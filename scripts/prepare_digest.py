"""Generate Substack digest locally (requires claude CLI), send for admin approval, save to DB.

Run this locally before the Monday cron fires:
    uv run python scripts/prepare_digest.py
    uv run python scripts/prepare_digest.py --dry-run
"""
import asyncio
import argparse
import logging
from datetime import datetime

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, ContextTypes

from sgkids.config import settings
from sgkids.database import get_db, get_items_for_digest, save_digest_draft
from sgkids.processing.claude import compose_digest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

CHUNK_SIZE = 3800
APPROVE_CB = "digest_approve"
REJECT_CB = "digest_reject"


def _split_text(text: str) -> list[str]:
    chunks: list[str] = []
    current = ""
    for paragraph in text.split("\n\n"):
        block = paragraph + "\n\n"
        if len(current) + len(block) > CHUNK_SIZE:
            if current.strip():
                chunks.append(current.strip())
            current = block
        else:
            current += block
    if current.strip():
        chunks.append(current.strip())
    return chunks or [text[:CHUNK_SIZE]]


async def _send_for_approval(bot: Bot, draft: str, title: str) -> str:
    """Send draft to admin for approval. Returns 'approve', 'reject', or 'timeout'."""
    admin_id = settings.telegram_admin_chat_id
    timeout_minutes = settings.digest_approval_timeout_minutes

    chunks = _split_text(draft)
    for chunk in chunks[:-1]:
        await bot.send_message(chat_id=admin_id, text=chunk)
        await asyncio.sleep(0.5)

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("Approve", callback_data=APPROVE_CB),
        InlineKeyboardButton("Reject — Regenerate", callback_data=REJECT_CB),
    ]])
    await bot.send_message(
        chat_id=admin_id,
        text=chunks[-1] + f"\n\n---\n*{title}*\nApprove to save for Substack.",
        reply_markup=keyboard,
        parse_mode="Markdown",
    )

    result: dict = {"decision": None}
    app = Application.builder().token(settings.telegram_bot_token).build()

    async def _callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        if query.data in (APPROVE_CB, REJECT_CB) and str(query.message.chat.id) == str(admin_id):
            result["decision"] = "approve" if query.data == APPROVE_CB else "reject"
            await query.answer()
            await query.edit_message_reply_markup(reply_markup=None)
            await app.stop()

    app.add_handler(CallbackQueryHandler(_callback))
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
        await bot.send_message(chat_id=admin_id, text="Digest approval timed out — not saved.")
        return "timeout"
    return result["decision"]


async def _run(dry_run: bool, max_attempts: int = 3):
    db = get_db()
    items = get_items_for_digest(db, days=settings.max_item_age_days)
    if not items:
        logger.info("No items for digest this week")
        return

    now = datetime.now()
    title = f"Singapore for Kids — Week of {now.strftime('%d %B %Y')}"
    item_ids = [item["id"] for item in items]
    logger.info(f"Composing digest from {len(items)} items")

    if dry_run:
        draft = compose_digest(items)
        print(f"\n--- DRY RUN: Digest draft ---\n{draft}\n")
        return

    bot = Bot(token=settings.telegram_bot_token)
    for attempt in range(1, max_attempts + 1):
        logger.info(f"Composing digest (attempt {attempt}/{max_attempts})")
        draft = compose_digest(items)
        decision = await _send_for_approval(bot, draft, title)

        if decision == "approve":
            draft_id = save_digest_draft(db, title=title, body=draft, item_ids=item_ids)
            logger.info(f"Digest approved and saved to DB (draft_id={draft_id})")
            await bot.send_message(
                chat_id=settings.telegram_admin_chat_id,
                text=f"Digest saved. It will be published to Substack on the next scheduled run.\nTitle: {title}",
            )
            return
        elif decision == "reject":
            if attempt < max_attempts:
                await bot.send_message(
                    chat_id=settings.telegram_admin_chat_id,
                    text=f"Regenerating digest (attempt {attempt + 1}/{max_attempts})...",
                )
            else:
                await bot.send_message(
                    chat_id=settings.telegram_admin_chat_id,
                    text="Max regenerations reached — digest not saved.",
                )
                logger.warning("Digest rejected after max attempts")
        else:
            return  # timeout


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(_run(dry_run=args.dry_run))
