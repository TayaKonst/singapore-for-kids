"""One-time interactive Telethon authentication."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from telethon.sync import TelegramClient
from sgkids.config import settings


def main():
    print("Telethon one-time authentication")
    print(f"Session will be saved to: {settings.telethon_session}")
    client = TelegramClient(settings.telethon_session, settings.telegram_api_id, settings.telegram_api_hash)
    client.start(phone=settings.telegram_phone)
    print("Authentication successful! Session saved.")
    client.disconnect()


if __name__ == "__main__":
    main()
