import httpx
import logging
from datetime import datetime, timezone
from bs4 import BeautifulSoup
from sgkids.models import RawItem
from sgkids.scrapers.base import AbstractScraper
from sgkids.processing.deduplication import make_url_hash, make_content_hash
from sgkids.config import settings

logger = logging.getLogger(__name__)

MEETUP_GRAPHQL_URL = "https://api.meetup.com/gql"


class MeetupScraper(AbstractScraper):
    def __init__(self, keyword: str):
        self.keyword = keyword

    def scrape(self) -> list[RawItem]:
        logger.info(f"Scraping Meetup keyword: {self.keyword}")
        items = self._graphql_scrape()
        if not items:
            items = self._html_fallback()
        return items

    def _graphql_scrape(self) -> list[RawItem]:
        if not settings.meetup_api_key:
            return []
        try:
            query = """
            query($query: String!, $lat: Float!, $lon: Float!) {
              keywordSearch(filter: {query: $query, lat: $lat, lon: $lon, radius: 50}) {
                edges { node { result { ... on Event {
                  title description eventUrl dateTime
                }}}}
              }
            }"""
            variables = {"query": self.keyword, "lat": 1.3521, "lon": 103.8198}
            headers = {"Authorization": f"Bearer {settings.meetup_api_key}"}
            resp = httpx.post(MEETUP_GRAPHQL_URL, json={"query": query, "variables": variables},
                              headers=headers, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            items = []
            now = datetime.now(timezone.utc)
            edges = data.get("data", {}).get("keywordSearch", {}).get("edges", [])
            for edge in edges:
                result = edge.get("node", {}).get("result", {})
                title = result.get("title", "")
                body = result.get("description", "")
                event_url = result.get("eventUrl", "")
                url_hash = make_url_hash(event_url) if event_url else make_content_hash("meetup", title, body)
                content_hash = make_content_hash("meetup", title, body)
                items.append(RawItem(
                    id=None,
                    source_name="Meetup",
                    source_type="meetup",
                    url=event_url or None,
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
            logger.warning(f"Meetup GraphQL failed for '{self.keyword}': {e}")
            return []

    def _html_fallback(self) -> list[RawItem]:
        logger.info(f"Meetup HTML fallback for: {self.keyword}")
        try:
            url = f"https://www.meetup.com/find/?keywords={self.keyword.replace(' ', '+')}&source=EVENTS"
            resp = httpx.get(url, follow_redirects=True, timeout=30)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            items = []
            now = datetime.now(timezone.utc)
            for card in soup.select("[data-event-label]"):
                title_el = card.select_one("h3, h2")
                link_el = card.select_one("a[href]")
                title = title_el.get_text(strip=True) if title_el else ""
                event_url = link_el["href"] if link_el else ""
                url_hash = make_url_hash(event_url) if event_url else make_content_hash("meetup", title, "")
                content_hash = make_content_hash("meetup", title, "")
                items.append(RawItem(
                    id=None,
                    source_name="Meetup",
                    source_type="meetup",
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
            logger.error(f"Meetup HTML fallback failed for '{self.keyword}': {e}")
            return []
