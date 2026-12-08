"""Re-generate the text of not-yet-published items in the current post style.

Takes every processed_items row with status='ready', re-runs adapt_item() on its
raw source, and updates adapted_text + quality_score. Use after changing
SINGLE_ITEM_PROMPT so the queue doesn't publish posts in the old style.

    uv run python scripts/readapt_ready.py --dry-run --limit 3
    uv run python scripts/readapt_ready.py
"""
import argparse
import logging

from sgkids.database import get_db
from sgkids.processing.claude import ClaudeAuthError, adapt_item

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print before/after, don't write to DB")
    parser.add_argument("--limit", type=int, default=0, help="max items to re-adapt (0 = all)")
    args = parser.parse_args()

    db = get_db()
    sql = """
        SELECT p.id AS processed_id, p.adapted_text, p.quality_score,
               r.source_name, r.title, r.body, r.url
        FROM processed_items p
        JOIN raw_items r ON r.id = p.raw_item_id
        WHERE p.status = 'ready'
        ORDER BY p.id DESC
    """
    rows = list(db.query(sql))
    if args.limit:
        rows = rows[: args.limit]
    logger.info(f"Re-adapting {len(rows)} ready item(s){' (dry run)' if args.dry_run else ''}")

    updated = failed = 0
    for row in rows:
        try:
            text, score = adapt_item(
                source_name=row["source_name"] or "",
                title=row["title"] or "",
                body=row["body"] or "",
                url=row["url"] or "",
            )
        except ClaudeAuthError as e:
            logger.error(f"Claude auth failure, stopping: {e}")
            break
        except Exception as e:
            logger.warning(f"Item {row['processed_id']}: re-adapt failed, keeping old text: {e}")
            failed += 1
            continue

        if args.dry_run:
            print(f"\n===== #{row['processed_id']} (score {row['quality_score']} -> {score}) =====")
            print(f"--- BEFORE ---\n{row['adapted_text']}\n--- AFTER ---\n{text}")
        else:
            db["processed_items"].update(
                row["processed_id"], {"adapted_text": text, "quality_score": score}
            )
        updated += 1

    logger.info(f"Done: {updated} re-adapted, {failed} failed")


if __name__ == "__main__":
    main()
