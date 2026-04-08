"""Manual test: run a scraper and print results to stdout."""
import argparse
import yaml
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from sgkids.scrapers.rss import RssScraper
from sgkids.scrapers.html import HtmlScraper
from sgkids.scrapers.playwright_scraper import PlaywrightScraper
from sgkids.scrapers.eventbrite import EventbriteScraper
from sgkids.scrapers.meetup import MeetupScraper
from sgkids.scrapers.telegram import TelegramScraper
from sgkids.scrapers.instagram import InstagramScraper, extract_instagram_username


def main():
    parser = argparse.ArgumentParser(description="Test a scraper")
    parser.add_argument(
        "--source",
        choices=["rss", "html", "playwright", "telegram", "eventbrite", "meetup", "instagram"],
        required=True,
    )
    parser.add_argument("--index", type=int, default=0, help="Index of source in sources.yml")
    args = parser.parse_args()

    with open("sources.yml") as f:
        sources = yaml.safe_load(f)["sources"]

    if args.source == "rss":
        src = sources["rss"][args.index]
        scraper = RssScraper(name=src["name"], url=src["url"])
    elif args.source == "html":
        src = sources["html"][args.index]
        scraper = HtmlScraper(name=src["name"], url=src["url"], selectors=src.get("selectors", {}))
    elif args.source == "playwright":
        src = sources["playwright"][args.index]
        scraper = PlaywrightScraper(
            name=src["name"],
            url=src["url"],
            selectors=src.get("selectors", {}),
            wait_seconds=src.get("wait_seconds", 4.0),
        )
    elif args.source == "telegram":
        src = sources["telegram"][args.index]
        scraper = TelegramScraper(channel_username=src["channel_username"])
    elif args.source == "eventbrite":
        org_ids = sources.get("eventbrite", {}).get("org_ids", [])
        scraper = EventbriteScraper(org_id=str(org_ids[args.index]))
    elif args.source == "meetup":
        keywords = sources.get("meetup", {}).get("keywords", [])
        scraper = MeetupScraper(keyword=keywords[args.index])
    elif args.source == "instagram":
        profiles = sources.get("instagram", {}).get("profiles", [])
        username = extract_instagram_username(profiles[args.index])
        scraper = InstagramScraper(username=username)

    items = scraper.scrape()
    print(f"\n=== {args.source.upper()} scraper: {len(items)} items found ===\n")
    for i, item in enumerate(items[:5], 1):
        print(f"--- Item {i} ---")
        print(f"Title: {item.title}")
        print(f"URL:   {item.url}")
        print(f"Body:  {item.body[:200]}...")
        print()


if __name__ == "__main__":
    main()
