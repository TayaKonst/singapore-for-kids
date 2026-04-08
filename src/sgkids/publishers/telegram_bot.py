import logging
import asyncio
import random
from collections import deque
from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import TelegramError
from sgkids.config import settings
from sgkids.database import (
    get_db,
    get_ready_processed_items_with_source,
    get_lower_quality_ready_items,
    count_telegram_sent_between,
    get_last_telegram_sent_source,
    mark_telegram_sent,
)
from sgkids.processing.claude import rank_items_for_telegram, translate_telegram_post_to_russian

logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)

URL_ONLY_RE = re.compile(r"^https?://\S+$", flags=re.IGNORECASE)
INLINE_URL_RE = re.compile(r"https?://\S+", flags=re.IGNORECASE)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
MARKDOWN_ESCAPE_RE = re.compile(r"([_*\[\]`])")


def _day_window_utc() -> tuple[datetime, datetime]:
    try:
        local_tz = ZoneInfo(settings.telegram_day_timezone)
    except ZoneInfoNotFoundError:
        logger.warning(f"Unknown TELEGRAM_DAY_TIMEZONE='{settings.telegram_day_timezone}', using UTC")
        local_tz = timezone.utc
    now_local = datetime.now(local_tz)
    day_start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end_local = day_start_local + timedelta(days=1)
    return day_start_local.astimezone(timezone.utc), day_end_local.astimezone(timezone.utc)


def _pick_alternating_items(items: list[dict], limit: int, last_source: str | None) -> list[dict]:
    queues: dict[str, deque[dict]] = {}
    for item in items:
        source = item["source_name"]
        if source not in queues:
            queues[source] = deque()
        queues[source].append(item)

    selected: list[dict] = []
    current_source = last_source
    while len(selected) < limit:
        candidate_sources = [
            source for source, queue in queues.items()
            if queue and source != current_source
        ]
        if not candidate_sources:
            candidate_sources = [source for source, queue in queues.items() if queue]
        if not candidate_sources:
            break

        source_to_use = min(
            candidate_sources,
            key=lambda source: queues[source][0]["processed_at"],
        )
        selected.append(queues[source_to_use].popleft())
        current_source = source_to_use
    return selected


def _pick_ai_ranked_items(items: list[dict], limit: int, last_sent_source: str = "") -> list[dict]:
    if not items or limit <= 0:
        return []
    try:
        ranked_ids = rank_items_for_telegram(items, max_items=limit, last_sent_source=last_sent_source)
    except Exception as e:
        logger.warning(f"AI ranking failed, fallback to default ordering: {e}")
        return []

    if not ranked_ids:
        return []

    by_id = {int(item["id"]): item for item in items}
    selected: list[dict] = []
    seen_sources: set[str] = set()
    for item_id in ranked_ids:
        item = by_id.get(int(item_id))
        if not item:
            continue
        source = item.get("source_name", "")
        if source in seen_sources:
            continue
        seen_sources.add(source)
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


def _clean_post_body(text: str) -> str:
    parts: list[str] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or URL_ONLY_RE.fullmatch(line):
            continue
        line = INLINE_URL_RE.sub("", line).strip()
        if line:
            parts.append(line)
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _escape_markdown_text(text: str) -> str:
    return MARKDOWN_ESCAPE_RE.sub(r"\\\1", text or "")


def _first_sentence(text: str) -> str:
    cleaned = _clean_post_body(text)
    if not cleaned:
        return ""
    return SENTENCE_SPLIT_RE.split(cleaned, maxsplit=1)[0].strip()


def _extract_description(adapted_text: str) -> str:
    """Extract the description paragraph (first content paragraph after the title) from adapted_text."""
    lines = (adapted_text or "").splitlines()
    paragraphs = []
    current: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped:
            current.append(stripped)
        else:
            if current:
                paragraphs.append(" ".join(current))
                current = []
    if current:
        paragraphs.append(" ".join(current))

    # Skip the title paragraph (starts with *), return the next non-subheading paragraph
    for para in paragraphs:
        if para.startswith("*") and para.endswith("*") and len(para) < 100:
            continue  # title or subheading
        if para.startswith("*Why is") or para.startswith("*Who will"):
            continue
        if para.startswith("[") or para.startswith("http"):
            continue
        return para
    return _first_sentence(adapted_text)


def _safe_item_url(item: dict) -> str:
    url = (item.get("source_url") or item.get("url") or "").strip()
    if not url.startswith("http://") and not url.startswith("https://"):
        return ""
    return url.replace("(", "%28").replace(")", "%29").replace(" ", "%20")


def _format_single_event_post(item: dict) -> str:
    # Claude's adapted_text already contains the full formatted post including
    # bold title, body, and URL. If no link was included, append the source URL.
    adapted = (item.get("adapted_text") or "").strip()
    url = _safe_item_url(item)
    if adapted:
        has_link = bool(re.search(r"\[.+?\]\(https?://", adapted))
        if not has_link and url:
            adapted = adapted + f"\n\n[More details]({url})"
        return adapted
    # Fallback for legacy items that lack adapted_text
    title = (item.get("title") or "").strip()
    sections: list[str] = []
    if title:
        sections.append(_escape_markdown_text(title))
    if url:
        sections.append(f"[More details]({url})")
    return "\n\n".join(sections) or "New family activity in Singapore."


def _format_multi_event_post(items: list[dict]) -> str:
    lines: list[str] = ["More worth your attention this week:\n"]
    for item in items:
        title = (item.get("title") or "").strip()
        url = _safe_item_url(item)
        desc = _extract_description(item.get("adapted_text") or "")
        if not desc:
            desc = title
        if desc and desc[-1] not in ".!?":
            desc += "."

        safe_title = _escape_markdown_text(title)
        if url:
            lines.append(f"*[{safe_title}]({url})*\n{desc}")
        else:
            lines.append(f"*{safe_title}*\n{desc}")

    if len(lines) == 1:
        return "New family activities in Singapore."
    return "\n\n".join(lines)


def _format_channel_post(items: list[dict]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return _format_single_event_post(items[0])
    return _format_multi_event_post(items)


async def _send_message(bot: Bot, text: str, chat_id: str) -> bool:
    try:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode=ParseMode.MARKDOWN,
            disable_web_page_preview=False,
        )
        return True
    except TelegramError as e:
        logger.error(f"Failed to send Telegram message: {e}")
        return False


async def _alert_admin(bot: Bot, message: str):
    if not settings.telegram_admin_chat_id:
        return
    try:
        await bot.send_message(chat_id=settings.telegram_admin_chat_id, text=f"[sgkids alert] {message}")
    except Exception:
        pass


_WEEKLY_THEMES = {
    0: "Museum Monday",
    1: "Try Something New",
    2: "Midweek Move",
    3: "Learning Thursday",
    4: "This Weekend",
    5: None,
    6: None,
}


def _load_random_evergreen_tip() -> str | None:
    try:
        path = settings.evergreen_tips_path
        if not path.exists():
            return None
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return random.choice(lines) if lines else None
    except Exception as e:
        logger.warning(f"Could not load evergreen tip: {e}")
        return None


_ROUNDUP_INTROS = [
    "Singapore has more going on this week than you might expect. A few events that didn't make the main feed but are still worth knowing about:",
    "Beyond the headline events, there's a quieter but interesting layer of things happening around the city this week:",
    "Not every good thing announces itself loudly. Here are a few more events worth putting on your radar:",
    "A handful of other things happening in Singapore this week that caught our eye:",
    "The city's cultural calendar is fuller than it looks. A few more events worth considering:",
]

def _format_roundup_post(items: list[dict]) -> str:
    """Format lower-quality items as a roundup with an intro and one entry per event."""
    intro = random.choice(_ROUNDUP_INTROS)
    lines = [intro + "\n"]
    for item in items:
        title = (item.get("title") or "").strip()
        url = _safe_item_url(item)
        desc = _extract_description(item.get("adapted_text") or "")
        if not desc:
            desc = title
        if desc and desc[-1] not in ".!?":
            desc += "."

        safe_title = _escape_markdown_text(title)
        if url:
            lines.append(f"*[{safe_title}]({url})*\n{desc}")
        else:
            lines.append(f"*{safe_title}*\n{desc}")
    return "\n\n".join(lines)


def _format_weekend_digest_post(items: list[dict]) -> str:
    """Format a 'This Weekend in Singapore' digest from the top ready items."""
    lines = ["*This Weekend in Singapore*\n"]
    for item in items[:5]:
        title = (item.get("title") or "").strip()
        url = _safe_item_url(item)
        sentence = _first_sentence(item.get("adapted_text") or "")
        if not sentence:
            sentence = title
        if sentence and sentence[-1] not in ".!?":
            sentence += "."
        safe_sentence = _escape_markdown_text(sentence)
        if url:
            lines.append(f"[{safe_sentence}]({url})")
        elif sentence:
            lines.append(safe_sentence)
    return "\n".join(lines)


def _is_quiet_hours() -> bool:
    """Return True if current local time is within the configured quiet hours (no posting)."""
    try:
        local_tz = ZoneInfo(settings.telegram_day_timezone)
    except ZoneInfoNotFoundError:
        local_tz = timezone.utc
    hour = datetime.now(local_tz).hour
    start = settings.telegram_quiet_hour_start
    end = settings.telegram_quiet_hour_end
    # e.g. start=21, end=7 means quiet from 21:00 to 06:59
    if start > end:
        return hour >= start or hour < end
    return start <= hour < end


async def publish_posts(dry_run: bool = False) -> int:
    if _is_quiet_hours():
        logger.info("Quiet hours active (%s–%s %s) — skipping Telegram publish",
                    settings.telegram_quiet_hour_start, settings.telegram_quiet_hour_end,
                    settings.telegram_day_timezone)
        return 0

    db = get_db()
    start_utc, end_utc = _day_window_utc()
    sent_today = count_telegram_sent_between(db, start_utc.isoformat(), end_utc.isoformat())
    remaining_today = settings.telegram_daily_post_limit - sent_today
    if remaining_today <= 0:
        logger.info(
            "Daily Telegram limit reached: sent=%s limit=%s",
            sent_today,
            settings.telegram_daily_post_limit,
        )
        return 0

    run_limit = min(settings.max_telegram_posts_per_run, remaining_today)
    ready_pool = get_ready_processed_items_with_source(db, limit=max(50, run_limit * 10))
    if not ready_pool:
        tip = _load_random_evergreen_tip()
        if tip:
            logger.info("No ready items — posting evergreen tip")
            if dry_run:
                print(f"\n--- DRY RUN: Evergreen tip ---\n{tip}\n")
                return 1
            bot = Bot(token=settings.telegram_bot_token)
            await _send_message(bot, tip, settings.telegram_channel_id)
            return 1
        logger.info("No ready items to publish to Telegram")
        return 0

    # On Fridays, send a "This Weekend" digest as the first post of the run
    try:
        local_tz = ZoneInfo(settings.telegram_day_timezone)
    except ZoneInfoNotFoundError:
        local_tz = timezone.utc
    today_weekday = datetime.now(local_tz).weekday()
    if today_weekday == 4 and sent_today == 0:  # Friday, first run of the day
        weekend_text = _format_weekend_digest_post(ready_pool[:5])
        if weekend_text:
            if dry_run:
                print(f"\n--- DRY RUN: This Weekend digest ---\n{weekend_text}\n")
            else:
                bot_temp = Bot(token=settings.telegram_bot_token)
                await _send_message(bot_temp, weekend_text, settings.telegram_channel_id)
                logger.info("Published 'This Weekend' digest post")

    last_sent_source = get_last_telegram_sent_source(db)
    candidate_pool = ready_pool[: max(1, settings.telegram_ai_ranking_pool_size)]
    if settings.telegram_use_ai_ranking:
        items = _pick_ai_ranked_items(candidate_pool, limit=run_limit, last_sent_source=last_sent_source or "")
        if items:
            logger.info("AI ranking selected ids: %s", [item["id"] for item in items])
        else:
            items = _pick_alternating_items(
                candidate_pool,
                limit=run_limit,
                last_source=last_sent_source,
            )
    else:
        items = _pick_alternating_items(
            candidate_pool,
            limit=run_limit,
            last_source=last_sent_source,
        )
    if not items:
        logger.info("No items selected for Telegram publish")
        return 0

    text = _format_channel_post(items)
    if not text:
        logger.info("No publishable text after formatting")
        return 0

    ru_channel_id = (settings.telegram_ru_channel_id or "").strip()
    ru_text = ""
    if ru_channel_id:
        try:
            ru_text = translate_telegram_post_to_russian(text)
        except Exception as e:
            logger.error(f"Failed to translate Telegram post to Russian: {e}")

    bot = None if dry_run else Bot(token=settings.telegram_bot_token)
    posted_items = 0
    sent_posts = 0
    if dry_run:
        print(f"\n--- DRY RUN: Telegram post ---\n{text}\n")
        if ru_channel_id:
            if ru_text:
                print(f"\n--- DRY RUN: Telegram RU post ---\n{ru_text}\n")
            else:
                print("\n--- DRY RUN: Telegram RU post ---\n(translation failed)\n")
        sent_posts = 1
    else:
        success = await _send_message(bot, text, settings.telegram_channel_id)
        if success:
            ru_success = True
            if ru_channel_id:
                if not ru_text:
                    ru_success = False
                else:
                    ru_success = await _send_message(bot, ru_text, ru_channel_id)
            sent_posts = 1
            posted_items = len(items)
            for item in items:
                mark_telegram_sent(db, item["id"])
            logger.info(
                "Published Telegram post with %s item(s): %s",
                len(items),
                [item["id"] for item in items],
            )
            if ru_channel_id and ru_success:
                logger.info(
                    "Published Russian Telegram mirror post with %s item(s): %s",
                    len(items),
                    [item["id"] for item in items],
                )
            if ru_channel_id and not ru_success:
                await _alert_admin(
                    bot,
                    f"English post published but Russian mirror failed for items {[item['id'] for item in items]}",
                )
            await asyncio.sleep(1.5)
        else:
            await _alert_admin(bot, f"Failed to publish items {[item['id'] for item in items]}")

    reported_sent_today = sent_today if dry_run else sent_today + posted_items

    # Roundup post: gather lower-quality items into a single digest if ≥ 2 are waiting
    roundup_items = get_lower_quality_ready_items(db, limit=8)
    if len(roundup_items) >= 2 and (reported_sent_today < settings.telegram_daily_post_limit):
        roundup_text = _format_roundup_post(roundup_items)
        if dry_run:
            print(f"\n--- DRY RUN: Roundup post ---\n{roundup_text}\n")
        else:
            roundup_bot = Bot(token=settings.telegram_bot_token)
            roundup_ok = await _send_message(roundup_bot, roundup_text, settings.telegram_channel_id)
            if roundup_ok:
                for item in roundup_items:
                    mark_telegram_sent(db, item["id"])
                reported_sent_today += 1
                sent_posts += 1
                logger.info("Published roundup post covering %s lower-quality items", len(roundup_items))
                if ru_channel_id:
                    try:
                        ru_roundup = translate_telegram_post_to_russian(roundup_text)
                        await _send_message(roundup_bot, ru_roundup, ru_channel_id)
                    except Exception as e:
                        logger.error(f"Failed to translate/send roundup to RU channel: {e}")

    logger.info(
        "Published %s post(s) covering %s item(s) (sent_today=%s, daily_limit=%s)",
        sent_posts,
        posted_items if not dry_run else len(items),
        reported_sent_today,
        settings.telegram_daily_post_limit,
    )
    return sent_posts


def run(dry_run: bool = False) -> int:
    return asyncio.run(publish_posts(dry_run=dry_run))
