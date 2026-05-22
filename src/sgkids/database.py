import sqlite3
import sqlite_utils
from datetime import datetime, timezone
from typing import Optional
from sgkids.models import RawItem, ProcessedItem
from sgkids.config import settings


def get_db() -> sqlite_utils.Database:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_utils.Database(settings.db_path)
    _ensure_schema(db)
    return db


def _ensure_schema(db: sqlite_utils.Database):
    if "digest_drafts" not in db.table_names():
        db["digest_drafts"].create({
            "id": int,
            "title": str,
            "body": str,
            "item_ids": str,  # JSON array
            "created_at": str,
            "status": str,    # approved | published
        }, pk="id", not_null={"title", "body", "item_ids", "created_at", "status"})

    if "raw_items" not in db.table_names():
        db["raw_items"].create({
            "id": int,
            "source_name": str,
            "source_type": str,
            "url": str,
            "title": str,
            "body": str,
            "published_at": str,
            "scraped_at": str,
            "url_hash": str,
            "content_hash": str,
            "status": str,
        }, pk="id", not_null={"source_name", "source_type", "body", "scraped_at", "url_hash", "content_hash", "status"})
        db["raw_items"].create_index(["url_hash"], unique=True, if_not_exists=True)
        db["raw_items"].create_index(["content_hash"], if_not_exists=True)
        db["raw_items"].create_index(["status"], if_not_exists=True)

    if "processed_items" not in db.table_names():
        db["processed_items"].create({
            "id": int,
            "raw_item_id": int,
            "adapted_text": str,
            "source_url": str,
            "processed_at": str,
            "status": str,
            "telegram_sent_at": str,
            "digest_sent_at": str,
            "quality_score": int,
        }, pk="id", not_null={"raw_item_id", "adapted_text", "processed_at", "status"},
           foreign_keys=[("raw_item_id", "raw_items", "id")])
        db["processed_items"].create_index(["raw_item_id"], if_not_exists=True)
        db["processed_items"].create_index(["status"], if_not_exists=True)
    else:
        # Additive migration: add quality_score column if it does not exist yet
        existing_cols = {col.name for col in db["processed_items"].columns}
        if "quality_score" not in existing_cols:
            db["processed_items"].add_column("quality_score", int)


def url_hash_exists(db: sqlite_utils.Database, url_hash: str) -> bool:
    return db.execute("SELECT 1 FROM raw_items WHERE url_hash = ?", [url_hash]).fetchone() is not None


def content_hash_exists(db: sqlite_utils.Database, content_hash: str) -> bool:
    return db.execute("SELECT 1 FROM raw_items WHERE content_hash = ?", [content_hash]).fetchone() is not None


def insert_raw_item(db: sqlite_utils.Database, item: RawItem) -> int:
    row = {
        "source_name": item.source_name,
        "source_type": item.source_type,
        "url": item.url,
        "title": item.title,
        "body": item.body,
        "published_at": item.published_at.isoformat() if item.published_at else None,
        "scraped_at": item.scraped_at.isoformat(),
        "url_hash": item.url_hash,
        "content_hash": item.content_hash,
        "status": item.status,
    }
    return db["raw_items"].insert(row).last_pk


def get_pending_raw_items(db: sqlite_utils.Database) -> list[dict]:
    conn = db.conn
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM raw_items WHERE status = 'pending' ORDER BY scraped_at ASC"
    ).fetchall()
    conn.row_factory = None
    return [dict(row) for row in rows]


def mark_raw_item_status(db: sqlite_utils.Database, item_id: int, status: str):
    db["raw_items"].update(item_id, {"status": status})


def insert_processed_item(db: sqlite_utils.Database, item: ProcessedItem) -> int:
    row = {
        "raw_item_id": item.raw_item_id,
        "adapted_text": item.adapted_text,
        "source_url": item.source_url,
        "processed_at": item.processed_at.isoformat(),
        "status": item.status,
        "telegram_sent_at": None,
        "digest_sent_at": None,
        "quality_score": item.quality_score,
    }
    return db["processed_items"].insert(row).last_pk


def get_ready_processed_items(db: sqlite_utils.Database, limit: int = 5) -> list[dict]:
    conn = db.conn
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM processed_items WHERE status = 'ready' ORDER BY processed_at ASC LIMIT ?",
        [limit]
    ).fetchall()
    conn.row_factory = None
    return [dict(row) for row in rows]


def get_ready_processed_items_with_source(db: sqlite_utils.Database, limit: int = 50) -> list[dict]:
    conn = db.conn
    conn.row_factory = sqlite3.Row
    freshness_hours = settings.item_freshness_hours
    threshold = settings.quality_score_threshold
    rows = conn.execute(
        """SELECT pi.*, ri.source_name, ri.title, ri.published_at
           FROM processed_items pi
           JOIN raw_items ri ON pi.raw_item_id = ri.id
           WHERE pi.status = 'ready'
             AND ri.scraped_at >= datetime('now', ?)
           ORDER BY COALESCE(pi.quality_score, 0) DESC, pi.processed_at DESC
           LIMIT ?""",
        [f"-{freshness_hours} hours", limit],
    ).fetchall()
    conn.row_factory = None
    return [dict(row) for row in rows]



def expire_stale_items(db: sqlite_utils.Database):
    """Mark raw items as expired if they are outside the freshness window and not yet processed/published."""
    freshness_hours = settings.item_freshness_hours
    db.conn.execute(
        """UPDATE raw_items
           SET status = 'expired'
           WHERE status IN ('pending', 'failed')
             AND scraped_at < datetime('now', ?)""",
        [f"-{freshness_hours} hours"],
    )
    db.conn.commit()


def reset_recent_failed_items(db: sqlite_utils.Database):
    """Reset failed items that are still within the freshness window back to pending for retry."""
    freshness_hours = settings.item_freshness_hours
    db.conn.execute(
        """UPDATE raw_items
           SET status = 'pending'
           WHERE status = 'failed'
             AND scraped_at >= datetime('now', ?)""",
        [f"-{freshness_hours} hours"],
    )
    db.conn.commit()


def cleanup_old_records(db: sqlite_utils.Database):
    """Delete raw and processed items older than retention_days with terminal statuses."""
    retention_days = settings.item_retention_days
    cutoff = f"-{retention_days} days"
    # Delete processed items first (FK child)
    db.conn.execute(
        """DELETE FROM processed_items
           WHERE id IN (
               SELECT pi.id FROM processed_items pi
               JOIN raw_items ri ON pi.raw_item_id = ri.id
               WHERE ri.scraped_at < datetime('now', ?)
                 AND (ri.status IN ('skipped', 'expired')
                      OR pi.telegram_sent_at IS NOT NULL
                      OR pi.digest_sent_at IS NOT NULL)
           )""",
        [cutoff],
    )
    db.conn.execute(
        """DELETE FROM raw_items
           WHERE scraped_at < datetime('now', ?)
             AND status IN ('skipped', 'expired', 'processed')""",
        [cutoff],
    )
    db.conn.commit()


def count_telegram_sent_between(db: sqlite_utils.Database, start_iso: str, end_iso: str) -> int:
    row = db.execute(
        """SELECT COUNT(*)
           FROM processed_items
           WHERE telegram_sent_at IS NOT NULL
             AND telegram_sent_at >= ?
             AND telegram_sent_at < ?""",
        [start_iso, end_iso],
    ).fetchone()
    return int(row[0]) if row else 0


def get_last_telegram_sent_source(db: sqlite_utils.Database) -> Optional[str]:
    row = db.execute(
        """SELECT ri.source_name
           FROM processed_items pi
           JOIN raw_items ri ON pi.raw_item_id = ri.id
           WHERE pi.telegram_sent_at IS NOT NULL
           ORDER BY pi.telegram_sent_at DESC
           LIMIT 1"""
    ).fetchone()
    return str(row[0]) if row else None


def mark_telegram_sent(db: sqlite_utils.Database, item_id: int):
    db["processed_items"].update(item_id, {
        "status": "telegram_sent",
        "telegram_sent_at": datetime.now(timezone.utc).isoformat(),
    })


def get_items_for_digest(db: sqlite_utils.Database, days: int = 7) -> list[dict]:
    conn = db.conn
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT pi.*, ri.source_name, ri.source_type, ri.published_at
           FROM processed_items pi
           JOIN raw_items ri ON pi.raw_item_id = ri.id
           WHERE pi.digest_sent_at IS NULL
             AND pi.status IN ('ready', 'telegram_sent')
             AND pi.processed_at >= datetime('now', ?)
           ORDER BY pi.processed_at DESC""",
        [f"-{days} days"]
    ).fetchall()
    conn.row_factory = None
    return [dict(row) for row in rows]


def mark_digest_sent(db: sqlite_utils.Database, item_ids: list[int]):
    for item_id in item_ids:
        db["processed_items"].update(item_id, {
            "digest_sent_at": datetime.utcnow().isoformat(),
        })


def save_digest_draft(db: sqlite_utils.Database, title: str, body: str, item_ids: list[int]) -> int:
    import json
    return db["digest_drafts"].insert({
        "title": title,
        "body": body,
        "item_ids": json.dumps(item_ids),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "approved",
    }).last_pk


def get_approved_digest(db: sqlite_utils.Database) -> Optional[dict]:
    conn = db.conn
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM digest_drafts WHERE status = 'approved' ORDER BY created_at ASC LIMIT 1"
    ).fetchone()
    conn.row_factory = None
    return dict(row) if row else None


def mark_digest_draft_published(db: sqlite_utils.Database, draft_id: int):
    db["digest_drafts"].update(draft_id, {"status": "published"})
