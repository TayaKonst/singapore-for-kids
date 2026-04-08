import httpx
import logging
from datetime import datetime, timezone
from sgkids.models import RawItem
from sgkids.scrapers.base import AbstractScraper
from sgkids.processing.deduplication import make_url_hash, make_content_hash

logger = logging.getLogger(__name__)

BASE_URL = "https://www.sistic.com.sg"
API_URL = "https://cms.sistic.com.sg/sistic/docroot/api/homepage-main?client=1"


class SisticScraper(AbstractScraper):
    def scrape(self) -> list[RawItem]:
        logger.info("Scraping SISTIC API")
        now = datetime.now(timezone.utc)
        items = []

        try:
            r = httpx.get(
                API_URL,
                headers={"User-Agent": "Mozilla/5.0", "Referer": BASE_URL},
                timeout=20,
            )
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            logger.error(f"SISTIC API error: {e}")
            return []

        for section in ("this-week", "attractions"):
            for event in data.get(section, []):
                title = event.get("title") or event.get("name", "")
                alias = event.get("alias", "")
                synopsis = event.get("synopsis", "") or event.get("rich_synopsis", "")
                # strip basic HTML tags from synopsis
                import re
                synopsis = re.sub(r"<[^>]+>", "", synopsis or "").strip()
                venue = event.get("venue_name", "")
                event_date = event.get("event_date", "")
                desc = synopsis
                if venue or event_date:
                    desc = f"{synopsis} | {venue} | {event_date}".strip(" |")

                url = f"{BASE_URL}/events/{alias}" if alias else ""

                if not title:
                    continue

                url_hash = make_url_hash(url) if url else make_content_hash("SISTIC", title, desc)
                content_hash = make_content_hash("SISTIC", title, desc)

                items.append(RawItem(
                    id=None,
                    source_name="SISTIC",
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

        # deduplicate within batch
        seen = set()
        unique = []
        for item in items:
            if item.url_hash not in seen:
                seen.add(item.url_hash)
                unique.append(item)

        logger.info(f"  Found {len(unique)} items from SISTIC")
        return unique
