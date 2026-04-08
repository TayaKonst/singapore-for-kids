# Plan: Singapore for Kids — Automated Content Aggregation

## Context

Build an automated pipeline that collects content about Singapore family activities from multiple sources, processes it with Claude AI to adapt the tone, and publishes to a Telegram channel (daily) and Substack newsletter (weekly digest). The goal is a fully hands-off system running on a VPS.

**Key decisions already made:**
- One English-only Telegram channel (bot token exists)
- One English Substack (weekly longread digest)
- Sources: RSS/blogs, HTML scraping, other Telegram channels, Instagram (optional), Eventbrite, Meetup.com
- Processing: Claude API adapts tone → auto-publish, no human review
- Infrastructure: VPS (Hetzner CX22 ~€4/mo), Python + uv, Docker Compose

---

## Project Structure

```
singapore-for-kids/
├── pyproject.toml              # uv project config
├── uv.lock
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── crontab                     # deployed into container
├── sources.yml                 # declarative list of all sources (no code changes to add a source)
├── data/                       # Docker volume — db.sqlite3, telethon.session, instagram_session.json
├── logs/                       # Docker volume
└── src/sgkids/
    ├── config.py               # pydantic-settings, loads .env
    ├── database.py             # SQLite via sqlite-utils, all CRUD
    ├── models.py               # dataclasses for RawItem, ProcessedItem
    ├── scrapers/
    │   ├── base.py             # AbstractScraper ABC
    │   ├── rss.py              # feedparser
    │   ├── html.py             # httpx + BeautifulSoup, CSS selectors from sources.yml
    │   ├── telegram.py         # Telethon user API (reads other channels)
    │   ├── instagram.py        # instagrapi, disabled by default via sources.yml flag
    │   ├── eventbrite.py       # Org-ID REST API + HTML fallback
    │   └── meetup.py           # GraphQL API + HTML fallback
    ├── processing/
    │   ├── deduplication.py    # URL hash + content hash + 14-day age window
    │   └── claude.py           # Claude API prompts for tone adaptation + digest
    ├── publishers/
    │   ├── telegram_bot.py     # python-telegram-bot, max 5 posts/run
    │   └── substack.py         # python-substack + email fallback
    └── jobs/
        ├── scrape.py           # entry point for cron: run all scrapers
        ├── process.py          # entry point: Claude-process pending items
        ├── publish_telegram.py # entry point: publish ready items to TG
        └── publish_substack.py # entry point: compile + publish weekly digest
```

---

## Data Flow

```
SCRAPE (every 3h)
  → all scrapers run → new RawItems saved to DB (status=pending)
  → dedup by URL hash / content hash / age window

PROCESS (every 3h, +30min)
  → fetch pending RawItems → Claude adapts tone → ProcessedItems saved (status=ready)

PUBLISH TELEGRAM (every 3h, +60min)
  → fetch ready ProcessedItems → post max 5 to TG channel → mark telegram_sent_at

PUBLISH SUBSTACK (Monday 09:00 SGT, weekly)
  → fetch all processed items from last 7 days not yet in digest
  → Claude composes longread digest → python-substack publishes
```

---

## Key Implementation Details

### Sources (`sources.yml`)
Declarative config — add/remove sources without touching Python:
```yaml
sources:
  rss:
    - name: "Little Day Out"
      url: "https://www.littledayout.com/feed/"
  telegram:
    - channel_username: "sgparentschat"
  instagram:
    enabled: false   # flip to true when ready
    accounts: ["singaporemotherhood"]
  eventbrite:
    org_ids: [...]   # known Singapore family event organisers
  meetup:
    keywords: ["kids", "family"]
```

### Claude Prompts (`processing/claude.py`)
- **Model**: `claude-3-5-haiku-20241022` (cost-efficient for volume)
- **Single item**: Adapt to warm, conversational, family-friendly tone. Under 280 words. Singapore-specific language. Source URL always appended. "Do not invent any facts."
- **Weekly digest**: 800–1200 word longread. Sections: Events This Week / Places to Explore / Tips & Reads / From the Community.
- Retry with `tenacity`: 3 retries, exponential backoff on rate limits

### Deduplication (`processing/deduplication.py`)
1. URL hash (SHA256 of normalised URL) — primary key
2. Content hash (SHA256 of source+title+body[:200]) — for Telegram messages with no URL
3. Age window: skip items older than 14 days

### Substack Publishing (`publishers/substack.py`)
- Primary: `python-substack` (ma2za, v1.0)
- Fallback: email-to-publish via `smtplib` — both classes implemented, swap in config

### Telethon Setup Note
Requires one-time interactive auth:
```bash
docker compose exec sgkids uv run python scripts/auth_telethon.py
```
Session saved to `data/telethon.session` on volume.

### Error Handling
- Per-scraper try/except in `jobs/scrape.py` — one broken scraper doesn't stop others
- Failed Claude processing: mark `processing_failed=True`, log WARN, continue
- Alerting: pipeline errors send message to admin Telegram chat

---

## Environment Variables (`.env`)

```bash
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHANNEL_ID=
TELEGRAM_ADMIN_CHAT_ID=
TELEGRAM_API_ID=           # from my.telegram.org (for Telethon)
TELEGRAM_API_HASH=
TELEGRAM_PHONE=
ANTHROPIC_API_KEY=
SUBSTACK_EMAIL=
SUBSTACK_PASSWORD=
SUBSTACK_PUBLICATION_URL=
EVENTBRITE_API_KEY=
MEETUP_API_KEY=            # optional, Pro account
INSTAGRAM_USERNAME=        # optional
INSTAGRAM_PASSWORD=        # optional
MAX_TELEGRAM_POSTS_PER_RUN=5
MAX_ITEM_AGE_DAYS=14
```

---

## Cron Schedule (UTC)

```cron
# Scrape — every 3h (09:00, 15:00, 21:00, 03:00 SGT)
0 1,7,13,19 * * *   uv run python -m sgkids.jobs.scrape
# Process — +30min
30 1,7,13,19 * * *  uv run python -m sgkids.jobs.process
# Publish Telegram — +60min
0 2,8,14,20 * * *   uv run python -m sgkids.jobs.publish_telegram
# Substack digest — Monday 09:00 SGT
0 1 * * 1           uv run python -m sgkids.jobs.publish_substack
```

---

## Key Files to Create

| File | Priority |
|------|----------|
| `pyproject.toml` | 1 — before anything else |
| `src/sgkids/database.py` + `models.py` | 2 — schema must be stable |
| `sources.yml` | 3 — populate with real sources |
| `src/sgkids/scrapers/rss.py` | 4 — simplest, validate pipeline |
| `src/sgkids/processing/claude.py` | 5 — core value |
| `src/sgkids/publishers/telegram_bot.py` | 6 |
| remaining scrapers | 7 — add incrementally |
| `src/sgkids/publishers/substack.py` | 8 |
| `Dockerfile` + `docker-compose.yml` | 9 — when ready to deploy |

---

## Verification

1. `uv run python scripts/test_scraper.py --source rss` — prints items to stdout
2. `uv run python -m sgkids.jobs.scrape` → check DB: `raw_items` count > 0
3. `uv run python -m sgkids.jobs.process` → check `processed_items` count > 0
4. `uv run python -m sgkids.jobs.publish_telegram --dry-run` → prints formatted posts
5. Post to private test Telegram channel → verify formatting and tone
6. `uv run python -m sgkids.jobs.publish_substack --dry-run` → prints digest
7. Publish one Substack draft → review in dashboard before switching to auto
8. Deploy to VPS → `docker compose logs -f` → confirm cron runs on schedule

---

## Risks

| Risk | Mitigation |
|------|-----------|
| Instagram scraping breaks | Off by default, YAML toggle, isolated scraper |
| Substack unofficial API breaks | Email-to-publish fallback class coded |
| Eventbrite search API gone | Org-ID list + HTML scraper fallback |
| Meetup requires Pro account | GraphQL Pro OR HTML scraper fallback |
| Telethon session expires | `scripts/reauth_telethon.py` for re-auth |
| Claude hallucinates facts | Prompt: "Do not invent any facts"; source URL always appended |
