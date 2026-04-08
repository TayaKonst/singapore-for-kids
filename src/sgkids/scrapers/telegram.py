import logging
import asyncio
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse
from telethon.sync import TelegramClient
from sgkids.models import RawItem
from sgkids.scrapers.base import AbstractScraper
from sgkids.processing.deduplication import make_url_hash, make_content_hash
from sgkids.config import settings

logger = logging.getLogger(__name__)


def _normalise_channel_username(channel: str) -> str:
    value = (channel or "").strip()
    if not value:
        return value
    if value.startswith("http://") or value.startswith("https://"):
        parsed = urlparse(value)
        path = parsed.path.strip("/")
        if path.startswith("s/"):
            path = path[2:]
        if "/" in path:
            path = path.split("/", 1)[0]
        return path
    if value.startswith("@"):
        return value[1:]
    return value


class TelegramScraper(AbstractScraper):
    def __init__(self, channel_username: str):
        self.channel_username = _normalise_channel_username(channel_username)

    def scrape(self) -> list[RawItem]:
        logger.info(f"Scraping Telegram channel: @{self.channel_username}")
        try:
            return asyncio.run(self._async_scrape())
        except Exception as e:
            logger.error(f"Telegram scraper failed for @{self.channel_username}: {e}")
            return []

    async def _async_scrape(self) -> list[RawItem]:
        async with TelegramClient(
            settings.telethon_session,
            settings.telegram_api_id,
            settings.telegram_api_hash,
        ) as client:
            items = []
            now = datetime.now(timezone.utc)
            cutoff = now - timedelta(days=settings.max_item_age_days)
            async for msg in client.iter_messages(self.channel_username, limit=50):
                if not msg.text:
                    continue
                if msg.date < cutoff:
                    break
                url = None
                if msg.entities:
                    for ent in msg.entities:
                        if hasattr(ent, "url") and ent.url:
                            url = ent.url
                            break
                content_hash = make_content_hash(self.channel_username, "", msg.text)
                url_hash = make_url_hash(url) if url else content_hash
                items.append(RawItem(
                    id=None,
                    source_name=f"TG:{self.channel_username}",
                    source_type="telegram",
                    url=url,
                    title=None,
                    body=msg.text,
                    published_at=msg.date,
                    scraped_at=now,
                    url_hash=url_hash,
                    content_hash=content_hash,
                    status="pending",
                ))
            logger.info(f"  Found {len(items)} items from @{self.channel_username}")
            return items
