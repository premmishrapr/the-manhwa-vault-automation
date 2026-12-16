"""Automated 16:9 Long-Form Complete Saga / Chapter Movie Orchestrator for The Manhwa Vault."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from orchestrate import (
    ALLOWED_PRESETS,
    ALLOWED_THEMES,
    DEFAULT_GEMINI_MODELS,
    DESCRIPTION_DISCLAIMER,
    EST_TZ,
    IST_TZ,
    RETRY_DELAYS,
    ROOT_DIR,
    build_dynamic_hashtags,
    build_youtube_service,
    is_truthy,
    load_character_registry,
    post_debate_comment,
    resolve_primary_characters,
    verify_youtube_channel_lock,
)

CATALOG_PATH = ROOT_DIR / "assets" / "long_sagas_catalog.json"
PUBLISHED_LONG_PATH = ROOT_DIR / "published_long.json"
LONG_SCRIPT_PATH = ROOT_DIR / "data" / "long_script.json"
LONG_LINES_PATH = ROOT_DIR / "data" / "long_lines.json"
LONG_MANIFEST_PATH = ROOT_DIR / "data" / "long_assets_manifest.json"
LONG_SHOTS_DIR = ROOT_DIR / "cache" / "long_shots"
LONG_AUDIO_PATH = ROOT_DIR / "audio" / "long_mix.m4a"
LONG_VIDEO_PATH = ROOT_DIR / "output" / "long_saga.mp4"
LONG_THUMB_PATH = ROOT_DIR / "output" / "long_thumbnail.jpg"
LONG_COMPOSITOR_PATH = ROOT_DIR / "long_compositor.html"


def load_sagas_catalog():
    if not CATALOG_PATH.exists():
        raise FileNotFoundError(f"Missing long sagas catalog: {CATALOG_PATH}")
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


def load_published_long():
    if not PUBLISHED_LONG_PATH.exists():
        return []
    raw = PUBLISHED_LONG_PATH.read_text(encoding="utf-8").strip()
    return json.loads(raw) if raw else []


def save_published_long(record):
    records = load_published_long()
    records.append(record)
    PUBLISHED_LONG_PATH.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")


def select_saga(catalog, requested_saga_id="", allow_repeat=False):
    sagas = catalog.get("sagas") or []
    if not sagas:
        raise ValueError("No sagas found in assets/long_sagas_catalog.json")

    req = str(requested_saga_id or "").strip()
    if req:
        for s in sagas:
            if s.get("saga_id") == req:
                return s
        raise ValueError(f"Requested SAGA_ID={req!r} not found in {CATALOG_PATH.name}")

    published_ids = {str(r.get("saga_id") or "") for r in load_published_long()}
    for s in sagas:
        if s.get("saga_id") not in published_ids:
            return s
    if allow_repeat:
        return sagas[0]
    return None


def format_timestamp(seconds):
    sec = max(0, int(round(float(seconds))))
    mins, rem = divmod(sec, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{rem:02d}"
    return f"{mins:02d}:{rem:02d}"


def build_long_gemini_prompt(saga, allowed_keys, character_metadata):
    char_list_desc = "\n".join(
        f'- "{k}": {character_metadata[k]["display_name"]} (Visual: {character_metadata[k].get("visual_anchor") or "distinctive dark anime/manhwa character"})'
        for k in allowed_keys
    )
    chapters_block = "\n".join(
        f"- {ch['chapter_title']}: {ch['beats']}"
        for ch in (saga.get("chapters") or [])
    )
    num_chapters = max(1, len(saga.get("chapters") or []))
    target_shots = num_chapters * 4  # 16 to 20 detailed narrative paragraphs (~1,050-1,400 words = 8-10 min)

    return f"""You are the lead documentary writer and anime director for "The Manhwa Vault" (@ManhwaVaultDaily).
Write a gripping, high-retention 16:9 LONG-FORM Manhwa Explained script (target 8 to 10 minutes spoken, ~1,100 to 1,400 words total) covering an entire story arc cleanly.

Saga Details:
- Series Name: {saga['series_name']}
- Chapter Range: {saga['chapter_range']}
- Arc Title: {saga['arc_label']}
- Opening Hook Angle: {saga['youtube_hook_angle']}
- Year: {saga.get('year', '2023')}

Chapters Covered (MUST cover every single chapter in chronological order):
{chapters_block}

STRICT CANON CHARACTER LOCK:
You may ONLY select `character_key` and optional `secondary_character_key` from these canonical keys:
{char_list_desc}

LONG-FORM DOCUMENTARY STRUCTURE (MANDATORY):
1. Output EXACTLY {target_shots} narration paragraphs in `lines` (4 paragraphs per chapter, 55 to 75 words per paragraph = ~1,100–1,400 words total).
2. **Cold Open (Line 0):** Start immediately inside the crisis/betrayal within the first 5 words—zero "Welcome back to the channel" intros! Set up the impossible stakes of {saga['chapter_range']}.
3. **Chapter Transitions:** Every 4th line (lineIndex 0, 4, 8, ...) starts a new chapter from the Chapters Covered list above; set `chapter_title` on that shot ONLY (leave `chapter_title` as "" on intermediate shots of the same chapter), and set `active_chapter_label` on every shot (e.g., "CH 2 • THE 10B HEIST").
4. **Storytelling Quality:** Write like a dark anime documentary narrator—vivid cause-and-effect, concrete dialogue reactions, exact numbers, ruthless mind games, and zero repetitive filler.
5. `shots`: exact 1-to-1 array matching `lines` (length {target_shots}). Each shot has:
   - `lineIndex`: integer
   - `chapter_title`: string (non-empty ONLY at chapter start, e.g. "CHAPTER 1 • THE -70°C BETRAYAL", else "")
   - `active_chapter_label`: concise label for HUD
   - `preset`: one of ["comicSplash", "panelAction", "characterClash", "originFlashback", "cosmicReveal", "cliffhangerPanel"]
   - `character_key`: MUST be from the allowed list
   - `secondary_character_key`: optional second key (only for `characterClash`)
   - `sfx_word`: optional manga SFX on major impact moments ("FREEZE!", "CRACK!", "BOOM!", "SLASH!") or ""
   - `visual_prompt`: rich 14–22 word 16:9 widescreen anime scene description (camera angle, character pose, environment, lighting, ZERO text)
6. `character_visuals`: visual appearance anchor map for every allowed character key.
7. `redacted_stamp`: 2–4 uppercase words for thumbnail badge (e.g., "FULL ARC • CH 1-28").
8. `thumbnail_hook`: 3–4 giant bold uppercase words for the 16:9 YouTube thumbnail (e.g., "HE FROZE THEM ALL").
9. `youtube_title`: High-CTR curiosity long-form title UNDER 78 chars (NO `#shorts` tag!). Include `{saga['chapter_range']}` or `Full Story Explained`.
10. `youtube_description`: 2-sentence compelling story summary (YouTube Chapters & disclaimer will be appended automatically).
11. `debate_comment`: One polarizing fan debate question under 130 chars ending with 👇.
12. `tags`: 12–15 US Manhwa/Anime search tags (e.g., "global freeze manhwa explained", "global freeze full story", "manhwa recap").

Return ONLY valid JSON:
{{
  "arc_theme": "{saga.get('arc_theme', 'cosmic_infinity')}",
  "redacted_stamp": "FULL SAGA • {saga['chapter_range'].upper()}",
  "thumbnail_hook": "...",
  "character_visuals": {{"{allowed_keys[0]}": "..."}},
  "lines": ["..."],
  "shots": [
    {{
      "lineIndex": 0,
      "chapter_title": "...",
      "active_chapter_label": "...",
      "preset": "comicSplash",
      "character_key": "{allowed_keys[0]}",
      "secondary_character_key": null,
      "sfx_word": "FREEZE!",
      "visual_prompt": "widescreen cinematic dark anime shot of ..."
    }}
  ],
  "youtube_title": "...",
  "youtube_description": "...",
  "debate_comment": "...",
  "tags": ["..."]
}}"""


def build_long_fallback_script(saga, allowed_keys, character_metadata, compact=False):
    chapters = saga.get("chapters") or []
    series = saga["series_name"]
    ch_range = saga["chapter_range"]
    lead_key = allowed_keys[0]
    lead_name = character_metadata[lead_key]["display_name"]
    second_key = allowed_keys[1] if len(allowed_keys) > 1 else lead_key
    second_name = character_metadata[second_key]["display_name"]

    lines = []
    shots = []
    presets = ["comicSplash", "originFlashback", "panelAction", "characterClash", "cosmicReveal"]

    for c_idx, ch in enumerate(chapters):
        chap_title = ch["chapter_title"]
        short_label = chap_title.replace("CHAPTER ", "CH ")
        beats = ch["beats"]
        if compact:
            paras = [
                f"{lead_name} faced total ruin as {beats}",
                f"Every move inside {short_label.lower()} pushed {second_name} closer to a fatal mistake while {lead_name} stayed three steps ahead.",
            ]
        else:
            paras = [
                f"{lead_name} stepped into a ruthless turning point during {short_label.lower()}: {beats}",
                f"In {series}, survival is never decided by luck—it belongs strictly to whoever controls supplies, steel walls, and patience when temperatures plunge past minus seventy.",
                f"While {second_name} underestimated how coldly {lead_name} calculated every risk, the balance inside the shelter shifted beyond repair.",
                f"By the end of {short_label.lower()}, everyone realized the old social rules were dead—and crossing {lead_name} carried a lethal price.",
            ]

        for p_idx, text in enumerate(paras):
            shot_idx = len(lines)
            lines.append(text)
            preset = presets[(c_idx + p_idx) % len(presets)]
            char_k = allowed_keys[(c_idx + p_idx) % len(allowed_keys)]
            sec_k = None
            if preset == "characterClash" and len(allowed_keys) > 1:
                candidates = [k for k in allowed_keys if k != char_k]
                sec_k = candidates[0] if candidates else None
            if preset == "characterClash" and not sec_k:
                preset = "panelAction"

            shots.append({
                "lineIndex": shot_idx,
                "chapter_title": chap_title if p_idx == 0 else "",
                "active_chapter_label": short_label[:46],
                "preset": preset,
                "character_key": char_k,
                "secondary_character_key": sec_k,
                "sfx_word": "FREEZE!" if (c_idx == 0 and p_idx == 0) else ("BOOM!" if preset == "characterClash" else ""),
                "visual_prompt": (
                    f"widescreen dark manhwa anime scene of {character_metadata[char_k]['display_name']}, "
                    f"{short_label.lower()}, dramatic lighting, sharp contrast"
                ),
            })

    if shots:
        shots[-1]["preset"] = "cliffhangerPanel"

    character_visuals = {
        k: character_metadata[k].get("visual_anchor")
        or f"distinctive dark korean manhwa anime character {character_metadata[k]['display_name']}"
        for k in allowed_keys
    }

    title = f"{series.split(':')[0]} ({ch_range}) — Full Dark Saga Explained"
    if len(title) > 84:
        title = f"{series.split(':')[0]} {ch_range} — Full Story Explained"[:84]

    return {
        "saga_id": saga["saga_id"],
        "series_name": series,
        "chapter_range": ch_range,
        "arc_label": saga["arc_label"],
        "year": saga.get("year", "2023"),
        "arc_theme": saga.get("arc_theme", "cosmic_infinity"),
        "redacted_stamp": f"FULL SAGA • {ch_range.upper()}"[:28],
        "thumbnail_hook": "HE FROZE THEM ALL",
        "lead_character_key": lead_key,
        "allowed_character_keys": allowed_keys,
        "character_metadata": character_metadata,
        "character_visuals": character_visuals,
        "lines": lines,
        "shots": shots,
        "youtube_title": title,
        "youtube_description": (
            f"Watch the complete breakdown of {series} ({ch_range}): {saga['youtube_hook_angle']}"
        ),
        "debate_comment": f"Was {lead_name} completely justified in {ch_range}, or too ruthless? Drop your verdict 👇",
        "tags": [
            "the manhwa vault",
            "manhwa recap",
            "manhwa explained",
            "full manhwa story",
            series.lower(),
            ch_range.lower(),
            *[character_metadata[k]["display_name"].lower() for k in allowed_keys[:4]],
            "apocalypse manhwa",
            "anime lore",
        ],
    }


def sanitize_long_script(raw, saga, allowed_keys, character_metadata):
    fb = build_long_fallback_script(saga, allowed_keys, character_metadata, compact=False)
    lines = [str(x).strip() for x in (raw.get("lines") or []) if str(x).strip()]
    if len(lines) < 6:
        lines = fb["lines"]

    arc_theme = str(raw.get("arc_theme") or "").strip()
    if arc_theme not in ALLOWED_THEMES:
        arc_theme = fb["arc_theme"]

    raw_shots = raw.get("shots") or []
    allowed_set = set(allowed_keys)
    validated_shots = []
    for idx in range(len(lines)):
        src = raw_shots[idx] if idx < len(raw_shots) and isinstance(raw_shots[idx], dict) else {}
        fb_shot = fb["shots"][idx % len(fb["shots"])]
        preset = str(src.get("preset") or "").strip()
        if preset not in ALLOWED_PRESETS:
            preset = fb_shot["preset"]
        char_k = str(src.get("character_key") or "").strip()
        if char_k not in allowed_set:
            char_k = allowed_keys[idx % len(allowed_keys)]
        sec_k = str(src.get("secondary_character_key") or "").strip() or None
        if sec_k not in allowed_set or sec_k == char_k:
            sec_k = None
        if preset == "characterClash":
            if not sec_k and len(allowed_keys) >= 2:
                sec_k = next((k for k in allowed_keys if k != char_k), None)
            if not sec_k:
                preset = "panelAction"
        else:
            sec_k = None

        validated_shots.append({
            "lineIndex": idx,
            "chapter_title": str(src.get("chapter_title") or (fb["shots"][idx]["chapter_title"] if idx < len(fb["shots"]) else "")).strip().upper()[:56],
            "active_chapter_label": str(src.get("active_chapter_label") or fb_shot["active_chapter_label"]).strip().upper()[:40],
            "preset": preset,
            "character_key": char_k,
            "secondary_character_key": sec_k,
            "sfx_word": str(src.get("sfx_word") or "").strip().upper()[:14],
            "visual_prompt": str(src.get("visual_prompt") or fb_shot["visual_prompt"]).strip()[:220],
        })

    raw_vis = raw.get("character_visuals") if isinstance(raw.get("character_visuals"), dict) else {}
    character_visuals = {
        k: str(raw_vis.get(k) or fb["character_visuals"].get(k, "")).strip()[:160]
        for k in allowed_keys
    }

    yt_title = re.sub(r"#shorts\b", "", str(raw.get("youtube_title") or fb["youtube_title"]), flags=re.IGNORECASE).strip()
    if len(yt_title) > 90:
        yt_title = yt_title[:87].rsplit(" ", 1)[0].rstrip(" ,;:-")

    raw_tags = raw.get("tags") if isinstance(raw.get("tags"), list) else []
    seen = set()
    final_tags = []
    for t in [*raw_tags, *fb["tags"]]:
        c = str(t or "").strip()
        if c and c.lower() not in seen:
            seen.add(c.lower())
            final_tags.append(c[:30])
        if len(final_tags) >= 15:
            break

    return {
        "saga_id": saga["saga_id"],
        "series_name": saga["series_name"],
        "chapter_range": saga["chapter_range"],
        "arc_label": saga["arc_label"],
        "year": saga.get("year", "2023"),
        "arc_theme": arc_theme,
        "redacted_stamp": str(raw.get("redacted_stamp") or fb["redacted_stamp"]).strip().upper()[:30],
        "thumbnail_hook": str(raw.get("thumbnail_hook") or fb["thumbnail_hook"]).strip().upper()[:34],
        "lead_character_key": allowed_keys[0],
        "allowed_character_keys": allowed_keys,
        "character_metadata": character_metadata,
        "character_visuals": character_visuals,
        "lines": lines,
        "shots": validated_shots,
        "youtube_title": yt_title,
        "youtube_description": str(raw.get("youtube_description") or fb["youtube_description"]).strip(),
        "debate_comment": str(raw.get("debate_comment") or fb["debate_comment"]).strip()[:160],
        "tags": final_tags,
    }


def generate_long_script(saga, allowed_keys, character_metadata, compact_offline=False):
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key or compact_offline:
        print("[long_saga] Using deterministic chapter compilation script builder.")
        return build_long_fallback_script(saga, allowed_keys, character_metadata, compact=compact_offline)

    from google import genai
    from google.genai import types

    models_env = os.environ.get("GEMINI_MODELS", "").strip()
    models = [m.strip() for m in models_env.split(",") if m.strip()] if models_env else list(DEFAULT_GEMINI_MODELS)
    prompt = build_long_gemini_prompt(saga, allowed_keys, character_metadata)
    client = genai.Client(api_key=api_key)

    for model_name in models:
        print(f"[long_saga] Requesting Gemini long-form script with model={model_name}")
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.72,
                    ),
                )
                raw_text = (resp.text or "").strip()
                if raw_text.startswith("```"):
                    raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL).strip()
                parsed = json.loads(raw_text)
                validated = sanitize_long_script(parsed, saga, allowed_keys, character_metadata)
                print(f"[long_saga] Gemini long script validated ({len(validated['lines'])} scenes, model={model_name}).")
                return validated
            except Exception as exc:
                err_upper = str(exc).upper()
                if "404" in err_upper or "NOT_FOUND" in err_upper:
                    break
                if attempt < len(RETRY_DELAYS):
                    time.sleep(RETRY_DELAYS[attempt])
                    continue
    print("[long_saga] Gemini models exhausted; using deterministic chapter script.")
    return build_long_fallback_script(saga, allowed_keys, character_metadata, compact=False)


def build_chapters_and_description(script_data, lines_data):
    timed_lines = lines_data.get("lines") or []
    shots = script_data.get("shots") or []
    chapters_lines = []
    for idx, shot in enumerate(shots):
        chap_title = str(shot.get("chapter_title") or "").strip()
        if not chap_title:
            continue
        start_sec = 0.0 if idx == 0 else float(timed_lines[idx]["start"]) if idx < len(timed_lines) else 0.0
        chapters_lines.append(f"{format_timestamp(start_sec)} {chap_title.title()}")

    base_desc = script_data["youtube_description"].strip()
    hashtags = build_dynamic_hashtags(
        script_data["series_name"],
        "Manhwa Explained",
        script_data["allowed_character_keys"],
        script_data["character_metadata"],
    ).replace("#shorts", "#manhwaexplained")

    blocks = [base_desc]
    if chapters_lines:
        blocks.append("CHAPTERS:\n" + "\n".join(chapters_lines))
    blocks.append(DESCRIPTION_DISCLAIMER)
    blocks.append(hashtags)
    return "\n\n".join(blocks), chapters_lines


def upload_long_video(youtube, script_data, video_path, thumb_path, privacy_status):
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
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"[long_saga] YouTube upload progress: {int(status.progress() * 100)}%")

    video_id = resp["id"]
    video_url = f"https://www.youtube.com/watch?v={video_id}"
    print(f"[long_saga] Uploaded 16:9 Long Video ({privacy_status}): {video_url}")

    if thumb_path.exists():
        try:
            thumb_media = MediaFileUpload(str(thumb_path), mimetype="image/jpeg")
            youtube.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
            print(f"[long_saga] Uploaded 1280x720 custom thumbnail for {video_id}")
        except HttpError as exc:
            print(f"[long_saga] Warning: custom thumbnail upload failed: {exc}")

    return video_id, video_url


def run_cmd(cmd, desc, extra_env=None):
    print(f"[long_saga] Running {desc}: {' '.join(cmd)}", flush=True)
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(cmd, cwd=str(ROOT_DIR), env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"{desc} failed with exit code {proc.returncode}")


def main():
    parser = argparse.ArgumentParser(description="The Manhwa Vault 16:9 Long-Form Saga Generator")
    parser.add_argument("--saga-id", default=os.environ.get("SAGA_ID", ""))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--offline-smoke", action="store_true")
    args = parser.parse_args()

    dry_run = bool(args.dry_run or args.offline_smoke or is_truthy(os.environ.get("DRY_RUN", "false")))
    privacy_status = os.environ.get("PRIVACY_STATUS", "public").strip().lower() or "public"

    catalog = load_sagas_catalog()
    saga = select_saga(catalog, args.saga_id, allow_repeat=dry_run)
    if not saga:
        print("[long_saga] All sagas in long_sagas_catalog.json are already published. Exiting cleanly.")
        return
    print(f"[long_saga] Selected saga: {saga['saga_id']} — {saga['arc_label']} ({saga['chapter_range']})")

    registry = load_character_registry()
    allowed_keys, character_metadata = resolve_primary_characters(
        saga["primary_characters"],
        registry,
        fallback_text=f"{saga['series_name']} {saga['arc_label']}",
    )

    script_data = generate_long_script(saga, allowed_keys, character_metadata, compact_offline=args.offline_smoke)
    LONG_SCRIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
    LONG_SCRIPT_PATH.write_text(json.dumps(script_data, indent=2), encoding="utf-8")

    # 1. Voiceover + dark anime score (no fixed 42s speed squeeze)
    voice_cmd = [
        sys.executable,
        str(ROOT_DIR / "voice.py"),
        "--script",
        str(LONG_SCRIPT_PATH),
        "--out-audio",
        str(LONG_AUDIO_PATH),
        "--out-lines",
        str(LONG_LINES_PATH),
        "--rate",
        os.environ.get("LONG_TTS_RATE", "+6%"),
        "--min-dur",
        "12",
        "--max-dur",
        "1800",
        "--no-speed-fit",
        "--fps",
        os.environ.get("LONG_RENDER_FPS", "24"),
    ]
    if args.offline_smoke:
        voice_cmd.append("--synthetic")
    run_cmd(voice_cmd, "long-form voice synthesis & BGM mastering")

    lines_data = json.loads(LONG_LINES_PATH.read_text(encoding="utf-8"))
    final_desc, chapters_list = build_chapters_and_description(script_data, lines_data)
    script_data["youtube_description"] = final_desc
    script_data["chapters"] = chapters_list
    LONG_SCRIPT_PATH.write_text(json.dumps(script_data, indent=2), encoding="utf-8")

    # 2. Generate 16:9 widescreen anime scenes (1344x768)
    shots_cmd = [
        sys.executable,
        str(ROOT_DIR / "scripts" / "generate_anime_shots.py"),
        "--script",
        str(LONG_SCRIPT_PATH),
        "--manifest",
        str(LONG_MANIFEST_PATH),
        "--out-dir",
        str(LONG_SHOTS_DIR),
        "--width",
        "1344",
        "--height",
        "768",
        "--allow-fallback",
    ]
    if args.offline_smoke:
        shots_cmd.append("--offline")
    run_cmd(shots_cmd, "generate 16:9 anime illustrations")

    # 3. Render 1920x1080 widescreen movie + 1280x720 thumbnail
    render_cmd = [
        "node",
        str(ROOT_DIR / "render.mjs"),
        "--script",
        str(LONG_SCRIPT_PATH),
        "--lines",
        str(LONG_LINES_PATH),
        "--audio",
        str(LONG_AUDIO_PATH),
        "--manifest",
        str(LONG_MANIFEST_PATH),
        "--out-video",
        str(LONG_VIDEO_PATH),
        "--out-thumb",
        str(LONG_THUMB_PATH),
        "--compositor",
        str(LONG_COMPOSITOR_PATH),
        "--width",
        "1920",
        "--height",
        "1080",
    ]
    if args.offline_smoke:
        render_cmd.append("--allow-placeholder")
    long_fps = os.environ.get("LONG_RENDER_FPS", "24")
    run_cmd(render_cmd, "16:9 long-form video render", extra_env={"RENDER_FPS": long_fps})

    if dry_run:
        print(f"[long_saga] DRY_RUN=true complete -> {LONG_VIDEO_PATH} & {LONG_THUMB_PATH}")
        return

    youtube = build_youtube_service()
    verify_youtube_channel_lock(youtube)
    video_id, video_url = upload_long_video(youtube, script_data, LONG_VIDEO_PATH, LONG_THUMB_PATH, privacy_status)
    post_debate_comment(youtube, video_id, script_data.get("debate_comment", ""))

    if privacy_status != "private":
        now_est = datetime.now(EST_TZ)
        now_ist = datetime.now(IST_TZ)
        save_published_long({
            "saga_id": saga["saga_id"],
            "series_name": saga["series_name"],
            "chapter_range": saga["chapter_range"],
            "title": script_data["youtube_title"],
            "youtube_id": video_id,
            "youtube_url": video_url,
            "privacy_status": privacy_status,
            "published_at_est": now_est.isoformat(),
            "published_at_ist": now_ist.isoformat(),
        })
        print(f"[long_saga] Recorded long video in {PUBLISHED_LONG_PATH}")


if __name__ == "__main__":
    main()
