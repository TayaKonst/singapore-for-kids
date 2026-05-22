# Singapore Kids Events Bot

An automated Telegram pipeline that curates high-quality cultural events for families in Singapore — museum exhibitions, classical music concerts, theatre performances for children.

**English channel:** [t.me/singaporeforkids](https://t.me/singaporeforkids)
**Russian channel:** [t.me/singaporeforkids_ru](https://t.me/singaporeforkids_ru)

---

## The Problem

Parents in Singapore struggle to find quality cultural events for their children. Information is scattered across dozens of websites, updated inconsistently — and most event aggregators mix everything together without any quality filter.

## What This Bot Does

- Monitors a curated list of trusted cultural sources (museums, concert halls, theatre venues)
- Filters for high-quality events: exhibitions, classical music, children's theatre — not just any kids' activity
- Publishes formatted announcements in English; translates and mirrors them to a Russian-language channel automatically
- Runs on a cron schedule on a VPS — no manual input required after setup

## How It Works

```
Cron on DigitalOcean VPS
    └── Python script
          ├── Scrapes approved source list
          ├── Claude Code CLI — filters by quality criteria, adapts and translates content
          ├── Deduplication check (SQLite)
          └── Telegram Bot API — posts to English + Russian channels
```

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.12 |
| Scraping | requests, BeautifulSoup, feedparser |
| AI filtering & formatting | Claude Code CLI (via subprocess) |
| Storage | SQLite via sqlite-utils |
| Scheduling | cron on DigitalOcean VPS |
| Distribution | Telegram Bot API |

## Key Design Decisions

**Why Claude Code CLI for filtering?** Rule-based filtering can't reliably distinguish a quality cultural event from a generic kids' workshop. Claude evaluates context — venue reputation, event type, program description — the same way a human curator would. Using the CLI avoids API key management and billing overhead.

**Why SQLite?** Lightweight, zero-configuration, sufficient for the event volume. No need for a full database server for this use case.

**Why cron on a VPS?** Reliable, always-on scheduling without depending on third-party CI quotas or cold-start delays. The same server hosts the SQLite database, keeping the stack simple.

## Project Structure

```
singaporeforkids/
├── src/sgkids/
│   ├── jobs/            # scrape, process, publish_telegram, publish_substack
│   ├── scrapers/        # per-source scrapers (RSS, HTML, Telegram, Eventbrite)
│   ├── processing/      # Claude CLI integration, deduplication
│   ├── publishers/      # Telegram bot, Substack
│   ├── config.py        # pydantic-settings from .env
│   └── database.py      # all DB access (sqlite-utils)
├── sources.yml          # declarative source list — no code changes to add sources
├── data/db.sqlite3      # SQLite database
└── crontab              # deployed to /etc/cron.d on the VPS
```

## What I Learned

- Designing prompt logic for consistent AI-based content filtering and translation
- Building reliable scrapers across sites with different HTML structures
- Handling deduplication across scheduled runs
- Deploying and monitoring a lightweight automation on a VPS
- End-to-end product ownership: from problem definition to live users

---

## Author

**Taisiia Konstantinova** · [@taya_konstantinova](https://t.me/taya_konstantinova)

Building AI automation tools for everyday life. Currently completing a Python/DevOps track at Yandex Practicum.

→ More projects: [github.com/TayaKonst](https://github.com/TayaKonst)
