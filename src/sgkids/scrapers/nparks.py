import httpx
import logging
from datetime import datetime, timezone, timedelta
from bs4 import BeautifulSoup
from sgkids.models import RawItem
from sgkids.scrapers.base import AbstractScraper
from sgkids.processing.deduplication import make_url_hash, make_content_hash
from sgkids.config import settings

logger = logging.getLogger(__name__)

AJAX_URL = "https://www.nparks.gov.sg/visit/events/EventList"
BASE_URL = "https://www.nparks.gov.sg"


class NparksScraper(AbstractScraper):
    def scrape(self) -> list[RawItem]:
        logger.info("Scraping NParks events (AJAX)")
        try:
            now = datetime.now(timezone.utc)
            payload = {
                "searchQuery": "",
                "DateFrom": now.strftime("%d/%m/%Y"),
                "DateTo": (now + timedelta(days=30)).strftime("%d/%m/%Y"),
                "SuitablilitySelection": "Families,Children",
                "page": 1,
            }
            headers = {
                "X-Requested-With": "XMLHttpRequest",
                "Referer": "https://www.nparks.gov.sg/visit/events",
            }
            resp = httpx.post(AJAX_URL, data=payload, headers=headers, timeout=30)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            items = []
            for card in soup.select(".card, .event-card, article"):
                title_el = card.select_one("h3, h2, .card-title, .event-title")
                link_el = card.select_one("a[href]")
                desc_el = card.select_one("p, .card-text, .event-description")

                title = title_el.get_text(strip=True) if title_el else ""
                href = link_el["href"] if link_el else ""
                url = href if href.startswith("http") else f"{BASE_URL}{href}"
                body = desc_el.get_text(strip=True) if desc_el else ""

                if not title:
                    continue

                url_hash = make_url_hash(url) if url else make_content_hash("NParks", title, body)
                content_hash = make_content_hash("NParks", title, body)
                items.append(RawItem(
                    id=None,
                    source_name="NParks Events",
                    source_type="html",
                    url=url or None,
                    title=title,
                    body=body,
                    published_at=None,
                    scraped_at=now,
                    url_hash=url_hash,
                    content_hash=content_hash,
                    status="pending",
                ))
            logger.info(f"  Found {len(items)} items from NParks")
            return items
        except Exception as e:
            logger.error(f"NParks scraper failed: {e}")
            return []
