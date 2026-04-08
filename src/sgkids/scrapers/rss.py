import feedparser
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from sgkids.models import RawItem
from sgkids.scrapers.base import AbstractScraper, fetch_article_body
from sgkids.processing.deduplication import make_url_hash, make_content_hash
from sgkids.config import settings

logger = logging.getLogger(__name__)


class RssScraper(AbstractScraper):
    def __init__(
        self,
        name: str,
        url: str,
        fetch_full_article: bool = False,
        article_body_selector: str | None = None,
    ):
        self.name = name
        self.url = url
        self.fetch_full_article = fetch_full_article
        self.article_body_selector = article_body_selector

    def scrape(self) -> list[RawItem]:
        logger.info(f"Scraping RSS: {self.name} ({self.url})")
        feed = feedparser.parse(self.url)
        items = []
        now = datetime.now(timezone.utc)
        for entry in feed.entries:
            url = entry.get("link", "")
            title = entry.get("title", "")
            body = entry.get("summary", entry.get("content", [{}])[0].get("value", ""))
            try:
                published_at = parsedate_to_datetime(entry.get("published", ""))
            except Exception:
                published_at = None

            if published_at and (now - published_at).days > settings.max_item_age_days:
                continue

            url_hash = make_url_hash(url) if url else make_content_hash(self.name, title, body)
            content_hash = make_content_hash(self.name, title, body)

            items.append(RawItem(
                id=None,
                source_name=self.name,
                source_type="rss",
                url=url or None,
                title=title,
                body=body,
                published_at=published_at,
                scraped_at=now,
                url_hash=url_hash,
                content_hash=content_hash,
                status="pending",
            ))

        if self.fetch_full_article:
            items = self._enrich_with_full_articles(items)

        logger.info(f"  Found {len(items)} items from {self.name}")
        return items

    def _enrich_with_full_articles(self, items: list[RawItem]) -> list[RawItem]:
        """Replace truncated RSS summaries with full article text, fetched concurrently."""
        def fetch(item: RawItem) -> tuple[RawItem, str]:
            if not item.url:
                return item, ""
            return item, fetch_article_body(item.url, self.article_body_selector)

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(fetch, item): item for item in items}
            for future in as_completed(futures):
                item, full_body = future.result()
                if full_body:
                    item.body = full_body
        return items
