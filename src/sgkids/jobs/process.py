"""Job: Claude-process all pending RawItems."""
import logging
from sgkids.database import (
    get_db, get_pending_raw_items, mark_raw_item_status, insert_processed_item,
    reset_recent_failed_items, expire_stale_items, cleanup_old_records,
)
from sgkids.processing.claude import process_raw_item, is_relevant, ClaudeAuthError
from sgkids.publishers.telegram_bot import alert_admin_sync
from sgkids.config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


def run():
    db = get_db()
    reset_recent_failed_items(db)
    expire_stale_items(db)
    cleanup_old_records(db)
    pending = get_pending_raw_items(db)[:settings.max_process_items_per_run]
    logger.info(f"Processing {len(pending)} pending items (cap: {settings.max_process_items_per_run})")
    processed = 0
    skipped = 0
    failed = 0
    for raw in pending:
        try:
            if not is_relevant(raw.get("title") or "", raw.get("body") or ""):
                logger.info(f"Skipping irrelevant item {raw['id']}: {raw.get('title', '')[:60]}")
                mark_raw_item_status(db, raw["id"], "skipped")
                skipped += 1
                continue
            processed_item = process_raw_item(raw)
            insert_processed_item(db, processed_item)
            mark_raw_item_status(db, raw["id"], "processed")
            processed += 1
        except ClaudeAuthError as e:
            # Auth is down: leave this item retryable (failed -> reset to pending
            # next run) and stop — every remaining item would fail the same way.
            logger.error(f"Claude auth failure on item {raw['id']}, aborting run: {e}")
            mark_raw_item_status(db, raw["id"], "failed")
            failed += 1
            alert_admin_sync(
                "Claude CLI auth is down (token expired/revoked). Processing paused; "
                "run `claude setup-token` on the droplet to restore. Items are queued for retry."
            )
            break
        except Exception as e:
            logger.warning(f"Failed to process item {raw['id']}: {e}")
            mark_raw_item_status(db, raw["id"], "failed")
            failed += 1

    logger.info(f"Process complete. Processed: {processed}, Skipped: {skipped}, Failed: {failed}")


if __name__ == "__main__":
    run()
