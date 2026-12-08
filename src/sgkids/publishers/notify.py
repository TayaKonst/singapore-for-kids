"""Owner notifications through a separate personal bot (NOTIFY_BOT_TOKEN).

Used to DM the owner links to freshly published posts. Falls back to the main
channel bot when no separate notify bot is configured.
"""
import logging

import httpx

from sgkids.config import settings

logger = logging.getLogger(__name__)


def notify_owner(text: str) -> bool:
    token = (settings.notify_bot_token or settings.telegram_bot_token or "").strip()
    chat_id = (settings.notify_chat_id or settings.telegram_admin_chat_id or "").strip()
    if not token or not chat_id:
        logger.warning("notify_owner: no bot token / chat id configured, skipping")
        return False
    try:
        resp = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": False},
            timeout=20,
        )
        if resp.status_code != 200:
            # Telegram's error description never contains the token, safe to log.
            logger.error(f"notify_owner failed: {resp.status_code} {resp.text[:200]}")
            return False
        return True
    except httpx.HTTPError as e:
        logger.error(f"notify_owner failed: {type(e).__name__}")
        return False
