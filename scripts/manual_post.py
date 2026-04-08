"""Insert a manually crafted post into the DB and publish it to Telegram immediately."""
import asyncio
import hashlib
from datetime import datetime, timezone

from sgkids.database import get_db, insert_raw_item, insert_processed_item
from sgkids.models import RawItem, ProcessedItem
from sgkids.publishers.telegram_bot import publish_posts

SOURCE_URL = "https://mailchi.mp/ohopenhouse/friends-of-oh-step-inside-one-of-singapores-last-kelongs-17450218?e=fd6bcb38e1"

ADAPTED_TEXT = """*OH! Open House — Events this weekend in Singapore*

🏡 *House of Collectors: Nicholas Song*
Sat 28 Mar, 2–4pm | Pasir Ris | $40/person
Private viewing of artworks by local artists. RSVP: shannon@ohopenhouse.org

🎨 *Marking Matters? Marking Punggol*
14–29 Mar, 10am–10pm | The Cove, Waterway Point | Free
99 sculptures by Thai artist Mit Jai Inn — earn one by volunteering.
[markingpunggol.org](https://markingpunggol.org)

✋ *Breath at Light's Edge Workshop*
Sun 29 Mar, 10:30–11:30am | The Plaza, Waterway Point | $15 per adult-child pair
Create mini installations inspired by Punggol's landscape.

📚 *Dear Punggol: Storytelling Session*
Sun 29 Mar, 11am–12pm | Punggol Regional Library L1 | Free
Stories of Punggol's last farms with paper dioramas.

[See full programme and register](https://mailchi.mp/ohopenhouse/friends-of-oh-step-inside-one-of-singapores-last-kelongs-17450218?e=fd6bcb38e1)"""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


async def _send_direct(dry_run: bool) -> None:
    from sgkids.config import settings
    from sgkids.publishers.telegram_bot import _send_message
    from telegram import Bot

    if dry_run:
        print(f"\n--- DRY RUN: Telegram post ---\n{ADAPTED_TEXT}\n")
        return

    bot = Bot(token=settings.telegram_bot_token)
    success = await _send_message(bot, ADAPTED_TEXT, settings.telegram_channel_id)
    if success:
        print("Published to Telegram channel.")
    else:
        print("ERROR: Failed to send to Telegram.")

    ru_channel_id = (settings.telegram_ru_channel_id or "").strip()
    if ru_channel_id:
        from sgkids.processing.claude import translate_telegram_post_to_russian
        try:
            ru_text = translate_telegram_post_to_russian(ADAPTED_TEXT)
            ru_ok = await _send_message(bot, ru_text, ru_channel_id)
            print("Published Russian mirror." if ru_ok else "ERROR: Russian mirror failed.")
        except Exception as e:
            print(f"Russian translation/publish failed: {e}")


def insert_and_publish(dry_run: bool = False) -> None:
    db = get_db()
    now = datetime.now(timezone.utc)

    raw = RawItem(
        id=None,
        source_name="OH! Open House",
        source_type="manual",
        url=SOURCE_URL,
        title="OH! Open House — Events this weekend in Singapore",
        body=ADAPTED_TEXT,
        published_at=now,
        scraped_at=now,
        url_hash=_sha256(SOURCE_URL),
        content_hash=_sha256("OH! Open House" + ADAPTED_TEXT[:200]),
        status="processed",
    )

    existing = db.execute(
        "SELECT id FROM raw_items WHERE url_hash = ?", [raw.url_hash]
    ).fetchone()
    if existing:
        raw_id = existing[0]
        print(f"Raw item already exists (id={raw_id}), reusing.")
    else:
        raw_id = insert_raw_item(db, raw)
        print(f"Inserted raw item id={raw_id}")

    existing_proc = db.execute(
        "SELECT id FROM processed_items WHERE raw_item_id = ?", [raw_id]
    ).fetchone()
    if existing_proc:
        proc_id = existing_proc[0]
        db["processed_items"].update(proc_id, {"status": "telegram_sent", "telegram_sent_at": now.isoformat()})
        print(f"Processed item already exists (id={proc_id}), marked as sent.")
    else:
        processed = ProcessedItem(
            id=None,
            raw_item_id=raw_id,
            adapted_text=ADAPTED_TEXT,
            source_url=SOURCE_URL,
            processed_at=now,
            status="telegram_sent",
            quality_score=90,
        )
        proc_id = insert_processed_item(db, processed)
        db["processed_items"].update(proc_id, {"telegram_sent_at": now.isoformat()})
        print(f"Inserted processed item id={proc_id}")

    print(f"\nPublishing (dry_run={dry_run})...")
    asyncio.run(_send_direct(dry_run=dry_run))
    print("Done.")


if __name__ == "__main__":
    import sys
    dry = "--dry-run" in sys.argv
    insert_and_publish(dry_run=dry)
