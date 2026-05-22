"""Draft and publish today's two calendar posts: City Square Mall + RoboFest."""
import asyncio
import hashlib
import sys
from datetime import datetime, timezone

from sgkids.database import get_db, insert_raw_item, insert_processed_item
from sgkids.models import RawItem, ProcessedItem
from sgkids.processing.claude import adapt_item
from sgkids.publishers.telegram_bot import _send_message, translate_telegram_post_to_russian
from sgkids.config import settings
from telegram import Bot


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


POSTS = [
    {
        "calendar_id": 4,
        "processed_item_id": 237,  # exists — redraft
        "source_name": "The New Age Parents",
        "url": "https://thenewageparents.com/city-square-mall-march-school-holidays/",
        "title": "Nostalgic Carnival and Heritage Trail at City Square Mall — Closing This Weekend",
        "body": (
            "City Square Mall is running a school holidays programme until 12 April 2026, "
            "built around the site's history as the former New World Amusement Park. "
            "Uncle Ringo has brought back a nostalgic carnival with carousel, tea cup, and "
            "choo choo train rides on Level 1. A walking heritage trail in partnership with "
            "Hidden Heritage Singapore uncovers the area's stories through to 10 May. "
            "There are also eco-conscious workshops and floral installations throughout the campaign. "
            "This is the last weekend to catch the carnival rides before the programme ends on 12 April."
        ),
    },
    {
        "calendar_id": 46,
        "processed_item_id": None,  # new
        "source_name": "Science Centre Singapore",
        "url": "https://www.science.edu.sg/whats-on/workshops-activities/robofest",
        "title": "RoboFest 2026 — Singapore's Inaugural Robotics and AI Festival",
        "body": (
            "RoboFest 2026 runs 9–12 April 2026 at Science Centre Singapore, Singapore's inaugural "
            "robotics and AI festival. Tickets $4–$16, includes Science Centre admission. "
            "Four zones: The Playground (robot boxing, fire-fighting demos, comedy show, AI challenges), "
            "Robotics in Real Life (soft robotics, assistive robots, household robots), "
            "Learning Hub (hands-on programming, LEGO Education AI Kit Singapore debut, drone coding, "
            "Ameca humanoid robot interactions), and RoboCup Arena hosting the 18th RoboCup Singapore "
            "competition — the national selection for the world championship. "
            "Expert talks throughout. Weekdays 9am–5pm, weekends 10am–6pm."
        ),
    },
]


async def _publish(text: str, dry_run: bool) -> bool:
    if dry_run:
        print(f"\n{'='*60}\n{text}\n{'='*60}\n")
        return True
    bot = Bot(token=settings.telegram_bot_token)
    ok = await _send_message(bot, text, settings.telegram_channel_id)
    if ok:
        ru_channel_id = (settings.telegram_ru_channel_id or "").strip()
        if ru_channel_id:
            try:
                ru_text = translate_telegram_post_to_russian(text)
                await _send_message(bot, ru_text, ru_channel_id)
            except Exception as e:
                print(f"Russian mirror failed: {e}")
    return ok


def run(dry_run: bool = False) -> None:
    db = get_db()
    now = datetime.now(timezone.utc)

    for post in POSTS:
        print(f"\nDrafting: {post['title']}")
        adapted_text, quality_score = adapt_item(
            source_name=post["source_name"],
            title=post["title"],
            body=post["body"],
            url=post["url"],
        )
        print(f"Quality score: {quality_score}")

        if post["processed_item_id"]:
            # Update existing processed item with fresh text
            db["processed_items"].update(post["processed_item_id"], {
                "adapted_text": adapted_text,
                "quality_score": quality_score,
                "processed_at": now.isoformat(),
                "status": "ready",
            })
            proc_id = post["processed_item_id"]
            print(f"Updated processed_item id={proc_id}")
        else:
            # Insert new raw + processed item
            url_hash = _sha256(post["url"])
            existing_raw = db.execute(
                "SELECT id FROM raw_items WHERE url_hash = ?", [url_hash]
            ).fetchone()
            if existing_raw:
                raw_id = existing_raw[0]
            else:
                raw = RawItem(
                    id=None,
                    source_name=post["source_name"],
                    source_type="manual",
                    url=post["url"],
                    title=post["title"],
                    body=post["body"],
                    published_at=now,
                    scraped_at=now,
                    url_hash=url_hash,
                    content_hash=_sha256(post["source_name"] + post["body"][:200]),
                    status="processed",
                )
                raw_id = insert_raw_item(db, raw)
                print(f"Inserted raw_item id={raw_id}")

            processed = ProcessedItem(
                id=None,
                raw_item_id=raw_id,
                adapted_text=adapted_text,
                source_url=post["url"],
                processed_at=now,
                status="ready",
                quality_score=quality_score,
            )
            proc_id = insert_processed_item(db, processed)
            print(f"Inserted processed_item id={proc_id}")

            # Link to content_calendar
            db["content_calendar"].update(post["calendar_id"], {"processed_item_id": proc_id})

        # Publish
        ok = asyncio.run(_publish(adapted_text, dry_run=dry_run))
        if ok and not dry_run:
            db["processed_items"].update(proc_id, {
                "status": "telegram_sent",
                "telegram_sent_at": now.isoformat(),
            })
            db["content_calendar"].update(post["calendar_id"], {
                "status": "posted",
                "posted_at": now.isoformat(),
            })
            print(f"Published and marked sent (calendar_id={post['calendar_id']})")
        elif not ok:
            print(f"ERROR: Failed to publish (calendar_id={post['calendar_id']})")


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    run(dry_run=dry)
