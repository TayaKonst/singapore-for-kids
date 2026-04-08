# Content Preferences Implementation Plan

## Context

The user completed a 60-question interview to define exactly how the SingaporeForKids pipeline should curate, adapt, and publish content. Currently the pipeline uses generic Claude prompts and default settings. This plan implements all expressed preferences as concrete changes across prompts, config, jobs, and publishers.

---

## Collected Preferences Summary

### Content Scope
- **Primary focus**: Events & activities (not food)
- **Age target**: Young kids 4–9 and preteens 10–12
- **Geography**: Singapore-only, no travel content
- **Price**: All price levels; include price after the hook, not as opener
- **Days**: Weekdays + weekends equally
- **Lead time**: Up to 2 weeks ahead (filter by event date, not scrape date)
- **Indoor/outdoor**: Balanced mix
- **Arts & culture**: Yes, core content
- **Sports**: Occasional
- **Hidden gems**: Prioritise lesser-known over obvious popular spots
- **Festive**: Moderate coverage when it appears naturally
- **School holidays**: Separate holiday edition posts/newsletter
- **Recurring events**: Only post when something starts for the first time
- **Inclusivity**: Not a current focus
- **Food content**: No

### Tone & Style
- **Voice**: Warm & friendly, like a trusted curator tipping off a friend
- **Persona**: Anonymous curator, brand = trusted curation
- **Rewrite level**: Heavy — full reimagining from source facts
- **Length**: Medium Telegram posts (6–10 lines)
- **Emojis**: None
- **Hashtags**: None
- **Logistics**: Skip (no transport, parking)
- **Age info**: Only when source specifies it
- **Opinions**: Neutral/factual — no "we recommend"
- **Education label**: Blend in, do not tag
- **Attribution**: Hyperlink source name at end of post
- **Corrections**: Delete wrong post, repost fresh

### Post Structure (Telegram)
```
**[Event Title]**

[Hook sentence + description — 4–6 lines]
[Price info if known]
[If organiser/presenter is well-known: 1 sentence about them]

[Source Name](URL)
```

### Telegram Publishing
- **Frequency**: 2–3 posts per day (spread across current pipeline schedule)
- **Weekly themes**: Yes — fun recurring format (e.g. "Museum Monday", "Free Friday")
- **Friday evening digest**: "This Weekend in Singapore" compiled post every Friday
- **Monthly poll**: Once a month, community engagement question
- **Flash posts**: Included without special label
- **Quality gate**: Claude scores 1–10; only publish items scoring ≥ 8 (high bar — venue/organiser prestige matters)
- **Venue prestige**: Esplanade, Science Centre, NHB museums, NParks, SAM, Victoria Theatre, Botanic Gardens = preferred venues; Claude should weight these highly
- **Empty day fallback**: Post an evergreen family activity tip instead
- **Resharing**: Never — always fresh content only
- **Formatting**: Bold titles and key details (MarkdownV2)
- **Links**: Direct to event/booking page

### Substack Newsletter
- **Frequency**: Twice a week — **Monday + Friday**
- **Sections**: (1) Editor's note (2–3 sentences, AI-generated) → (2) Featured event of the week → (3) Coming up soon (events 2–4 weeks ahead)
- **Length**: Short (3–5 min read)
- **Tone**: More personal & warm than Telegram
- **Hero image**: 1 per newsletter (featured event image)
- **Location**: Postal code / address only — no Google Maps links
- **Exclusivity**: All content public
- **Holiday editions**: Special newsletter for each school holiday break

### Sources
- **Priority**: Official first (NParks, NHB, Esplanade, MOE, museums) then community
- **Language**: English only
- **Telethon**: Equal weight with other scrapers
- **Ticketing platforms**: Add Klook, Eventbrite, BookMyShow SG (SISTIC already exists)
- **Content freshness**: Expire by event date (not scrape date); no MAX_ITEM_AGE_DAYS cap

### AI Processing
- **Relevance**: Moderate — Claude infers family relevance even if not explicitly stated
- **Uncertain items**: Exclude by default (flip current default from True → False)
- **Deduplication**: Keep current URL/content hash dedup
- **Quality scoring**: New field `quality_score` (int 1–10); gate publishing at 7+
- **Engagement learning**: Track engagement signals → auto-tune content mix over time

### Admin
- **Alerts**: Errors/failures only (current behaviour — keep)
- **Post timing**: Current spread-across-day schedule (keep)

---

## Files to Modify

### 1. `src/sgkids/processing/claude.py`
**Changes:**
- Update `adapt_item()` prompt:
  - Enforce structure: bold title → hook → description → price (if known) → notable person (if applicable) → hyperlinked source attribution
  - Instruct: warm & friendly, no emojis, no hashtags, no logistics, heavy rewrite, 6–10 lines, neutral facts
  - Add quality scoring: ask Claude to return `quality_score` (1–10) alongside existing fields
  - Scoring prompt: prestige venues (Esplanade, Science Centre, NHB museums, SAM, Botanic Gardens, Victoria Theatre, NParks) score 8–10 by default; unknown/community venues score lower unless content is exceptional
  - Change `is_relevant` default on uncertainty from `True` → `False`
  - Moderate relevance: infer family suitability even if not stated; skip if clearly adult-only
- Update `compose_digest()` prompt:
  - Structure: editor's note (2–3 sentences, seasonal/contextual) → featured event → coming up soon
  - Warm personal tone, short (3–5 min read)
  - Include postal address for venues, no map links
  - Hero image: pull from featured event's image URL if available

### 2. `src/sgkids/models.py`
**Changes:**
- Add `quality_score: int | None = None` to `ProcessedItem`

### 3. `src/sgkids/database.py`
**Changes:**
- Add `quality_score` column to `processed_items` table (additive, auto-created on next `get_db()`)
- Add `quality_score` to insert/update functions for processed items
- Change expiry logic: filter by `event_date` (if present) instead of `scraped_at + MAX_ITEM_AGE_DAYS`
- Add `get_items_for_publishing()` query that filters `quality_score >= 7`

### 4. `src/sgkids/config.py`
**Changes:**
- Add `QUALITY_SCORE_THRESHOLD: int = 8`
- Add `PRESTIGE_VENUES: list[str]` — list of high-quality venue names that boost scoring (Esplanade, Science Centre, NHB, SAM, Botanic Gardens, Victoria Theatre, NParks, etc.)
- Add `NEWSLETTER_DAYS: list[int] = [0, 4]` (Monday=0, Friday=4)
- Remove or ignore `MAX_ITEM_AGE_DAYS` for scrape-date expiry (keep for fallback)
- Add `EVERGREEN_TIPS_PATH: str = "data/evergreen_tips.txt"` for fallback content

### 5. `src/sgkids/jobs/publish_telegram.py`
**Changes:**
- Before posting loop: check if today is Friday → prepend "This Weekend" digest post
- Check if it's the monthly poll week → append poll if month has no poll yet
- Apply `quality_score >= settings.QUALITY_SCORE_THRESHOLD` filter before selecting items
- On empty item list: load a random line from `data/evergreen_tips.txt` and post as tip
- Update post cap from 5 → accommodate 2–3 posts/day across scheduled runs

### 6. `src/sgkids/jobs/publish_substack.py`
**Changes:**
- Change trigger: publish on Monday AND Friday (check `datetime.weekday() in settings.NEWSLETTER_DAYS`)
- Pass `edition_type` to `compose_digest()`: `"regular"` or `"holiday"` (detect school holidays)
- Add school holiday date check (Singapore MOE calendar) to flag holiday editions

### 7. `sources.yml`
**Changes:**
- Add Klook Singapore family events RSS/API entry
- Add Eventbrite Singapore entry (family category filter)
- Add BookMyShow SG entry
- Mark source `priority` field: official sources get `priority: 1`, community `priority: 2`

### 8. `src/sgkids/scrapers/` (new scrapers if needed)
- `klook.py` — Klook activities scraper (inherits `AbstractScraper`)
- `eventbrite.py` — Eventbrite Singapore events scraper
- `bookmy show.py` — BookMyShow SG scraper
- Register all three in `src/sgkids/jobs/scrape.py`

### 9. `data/evergreen_tips.txt` (new file)
- 20–30 evergreen Singapore family activity tips (one per line)
- Claude posts a random one when no fresh events are available that day

### 10. `src/sgkids/jobs/scrape.py`
**Changes:**
- Sort scrapers by source priority (official first)
- Replace scrape-date age filter with event-date filter: skip items whose `event_date` has already passed

---

## Weekly Theme Schedule (Claude prompt addition)
```
Monday    → "Museum Monday" — arts, culture, museum picks
Tuesday   → "Try Something New" — hidden gems, new openings
Wednesday → "Midweek Move" — outdoor, sports, active
Thursday  → "Learning Thursday" — workshops, classes, STEM
Friday    → "This Weekend" — digest of weekend picks
Saturday  → General event post
Sunday    → General event post
```

---

## Verification

1. **Run scraper**: `uv run python -m sgkids.jobs.scrape` — verify new ticketing scrapers return items
2. **Run processor**: `uv run python -m sgkids.jobs.process` — verify `quality_score` field populated and uncertain items excluded
3. **Dry-run Telegram**: `uv run python -m sgkids.jobs.publish_telegram --dry-run` — verify post structure (bold title, no emojis, no hashtags, attribution link, 6–10 lines)
4. **Dry-run Friday**: run on a Friday → verify "This Weekend" digest appears first
5. **Empty day test**: clear pending items → verify evergreen tip posts instead of silence
6. **Newsletter Monday**: `uv run python -m sgkids.jobs.publish_substack --dry-run` — verify editor's note → featured → coming up soon structure
7. **Newsletter Friday**: confirm second weekly issue triggers on Friday
8. **Quality gate**: manually set a processed item to `quality_score = 5` → confirm it is not published
