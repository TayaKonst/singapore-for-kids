import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx

from sgkids.config import settings
from sgkids.models import RawItem
from sgkids.processing.deduplication import make_content_hash, make_url_hash
from sgkids.scrapers.base import AbstractScraper

logger = logging.getLogger(__name__)

GRAPH_BASE_URL = "https://graph.facebook.com"


def extract_instagram_username(profile: str | dict) -> str:
    if isinstance(profile, dict):
        value = (
            profile.get("username")
            or profile.get("profile_url")
            or profile.get("url")
            or ""
        )
    else:
        value = str(profile or "")

    value = value.strip()
    if not value:
        return ""

    lowered = value.lower()
    if "instagram.com" in lowered and not lowered.startswith("http"):
        value = f"https://{value}"

    if value.startswith("http://") or value.startswith("https://"):
        parsed = urlparse(value)
        path = parsed.path.strip("/")
        username = path.split("/", 1)[0] if path else ""
    else:
        username = value.strip("/").split("/", 1)[0]

    return username.lstrip("@").strip().lower()


def _parse_timestamp(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class InstagramScraper(AbstractScraper):
    def __init__(self, username: str):
        self.username = extract_instagram_username(username)

    def scrape(self) -> list[RawItem]:
        if not self.username:
            logger.warning("Instagram username is empty, skipping")
            return []

        if not settings.instagram_access_token or not settings.instagram_business_account_id:
            logger.warning(
                "Instagram credentials are missing; set INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_BUSINESS_ACCOUNT_ID"
            )
            return []

        logger.info(f"Scraping Instagram profile: @{self.username}")
        try:
            media_items = self._fetch_media_items()
        except Exception as e:
            logger.error(f"Instagram scraper failed for @{self.username}: {e}")
            return []

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=settings.max_item_age_days)
        items: list[RawItem] = []
        for media in media_items:
            permalink = media.get("permalink", "") or ""
            caption = (media.get("caption") or "").strip()
            media_type = media.get("media_type", "") or ""
            published_at = _parse_timestamp(media.get("timestamp", ""))

            if published_at and published_at < cutoff:
                continue
            if not caption and not permalink:
                continue

            if caption:
                first_line = caption.splitlines()[0].strip()
                title = first_line[:120] if first_line else f"Instagram post from @{self.username}"
            else:
                title = f"Instagram {media_type.lower()} from @{self.username}" if media_type else f"Instagram post from @{self.username}"

            body_parts = []
            if caption:
                body_parts.append(caption)
            if media_type:
                body_parts.append(f"Media type: {media_type}")
            if permalink:
                body_parts.append(f"Post URL: {permalink}")
            body = "\n\n".join(body_parts)

            content_hash = make_content_hash(f"IG:{self.username}", title, body)
            url_hash = make_url_hash(permalink) if permalink else content_hash

            items.append(RawItem(
                id=None,
                source_name=f"IG:{self.username}",
                source_type="instagram",
                url=permalink or None,
                title=title,
                body=body,
                published_at=published_at,
                scraped_at=now,
                url_hash=url_hash,
                content_hash=content_hash,
                status="pending",
            ))

        logger.info(f"  Found {len(items)} items from @{self.username}")
        return items

    def _fetch_media_items(self) -> list[dict]:
        endpoint = (
            f"{GRAPH_BASE_URL}/"
            f"{settings.instagram_graph_api_version}/"
            f"{settings.instagram_business_account_id}"
        )
        fields = (
            "business_discovery.username("
            f"{self.username}"
            "){id,username,media.limit("
            f"{settings.instagram_posts_per_profile}"
            "){id,caption,media_type,permalink,timestamp}}"
        )
        response = httpx.get(
            endpoint,
            params={
                "fields": fields,
                "access_token": settings.instagram_access_token,
            },
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        discovery = payload.get("business_discovery")
        if not discovery:
            error_message = payload.get("error", {}).get("message", "business_discovery is missing")
            raise RuntimeError(error_message)
        return discovery.get("media", {}).get("data", [])
