"""Job: publish a pre-approved Substack digest from the DB.

The digest must be prepared locally first (where the claude CLI is available):
    uv run python scripts/prepare_digest.py

This job only reads the approved draft from the DB and publishes it to Substack.
No Claude CLI required here — safe to run inside Docker.
"""
import asyncio
import logging
import argparse
import json
from datetime import datetime
from sgkids.database import get_db, get_approved_digest, mark_digest_sent, mark_digest_draft_published
from sgkids.publishers.substack import get_publisher
from sgkids.config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


async def _run_async(dry_run: bool, email_fallback: bool):
    db = get_db()
    draft = get_approved_digest(db)
    if not draft:
        logger.info("No approved digest found — run scripts/prepare_digest.py first")
        return

    title = draft["title"]
    body = draft["body"]
    item_ids = json.loads(draft["item_ids"])

    if dry_run:
        print(f"\n--- DRY RUN: Digest ---\nTitle: {title}\n\n{body}\n")
        return

    publisher = get_publisher(prefer_email=email_fallback)
    success = publisher.publish(title=title, body=body)
    if success:
        mark_digest_draft_published(db, draft["id"])
        mark_digest_sent(db, item_ids)
        logger.info(f"Digest published to Substack: {title}")
    else:
        logger.error("Digest publish to Substack failed — check logs")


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
