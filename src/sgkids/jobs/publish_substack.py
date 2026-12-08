"""Job: publish the weekly Substack digest and DM the owner the post link.

If a manually approved draft exists (scripts/prepare_digest.py), it is published.
Otherwise, when SUBSTACK_AUTO_PUBLISH is on (default), the digest is composed
with Claude from this week's items and published straight away.
"""
import asyncio
import logging
import argparse
import json
from datetime import datetime
from sgkids.database import (
    get_db,
    get_approved_digest,
    get_items_for_digest,
    mark_digest_sent,
    mark_digest_draft_published,
)
from sgkids.processing.claude import compose_digest
from sgkids.publishers.notify import notify_owner
from sgkids.publishers.substack import get_publisher
from sgkids.config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


def _auto_digest(db) -> tuple[str, str, list[int]] | None:
    items = get_items_for_digest(db, days=settings.max_item_age_days)
    if not items:
        logger.info("No items for digest this week")
        return None
    title = f"Singapore for Kids — Week of {datetime.now().strftime('%d %B %Y')}"
    logger.info(f"Composing digest from {len(items)} items")
    body = compose_digest(items)
    return title, body, [item["id"] for item in items]


async def _run_async(dry_run: bool, email_fallback: bool):
    db = get_db()
    draft = get_approved_digest(db)
    if draft:
        title, body = draft["title"], draft["body"]
        item_ids = json.loads(draft["item_ids"])
    elif settings.substack_auto_publish:
        try:
            composed = _auto_digest(db)
        except Exception as e:
            logger.error(f"Digest composition failed: {e}")
            if not dry_run:
                notify_owner(f"Substack: не удалось собрать дайджест — {type(e).__name__}. См. logs/substack.log")
            return
        if not composed:
            return
        title, body, item_ids = composed
    else:
        logger.info("No approved digest found — run scripts/prepare_digest.py first")
        return

    if dry_run:
        print(f"\n--- DRY RUN: Digest ---\nTitle: {title}\n\n{body}\n")
        return

    publisher = get_publisher(prefer_email=email_fallback)
    url = publisher.publish(title=title, body=body)
    if url:
        if draft:
            mark_digest_draft_published(db, draft["id"])
        mark_digest_sent(db, item_ids)
        logger.info(f"Digest published to Substack: {title} — {url}")
        notify_owner(f"Опубликован дайджест в Substack:\n{title}\n{url}")
    else:
        logger.error("Digest publish to Substack failed — check logs")
        notify_owner(f"Substack: публикация дайджеста «{title}» не удалась. См. logs/substack.log")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Print digest without publishing")
    parser.add_argument("--email-fallback", action="store_true", help="Use email-to-publish fallback")
    parser.add_argument("--force", action="store_true", help="Publish regardless of day-of-week check")
    args = parser.parse_args()

    if not args.force and not args.dry_run:
        today_weekday = datetime.now().weekday()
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
