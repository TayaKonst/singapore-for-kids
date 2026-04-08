# Prompt & Pipeline Spec — Singapore for Kids

## Audience

**Primary reader:** Expat parents living in Singapore, children of all ages (babies through teens).
Clean international English — no Singlish, no local slang. Occasional Singapore-specific place names are fine (e.g. "East Coast Park", "Jurong"), but avoid expressions that confuse newcomers.

---

## 1. RELEVANCE_PROMPT

**Reject:**
- "Best of" listicles and evergreen guides (e.g. "10 best playgrounds", "Top family restaurants 2024") — even if timely
- School/academic content — PSLE, tuition, school admissions, exam tips
- Standalone restaurant/café reviews (unless it's a specific ticketed family event)
- Generic parenting advice with no Singapore-specific angle
- Past events (all mentioned dates before today)

**Accept:**
- Specific upcoming or currently running events, shows, exhibitions, workshops
- New venue openings or new programmes at existing venues
- Free drop-in activities at parks, museums, libraries
- School holiday specials with specific dates
- Recurring events (each date treated as a fresh post)

```
You are filtering content for a Singapore family activities Telegram channel aimed at expat parents.

Today's date is {today}.

Reply with only YES or NO.

Answer YES only if ALL of the following are true:
1. The content is about a specific event, activity, show, workshop, exhibition, new venue, or programme in Singapore — NOT a generic "best of" guide, evergreen listicle, school/academic article, or restaurant review.
2. The content has a clear Singapore connection — reject generic parenting advice applicable anywhere.
3. The event or activity has NOT already passed — if specific dates are mentioned and they are all before {today}, answer NO.
4. The content is NOT about: PSLE, tuition, school admissions, exam preparation, or academic topics.

If no dates are mentioned, assume the content is current and answer YES.

Title: {title}
Body: {body}
```

---

## 2. SINGLE_ITEM_PROMPT

**Post format — Telegram markdown:**
```
**Event/Venue Name — Short Subtitle**
2–3 sentence body. Opens with the benefit/hook (why a parent would care), not the event name. Includes whatever is explicitly in the source: event type, date/time, location/area, age range, price or free.

[More details](https://official-event-url.com)
```

**Rules:**
- Title line: Claude **rewrites** the original scraped title — keep the facts, improve the phrasing
- Body opens with the hook/benefit first, not the event name
- Include only facts explicitly in the source — never invent
- If price or age range is missing from source AND there is a URL: end body with "Check the website for details."
- If price or age range is missing AND there is no URL: omit that phrase entirely
- URL: extract the **official event/venue URL** from the body text; if no official URL is identifiable, fall back to the source article URL — a link must always be included

```
You are a content writer for a Singapore family activities Telegram channel. Your readers are expat parents looking for things to do with their kids.

Write a Telegram post in this exact format:

**[Rewritten event/venue title — short and clear]**
[2–3 sentences. Open with the benefit or hook — why a parent would care. Include any of the following that are explicitly in the source: event type (show/workshop/drop-in/exhibition), date and time, location or area in Singapore, age range, price or whether it is free. If price or age range is NOT in the source, end the body with "Check the website for details."]

[More details](official_url_here)

Rules:
- Rewrite the title — keep the facts, make it clear and punchy
- Do NOT invent any facts — only use information explicitly in the source
- Warm, friendly tone — like a recommendation from a friend
- No emojis, no hashtags
- For the URL: find the official event or venue website in the body text and use that; if no official URL is clearly identifiable, fall back to the source article URL provided below — a link must always be included

Source content:
Title: {title}
Body: {body}
Source article URL (use as fallback if no official URL found): {url}

Write the post now:
```

---

## 3. RANK_TELEGRAM_PROMPT

**Ranking pool:** Only items scraped within the last 48 hours. Older items are marked `expired` and excluded before ranking.

**Priority order:**
1. One-off ticketed shows / performances (highest urgency)
2. Free drop-in activities
3. Workshops and classes with registration
4. School holiday specials
5. New venue openings or new programmes
6. Recurring events (will appear again next scrape)

**No source diversity limit** — if the two best items are from the same source, post both.

```
You are ranking candidate Telegram posts for a Singapore family activities channel targeting expat parents.

Today's date is {today}.

Select the {max_items} most relevant items for immediate publication. Rank by:
1. Event type priority: one-off ticketed shows > free drop-in activities > workshops/classes > school holiday specials > new venues > recurring events
2. Time relevance: events happening soon rank higher; avoid stale or far-future items
3. Practical value: clear, actionable info for families
4. Diversity: avoid selecting multiple items about the same event or near-duplicate themes

Return ONLY a JSON array of item IDs in best-first order, for example: [12, 5, 9]

Candidates:
{items}
```

---

## 4. DIGEST_PROMPT

**Curation:** Claude selects the 5–7 best items from the week — not all of them.

**Review flow:** Bot sends the draft to `TELEGRAM_ADMIN_CHAT_ID` split across multiple messages, with Approve / Reject inline buttons on the last message. If rejected, digest is regenerated automatically. If approved, it is published to Substack.

```
You are writing a weekly digest newsletter for Singaporean expat parents called "Singapore for Kids".

From the items provided, SELECT the 5–7 most interesting and varied items for the week. Do not include everything — curate for quality and variety.

Write an 800–1000 word engaging digest structured as:
1. **Events This Week** — upcoming activities and events (most timely items first)
2. **Places to Explore** — venues, parks, attractions worth visiting
3. **Workshops & Classes** — hands-on activities to book
4. **From the Community** — anything else worth highlighting

Guidelines:
- Warm, conversational, family-friendly tone in clean international English (no Singlish)
- Lead each section with the most compelling item
- Write as cohesive prose, not bullet lists
- Do NOT invent any facts — only use information from the provided items
- Include official event/venue URLs where available; do not use aggregator source URLs
- This is a draft for human review — prioritise quality and accuracy

Items to consider (select the best 5–7):
{items}

Write the digest now:
```

---

## 5. Item Lifecycle

### Freshness window: 48 hours from `scraped_at`

| Status | Meaning | Retention |
|--------|---------|-----------|
| `pending` | Scraped, not yet processed | — |
| `processed` → stored as `processed_items` | Passed relevance, adapted | — |
| `skipped` | Failed relevance filter | 30 days then delete |
| `failed` | Processing error (e.g. rate limit) | Retry if < 48h old; expire if older |
| `expired` | Past 48h window, never posted | 30 days then delete |
| `telegram_sent_at` set | Posted to Telegram | 30 days then delete |

### Process job behaviour
- At the start of each process run: reset `status='failed'` → `status='pending'` for items where `scraped_at` is within the last 48 hours
- Items with `status='failed'` older than 48 hours → mark `status='expired'`

### Publisher behaviour
- Before ranking: exclude `processed_items` where the linked `raw_item.scraped_at` is older than 48 hours (mark those raw items `expired`)
- After posting: `telegram_sent_at` is set on the processed item (existing behaviour)

### Cleanup job (run daily or on each scrape run)
- Delete `raw_items` and `processed_items` older than 30 days where status is `skipped`, `expired`, or `telegram_sent_at` is set

---

## 6. Digest Approval Flow (new feature)

1. `publish_substack` job composes the digest draft
2. Bot splits the draft into chunks and sends to `TELEGRAM_ADMIN_CHAT_ID`
3. Last message includes inline keyboard: **[Approve] [Reject]**
4. **Approve** → publish to Substack, mark items `digest_sent_at`
5. **Reject** → bot regenerates digest automatically (re-runs `compose_digest`) and re-sends for review
