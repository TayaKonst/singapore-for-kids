"""Job: publish ready ProcessedItems to Telegram channel."""
import logging
import argparse
from sgkids.publishers.telegram_bot import run as telegram_run

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Print posts without sending")
    parser.add_argument("--force", action="store_true", help="Bypass quiet hours check")
    args = parser.parse_args()
    sent = telegram_run(dry_run=args.dry_run, force=args.force)
    logger.info(f"Published {sent} posts to Telegram")


if __name__ == "__main__":
    main()
