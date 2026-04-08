from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class RawItem:
    id: Optional[int]
    source_name: str
    source_type: str  # rss, html, telegram, instagram, eventbrite, meetup
    url: Optional[str]
    title: Optional[str]
    body: str
    published_at: Optional[datetime]
    scraped_at: datetime
    url_hash: str
    content_hash: str
    status: str = "pending"  # pending, processing, processed, failed, skipped


@dataclass
class ProcessedItem:
    id: Optional[int]
    raw_item_id: int
    adapted_text: str
    source_url: Optional[str]
    processed_at: datetime
    status: str = "ready"  # ready, telegram_sent, digest_sent
    telegram_sent_at: Optional[datetime] = None
    digest_sent_at: Optional[datetime] = None
    quality_score: Optional[int] = None
