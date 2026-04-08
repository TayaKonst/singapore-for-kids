import httpx
import logging
from datetime import datetime, timezone
from sgkids.models import RawItem
from sgkids.scrapers.base import AbstractScraper
from sgkids.processing.deduplication import make_url_hash, make_content_hash

logger = logging.getLogger(__name__)

BASE_URL = "https://www.esplanade.com"
API_URL = f"{BASE_URL}/sitecore/api/website/event/listing/view-by-event"
API_PARAMS = {
    "languages": "en",
    "pageSize": 30,
    "pageNumber": 1,
    "parentId": "d3a2e2b2054f4374b469a678b9405d13",
    "datasourceId": "1ca038b825df4b49ac3afcaf7889777d",
}


class EsplanadeScraper(AbstractScraper):
    def scrape(self) -> list[RawItem]:
        logger.info("Scraping Esplanade API")
        items = []
        now = datetime.now(timezone.utc)

        for event_type in ("upcoming", "ongoing"):
            try:
                r = httpx.get(
                    API_URL,
                    params={**API_PARAMS, "eventType": event_type},
                    headers={"User-Agent": "Mozilla/5.0", "Referer": BASE_URL},
                    timeout=20,
                )
                r.raise_for_status()
                listings = r.json().get("Listings", [])
                for listing in listings:
                    pd = listing.get("PageData", {})
                    title = pd.get("Title", "")
                    desc = pd.get("Description", "")
                    relative_url = pd.get("Url", "")
                    url = f"{BASE_URL}{relative_url}" if relative_url else ""
                    venue = listing.get("Venue", "")
                    display_date = listing.get("DisplayDate", "")
                    if venue or display_date:
                        desc = f"{desc} | {venue} | {display_date}".strip(" |")

                    if not title:
                        continue

                    url_hash = make_url_hash(url) if url else make_content_hash("Esplanade", title, desc)
                    content_hash = make_content_hash("Esplanade", title, desc)

                    items.append(RawItem(
                        id=None,
                        source_name="Esplanade",
                        source_type="json_api",
                        url=url or None,
                        title=title,
                        body=desc,
                        published_at=None,
                        scraped_at=now,
                        url_hash=url_hash,
                        content_hash=content_hash,
                        status="pending",
                    ))
            except Exception as e:
                logger.error(f"Esplanade API error for eventType={event_type}: {e}")

        # deduplicate by url_hash within this batch
        seen = set()
        unique = []
        for item in items:
            if item.url_hash not in seen:
                seen.add(item.url_hash)
                unique.append(item)

        logger.info(f"  Found {len(unique)} items from Esplanade")
        return unique
