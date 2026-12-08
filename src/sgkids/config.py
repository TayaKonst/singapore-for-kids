from pydantic_settings import BaseSettings
from pydantic import field_validator
from pathlib import Path
from typing import Optional


class Settings(BaseSettings):
    telegram_bot_token: str = ""
    telegram_channel_id: str = ""
    telegram_ru_channel_id: str = ""
    telegram_admin_chat_id: str = ""
    telegram_api_id: Optional[int] = None
    telegram_api_hash: str = ""
    telegram_phone: str = ""
    substack_email: str = ""
    substack_password: str = ""
    substack_publication_url: str = ""
    # Optional browser cookies ("substack.sid=...; ...") — avoids captcha on password login.
    substack_cookies: str = ""
    # Compose + publish the digest automatically when no manually approved draft exists.
    substack_auto_publish: bool = True
    # Separate bot (e.g. @taycheckbot) that DMs the owner links to published posts.
    notify_bot_token: str = ""
    notify_chat_id: str = ""  # defaults to TELEGRAM_ADMIN_CHAT_ID when empty
    eventbrite_api_key: str = ""
    meetup_api_key: str = ""
    instagram_access_token: str = ""
    instagram_business_account_id: str = ""
    instagram_posts_per_profile: int = 12
    instagram_graph_api_version: str = "v22.0"
    max_telegram_posts_per_run: int = 1
    telegram_use_ai_ranking: bool = True
    telegram_ai_ranking_pool_size: int = 40
    telegram_daily_post_limit: int = 3
    telegram_day_timezone: str = "Asia/Singapore"
    max_process_items_per_run: int = 20
    max_item_age_days: int = 14
    item_freshness_hours: int = 48
    item_retention_days: int = 30
    digest_approval_timeout_minutes: int = 1440
    db_path: Path = Path("data/db.sqlite3")
    logs_dir: Path = Path("logs")
    sources_config: Path = Path("sources.yml")
    telethon_session: str = "data/telethon"
    quality_score_threshold: int = 8
    evergreen_tips_path: Path = Path("data/evergreen_tips.txt")
    # Quiet hours: no Telegram posts between these hours (local timezone). 21 = 9pm, 7 = 7am.
    telegram_quiet_hour_start: int = 21
    telegram_quiet_hour_end: int = 7
    # Weekdays on which Substack newsletter is published (0=Monday, 4=Friday)
    newsletter_weekdays: str = "0,4"

    @field_validator("telegram_api_id", mode="before")
    @classmethod
    def empty_str_to_none(cls, v):
        if v == "":
            return None
        return v

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


settings = Settings()
