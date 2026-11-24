import json
import logging
import re
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup

from sgkids.models import RawItem
from sgkids.processing.deduplication import make_content_hash, make_url_hash
from sgkids.scrapers.base import AbstractScraper

logger = logging.getLogger(__name__)

BASE_URL = "https://www.esplanade.com"
SITEMAP_URL = f"{BASE_URL}/sitemap.xml"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; SingaporeForKidsBot/1.0)"}

EVENT_URL_RE = re.compile(r"/whats-on/(?:.+/)?(20\d\d)/[^/]+$")
SITEMAP_ENTRY_RE = re.compile(r"<loc>([^<]+)</loc>\s*<lastmod>([^<]+)</lastmod>")
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)

EVENT_TEMPLATE = "Event Detail Page"
LASTMOD_WINDOW_DAYS = 45
MAX_PAGES_PER_RUN = 60  # polite upper bound on requests to esplanade.com
MAX_NEW_ITEMS_PER_RUN = 15  # the process job only handles ~20 items per run
REQUEST_DELAY_SECONDS = 1.0


def parse_sitemap(xml: str, today: date) -> list[str]:
    """Return current event URLs from the sitemap, most recently updated first."""
    cutoff = (today - timedelta(days=LASTMOD_WINDOW_DAYS)).isoformat()
    entries = []
    for url, lastmod in SITEMAP_ENTRY_RE.findall(xml):
        match = EVENT_URL_RE.search(url)
        if match and int(match.group(1)) >= today.year and lastmod[:10] >= cutoff:
            entries.append((lastmod, url))
    return [url for _, url in sorted(entries, reverse=True)]


def _value(fields: dict, name: str) -> str:
    field = fields.get(name)
    value = field.get("value") if isinstance(field, dict) else None
    return value.strip() if isinstance(value, str) else ""


def _text(value: str) -> str:
    return BeautifulSoup(value, "html.parser").get_text(" ", strip=True)


def _date(value: str) -> date | None:
    try:
        parsed = date.fromisoformat(value[:10])
    except ValueError:
        return None
    return parsed if parsed.year > 1 else None  # Sitecore's "empty" date is 0001-01-01


def _names(fields: dict, name: str) -> str:
    tags = fields.get(name)
    if not isinstance(tags, list):
        return ""
    return ", ".join(tag.get("displayName") or tag.get("name", "") for tag in tags)


def parse_event_page(html: str, url: str, today: date, now: datetime) -> RawItem | None:
    """Build a RawItem from an event page, or None if it isn't an upcoming event."""
    match = NEXT_DATA_RE.search(html)
    if not match:
        logger.warning(f"Esplanade page has no __NEXT_DATA__: {url}")
        return None
    route = (
        json.loads(match.group(1))
        .get("props", {}).get("pageProps", {}).get("page", {})
        .get("layout", {}).get("sitecore", {}).get("route") or {}
    )
    if route.get("templateName") != EVENT_TEMPLATE:
        return None

    fields = route.get("fields", {})
    start = _date(_value(fields, "Production Start Date"))
    end = _date(_value(fields, "Production End Date")) or start
    if not end or end < today:
        return None

    title = _value(fields, "Page Title") or _value(fields, "NavigationTitle")
    if not title:
        return None

    when = _text(_value(fields, "Custom Date and Time"))
    if not when:
        when = start.isoformat() if start == end or not start else f"{start} to {end}"
    details = {
        "Dates": when,
        "Venue": _text(_value(fields, "Custom Venue Name Display"))
        or _names(fields, "Default Venue Name Display Tag"),
        "Category": _names(fields, "Event Labels"),
        "Age": _value(fields, "Admission Age"),
        "Performers": _text(_value(fields, "Performer Names")),
        "Price": _text(_value(fields, "Custom Price Text")),
    }
    parts = [_value(fields, "Page Description"), _text(_value(fields, "Full Synopsis"))]
    parts += [f"{label}: {value}" for label, value in details.items() if value]
    body = "\n".join(part for part in parts if part)

    return RawItem(
        id=None,
        source_name="Esplanade",
        source_type="json_api",
        url=url,
        title=title,
        body=body,
        published_at=None,
        scraped_at=now,
        url_hash=make_url_hash(url),
        content_hash=make_content_hash("Esplanade", title, body),
        status="pending",
    )


class EsplanadeScraper(AbstractScraper):
    """Reads upcoming events via the public sitemap and each page's Next.js data."""

    def __init__(self, is_known: Callable[[str], bool] | None = None):
        self.is_known = is_known or (lambda url_hash: False)

    def scrape(self) -> list[RawItem]:
        logger.info("Scraping Esplanade sitemap")
        now = datetime.now(timezone.utc)
        today = now.date()

        with httpx.Client(headers=HEADERS, timeout=20, follow_redirects=True) as client:
            try:
                response = client.get(SITEMAP_URL)
                response.raise_for_status()
            except httpx.HTTPError as e:
                logger.error(f"Esplanade sitemap error: {e}")
                return []

            urls = [u for u in parse_sitemap(response.text, today) if not self.is_known(make_url_hash(u))]
            items: list[RawItem] = []
            for url in urls[:MAX_PAGES_PER_RUN]:
                if len(items) >= MAX_NEW_ITEMS_PER_RUN:
                    break
                time.sleep(REQUEST_DELAY_SECONDS)
                try:
                    page = client.get(url)
                    if page.status_code == 404:  # listed in the sitemap before going live
                        continue
                    page.raise_for_status()
                    item = parse_event_page(page.text, url, today, now)
                except (httpx.HTTPError, ValueError) as e:
                    logger.warning(f"Esplanade page failed {url}: {e}")
                    continue
                if item:
                    items.append(item)

        logger.info(f"  Found {len(items)} items from Esplanade ({len(urls)} candidates)")
        return items
