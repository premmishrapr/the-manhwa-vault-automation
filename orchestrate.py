import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT_DIR = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT_DIR / "assets" / "character_registry.json"
PUBLISHED_PATH = ROOT_DIR / "published.json"
SCRIPT_OUT_PATH = ROOT_DIR / "data" / "script.json"
LINES_OUT_PATH = ROOT_DIR / "data" / "lines.json"
VEDGEN_PLAN_PATH = ROOT_DIR / "data" / "vedgen_plan.json"
AUDIO_OUT_PATH = ROOT_DIR / "audio" / "mix.m4a"
MANIFEST_OUT_PATH = ROOT_DIR / "data" / "assets_manifest.json"
VIDEO_OUT_PATH = ROOT_DIR / "output" / "short.mp4"
THUMB_OUT_PATH = ROOT_DIR / "output" / "thumbnail.jpg"
SCENE_GEN_SCRIPT_PATH = ROOT_DIR / "scripts" / "generate_vault_scenes.py"
VEDGEN_BRIDGE_SCRIPT_PATH = ROOT_DIR / "vedgen_bridge.py"


class _FallbackUSEastern(tzinfo):
    """Stdlib US Eastern fallback when system/pip tzdata is absent."""

    @staticmethod
    def _nth_sunday(year, month, n):
        d = datetime(year, month, 1)
        days_to_sun = (6 - d.weekday()) % 7
        return d + timedelta(days=days_to_sun + (n - 1) * 7)

    def _is_dst(self, dt):
        naive = dt.replace(tzinfo=None)
        dst_start = self._nth_sunday(naive.year, 3, 2).replace(hour=2)
        dst_end = self._nth_sunday(naive.year, 11, 1).replace(hour=2)
        return dst_start <= naive < dst_end

    def utcoffset(self, dt):
        return timedelta(hours=-4 if self._is_dst(dt) else -5)

    def dst(self, dt):
        return timedelta(hours=1 if self._is_dst(dt) else 0)

    def tzname(self, dt):
        return "EDT" if self._is_dst(dt) else "EST"


def _load_tz(key, fallback):
    try:
        return ZoneInfo(key)
    except ZoneInfoNotFoundError:
        return fallback


EST_TZ = _load_tz("America/New_York", _FallbackUSEastern())
IST_TZ = _load_tz("Asia/Kolkata", timezone(timedelta(hours=5, minutes=30), name="IST"))

DEFAULT_GEMINI_MODELS = [
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
    "gemini-3.1-pro-preview",
    "gemini-3.5-flash-lite",
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-2.5-flash",
]
RETRY_DELAYS = [5, 12, 25]

ALLOWED_WEATHERS = {
    "auto",
    "heavyBlizzard",
    "cyanMotes",
    "warmDust",
    "redAlertPulse",
    "sparksAndSnow",
}

ALLOWED_THEMES = {
    "doom_emerald",
    "scarlet_chaos",
    "gamma_horror",
    "cosmic_infinity",
    "symbiote_abyss",
    "classic_marvel",
}

ALLOWED_PRESETS = {
    "comicSplash",
    "panelAction",
    "characterClash",
    "originFlashback",
    "cosmicReveal",
    "cliffhangerPanel",
}

SHEET_COLUMNS = [
    "Sr. No.",
    "Series Name",
    "Part",
    "Topic",
    "Category",
    "Year",
    "Status",
    "Notes",
    "Primary Characters",
    "YouTube_ID",
    "YouTube_URL",
    "Published_At",
]

DESCRIPTION_DISCLAIMER = (
    "Follow the complete saga part by part on The Manhwa Vault (@ManhwaVaultDaily)!\n\n"
    "Which Manhwa or Anime arc should we unlock from the Vault next? Drop your pick in the comments.\n\n"
    "Disclaimer: The Manhwa Vault is an independent fan-run commentary and lore analysis channel. "
    "All manhwa, anime, manga characters, storylines, and trademarks belong to their respective owners."
)


def hashtag_slug(text):
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def find_series_continuity(series_name, current_part_num=1):
    """Find playlist ID and immediate previous part URL from published.json for binge session chaining."""
    target = normalize_token(series_name)
    if not target:
        return None, None
    records = load_published_records()
    playlist_id = None
    best_prev_part = 0
    best_prev_url = None
    for rec in records:
        if normalize_token(rec.get("series_name", "")) != target:
            continue
        if rec.get("playlist_id"):
            playlist_id = str(rec["playlist_id"]).strip()
        vid = str(rec.get("youtube_id") or "").strip()
        if not vid:
            continue
        rec_part, _ = parse_part_info(rec.get("part", ""))
        if rec_part < current_part_num and rec_part >= best_prev_part:
            best_prev_part = rec_part
            best_prev_url = f"https://www.youtube.com/shorts/{vid}"
    return playlist_id, best_prev_url


def get_top_performing_hooks(series_name="", limit=3):
    """Return top-viewed Manhwa topics from published.json so Gemini mimics proven viral hooks."""
    records = load_published_records()
    target = normalize_token(series_name)
    same_series = [
        r for r in records
        if int(r.get("views") or 0) > 0
        and target
        and normalize_token(r.get("series_name", "")) == target
    ]
    if same_series:
        ranked = same_series
    else:
        ranked = [
            r for r in records
            if int(r.get("views") or 0) > 0
            and "books of doom" not in str(r.get("series_name", "")).lower()
            and "doctor doom" not in str(r.get("series_name", "")).lower()
        ]
    if not ranked:
        return []
    ranked.sort(key=lambda r: int(r.get("views") or 0), reverse=True)
    return [
        {
            "series_name": r.get("series_name", ""),
            "topic": r.get("topic", ""),
            "views": int(r.get("views") or 0),
            "engagement_pct": float(r.get("engagement_pct") or 0.0),
        }
        for r in ranked[:limit]
    ]


def build_dynamic_hashtags(series_name, category, allowed_keys, character_metadata):
    """Build 5-6 laser-targeted hashtags for the specific series and characters."""
    candidates = ["shorts", "manhwa", "manhwarecap", "animelore"]
    series_main = str(series_name or "").split(":")[0].split("—")[0].strip()
    series_tag = hashtag_slug(series_main)[:24]
    if series_tag:
        candidates.append(series_tag)
    for k in allowed_keys[:2]:
        char_tag = hashtag_slug(character_metadata.get(k, {}).get("display_name") or k)[:20]
        if char_tag:
            candidates.append(char_tag)
    cat_tag = hashtag_slug(str(category or "").split("/")[0])[:20]
    if cat_tag and cat_tag not in {"manhwa", "anime"}:
        candidates.append(cat_tag)

    seen = set()
    tags = []
    for t in candidates:
        if t and t not in seen:
            seen.add(t)
            tags.append(f"#{t}")
        if len(tags) >= 6:
            break
    return " ".join(tags)


def build_description_footer(series_name, category, allowed_keys, character_metadata, playlist_id=None, prev_url=None):
    lines = []
    if playlist_id or prev_url:
        binge_parts = []
        if prev_url:
            binge_parts.append(f"Previous Part: {prev_url}")
        if playlist_id:
            binge_parts.append(f"Full Saga Playlist: https://www.youtube.com/playlist?list={playlist_id}")
        lines.append("\n".join(binge_parts))
    lines.append(DESCRIPTION_DISCLAIMER)
    lines.append(build_dynamic_hashtags(series_name, category, allowed_keys, character_metadata))
    return "\n\n".join(lines)

FORBIDDEN_OPENERS = (
    "welcome to",
    "in this video",
    "hey guys",
    "hello everyone",
    "what's up",
    "whats up",
    "today we",
    "in part ",
)


def is_truthy(val):
    return str(val or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def load_character_registry():
    if not REGISTRY_PATH.exists():
        raise FileNotFoundError(f"Missing character registry at {REGISTRY_PATH}")
    data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return data.get("characters", {})


def normalize_token(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def slug_key(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")


def resolve_primary_characters(primary_chars_str, registry, fallback_text=""):
    raw_items = [
        x.strip()
        for x in re.split(r"[,;|/&]+|\s+vs\.?\s+|\s+and\s+", str(primary_chars_str or ""), flags=re.IGNORECASE)
        if x and x.strip()
    ]

    lookup = {}
    for key, info in registry.items():
        lookup[normalize_token(key)] = key
        lookup[normalize_token(info.get("display_name", ""))] = key
        lookup[normalize_token(info.get("fandom_page", "").replace("_", " "))] = key
        for alias in info.get("aliases", []):
            norm_alias = normalize_token(alias)
            if norm_alias:
                lookup[norm_alias] = key

    allowed_keys = []
    character_metadata = {}

    for item in raw_items:
        norm = normalize_token(item)
        matched_key = lookup.get(norm)
        if not matched_key:
            for candidate_norm, candidate_key in lookup.items():
                if candidate_norm and (candidate_norm == norm or (len(norm) >= 4 and norm in candidate_norm)):
                    matched_key = candidate_key
                    break

        if matched_key:
            if matched_key not in allowed_keys:
                allowed_keys.append(matched_key)
                character_metadata[matched_key] = registry[matched_key]
        else:
            dyn_key = slug_key(item)
            if dyn_key and dyn_key not in allowed_keys:
                allowed_keys.append(dyn_key)
                character_metadata[dyn_key] = {
                    "display_name": item.strip(),
                    "fandom_page": item.strip().replace(" ", "_"),
                    "base_character_key": dyn_key,
                    "accent_color": "#00D4FF",
                    "aliases": [],
                }

    if not allowed_keys and fallback_text:
        norm_fb = f" {normalize_token(fallback_text)} "
        for candidate_norm, candidate_key in lookup.items():
            if len(candidate_norm) >= 4 and f" {candidate_norm} " in norm_fb:
                if candidate_key not in allowed_keys:
                    allowed_keys.append(candidate_key)
                    character_metadata[candidate_key] = registry[candidate_key]

    if not allowed_keys:
        raise ValueError(
            f"Could not resolve any canonical Primary Characters from {primary_chars_str!r}. "
            "Ensure column I ('Primary Characters') is populated."
        )

    return allowed_keys, character_metadata


def parse_part_info(part_str):
    text = str(part_str or "").strip()
    m = re.search(r"(\d+)\s*(?:of|/|-)\s*(\d+)", text, flags=re.IGNORECASE)
    if m:
        part_num = max(1, int(m.group(1)))
        total_parts = max(part_num, int(m.group(2)))
        return part_num, total_parts
    m_single = re.search(r"(\d+)", text)
    if m_single:
        part_num = max(1, int(m_single.group(1)))
        return part_num, part_num
    return 1, 1


def determine_arc_theme(series_name, category="", notes=""):
    blob = f"{series_name} {category} {notes}".lower()
    if any(k in blob for k in ("global freeze", "zhang yi", "ice age", "blizzard", "bunker", "apocalypse")):
        return "cosmic_infinity"
    if any(k in blob for k in ("solo leveling", "jinwoo", "shadow monarch", "igris", "beru", "arise")):
        return "symbiote_abyss"
    if any(k in blob for k in ("jujutsu", "sukuna", "gojo", "shibuya", "berserk", "guts", "griffith", "eclipse", "chainsaw")):
        return "scarlet_chaos"
    if any(k in blob for k in ("omniscient", "dokja", "constellation", "tower of god")):
        return "doom_emerald"
    if any(k in blob for k in ("monster", "mutant", "horror", "curse")):
        return "gamma_horror"
    return "cosmic_infinity"


def load_published_records():
    if not PUBLISHED_PATH.exists():
        return []
    raw = PUBLISHED_PATH.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    data = json.loads(raw)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("published") or data.get("episodes") or data.get("videos") or []
    return []


def save_published_record(record):
    records = load_published_records()
    records.append(record)
    PUBLISHED_PATH.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")


def count_uploads_today_est(records):
    today_est = datetime.now(EST_TZ).strftime("%Y-%m-%d")
    count = 0
    for rec in records:
        est_str = str(rec.get("published_at_est") or "")
        if est_str.startswith(today_est):
            count += 1
    return count, today_est


def load_service_account_info():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise RuntimeError("Missing GOOGLE_SERVICE_ACCOUNT_JSON environment variable")
    if raw.startswith("{"):
        return json.loads(raw)
    p = Path(raw)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is neither valid JSON nor an existing file path")


def build_sheets_service():
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    info = load_service_account_info()
    creds = service_account.Credentials.from_service_account_info(
        info,
        scopes=["https://" + "www.googleapis.com/auth/spreadsheets"],
    )
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def fetch_sheet_rows(sheets_service, sheet_id, tab_name):
    range_name = f"'{tab_name}'!A1:L"
    resp = (
        sheets_service.spreadsheets()
        .values()
        .get(spreadsheetId=sheet_id, range=range_name)
        .execute()
    )
    values = resp.get("values") or []
    if len(values) < 2:
        return []

    headers = [str(h).strip() for h in values[0]]
    col_map = {}
    for idx, expected_col in enumerate(SHEET_COLUMNS):
        matched_idx = idx
        for h_idx, h_val in enumerate(headers):
            if h_val.lower() == expected_col.lower():
                matched_idx = h_idx
                break
        col_map[expected_col] = matched_idx

    rows = []
    for r_idx, raw_row in enumerate(values[1:], start=2):
        padded = list(raw_row) + [""] * max(0, 12 - len(raw_row))
        row_dict = {col: str(padded[col_map[col]]).strip() if col_map[col] < len(padded) else "" for col in SHEET_COLUMNS}
        row_dict["_sheet_row"] = r_idx
        if any(row_dict[c] for c in ("Sr. No.", "Series Name", "Topic")):
            rows.append(row_dict)
    return rows


def select_episode_row(rows, target_sr_no=""):
    sr_filter = str(target_sr_no or "").strip()
    selected_idx = None

    if sr_filter:
        for i, row in enumerate(rows):
            row_sr = str(row.get("Sr. No.", "")).strip()
            if row_sr == sr_filter:
                selected_idx = i
                break
            try:
                if float(row_sr) == float(sr_filter):
                    selected_idx = i
                    break
            except ValueError:
                pass
        if selected_idx is None:
            raise ValueError(f"Requested SR_NO={sr_filter!r} was not found in Google Sheet.")
    else:
        for i, row in enumerate(rows):
            status = str(row.get("Status", "")).strip().lower()
            if status in {"", "pending", "queued", "ready"}:
                selected_idx = i
                break

    if selected_idx is None:
        return None, None

    selected_row = rows[selected_idx]
    next_part_context = None
    if selected_idx + 1 < len(rows):
        nxt = rows[selected_idx + 1]
        if nxt.get("Series Name", "").strip().lower() == selected_row.get("Series Name", "").strip().lower():
            next_part_context = {
                "part": nxt.get("Part", ""),
                "topic": nxt.get("Topic", ""),
                "notes": nxt.get("Notes", ""),
            }

    return selected_row, next_part_context


def reset_sheet_progress(sheets_service, sheet_id, tab_name, performance_tab="Performance"):
    """Reset all topic rows in Google Sheet back to Pending and clear published records."""
    rows = fetch_sheet_rows(sheets_service, sheet_id, tab_name)
    data_updates = []
    for row in rows:
        r_num = row["_sheet_row"]
        data_updates.append({"range": f"'{tab_name}'!G{r_num}", "values": [["Pending"]]})
        data_updates.append({"range": f"'{tab_name}'!J{r_num}:L{r_num}", "values": [["", "", ""]]})

    if data_updates:
        sheets_service.spreadsheets().values().batchUpdate(
            spreadsheetId=sheet_id,
            body={"valueInputOption": "USER_ENTERED", "data": data_updates},
        ).execute()

    try:
        meta = sheets_service.spreadsheets().get(spreadsheetId=sheet_id).execute()
        existing_titles = {
            str(s.get("properties", {}).get("title") or "").strip()
            for s in (meta.get("sheets") or [])
        }
        if performance_tab in existing_titles:
            sheets_service.spreadsheets().values().clear(
                spreadsheetId=sheet_id,
                range=f"'{performance_tab}'!A2:Z",
            ).execute()
    except Exception as exc:
        print(f"[orchestrate] WARN could not clear '{performance_tab}' tab during reset: {exc}")

    PUBLISHED_PATH.write_text("[]\n", encoding="utf-8")
    long_pub_path = ROOT_DIR / "published_long.json"
    if long_pub_path.exists():
        long_pub_path.write_text("[]\n", encoding="utf-8")

    print(
        f"[orchestrate] Reset {len(rows)} row(s) in '{tab_name}' -> Pending and cleared published.json.",
        flush=True,
    )
    return len(rows)


def update_sheet_published(sheets_service, sheet_id, tab_name, row_number, video_id, video_url, published_at_est):
    sheets_service.spreadsheets().values().batchUpdate(
        spreadsheetId=sheet_id,
        body={
            "valueInputOption": "USER_ENTERED",
            "data": [
                {
                    "range": f"'{tab_name}'!G{row_number}",
                    "values": [["Published"]],
                },
                {
                    "range": f"'{tab_name}'!J{row_number}:L{row_number}",
                    "values": [[video_id, video_url, published_at_est]],
                },
            ],
        },
    ).execute()


def build_gemini_prompt(row, allowed_keys, character_metadata, part_num, total_parts, next_part_context, default_theme):
    char_list_desc = "\n".join(
        f'- "{k}": {character_metadata[k]["display_name"]} (Visual: {character_metadata[k].get("visual_anchor") or "distinctive dark anime/manhwa character"})'
        for k in allowed_keys
    )
    lead_display = character_metadata[allowed_keys[0]]["display_name"]
    next_part_block = (
        f"Next Part Context (MUST tease this exact twist in the final line AND loop seamlessly into Line 0):\n"
        f"- Part: {next_part_context['part']}\n"
        f"- Topic: {next_part_context['topic']}\n"
        f"- Notes: {next_part_context['notes']}"
        if next_part_context and part_num < total_parts
        else (
            f"This is the FINAL part (Part {part_num} of {total_parts}). "
            "Deliver a chilling finale verdict in the final line that loops seamlessly into Line 0 and challenges viewers which Manhwa or Anime saga to unlock next."
        )
    )

    top_hooks = get_top_performing_hooks(series_name=row.get("Series Name", ""), limit=3)
    winning_block = ""
    if top_hooks:
        bullets = "\n".join(
            f'- "{h["topic"]}" ({h["series_name"]}, {h["views"]} views, {h["engagement_pct"]:.2f}% eng)'
            for h in top_hooks
        )
        winning_block = (
            "\nPROVEN TOP-PERFORMING HOOKS ON THIS CHANNEL (match this curiosity intensity and pacing):\n"
            f"{bullets}\n"
        )

    return f"""You are the head writer and viral YouTube Shorts director for the US channel "The Manhwa Vault" (@ManhwaVaultDaily).
Write an ultra-high-retention, canon-accurate Manhwa / Anime / Manga dark lore breakdown script engineered for 70%+ Stayed-to-Watch and 100%+ Loop Retention:

Episode Details:
- Sr. No.: {row['Sr. No.']}
- Series Name: {row['Series Name']}
- Part: {row['Part']} (parsed as Part {part_num} of {total_parts})
- Topic: {row['Topic']}
- Category: {row['Category']}
- Year: {row['Year']}
- Notes: {row['Notes']}

{next_part_block}
{winning_block}

STRICT CANON CHARACTER LOCK:
You may ONLY select `character_key` and optional `secondary_character_key` from these exact canonical keys:
{char_list_desc}
NEVER output any character key outside this list!

VIRAL RETENTION & PSYCHOLOGY RULES (MANDATORY):
1. **Length & Pacing:** Output EXACTLY 8 to 10 punchy spoken lines in `lines`, totaling 75 to 105 words total (30 to 38 seconds when spoken briskly; max 10-14 words per line). Write temperatures and big numbers naturally as spoken words (e.g., "minus seventy", "ten billion") so voiceover reads cleanly. Zero filler, zero slow buildup, zero passive Wikipedia-style narration.
2. **STAGE 1 — Ruthless Scroll-Stopper Hook (Line 0, 0-2s):**
  - MUST name "{lead_display}" or the iconic series within the FIRST 4 WORDS.
  - Open mid-crisis with concrete stakes, brutal betrayal, or shocking numbers (e.g., "Zhang Yi froze to death saving his neighbors—then woke up thirty days early.").
  - NEVER open with weak intros ("Welcome to", "In this video", "Hey guys", "Today we", "In Part") and avoid cliché filler words ("unleashed", "balance of power", "echoed across").
  - Pair Shot 0 with `comicSplash` or `characterClash`.
3. **ONE KEY BEAT ONLY — ZERO PLOT OVERLOAD (Lines 1-3):**
  - Focus strictly on ONE dramatic conflict, revenge move, or power-scaling turning point. Keep focus on MAX 2 characters/factions.
4. **STAGE 2 — Mid-Video Re-Hook (Line 4, ~12-15s pattern-interrupt after dead silence):**
  - Right after a dramatic silence beat, drop a sharp twist or ruthless counter-move (e.g., "They laughed at his empty door—not knowing what lay beneath ten inches of steel.").
  - Pair Shot 4 with `characterClash` or `cosmicReveal`.
5. **Climax Payoff (Lines 5 to N-2):** Deliver the cold, satisfying canon payoff of the twist with concrete stakes.
6. **STAGE 3 — Seamless Infinite Loop Cliffhanger (Final Line, ~31-37s):**
  - Engineer the final line so its last words flow GRAMMATICALLY right back into Line 0 when the Short auto-loops (ending with `—`), while teasing Next Part Context (if Part {part_num} < {total_parts}) or the finale verdict (if Part {part_num} == {total_parts}).
7. `character_visuals`: JSON object mapping each allowed character key to a concise visual anchor (hair, outfit, eyes, signature aura) so every generated shot keeps the SAME character face & outfit.
8. `redacted_stamp`: 2 to 4 bold uppercase words stamped over the opening reveal (e.g., "TOO DARK FOR ANIME", "BRUTAL BETRAYAL", "ZERO MERCY", "COLDEST REVENGE").
9. `arc_theme`: choose one of ["doom_emerald", "scarlet_chaos", "gamma_horror", "cosmic_infinity", "symbiote_abyss", "classic_marvel"] (recommended: "{default_theme}").
10. `shots`: exact 1-to-1 array matching `lines` (same length, `lineIndex` 0..N-1). Each shot object has:
  - `lineIndex`: integer
  - `preset`: one of ["comicSplash", "panelAction", "characterClash", "originFlashback", "cosmicReveal", "cliffhangerPanel"]
  - `character_key`: MUST be from the allowed list above
  - `secondary_character_key`: optional string from the allowed list above (use only for `characterClash` when two distinct allowed characters are present)
  - `caption_box`: short uppercase beat badge (2-4 words, e.g., "30 DAYS BEFORE", "THE TRAP SPRINGS")
  - `hud_tag`: short uppercase top-left scene tag (e.g., "TIMELINE 01 • BETRAYAL", "CAM 04 • EXTERIOR FEED", "ARMOR GRADE • TITANIUM")
  - `weather`: atmospheric FX overlay from ["auto", "heavyBlizzard", "cyanMotes", "warmDust", "redAlertPulse", "sparksAndSnow"]
  - `sfx_word`: optional sharp anime/manhwa SFX on impact beats (e.g., "ARISE!", "FREEZE!", "SLASH!", "CRACK!", "BOOM!") or ""
  - `headline`: punchy uppercase panel headline (MAX 36 chars)
  - `visual_prompt`: concrete 14-26 word visual scene direction for clean cel-shaded Korean manhwa / anime illustration using wide or medium environmental framing showing the setting, props, and action (avoid generic studio headshots or close-up portraits; strictly NO comic panels, NO split screen, NO text)
  - `issue_tag`: format "{row['Series Name'].upper()} • {row['Year'] or 'MANHWA VAULT'}"
11. `thumbnail_hook`: 3 to 4 bold uppercase words for the opening shock frame / cover (e.g., "100 MOB VS BUNKER").
12. `youtube_title`: High-CTR curiosity title UNDER 70 chars total! Put the punchy hook in the FIRST 45 chars, then `(Part {part_num}) #shorts` at the end.
13. `youtube_description`: 2 crisp curiosity-driven sentences with high-search series & character keywords (channel links & hashtags will be appended automatically).
14. `debate_comment`: ONE short, polarizing fan debate question UNDER 120 chars forcing a quick side-pick (ending with 👇).
15. `tags`: 10 to 15 US Manhwa/Anime Shorts search tags including "the manhwa vault", "manhwa recap", "anime lore", the series name, and primary character names.

Return ONLY valid JSON matching this exact top-level schema:
{{
  "arc_theme": "...",
  "redacted_stamp": "TOO DARK FOR ANIME",
  "thumbnail_hook": "...",
  "character_visuals": {{
    "{allowed_keys[0]}": "..."
  }},
  "lines": ["...", "..."],
  "shots": [
    {{
      "lineIndex": 0,
      "preset": "comicSplash",
      "character_key": "{allowed_keys[0]}",
      "secondary_character_key": null,
      "caption_box": "...",
      "hud_tag": "TIMELINE 01 • BETRAYAL",
      "weather": "auto",
      "sfx_word": "CRACK!",
      "headline": "...",
      "visual_prompt": "wide low angle cinematic shot of [character] inside [detailed setting] performing [action] with dramatic lighting...",
      "issue_tag": "{row['Series Name'].upper()} • {row['Year'] or 'VAULT'}"
    }}
  ],
  "youtube_title": "...",
  "youtube_description": "...",
  "debate_comment": "...",
  "tags": ["..."]
}}"""


def build_deterministic_fallback_script(row, allowed_keys, character_metadata, part_num, total_parts, next_part_context, default_theme):
    series = row["Series Name"] or "Manhwa Vault Saga"
    topic = row["Topic"] or series
    year = row["Year"] or "Manhwa Vault"
    notes = row["Notes"] or f"a brutal turning point in {series} ({year})"
    lead_key = allowed_keys[0]
    lead_name = character_metadata[lead_key]["display_name"]
    second_key = allowed_keys[1] if len(allowed_keys) > 1 else lead_key
    second_name = character_metadata[second_key]["display_name"]

    notes_clean = notes.strip().rstrip(".!?")
    if len(notes_clean) > 76:
        notes_clean = notes_clean[:73].rsplit(" ", 1)[0].rstrip(",;:-")
    notes_lower_lead = (
        notes_clean[:1].lower() + notes_clean[1:]
        if notes_clean and not notes_clean.startswith(("Zhang", "Sung", "Gojo", "Sukuna", "Kim", "Guts", "Griffith", "Shibuya", "Jeju"))
        else notes_clean
    )

    topic_phrase = re.sub(r"^(?:how|when|why|inside|the\s+moment)\s+", "", topic, flags=re.IGNORECASE).strip() or topic
    if len(topic_phrase) > 64:
        topic_phrase = topic_phrase[:61].rsplit(" ", 1)[0].rstrip(",;:-")

    if part_num < total_parts:
        if next_part_context and next_part_context.get("topic"):
            nxt_phrase = re.sub(r"^(?:how|when|why|inside)\s+", "", next_part_context["topic"], flags=re.IGNORECASE).strip()
            closing_line = (
                f"And in Part {part_num + 1}, {nxt_phrase[:58].rstrip()} proves the exact reason why—"
            )
        else:
            closing_line = (
                f"And in Part {part_num + 1}, this cold comeback sparks chaos proving why—"
            )
    else:
        closing_line = (
            f"That move sealed {series.split(':')[0]} forever—drop your next saga pick below because—"
        )

    lines = [
        f"{lead_name} was pushed past the breaking point—one dark betrayal in {series.split(':')[0]} changed everything.",
        f"When {topic_phrase} struck, {lead_name} refused to play by the old rules.",
        f"Canon reveals {notes_lower_lead}, turning survival into cold revenge.",
        f"Every fragile alliance shattered the second {second_name} stepped into the spotlight.",
        f"But nobody saw the real trap coming—{lead_name} never once begged for mercy.",
        f"Instead, that ruthless counterstrike flipped the entire hierarchy upside down.",
        f"One cold decision sealed their fate—and nobody walked away untouched.",
        closing_line,
    ]

    presets = [
        "comicSplash",
        "originFlashback",
        "panelAction",
        "characterClash" if len(allowed_keys) > 1 else "panelAction",
        "cosmicReveal",
        "characterClash" if len(allowed_keys) > 1 else "panelAction",
        "panelAction",
        "cliffhangerPanel",
    ]
    sfx_pool = ["CRACK!", "", "SLASH!", "BOOM!", "FREEZE!", "ARISE!", "", ""]
    captions = [
        f"{year} • MANHWA VAULT",
        "THE BETRAYAL",
        "HIDDEN POWER",
        "SHATTERED TRUST",
        "COLDEST TWIST",
        "ZERO MERCY",
        "FATE SEALED",
        "THE CLIFFHANGER" if part_num < total_parts else "FINAL VERDICT",
    ]
    headlines = [
        f"{lead_name.upper()} STRIKES BACK",
        topic_phrase.upper()[:36],
        "THE HIDDEN PLAN",
        f"{lead_name.upper()} VS {second_name.upper()}"[:36],
        "TOO DARK FOR ANIME",
        "NO MERCY GIVEN",
        "TOTAL DOMINATION",
        "WHAT HAPPENS NEXT?" if part_num < total_parts else "THE SAGA FINALE",
    ]
    visual_prompts = [
        f"dramatic low angle anime key visual of {lead_name}, intense glowing eyes, dark winter storm atmosphere",
        f"moody cold anime flashback scene, {second_name} looming in dark shadows, icy tension",
        f"cinematic dark manhwa action frame, {lead_name} activating hidden supernatural power, sharp rim lighting",
        f"intense anime standoff between {lead_name} and {second_name}, crackling energy clash",
        f"shocking anime reveal of {lead_name} with cold fearless smirk, dramatic overhead lighting",
        f"high contrast dark anime confrontation, {lead_name} dominating the scene, glowing aura",
        f"ominous anime wide shot of frozen wasteland under dark storm clouds, solitary silhouette",
        f"chilling anime cliffhanger silhouette staring into icy darkness, eerie rim glow",
    ]

    character_visuals = {
        k: character_metadata[k].get("visual_anchor")
        or f"distinctive dark korean manhwa anime character {character_metadata[k]['display_name']}, sharp shading, dramatic eyes"
        for k in allowed_keys
    }

    issue_tag = f"{series.upper()} • {year}".strip(" •")
    shots = []
    for idx in range(len(lines)):
        char_k = allowed_keys[idx % min(2, len(allowed_keys))]
        sec_k = None
        preset = presets[idx]
        if preset == "characterClash" and len(allowed_keys) > 1:
            sec_k = allowed_keys[(idx + 1) % min(2, len(allowed_keys))]
            if sec_k == char_k:
                sec_k = None
                preset = "panelAction"
        shots.append({
            "lineIndex": idx,
            "preset": preset,
            "character_key": char_k,
            "secondary_character_key": sec_k,
            "caption_box": captions[idx],
            "sfx_word": sfx_pool[idx],
            "headline": headlines[idx][:36],
            "visual_prompt": visual_prompts[idx],
            "issue_tag": issue_tag,
        })

    base_title = f"{topic} (Part {part_num}) #shorts"
    if len(base_title) >= 75:
        suffix = f" (Part {part_num}) #shorts"
        avail = 74 - len(suffix)
        cut_topic = topic[:avail].rsplit(" ", 1)[0] if " " in topic[:avail] else topic[:avail]
        cut_topic = re.sub(r"(?:'s|\b(?:a|an|the|in|of|to|for|with|and|or))$", "", cut_topic.strip(), flags=re.IGNORECASE).rstrip(" ,;:-")
        base_title = f"{cut_topic}{suffix}"

    summary = (
        f"Inside {series} ({year}), {topic_phrase} pushed {lead_name} past the edge in this dark lore breakdown. "
        f"See how the clash with {', '.join(character_metadata[k]['display_name'] for k in allowed_keys[:2])} changed everything."
    )
    playlist_id, prev_url = find_series_continuity(series, part_num)
    footer = build_description_footer(series, row.get("Category", ""), allowed_keys, character_metadata, playlist_id, prev_url)

    if len(allowed_keys) > 1 and second_name != lead_name:
        debate_comment = f"Team {lead_name} or did {second_name} deserve one more chance? Pick a side 👇"
    else:
        debate_comment = f"Would you survive what {lead_name} went through or fold on day one? 👇"

    return {
        "arc_theme": default_theme,
        "redacted_stamp": "TOO DARK FOR ANIME",
        "thumbnail_hook": f"{lead_name.upper()} VS ALL"[:30],
        "character_visuals": character_visuals,
        "lines": lines,
        "shots": shots,
        "youtube_title": base_title,
        "youtube_description": f"{summary}\n\n{footer}",
        "debate_comment": debate_comment[:140],
        "tags": [
            "the manhwa vault",
            "manhwa recap",
            "anime lore",
            "manhwa shorts",
            "anime shorts",
            "webtoon",
            series.lower(),
            topic.lower(),
            *[character_metadata[k]["display_name"].lower() for k in allowed_keys[:4]],
            f"manhwa {year}".strip(),
        ],
    }


def sanitize_and_validate_script(raw_script, row, allowed_keys, character_metadata, part_num, total_parts, next_part_context, default_theme):
    fallback = build_deterministic_fallback_script(
        row, allowed_keys, character_metadata, part_num, total_parts, next_part_context, default_theme
    )

    lines = [str(x).strip() for x in (raw_script.get("lines") or []) if str(x).strip()]
    if len(lines) < 7 or len(lines) > 11:
        lines = fallback["lines"]

    line0_lower = lines[0].lower()
    if any(line0_lower.startswith(bad) for bad in FORBIDDEN_OPENERS):
        lines[0] = fallback["lines"][0]

    if part_num < total_parts and next_part_context:
        nxt_topic = str(next_part_context.get("topic") or "").strip()
        if nxt_topic:
            nxt_words = [w.lower() for w in re.findall(r"[A-Za-z0-9']+", nxt_topic) if len(w) > 3]
            final_lower = lines[-1].lower()
            if nxt_words and not any(w in final_lower for w in nxt_words):
                lines[-1] = fallback["lines"][-1]
    elif part_num == total_parts:
        final_lower = lines[-1].lower()
        if "next" not in final_lower and "which" not in final_lower and "comment" not in final_lower and "below" not in final_lower:
            lines[-1] = fallback["lines"][-1]

    word_count = sum(len(re.findall(r"\S+", l)) for l in lines)
    if word_count < 65 or word_count > 125:
        lines = fallback["lines"]

    raw_theme = str(raw_script.get("arc_theme") or "").strip()
    arc_theme = raw_theme if raw_theme in ALLOWED_THEMES else default_theme

    raw_stamp = str(raw_script.get("redacted_stamp") or fallback["redacted_stamp"]).strip().upper()
    stamp_words = raw_stamp.split()[:4]
    redacted_stamp = (" ".join(stamp_words) if stamp_words else "TOO DARK FOR ANIME")[:24]

    raw_char_visuals = raw_script.get("character_visuals") if isinstance(raw_script.get("character_visuals"), dict) else {}
    character_visuals = {}
    for k in allowed_keys:
        vis = str(raw_char_visuals.get(k) or "").strip()
        if not vis:
            vis = fallback["character_visuals"].get(k, "")
        character_visuals[k] = vis[:160]

    raw_shots = raw_script.get("shots") or []
    allowed_set = set(allowed_keys)
    series_upper = (row["Series Name"] or "MANHWA VAULT").upper()
    default_issue_tag = f"{series_upper} • {row['Year'] or 'MANHWA VAULT'}".strip(" •")
    rehook_idx = len(lines) // 2

    validated_shots = []
    for idx in range(len(lines)):
        src = raw_shots[idx] if idx < len(raw_shots) and isinstance(raw_shots[idx], dict) else {}
        preset = str(src.get("preset") or "").strip()
        if preset not in ALLOWED_PRESETS:
            if idx == 0:
                preset = "comicSplash"
            elif idx == rehook_idx:
                preset = "characterClash" if len(allowed_keys) > 1 else "cosmicReveal"
            elif idx == len(lines) - 1:
                preset = "cliffhangerPanel"
            else:
                preset = "panelAction"

        if idx == 0 and preset not in {"comicSplash", "characterClash"}:
            preset = "comicSplash"

        char_key = str(src.get("character_key") or "").strip()
        if char_key not in allowed_set:
            char_key = allowed_keys[idx % len(allowed_keys)]

        sec_key = src.get("secondary_character_key")
        sec_key = str(sec_key).strip() if sec_key else None
        if sec_key not in allowed_set or sec_key == char_key:
            sec_key = None

        if preset == "characterClash":
            if not sec_key and len(allowed_keys) >= 2:
                candidates = [k for k in allowed_keys if k != char_key]
                sec_key = candidates[0] if candidates else None
            if not sec_key:
                preset = "panelAction"
        else:
            sec_key = None

        caption_box = str(src.get("caption_box") or "").strip().upper()
        if not caption_box:
            caption_box = fallback["shots"][idx % len(fallback["shots"])]["caption_box"]

        hud_tag = str(src.get("hud_tag") or caption_box).strip().upper()[:38]
        weather = str(src.get("weather") or "auto").strip()
        if weather not in ALLOWED_WEATHERS:
            weather = "auto"

        sfx_word = str(src.get("sfx_word") or "").strip().upper()
        headline = str(src.get("headline") or row["Topic"] or series_upper).strip().upper()[:36]
        visual_prompt = str(src.get("visual_prompt") or "").strip()
        if not visual_prompt:
            visual_prompt = fallback["shots"][idx % len(fallback["shots"])]["visual_prompt"]
        issue_tag = str(src.get("issue_tag") or default_issue_tag).strip().upper()[:48]

        validated_shots.append({
            "lineIndex": idx,
            "preset": preset,
            "character_key": char_key,
            "secondary_character_key": sec_key,
            "caption_box": caption_box[:40],
            "hud_tag": hud_tag,
            "weather": weather,
            "sfx_word": sfx_word[:14],
            "headline": headline,
            "visual_prompt": visual_prompt[:240],
            "issue_tag": issue_tag,
        })

    yt_title = str(raw_script.get("youtube_title") or fallback["youtube_title"]).strip()
    part_marker = f"(Part {part_num})"
    if not re.search(rf"\bpart\s*{part_num}\b", yt_title, flags=re.IGNORECASE):
        yt_title = f"{yt_title} {part_marker}"
    if "#shorts" not in yt_title.lower():
        yt_title = f"{yt_title} #shorts"
    if len(yt_title) >= 75:
        suffix = f" {part_marker} #shorts"
        stripped = re.sub(r"\([^)]*part\s*\d+[^)]*\)", "", yt_title, flags=re.IGNORECASE)
        stripped = re.sub(r"#shorts", "", stripped, flags=re.IGNORECASE).strip(" :-|")
        avail = 74 - len(suffix)
        cut = stripped[:avail].rsplit(" ", 1)[0] if " " in stripped[:avail] else stripped[:avail]
        cut = re.sub(r"(?:'s|\b(?:a|an|the|in|of|to|for|with|and|or))$", "", cut.strip(), flags=re.IGNORECASE).rstrip(" ,;:-")
        yt_title = f"{cut}{suffix}"

    yt_desc = str(raw_script.get("youtube_description") or "").strip()
    if not yt_desc:
        yt_desc = fallback["youtube_description"]
    elif "The Manhwa Vault is an independent fan-run commentary" not in yt_desc:
        playlist_id, prev_url = find_series_continuity(row["Series Name"], part_num)
        footer = build_description_footer(
            row["Series Name"],
            row.get("Category", ""),
            allowed_keys,
            character_metadata,
            playlist_id,
            prev_url,
        )
        yt_desc = f"{yt_desc}\n\n{footer}"

    debate_comment = str(raw_script.get("debate_comment") or fallback["debate_comment"]).strip()
    if len(debate_comment) < 12:
        debate_comment = fallback["debate_comment"]
    debate_comment = debate_comment[:160]

    raw_tags = raw_script.get("tags") if isinstance(raw_script.get("tags"), list) else []
    mandatory = [
        "the manhwa vault",
        "manhwa recap",
        "anime lore",
        row["Series Name"].lower().strip(),
        *[character_metadata[k]["display_name"].lower() for k in allowed_keys[:4]],
    ]
    seen_tags = set()
    final_tags = []
    for t in [*mandatory, *raw_tags, *fallback["tags"]]:
        clean = str(t or "").strip()
        low = clean.lower()
        if clean and low not in seen_tags:
            seen_tags.add(low)
            final_tags.append(clean[:30])
        if len(final_tags) >= 15:
            break
    while len(final_tags) < 10:
        extra = f"manhwa lore {len(final_tags)}"
        final_tags.append(extra)

    thumb_hook = str(raw_script.get("thumbnail_hook") or fallback["thumbnail_hook"]).strip().upper()
    thumb_words = thumb_hook.split()[:4]
    thumb_hook = " ".join(thumb_words) if thumb_words else fallback["thumbnail_hook"]

    return {
        "sr_no": row["Sr. No."],
        "series_name": row["Series Name"],
        "part": row["Part"],
        "part_number": part_num,
        "total_parts": total_parts,
        "topic": row["Topic"],
        "category": row["Category"],
        "year": row["Year"],
        "arc_theme": arc_theme,
        "redacted_stamp": redacted_stamp,
        "lead_character_key": allowed_keys[0],
        "allowed_character_keys": allowed_keys,
        "character_metadata": character_metadata,
        "character_visuals": character_visuals,
        "next_part_context": next_part_context,
        "thumbnail_hook": thumb_hook,
        "lines": lines,
        "shots": validated_shots,
        "youtube_title": yt_title,
        "youtube_description": yt_desc,
        "debate_comment": debate_comment,
        "tags": final_tags,
    }


def generate_script_with_gemini(row, allowed_keys, character_metadata, part_num, total_parts, next_part_context):
    default_theme = determine_arc_theme(row["Series Name"], row["Category"], row["Notes"])
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if not api_key:
        print("[orchestrate] GEMINI_API_KEY not set; using deterministic canon script generator.")
        fb = build_deterministic_fallback_script(
            row, allowed_keys, character_metadata, part_num, total_parts, next_part_context, default_theme
        )
        return sanitize_and_validate_script(
            fb, row, allowed_keys, character_metadata, part_num, total_parts, next_part_context, default_theme
        )

    from google import genai
    from google.genai import types

    models_env = os.environ.get("GEMINI_MODELS", "").strip()
    models = [m.strip() for m in models_env.split(",") if m.strip()] if models_env else list(DEFAULT_GEMINI_MODELS)
    prompt = build_gemini_prompt(
        row, allowed_keys, character_metadata, part_num, total_parts, next_part_context, default_theme
    )
    client = genai.Client(api_key=api_key)

    for model_name in models:
        print(f"[orchestrate] Requesting Gemini script with model={model_name}")
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.75,
                    ),
                )
                raw_text = (response.text or "").strip()
                if raw_text.startswith("```"):
                    raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL).strip()
                parsed = json.loads(raw_text)
                validated = sanitize_and_validate_script(
                    parsed,
                    row,
                    allowed_keys,
                    character_metadata,
                    part_num,
                    total_parts,
                    next_part_context,
                    default_theme,
                )
                print(f"[orchestrate] Gemini script validated cleanly ({len(validated['lines'])} lines, model={model_name}).")
                return validated
            except Exception as exc:
                err_str = str(exc)
                err_upper = err_str.upper()
                if "404" in err_upper or "NOT_FOUND" in err_upper:
                    print(f"[orchestrate] Model {model_name} returned 404/NOT_FOUND; switching to next model immediately.")
                    break

                is_transient = any(
                    tok in err_upper
                    for tok in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "TIMEOUT", "CONNECTION", "RESET")
                )
                if attempt < len(RETRY_DELAYS) and is_transient:
                    wait_sec = RETRY_DELAYS[attempt]
                    print(
                        f"[orchestrate] Transient Gemini error on {model_name} (attempt {attempt + 1}): {err_str}. "
                        f"Retrying in {wait_sec}s..."
                    )
                    time.sleep(wait_sec)
                    continue

                if attempt < len(RETRY_DELAYS):
                    wait_sec = RETRY_DELAYS[attempt]
                    print(
                        f"[orchestrate] Gemini parse/error on {model_name} (attempt {attempt + 1}): {err_str}. "
                        f"Retrying in {wait_sec}s..."
                    )
                    time.sleep(wait_sec)
                    continue

                print(f"[orchestrate] Exhausted retries for model {model_name}: {err_str}")

    print("[orchestrate] All Gemini models failed; falling back to deterministic canon script generator.")
    fb = build_deterministic_fallback_script(
        row, allowed_keys, character_metadata, part_num, total_parts, next_part_context, default_theme
    )
    return sanitize_and_validate_script(
        fb, row, allowed_keys, character_metadata, part_num, total_parts, next_part_context, default_theme
    )


def build_youtube_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip()

    if not (client_id and client_secret and refresh_token):
        raise RuntimeError(
            "Missing YouTube OAuth secrets: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, or GOOGLE_REFRESH_TOKEN"
        )

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://" + "oauth2" + "." + "googleapis" + "." + "com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def verify_youtube_channel_lock(youtube):
    expected_name = os.environ.get("EXPECTED_CHANNEL_NAME", "The Manhwa Vault").strip() or "The Manhwa Vault"
    resp = youtube.channels().list(part="snippet", mine=True).execute()
    items = resp.get("items") or []
    if not items:
        raise RuntimeError(
            f"[Channel Safety Lock] No YouTube channel found on active OAuth credentials. "
            f"Expected {expected_name!r}. Re-run scripts/get_youtube_token.py and select the Brand Account."
        )
    channel_id = items[0].get("id", "")
    channel_title = str(items[0].get("snippet", {}).get("title") or "").strip()
    if channel_title.lower() != expected_name.lower():
        raise RuntimeError(
            f"[Channel Safety Lock] Authenticated channel {channel_title!r} (ID: {channel_id}) "
            f"does NOT match EXPECTED_CHANNEL_NAME={expected_name!r}. Aborting upload."
        )
    print(f"[orchestrate] Channel Safety Lock verified: {channel_title} ({channel_id})")
    return channel_id, channel_title


def upload_video_and_thumbnail(youtube, script_data, video_path, thumb_path, privacy_status):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    category_id = os.environ.get("YOUTUBE_CATEGORY_ID", "24").strip() or "24"
    body = {
        "snippet": {
            "title": script_data["youtube_title"],
            "description": script_data["youtube_description"],
            "tags": script_data["tags"],
            "categoryId": category_id,
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"[orchestrate] YouTube upload progress: {int(status.progress() * 100)}%")

    video_id = response["id"]
    video_url = f"https://www.youtube.com/shorts/{video_id}"
    print(f"[orchestrate] Uploaded Short ({privacy_status}): {video_url}")

    if thumb_path.exists():
        try:
            thumb_media = MediaFileUpload(str(thumb_path), mimetype="image/jpeg")
            youtube.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
            print(f"[orchestrate] Uploaded custom thumbnail for {video_id}")
        except HttpError as exc:
            print(f"[orchestrate] Warning: failed to set custom thumbnail (channel verification may be required): {exc}")

    return video_id, video_url


def post_debate_comment(youtube, video_id, comment_text):
    text = str(comment_text or "").strip()
    if not text:
        return None
    try:
        time.sleep(3)
        resp = (
            youtube.commentThreads()
            .insert(
                part="snippet",
                body={
                    "snippet": {
                        "videoId": video_id,
                        "topLevelComment": {
                            "snippet": {
                                "textOriginal": text,
                            }
                        },
                    }
                },
            )
            .execute()
        )
        comment_id = resp.get("id")
        print(f"[orchestrate] Posted Auto Debate Comment ({comment_id}): {text}")
        return comment_id
    except Exception as exc:
        print(
            f"[orchestrate] Warning: could not post auto debate comment "
            f"(re-run scripts/get_youtube_token.py with youtube.force-ssl scope): {exc}"
        )
        return None


def find_or_create_playlist_and_insert(youtube, series_name, video_id, privacy_status):
    playlist_title = f"{series_name} — Complete Lore Explained"
    try:
        playlist_id = None
        page_token = None
        while True:
            resp = (
                youtube.playlists()
                .list(part="snippet,status", mine=True, maxResults=50, pageToken=page_token)
                .execute()
            )
            for item in resp.get("items") or []:
                title = str(item.get("snippet", {}).get("title") or "").strip()
                if title.lower() == playlist_title.lower():
                    playlist_id = item["id"]
                    break
            if playlist_id or not resp.get("nextPageToken"):
                break
            page_token = resp.get("nextPageToken")

        if not playlist_id:
            pl_privacy = "unlisted" if privacy_status == "unlisted" else "public"
            created = (
                youtube.playlists()
                .insert(
                    part="snippet,status",
                    body={
                        "snippet": {
                            "title": playlist_title,
                            "description": (
                                f"Complete part-by-part Manhwa & Anime lore breakdown of {series_name} "
                                "by The Manhwa Vault (@ManhwaVaultDaily)."
                            ),
                            "defaultLanguage": "en",
                        },
                        "status": {"privacyStatus": pl_privacy},
                    },
                )
                .execute()
            )
            playlist_id = created["id"]
            print(f"[orchestrate] Created playlist '{playlist_title}' ({playlist_id})")
        else:
            print(f"[orchestrate] Found existing playlist '{playlist_title}' ({playlist_id})")

        youtube.playlistItems().insert(
            part="snippet",
            body={
                "snippet": {
                    "playlistId": playlist_id,
                    "resourceId": {"kind": "youtube#video", "videoId": video_id},
                }
            },
        ).execute()
        print(f"[orchestrate] Added {video_id} into playlist {playlist_id}")
        return playlist_id
    except Exception as exc:
        print(
            f"[orchestrate] Warning: could not add video to playlist '{playlist_title}' "
            f"(OAuth token may only have youtube.upload scope): {exc}"
        )
        return None


def run_subprocess(cmd, desc):
    print(f"[orchestrate] Running {desc}: {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, cwd=str(ROOT_DIR))
    if proc.returncode != 0:
        raise RuntimeError(f"{desc} failed with exit code {proc.returncode}")


def get_offline_sample_episode():
    row = {
        "Sr. No.": "1",
        "Series Name": "Global Freeze: I Created an Apocalypse Shelter",
        "Part": "Part 1 of 12",
        "Topic": "How Betrayal in a -70°C Ice Age Awakened Zhang Yi's Spatial Power",
        "Category": "Global Freeze Saga",
        "Year": "2023",
        "Status": "Pending",
        "Notes": (
            "Supernova triggers December 2050 ice age; kind-hearted Zhang Yi is betrayed and killed "
            "by neighbors he helped, then reborn one month early with a pocket dimension."
        ),
        "Primary Characters": "Zhang Yi, Greedy Neighbors",
        "YouTube_ID": "",
        "YouTube_URL": "",
        "Published_At": "",
        "_sheet_row": 2,
    }
    next_part_context = {
        "part": "Part 2 of 12",
        "topic": "How Zhang Yi Emptied a 10-Billion-Yuan Warehouse in One Night",
        "notes": "Using his Walmart warehouse supervisor access and spatial storage where time stops, Zhang Yi secretly drains billions in food, medicine, and fuel before the freeze hits.",
    }
    return row, next_part_context


def main():
    parser = argparse.ArgumentParser(description="The Manhwa Vault Cloud Shorts Orchestrator")
    parser.add_argument("--sr-no", default=os.environ.get("SR_NO", ""), help="Override exact Sr. No. row")
    parser.add_argument("--dry-run", action="store_true", help="Build video and thumbnail without uploading")
    parser.add_argument("--synthetic", action="store_true", help="Use offline synthetic TTS audio")
    parser.add_argument("--allow-placeholder", action="store_true", help="Allow Layer 3 offline test cards")
    parser.add_argument(
        "--reset-sheet",
        action="store_true",
        help="Reset all Google Sheet rows to Pending and clear published.json before running",
    )
    parser.add_argument(
        "--reset-only",
        action="store_true",
        help="Only reset Google Sheet rows & published.json, then exit without generating video",
    )
    parser.add_argument(
        "--offline-smoke",
        action="store_true",
        help="Run full offline smoke test for Sr. No. 1 (Global Freeze — Part 1 of 12)",
    )
    args = parser.parse_args()

    dry_run = bool(args.dry_run or args.offline_smoke or is_truthy(os.environ.get("DRY_RUN", "false")))
    reset_sheet = bool(args.reset_sheet or args.reset_only or is_truthy(os.environ.get("RESET_SHEET", "false")))
    synthetic_voice = bool(args.synthetic or args.offline_smoke or is_truthy(os.environ.get("SYNTHETIC_VOICE", "false")))
    allow_placeholder = bool(args.allow_placeholder or args.offline_smoke)
    sr_no = str(args.sr_no or "").strip()

    privacy_status = os.environ.get("PRIVACY_STATUS", "public").strip().lower() or "public"
    if privacy_status not in {"public", "unlisted", "private"}:
        raise ValueError(f"Invalid PRIVACY_STATUS={privacy_status!r}. Must be public, unlisted, or private.")

    max_per_day = int(os.environ.get("MAX_SHORTS_PER_DAY", "2"))

    if not dry_run and not sr_no and not reset_sheet:
        records = load_published_records()
        today_count, today_est = count_uploads_today_est(records)
        if today_count >= max_per_day:
            print(
                f"[orchestrate] US Eastern daily cap reached for {today_est}: "
                f"{today_count}/{max_per_day} uploaded. Exiting cleanly."
            )
            return

    if args.offline_smoke:
        print("[orchestrate] Running offline smoke test for Sr. No. 1 (Global Freeze — Part 1 of 12)")
        row, next_part_context = get_offline_sample_episode()
        sheets_service = None
        sheet_id = ""
        sheet_tab = "Shorts Topics"
    else:
        sheet_id = os.environ.get("SHORTS_SHEET_ID", "").strip()
        sheet_tab = os.environ.get("SHORTS_SHEET_TAB", "Shorts Topics").strip() or "Shorts Topics"
        if not sheet_id:
            raise RuntimeError("Missing SHORTS_SHEET_ID environment variable")

        sheets_service = build_sheets_service()
        if reset_sheet:
            perf_tab = os.environ.get("PERFORMANCE_SHEET_TAB", "Performance").strip() or "Performance"
            reset_sheet_progress(sheets_service, sheet_id, sheet_tab, performance_tab=perf_tab)
            if args.reset_only:
                print("[orchestrate] --reset-only complete; exiting cleanly.")
                return

        rows = fetch_sheet_rows(sheets_service, sheet_id, sheet_tab)
        row, next_part_context = select_episode_row(rows, target_sr_no=sr_no)
        if not row:
            print("[orchestrate] No pending rows found in Google Sheet. Exiting cleanly.")
            return

    print(
        f"[orchestrate] Selected Sr. No. {row['Sr. No.']}: "
        f"{row['Series Name']} ({row['Part']}) — {row['Topic']}"
    )

    registry = load_character_registry()
    allowed_keys, character_metadata = resolve_primary_characters(
        row.get("Primary Characters", ""),
        registry,
        fallback_text=f"{row.get('Series Name', '')} {row.get('Topic', '')} {row.get('Notes', '')}",
    )
    print(f"[orchestrate] Strict Character Lock: {allowed_keys}")

    part_num, total_parts = parse_part_info(row.get("Part", "Part 1 of 1"))
    script_data = generate_script_with_gemini(
        row=row,
        allowed_keys=allowed_keys,
        character_metadata=character_metadata,
        part_num=part_num,
        total_parts=total_parts,
        next_part_context=next_part_context,
    )

    SCRIPT_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCRIPT_OUT_PATH.write_text(json.dumps(script_data, indent=2), encoding="utf-8")
    print(f"[orchestrate] Wrote validated script -> {SCRIPT_OUT_PATH}")

    # 1. Voiceover + Broadcast Audio Mastering
    voice_cmd = [
        sys.executable,
        str(ROOT_DIR / "voice.py"),
        "--script",
        str(SCRIPT_OUT_PATH),
        "--out-audio",
        str(AUDIO_OUT_PATH),
        "--out-lines",
        str(LINES_OUT_PATH),
    ]
    if synthetic_voice:
        voice_cmd.append("--synthetic")
    run_subprocess(voice_cmd, "voice synthesis & mastering")

    # 2. Render video & thumbnail (Full-Screen Anime Motion Compositor default; night_file optional)
    env_flag = os.environ.copy()
    env_flag["DRY_RUN"] = "true" if dry_run else "false"
    render_engine = (os.environ.get("RENDER_ENGINE", "compositor") or "compositor").strip().lower()

    if render_engine == "night_file":
        sync_cmd = [
            sys.executable,
            str(ROOT_DIR / "scripts" / "sync_night_file.py"),
        ]
        run_subprocess(sync_cmd, "sync night_file_stage data")

        capture_cmd = [
            "node",
            str(ROOT_DIR / "night_file_stage" / "tools" / "capture.mjs"),
            "video",
            "../output/short.mp4",
            "--audio",
            "../audio/mix.m4a",
            "--thumb",
            "../output/thumbnail.jpg",
        ]
        print(f"[orchestrate] Running night_file renderer: {' '.join(capture_cmd)}", flush=True)
        proc_render = subprocess.run(capture_cmd, cwd=str(ROOT_DIR), env=env_flag)
        if proc_render.returncode != 0:
            raise RuntimeError(f"night_file_stage capture.mjs failed with exit code {proc_render.returncode}")
    else:
        shots_cmd = [
            sys.executable,
            str(ROOT_DIR / "scripts" / "generate_anime_shots.py"),
            "--script",
            str(SCRIPT_OUT_PATH),
            "--manifest",
            str(MANIFEST_OUT_PATH),
        ]
        if allow_placeholder:
            shots_cmd.append("--allow-fallback")
        if args.offline_smoke:
            shots_cmd.append("--offline")
        run_subprocess(shots_cmd, "generate per-shot anime illustrations")

        # Full-Screen 9:16 Anime Motion Canvas & FFmpeg Video Rendering
        render_cmd = [
            "node",
            str(ROOT_DIR / "render.mjs"),
            "--script",
            str(SCRIPT_OUT_PATH),
            "--lines",
            str(LINES_OUT_PATH),
            "--audio",
            str(AUDIO_OUT_PATH),
            "--manifest",
            str(MANIFEST_OUT_PATH),
            "--out-video",
            str(VIDEO_OUT_PATH),
            "--out-thumb",
            str(THUMB_OUT_PATH),
        ]
        if allow_placeholder:
            render_cmd.append("--allow-placeholder")

        print(f"[orchestrate] Running video renderer: {' '.join(render_cmd)}")
        proc_render = subprocess.run(render_cmd, cwd=str(ROOT_DIR), env=env_flag)
        if proc_render.returncode != 0:
            raise RuntimeError(f"render.mjs failed with exit code {proc_render.returncode}")

    if not VIDEO_OUT_PATH.exists() or VIDEO_OUT_PATH.stat().st_size == 0:
        raise RuntimeError("Render completed without producing valid output/short.mp4")
    if not THUMB_OUT_PATH.exists() or THUMB_OUT_PATH.stat().st_size == 0:
        raise RuntimeError("Render completed without producing valid output/thumbnail.jpg")

    if dry_run:
        print(
            "[orchestrate] DRY_RUN=true: skipping YouTube upload, Google Sheet update, and published.json update."
        )
        return

    # 4. Verify Channel Safety Lock, Upload to YouTube & Update Auto-Playlist / Comment / Sheet / published.json
    youtube = build_youtube_service()
    verify_youtube_channel_lock(youtube)
    video_id, video_url = upload_video_and_thumbnail(
        youtube=youtube,
        script_data=script_data,
        video_path=VIDEO_OUT_PATH,
        thumb_path=THUMB_OUT_PATH,
        privacy_status=privacy_status,
    )

    if privacy_status == "private":
        print(
            f"[orchestrate] PRIVACY_STATUS=private: uploaded {video_url} for inspection. "
            "Sheet status and published.json left unchanged."
        )
        return

    playlist_id = find_or_create_playlist_and_insert(
        youtube=youtube,
        series_name=row["Series Name"],
        video_id=video_id,
        privacy_status=privacy_status,
    )

    post_debate_comment(
        youtube=youtube,
        video_id=video_id,
        comment_text=script_data.get("debate_comment", ""),
    )

    now_est = datetime.now(EST_TZ)
    now_ist = datetime.now(IST_TZ)
    est_sheet_timestamp = now_est.strftime("%Y-%m-%d %H:%M:%S %Z")

    update_sheet_published(
        sheets_service=sheets_service,
        sheet_id=sheet_id,
        tab_name=sheet_tab,
        row_number=row["_sheet_row"],
        video_id=video_id,
        video_url=video_url,
        published_at_est=est_sheet_timestamp,
    )
    print(f"[orchestrate] Updated Google Sheet row {row['_sheet_row']} -> Published ({est_sheet_timestamp})")

    save_published_record({
        "sr_no": row["Sr. No."],
        "series_name": row["Series Name"],
        "part": row["Part"],
        "topic": row["Topic"],
        "youtube_id": video_id,
        "youtube_url": video_url,
        "privacy_status": privacy_status,
        "playlist_id": playlist_id,
        "published_at_est": now_est.isoformat(),
        "published_at_ist": now_ist.isoformat(),
    })
    print(f"[orchestrate] Recorded episode in {PUBLISHED_PATH}")


if __name__ == "__main__":
    main()
