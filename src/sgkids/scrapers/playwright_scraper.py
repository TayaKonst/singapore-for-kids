"""Generic Playwright-based scraper for JavaScript-rendered pages."""
import asyncio
import logging
from datetime import datetime, timezone
from urllib.parse import urljoin
from playwright.async_api import async_playwright
from bs4 import BeautifulSoup
from sgkids.models import RawItem
from sgkids.scrapers.base import AbstractScraper
from sgkids.processing.deduplication import make_url_hash, make_content_hash

logger = logging.getLogger(__name__)


class PlaywrightScraper(AbstractScraper):
    def __init__(self, name: str, url: str, selectors: dict, wait_seconds: float = 4.0):
        self.name = name
        self.url = url
        self.selectors = selectors
        self.wait_seconds = wait_seconds

    def scrape(self) -> list[RawItem]:
        return asyncio.run(self._scrape_async())

    async def _scrape_async(self) -> list[RawItem]:
        logger.info(f"Scraping (Playwright): {self.name} ({self.url})")
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                page = await browser.new_page()
                await page.goto(self.url, wait_until="domcontentloaded", timeout=30000)
                await asyncio.sleep(self.wait_seconds)
                html = await page.content()
                await browser.close()
        except Exception as e:
            logger.error(f"Playwright failed for {self.name}: {e}")
            return []

        soup = BeautifulSoup(html, "html.parser")
        items_sel = self.selectors.get("items", "article")
        elements = soup.select(items_sel)

        items = []
        now = datetime.now(timezone.utc)
        for el in elements:
            title = ""
            if title_sel := self.selectors.get("title"):
                title_el = el.select_one(title_sel)
                title = title_el.get_text(strip=True) if title_el else ""

            url = ""
            if url_sel := self.selectors.get("url"):
                url_el = el.select_one(url_sel)
                if url_el is None and el.name == "a":
                    url_el = el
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
                source_type="playwright",
                url=url or None,
                title=title,
                body=desc,
                published_at=None,
                scraped_at=now,
                url_hash=url_hash,
                content_hash=content_hash,
                status="pending",
            ))

        logger.info(f"  Found {len(items)} items from {self.name}")
        return items
