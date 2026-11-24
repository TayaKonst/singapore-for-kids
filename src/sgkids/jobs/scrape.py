"""Job: run all scrapers and save new RawItems to DB."""
import logging
import yaml
from sgkids.config import settings
from sgkids.database import get_db, url_hash_exists, content_hash_exists, insert_raw_item
from sgkids.scrapers.rss import RssScraper
from sgkids.scrapers.html import HtmlScraper
from sgkids.scrapers.esplanade import EsplanadeScraper
from sgkids.scrapers.sistic import SisticScraper
from sgkids.scrapers.nparks import NparksScraper
from sgkids.scrapers.eventbrite import EventbriteScraper
from sgkids.scrapers.meetup import MeetupScraper
from sgkids.scrapers.instagram import InstagramScraper, extract_instagram_username

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


def load_sources() -> dict:
    with open(settings.sources_config) as f:
        return yaml.safe_load(f)["sources"]


def run():
    db = get_db()
    sources = load_sources()
    new_items = 0

    # RSS
    for src in sources.get("rss", []):
        try:
            scraper = RssScraper(
                name=src["name"],
                url=src["url"],
                fetch_full_article=src.get("fetch_full_article", False),
                article_body_selector=src.get("article_body_selector"),
            )
            items = scraper.scrape()
            for item in items:
                if url_hash_exists(db, item.url_hash):
                    continue
                if content_hash_exists(db, item.content_hash):
                    continue
                insert_raw_item(db, item)
                new_items += 1
        except Exception as e:
            logger.error(f"RSS scraper failed for {src.get('name')}: {e}")

    # HTML
    for src in sources.get("html", []):
        try:
            scraper = HtmlScraper(
                name=src["name"],
                url=src["url"],
                selectors=src.get("selectors", {}),
                fetch_full_article=src.get("fetch_full_article", False),
                article_body_selector=src.get("article_body_selector"),
            )
            items = scraper.scrape()
            for item in items:
                if url_hash_exists(db, item.url_hash):
                    continue
                if content_hash_exists(db, item.content_hash):
                    continue
                insert_raw_item(db, item)
                new_items += 1
        except Exception as e:
            logger.error(f"HTML scraper failed for {src.get('name')}: {e}")

    # Playwright (JS-rendered pages)
    for src in sources.get("playwright", []):
        try:
            from sgkids.scrapers.playwright_scraper import PlaywrightScraper
            scraper = PlaywrightScraper(
                name=src["name"],
                url=src["url"],
                selectors=src.get("selectors", {}),
                wait_seconds=src.get("wait_seconds", 4.0),
            )
            items = scraper.scrape()
            for item in items:
                if url_hash_exists(db, item.url_hash):
                    continue
                if content_hash_exists(db, item.content_hash):
                    continue
                insert_raw_item(db, item)
                new_items += 1
        except Exception as e:
            logger.error(f"Playwright scraper failed for {src.get('name')}: {e}")

    # Esplanade
    try:
        scraper = EsplanadeScraper(is_known=lambda url_hash: url_hash_exists(db, url_hash))
        items = scraper.scrape()
        for item in items:
            if url_hash_exists(db, item.url_hash):
                continue
            if content_hash_exists(db, item.content_hash):
                continue
            insert_raw_item(db, item)
            new_items += 1
    except Exception as e:
        logger.error(f"Esplanade scraper failed: {e}")

    # SISTIC
    try:
        scraper = SisticScraper()
        items = scraper.scrape()
        for item in items:
            if url_hash_exists(db, item.url_hash):
                continue
            if content_hash_exists(db, item.content_hash):
                continue
            insert_raw_item(db, item)
            new_items += 1
    except Exception as e:
        logger.error(f"SISTIC scraper failed: {e}")

    # NParks
    try:
        scraper = NparksScraper()
        items = scraper.scrape()
        for item in items:
            if url_hash_exists(db, item.url_hash):
                continue
            if content_hash_exists(db, item.content_hash):
                continue
            insert_raw_item(db, item)
            new_items += 1
    except Exception as e:
        logger.error(f"NParks scraper failed: {e}")

    # Telegram (optional — skip if no API credentials)
    if settings.telegram_api_id and settings.telegram_api_hash:
        from sgkids.scrapers.telegram import TelegramScraper
        for src in sources.get("telegram", []):
            try:
                scraper = TelegramScraper(channel_username=src["channel_username"])
                items = scraper.scrape()
                for item in items:
                    if url_hash_exists(db, item.url_hash):
                        continue
                    if content_hash_exists(db, item.content_hash):
                        continue
                    insert_raw_item(db, item)
                    new_items += 1
            except Exception as e:
                logger.error(f"Telegram scraper failed for {src.get('channel_username')}: {e}")

    # Eventbrite
    for org_id in sources.get("eventbrite", {}).get("org_ids", []):
        try:
            scraper = EventbriteScraper(org_id=str(org_id))
            items = scraper.scrape()
            for item in items:
                if url_hash_exists(db, item.url_hash):
                    continue
                if content_hash_exists(db, item.content_hash):
                    continue
                insert_raw_item(db, item)
                new_items += 1
        except Exception as e:
            logger.error(f"Eventbrite scraper failed for org {org_id}: {e}")

    # Meetup
    for keyword in sources.get("meetup", {}).get("keywords", []):
        try:
            scraper = MeetupScraper(keyword=str(keyword))
            items = scraper.scrape()
            for item in items:
                if url_hash_exists(db, item.url_hash):
                    continue
                if content_hash_exists(db, item.content_hash):
                    continue
                insert_raw_item(db, item)
                new_items += 1
        except Exception as e:
            logger.error(f"Meetup scraper failed for keyword '{keyword}': {e}")

    # Instagram (optional — requires Graph API credentials)
    instagram_profiles = sources.get("instagram", {}).get("profiles", [])
    if instagram_profiles and settings.instagram_access_token and settings.instagram_business_account_id:
        for profile in instagram_profiles:
            username = extract_instagram_username(profile)
            if not username:
                logger.warning(f"Instagram source skipped (cannot parse username): {profile}")
                continue
            try:
                scraper = InstagramScraper(username=username)
                items = scraper.scrape()
                for item in items:
                    if url_hash_exists(db, item.url_hash):
                        continue
                    if content_hash_exists(db, item.content_hash):
                        continue
                    insert_raw_item(db, item)
                    new_items += 1
            except Exception as e:
                logger.error(f"Instagram scraper failed for {profile}: {e}")
    elif instagram_profiles:
        logger.info(
            "Skipping Instagram sources: set INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_BUSINESS_ACCOUNT_ID"
        )

    logger.info(f"Scrape complete. New items saved: {new_items}")


if __name__ == "__main__":
    run()
