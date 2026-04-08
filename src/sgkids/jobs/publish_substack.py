"""Job: compile and publish weekly Substack digest with Telegram admin approval."""
import asyncio
import logging
import argparse
from datetime import datetime
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, ContextTypes
from sgkids.database import get_db, get_items_for_digest, mark_digest_sent
from sgkids.processing.claude import compose_digest
from sgkids.publishers.substack import get_publisher
from sgkids.config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

CHUNK_SIZE = 3800  # Telegram message limit is 4096 chars; stay safely under
APPROVE_CB = "digest_approve"
REJECT_CB = "digest_reject"


def _split_text(text: str, chunk_size: int = CHUNK_SIZE) -> list[str]:
    """Split long text into chunks at paragraph boundaries."""
    chunks: list[str] = []
    current = ""
    for paragraph in text.split("\n\n"):
        block = paragraph + "\n\n"
        if len(current) + len(block) > chunk_size:
            if current.strip():
                chunks.append(current.strip())
            current = block
        else:
            current += block
    if current.strip():
        chunks.append(current.strip())
    return chunks or [text[:chunk_size]]


async def _send_digest_for_approval(bot: Bot, draft: str, title: str) -> str:
    """Send digest draft to admin in chunks with Approve/Reject buttons. Returns 'approve' or 'reject'."""
    admin_id = settings.telegram_admin_chat_id
    timeout_minutes = settings.digest_approval_timeout_minutes

    chunks = _split_text(draft)
    # Send all but last chunk as plain messages
    for chunk in chunks[:-1]:
        await bot.send_message(chat_id=admin_id, text=chunk)
        await asyncio.sleep(0.5)

    # Last chunk has the approval buttons
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("Approve", callback_data=APPROVE_CB),
        InlineKeyboardButton("Reject — Regenerate", callback_data=REJECT_CB),
    ]])
    await bot.send_message(
        chat_id=admin_id,
        text=chunks[-1] + f"\n\n---\n*{title}*\nApprove to publish to Substack.",
        reply_markup=keyboard,
        parse_mode="Markdown",
    )

    # Poll for callback
    result: dict = {"decision": None}
    app = Application.builder().token(settings.telegram_bot_token).build()

    async def _callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        if query.data in (APPROVE_CB, REJECT_CB) and str(query.message.chat.id) == str(admin_id):
            result["decision"] = "approve" if query.data == APPROVE_CB else "reject"
            await query.answer()
            await query.edit_message_reply_markup(reply_markup=None)
            await app.stop()

    app.add_handler(CallbackQueryHandler(_callback_handler))
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)

    deadline = asyncio.get_event_loop().time() + timeout_minutes * 60
    while result["decision"] is None and asyncio.get_event_loop().time() < deadline:
        await asyncio.sleep(5)

    await app.updater.stop()
    await app.stop()
    await app.shutdown()

    if result["decision"] is None:
        await bot.send_message(chat_id=admin_id, text="Digest approval timed out — not published.")
        return "timeout"
    return result["decision"]


async def _run_async(dry_run: bool, email_fallback: bool, max_regenerations: int = 3):
    db = get_db()
    items = get_items_for_digest(db, days=settings.max_item_age_days)
    if not items:
        logger.info("No items for digest this week")
        return

    logger.info(f"Composing digest from {len(items)} items")
    now = datetime.now()
    title = f"Singapore for Kids — Week of {now.strftime('%d %B %Y')}"
    publisher = get_publisher(prefer_email=email_fallback)

    if dry_run:
        draft = compose_digest(items)
        print(f"\n--- DRY RUN: Digest draft ---\n{draft}\n")
        return

    if not settings.telegram_admin_chat_id:
        # No admin chat configured — publish directly without approval
        logger.warning("No TELEGRAM_ADMIN_CHAT_ID set — publishing digest without approval")
        draft = compose_digest(items)
        success = publisher.publish(title=title, body=draft)
        if success:
            mark_digest_sent(db, [item["id"] for item in items])
            logger.info(f"Digest published: {title}")
        return

    bot = Bot(token=settings.telegram_bot_token)
    for attempt in range(1, max_regenerations + 1):
        logger.info(f"Composing digest draft (attempt {attempt})")
        draft = compose_digest(items)
        decision = await _send_digest_for_approval(bot, draft, title)

        if decision == "approve":
            success = publisher.publish(title=title, body=draft)
            if success:
                mark_digest_sent(db, [item["id"] for item in items])
                logger.info(f"Digest approved and published: {title}")
                await bot.send_message(
                    chat_id=settings.telegram_admin_chat_id,
                    text=f"Digest published to Substack: {title}",
                )
            else:
                logger.error("Digest publish failed after approval")
                await bot.send_message(
                    chat_id=settings.telegram_admin_chat_id,
                    text="Digest publish to Substack failed — check logs.",
                )
            return
        elif decision == "reject":
            if attempt < max_regenerations:
                await bot.send_message(
                    chat_id=settings.telegram_admin_chat_id,
                    text=f"Regenerating digest (attempt {attempt + 1}/{max_regenerations})...",
                )
            else:
                await bot.send_message(
                    chat_id=settings.telegram_admin_chat_id,
                    text="Max regenerations reached — digest not published.",
                )
                logger.warning("Digest rejected after max regenerations")
            continue
        else:
            # timeout
            return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Print digest without publishing or sending to admin")
    parser.add_argument("--email-fallback", action="store_true", help="Use email-to-publish fallback")
    parser.add_argument("--force", action="store_true", help="Publish regardless of day-of-week check")
    args = parser.parse_args()

    if not args.force and not args.dry_run:
        today_weekday = datetime.now().weekday()  # 0=Monday, 4=Friday
        newsletter_weekdays = {int(d.strip()) for d in settings.newsletter_weekdays.split(",")}
        if today_weekday not in newsletter_weekdays:
            logger.info(
                "Skipping digest: today is weekday %s, newsletter runs on weekdays %s",
                today_weekday,
                sorted(newsletter_weekdays),
            )
            return

    asyncio.run(_run_async(dry_run=args.dry_run, email_fallback=args.email_fallback))


if __name__ == "__main__":
    main()
