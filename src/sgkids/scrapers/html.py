import httpx
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from sgkids.models import RawItem
from sgkids.scrapers.base import AbstractScraper, fetch_article_body
from sgkids.processing.deduplication import make_url_hash, make_content_hash
from sgkids.config import settings

logger = logging.getLogger(__name__)


class HtmlScraper(AbstractScraper):
    def __init__(
        self,
        name: str,
        url: str,
        selectors: dict,
        fetch_full_article: bool = False,
        article_body_selector: str | None = None,
    ):
        self.name = name
        self.url = url
        self.selectors = selectors
        self.fetch_full_article = fetch_full_article
        self.article_body_selector = article_body_selector

    def scrape(self) -> list[RawItem]:
        logger.info(f"Scraping HTML: {self.name} ({self.url})")
        try:
            response = httpx.get(self.url, follow_redirects=True, timeout=30)
            response.raise_for_status()
        except Exception as e:
            logger.error(f"Failed to fetch {self.url}: {e}")
            return []

        soup = BeautifulSoup(response.text, "html.parser")
        items_sel = self.selectors.get("items", "article")
        item_elements = soup.select(items_sel)

        items = []
        now = datetime.now(timezone.utc)
        for el in item_elements:
            title = ""
            if title_sel := self.selectors.get("title"):
                title_el = el.select_one(title_sel)
                title = title_el.get_text(strip=True) if title_el else ""

            url = ""
            if url_sel := self.selectors.get("url"):
                url_el = el.select_one(url_sel)
                if url_el is None and el.name == "a":
                    url_el = el  # item itself is the link
                if url_el:
                    href = url_el.get("href", "")
                    url = href if href.startswith("http") else urljoin(self.url, href)

            desc = ""
            if desc_sel := self.selectors.get("description"):
                desc_el = el.select_one(desc_sel)
                desc = desc_el.get_text(strip=True) if desc_el else ""

            if not title and not desc:
                continue

            url_hash = make_url_hash(url) if url else make_content_hash(self.name, title, desc)
            content_hash = make_content_hash(self.name, title, desc)

            items.append(RawItem(
                id=None,
                source_name=self.name,
                source_type="html",
                url=url or None,
                title=title,
                body=desc,
                published_at=None,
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
        """Replace card descriptions with full article text, fetched concurrently."""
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
