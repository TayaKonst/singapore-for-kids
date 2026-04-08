import httpx
import logging
from datetime import datetime, timezone
from bs4 import BeautifulSoup
from sgkids.models import RawItem
from sgkids.scrapers.base import AbstractScraper
from sgkids.processing.deduplication import make_url_hash, make_content_hash
from sgkids.config import settings

logger = logging.getLogger(__name__)

EVENTBRITE_API_BASE = "https://www.eventbriteapi.com/v3"


class EventbriteScraper(AbstractScraper):
    def __init__(self, org_id: str):
        self.org_id = org_id

    def scrape(self) -> list[RawItem]:
        logger.info(f"Scraping Eventbrite org: {self.org_id}")
        items = self._api_scrape()
        if not items:
            items = self._html_fallback()
        return items

    def _api_scrape(self) -> list[RawItem]:
        if not settings.eventbrite_api_key:
            return []
        try:
            headers = {"Authorization": f"Bearer {settings.eventbrite_api_key}"}
            url = f"{EVENTBRITE_API_BASE}/organizations/{self.org_id}/events/"
            params = {"status": "live", "order_by": "start_asc", "expand": "description"}
            resp = httpx.get(url, headers=headers, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            items = []
            now = datetime.now(timezone.utc)
            for event in data.get("events", []):
                event_url = event.get("url", "")
                title = event.get("name", {}).get("text", "")
                body = event.get("description", {}).get("text", "")
                url_hash = make_url_hash(event_url)
                content_hash = make_content_hash("eventbrite", title, body)
                items.append(RawItem(
                    id=None,
                    source_name="Eventbrite",
                    source_type="eventbrite",
                    url=event_url,
                    title=title,
                    body=body,
                    published_at=None,
                    scraped_at=now,
                    url_hash=url_hash,
                    content_hash=content_hash,
                    status="pending",
                ))
            return items
        except Exception as e:
            logger.warning(f"Eventbrite API failed for org {self.org_id}: {e}")
            return []

    def _html_fallback(self) -> list[RawItem]:
        logger.info(f"Eventbrite HTML fallback for org {self.org_id}")
        try:
            url = f"https://www.eventbrite.com/o/{self.org_id}/"
            resp = httpx.get(url, follow_redirects=True, timeout=30)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            items = []
            now = datetime.now(timezone.utc)
            for card in soup.select(".eds-event-card-content__content"):
                title_el = card.select_one(".eds-event-card-content__title")
                link_el = card.select_one("a[href]")
                title = title_el.get_text(strip=True) if title_el else ""
                event_url = link_el["href"] if link_el else ""
                url_hash = make_url_hash(event_url) if event_url else make_content_hash("eventbrite", title, "")
                content_hash = make_content_hash("eventbrite", title, "")
                items.append(RawItem(
                    id=None,
                    source_name="Eventbrite",
                    source_type="eventbrite",
                    url=event_url or None,
                    title=title,
                    body="",
                    published_at=None,
                    scraped_at=now,
                    url_hash=url_hash,
                    content_hash=content_hash,
                    status="pending",
                ))
            return items
        except Exception as e:
            logger.error(f"Eventbrite HTML fallback failed for org {self.org_id}: {e}")
            return []
