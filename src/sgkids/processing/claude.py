import logging
import json
import os
import re
import shlex
import subprocess
import tempfile
import time
import uuid
from datetime import date, datetime, timezone
from tenacity import retry, stop_after_attempt, wait_exponential
from sgkids.models import ProcessedItem

logger = logging.getLogger(__name__)


class ClaudeAuthError(RuntimeError):
    """Raised when the Claude CLI fails due to expired/revoked/absent auth."""


_AUTH_ERROR_MARKERS = ("authenticate", "revoked", "expired", "not logged in", "401")


def _is_auth_error(message: str) -> bool:
    low = (message or "").lower()
    return any(marker in low for marker in _AUTH_ERROR_MARKERS)

SINGLE_ITEM_PROMPT = """You are a content writer for a Singapore family activities Telegram channel. Your readers are expat families with children aged 4–12 looking for quality things to do.

Write a short Telegram post (50–70 words in total) in this exact format:

*[Title]*

[Hook: 1–2 sentences, max 40 words.]

📅 [date and time]
📍 [venue]
👧 [age] · 💰 [price]

[Source Name]({url})

How to write each part:
- Title: max 8 words, wrapped in single asterisks. Say concretely what it is and what makes it unusual. No clickbait, no questions, no exclamation marks.
- Hook: open with the single most specific, distinctive detail from the source (the named company or artist, what exactly kids will do, "first time in Singapore", etc.), then say what a child gets out of it. If you have reliable knowledge about a named performer, artist or venue, you may weave in one short fact about them. Do not restate date/venue/price here — they go in the fact lines.
- Fact lines: use only facts present in the source. If a fact is missing, drop it — remove the whole line, or the half of the 👧/💰 line that is unknown. Never write "TBC", "check website" or guesses. Short formats: "Sat 14 Jun, 10am–12pm", "Free", "$15/child", "4+", "6–12".
- Link: [Source Name]({url}) on its own line at the end, where Source Name is the name of the source (e.g. "Esplanade", "NParks", "Little Day Out").

Style rules:
- Warm, plain, confident — like a parent tipping off a friend. Active voice, concrete nouns, short sentences.
- Heavy rewrite: do not copy sentences from the source.
- Banned phrases: "join us", "perfect for all ages", "curious ears", "hidden gem", "unforgettable", "don't miss", "must-see", "journey", "immerse", "delight", "exploration", "something for everyone".
- The only emojis allowed are the four fact-line labels (📅 📍 👧 💰). No other emojis, no hashtags, no transport or parking information.
- Do NOT invent any facts.

Example.
Weak: "Join us on 1 June 2026 at the Esplanade Concourse for a free musical journey that blends the intricate patterns of Carnatic music with the soulful harmonies of jazz, perfect for curious ears of all ages."
Strong:
*Carnatic rhythms meet jazz at Esplanade*

South Indian drum patterns trade solos with a jazz trio — a live lesson in how two musical traditions talk to each other, easy to follow even for kids new to both styles.

📅 Sun 1 Jun, 7:30pm
📍 Esplanade Concourse
💰 Free

[Esplanade](https://www.esplanade.com/...)

After writing the post, rate this event 1–10 for its value to families with children aged 4–14 in Singapore.

FIRST, check family relevance:
- If the event is a rock, pop, or metal concert; a nightlife event; an adult comedy show; or a contemporary music gig not suitable for children — score it 1–2 regardless of artistic merit.
- Classical music concerts, orchestral and chamber performances, ballet, and opera are considered suitable for children and may score higher.
- Traditional cultural performances at major venues (Esplanade, Victoria Concert Hall, national museums) may score higher. If held at a bar/club or clearly for a niche adult community only, score 1–2.

Scoring guide (only for family-relevant events):
- 9–10: Live children's theatre, family-targeted dance or music performance, ballet specifically for families or children, hands-on nature/science programme at a reputable venue.
- 7–8: Live performance by a known artist or company that is clearly suitable and engaging for children. Book reading or literary event aimed at kids. Exhibition with strong artistic merit explicitly welcoming families.
- 5–6: Workshop where children create art themselves (painting, sculpture, printmaking, craft with artistic intent). Educational exhibition. Performance by student or youth ensembles.
- 3–4: Board game meetup, recreational class, general science or cooking workshop. Recurring drop-in activity.
- 1–2: Adult concert, adult theatre, adult cultural performance not intended for children. Mall-based event, commercial IP show (Disney, cartoon characters), play area promotion, food event, or anything primarily promotional in nature. Generic listicle or evergreen guide. Generic promotion of a universally known Singapore landmark (Botanic Gardens, Gardens by the Bay, East Coast Park, Sentosa, etc.) with no specific event, new exhibition, or new opening — e.g. "it's free and open all day" is not a reason to post.

Return your response as JSON ONLY, no other text:
{{
  "adapted_text": "your full Telegram post here",
  "quality_score": 8
}}

Source content:
Title: {title}
Body: {body}
Source URL: {url}
Source name: {source_name}"""

DIGEST_PROMPT = """You are the editor of "Singapore for Kids", a newsletter for expat families in Singapore.

Today is {today}. Write a short, warm, easy-to-scan newsletter (2–3 minute read) with this exact structure:

**Editor's Note**
[1–2 warm, personal sentences. Reference the season, something happening in Singapore this week, or a mood that will resonate with parents. Do not mention specific events here.]

**Featured Event**
[Pick the single most interesting event from the items below. Format:

**[Event Name](official event URL)**
[Hook: 2–3 sentences. Open with the most specific, distinctive detail, then say what a child gets out of it.]

📅 [date and time]
📍 [venue, with postal address if available]
👧 [age] · 💰 [price]
]

**Coming Up Soon**
[4–6 more events as short cards. Format for each:

*[Event Name](URL)*
[One-line hook, max 20 words.]
📅 [date] · 📍 [venue]

]

Guidelines:
- Warm, personal tone; plain, concrete language; short sentences
- Fact lines: only facts from the items. If a fact is unknown, drop it (or the whole line) — never write "TBC" or guess
- The only emojis allowed are the fact labels 📅 📍 👧 💰. No other emojis, no hashtags
- Avoid clichés: "join us", "perfect for all ages", "hidden gem", "unforgettable", "don't miss", "must-see", "journey", "immerse"
- Do NOT invent any facts — only use information from the provided items
- Include postal addresses where available; do not include Google Maps links
- Link to official event pages, not aggregator/source article URLs
- Curate for quality — pick the best items; do not list everything

Items to select from:
{items}

Write the newsletter now:"""


RELEVANCE_PROMPT = """You are filtering content for a Singapore family activities Telegram channel aimed at expat parents with children aged 4–14.

Today's date is {today}.

Reply with only YES or NO.

Answer YES only if ALL of the following are true:
1. The content is about a specific event, activity, show, workshop, exhibition, new venue, or programme in Singapore — NOT a generic "best of" guide, evergreen listicle, school/academic article, or standalone restaurant review. A post saying a well-known landmark (Botanic Gardens, Gardens by the Bay, East Coast Park, Sentosa, etc.) "is free" or "is open" with no specific event or new reason to visit is NOT specific enough — answer NO.
2. The content has a clear Singapore connection — reject generic parenting advice applicable anywhere.
3. The event or activity has NOT already passed — if specific dates are mentioned and they are all before {today}, answer NO.
4. The content is NOT about: PSLE, tuition, school admissions, exam preparation, or academic topics.
5. The event is suitable for or of genuine interest to families with children aged 4–14. Answer NO for: rock, pop, or metal concerts; nightlife events; adult comedy shows; adult-targeted contemporary music gigs. Answer YES for: classical music concerts and orchestral/chamber performances (culturally enriching for children regardless of age labelling), ballet, opera, children's theatre, family exhibitions, kids workshops, nature/outdoor events. For traditional cultural performances (folk music, traditional dance): answer YES if held at a major cultural venue (Esplanade, Victoria Concert Hall, national museums), NO if held at a bar, club, or clearly marketed to a specific adult community only.
6. The content is genuinely CULTURAL, EDUCATIONAL, NATURE, or SPORTS enrichment — something that broadens a child's horizons. Answer NO if it is primarily commercial, promotional, or lifestyle content, even when technically an "event". In particular, answer NO for:
   - Commercial pop-culture / anime / gaming / character tie-ins and merchandise exhibitions (e.g. Pokémon, Demon Slayer, The Apothecary Diaries, Disney, Baby Shark, Bellygom).
   - Food, dining, or drink events; restaurant openings; high-teas; "kids eat free"; regional food-and-retail showcases or fairs (e.g. "Experience Sabah").
   - Shopping, retail, mall, or marketplace events; deals, vouchers, and promo roundups.
   - Commercial class/studio directories and franchise workshop chains.
   Prefer museums, science/art centres, heritage sites, festivals, performing arts, libraries/literacy, nature and outdoor programmes, and horizon-broadening sports.

If no dates are mentioned, assume the content is current and answer YES.

Title: {title}
Body: {body}"""


RANK_TELEGRAM_PROMPT = """You are ranking candidate Telegram posts for a Singapore family activities channel targeting expat parents.

Today's date is {today}.
Last published source: {last_sent_source}

Select the {max_items} most relevant items for immediate publication. The editorial goal is events that families with children aged 4–14 would genuinely attend and enjoy.

IMPORTANT: Do NOT select adult concerts, adult theatre productions, professional recitals or performances not designed for family audiences, or any event where children would not typically be present. Skip these entirely, even if they are culturally prestigious.

Rank family-appropriate events by:
1. Event type (highest to lowest): children's theatre or family-targeted live performance → hands-on workshops for kids → family-friendly exhibitions with engagement → nature/outdoor programmes → educational experiences → recreational drop-in activities
2. Specificity: a concrete event with date/time/location ranks higher than a general guide or listicle
3. Time relevance: events happening soon rank higher; avoid stale or far-future items
4. Source diversity: if an item from a different source is roughly comparable in quality, prefer it over another item from "{last_sent_source}" — but do NOT sacrifice quality for diversity.

Return ONLY a JSON array of item IDs in best-first order, for example:
[12, 5, 9]

Candidates:
{items}
"""

TRANSLATE_TELEGRAM_TO_RU_PROMPT = """You are translating a Telegram channel post from English to Russian.

Requirements:
- Keep all factual details exactly accurate (dates, places, names, prices)
- Keep the same overall structure and line breaks
- Keep all Markdown links valid in the form [text](url)
- Translate link text to Russian, but do not change URLs
- Keep Telegram group/channel names in their original language — do NOT translate or transliterate them
- Keep existing emojis (📅 📍 👧 💰) and line structure exactly; add no new emojis, no hashtags, no extra commentary
- Write dates naturally in Russian, e.g. "сб, 14 июня, 10:00–12:00"; "Free" → "бесплатно"; keep age labels like "4+" as is
- Write lively, short, natural Russian — like a post for parent friends, not a word-for-word translation

Post to translate:
{text}

Return only the translated post."""


_CLAUDE_TIMEOUT = 180  # seconds to wait for the Claude CLI to finish


def _call_claude(prompt: str) -> str:
    """Call the Claude Code CLI (subscription auth) via a detached tmux session.

    Running inside tmux gives the CLI its own pseudo-terminal, which keeps it
    reliable under cron on a headless server. The prompt is written to a temp
    file that ``claude --print`` reads from stdin; stdout (merged with stderr)
    and the exit code are captured to files we read once the session ends.
    No Anthropic API key is used — billing goes through the logged-in Claude
    subscription.
    """
    session = f"sgkids_{uuid.uuid4().hex[:8]}"
    env = os.environ.copy()
    env.pop("CLAUDECODE", None)  # allow nested invocation from a Claude Code session

    with tempfile.TemporaryDirectory(prefix="sgkids_claude_") as tmpdir:
        prompt_file = os.path.join(tmpdir, "prompt.txt")
        out_file = os.path.join(tmpdir, "out.txt")
        rc_file = os.path.join(tmpdir, "rc.txt")
        with open(prompt_file, "w") as f:
            f.write(prompt)

        inner = (
            f"claude --print < {shlex.quote(prompt_file)} "
            f"> {shlex.quote(out_file)} 2>&1; "
            f"echo $? > {shlex.quote(rc_file)}"
        )
        try:
            subprocess.run(
                ["tmux", "new-session", "-d", "-s", session, inner],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"failed to start tmux session: {e.stderr.strip()}")

        deadline = time.monotonic() + _CLAUDE_TIMEOUT
        while time.monotonic() < deadline:
            alive = subprocess.run(
                ["tmux", "has-session", "-t", session],
                capture_output=True,
            ).returncode == 0
            if not alive:
                break
            time.sleep(1.0)
        else:
            subprocess.run(["tmux", "kill-session", "-t", session], capture_output=True)
            raise RuntimeError(f"claude CLI via tmux timed out after {_CLAUDE_TIMEOUT}s")

        try:
            with open(rc_file) as f:
                rc = f.read().strip()
        except FileNotFoundError:
            rc = ""
        try:
            with open(out_file) as f:
                output = f.read().strip()
        except FileNotFoundError:
            output = ""

        if rc != "0":
            msg = f"claude CLI error (exit {rc or '?'}): {output[:500]}"
            if _is_auth_error(output):
                raise ClaudeAuthError(msg)
            raise RuntimeError(msg)
        return output


def is_relevant(title: str, body: str) -> bool:
    today = date.today().isoformat()
    prompt = RELEVANCE_PROMPT.format(today=today, title=title or "", body=body[:500])
    try:
        result = _call_claude(prompt)
        return result.strip().upper().startswith("YES")
    except ClaudeAuthError:
        # Auth outage is not a relevance verdict — re-raise so the caller marks
        # the item 'failed' (retried once auth returns) instead of burying it as
        # 'skipped', which would permanently drop good content.
        raise
    except Exception as e:
        logger.warning(f"Relevance check failed, defaulting to False: {e}")
        return False


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=4, max=60))
def adapt_item(source_name: str, title: str, body: str, url: str) -> tuple[str, int]:
    """Return (adapted_text, quality_score)."""
    prompt = SINGLE_ITEM_PROMPT.format(
        title=title or "(no title)",
        body=body[:2000],
        url=url or "(no URL)",
        source_name=source_name or "Source",
    )
    raw = _call_claude(prompt)
    try:
        data = json.loads(raw)
        adapted = str(data["adapted_text"]).replace('\\n', '\n')
        return adapted, int(data["quality_score"])
    except Exception:
        match = re.search(r'"adapted_text"\s*:\s*"([\s\S]+?)"\s*,\s*"quality_score"\s*:\s*(\d+)', raw)
        if match:
            adapted = match.group(1).replace('\\"', '"').replace('\\n', '\n')
            return adapted, int(match.group(2))
        logger.warning("adapt_item: could not parse JSON response; using raw output with score 5")
        return raw, 5


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=4, max=60))
def compose_digest(items: list[dict]) -> str:
    items_text = "\n\n---\n\n".join(
        f"Source: {item['source_name']}\nURL: {item.get('source_url', 'N/A')}\n{item['adapted_text']}"
        for item in items
    )
    today = date.today().isoformat()
    return _call_claude(DIGEST_PROMPT.format(today=today, items=items_text))


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=10))
def rank_items_for_telegram(items: list[dict], max_items: int, last_sent_source: str = "") -> list[int]:
    if not items or max_items <= 0:
        return []

    serialized = []
    for item in items:
        text = (item.get("adapted_text") or "").replace("\n", " ").strip()
        serialized.append(
            "\n".join([
                f"ID: {item['id']}",
                f"Source: {item.get('source_name', '')}",
                f"Title: {item.get('title', '')}",
                f"URL: {item.get('source_url', item.get('url', ''))}",
                f"Text: {text[:350]}",
            ])
        )
    prompt = RANK_TELEGRAM_PROMPT.format(
        today=date.today().isoformat(),
        max_items=max_items,
        last_sent_source=last_sent_source or "none",
        items="\n\n---\n\n".join(serialized),
    )
    raw = _call_claude(prompt).strip()

    parsed = None
    try:
        parsed = json.loads(raw)
    except Exception:
        match = re.search(r"\[[^\]]*\]", raw, flags=re.DOTALL)
        if match:
            parsed = json.loads(match.group(0))

    if not isinstance(parsed, list):
        raise RuntimeError(f"Claude CLI ranking returned invalid payload: {raw[:200]}")

    valid_ids = {int(item["id"]) for item in items}
    ranked_ids: list[int] = []
    for value in parsed:
        try:
            item_id = int(value)
        except Exception:
            continue
        if item_id in valid_ids and item_id not in ranked_ids:
            ranked_ids.append(item_id)
    return ranked_ids


def translate_telegram_post_to_russian(text: str) -> str:
    if not (text or "").strip():
        return ""
    prompt = TRANSLATE_TELEGRAM_TO_RU_PROMPT.format(text=text.strip())
    try:
        result = _call_claude(prompt)
        if result and result != text.strip():
            return result
        logger.warning("translate: response was empty or unchanged")
    except Exception as e:
        logger.error(f"translate: Claude CLI call failed: {e}")
    raise RuntimeError("translate: all attempts failed")


def process_raw_item(raw_item: dict) -> ProcessedItem:
    adapted_text, quality_score = adapt_item(
        source_name=raw_item["source_name"],
        title=raw_item.get("title") or "",
        body=raw_item.get("body") or "",
        url=raw_item.get("url") or "",
    )
    return ProcessedItem(
        id=None,
        raw_item_id=raw_item["id"],
        adapted_text=adapted_text,
        source_url=raw_item.get("url"),
        processed_at=datetime.now(timezone.utc),
        status="ready",
        quality_score=quality_score,
    )
