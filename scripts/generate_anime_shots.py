"""Generate character-consistent 9:16 / 16:9 anime & manhwa illustrations via Gemini Native Image Gen (with Pollinations fallback)."""

import argparse
import base64
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SCRIPT_PATH = ROOT_DIR / "data" / "script.json"
DEFAULT_MANIFEST_PATH = ROOT_DIR / "data" / "assets_manifest.json"
DEFAULT_SHOTS_DIR = ROOT_DIR / "cache" / "episode_shots"
STYLE_REFS_DIR = ROOT_DIR / "assets" / "style_refs"

DEFAULT_GEMINI_IMAGE_MODELS = [
    "gemini-3.1-flash-image-preview",
    "gemini-2.5-flash-image",
    "gemini-3-pro-image-preview",
]

STYLE_PREFIX = (
    "modern clean cel-shaded korean manhwa anime keyframe illustration, crisp black ink linework, "
    "dramatic cinematic lighting, detailed expressive anime character, rich environmental depth, "
    "vertical 9:16, single full-bleed unified scene, no comic panels, no split screen, "
    "no speech bubbles, no text, no captions, no watermark"
)

PRESET_MOODS = {
    "comicSplash": "dramatic anime key visual, dynamic low angle, rich atmospheric background",
    "originFlashback": "moody cold flashback scene, icy shadows, tragic anime atmosphere",
    "panelAction": "cinematic anime action frame, sharp motion rim lighting, high stakes tension",
    "characterClash": "intense anime standoff, tense rival confrontation, dramatic rim light",
    "cosmicReveal": "supernatural power awakening, glowing cyan energy vortex, dramatic contrast",
    "cliffhangerPanel": "chilling cliffhanger cinematic shot, half-lit warm vs cold rim glow, tense atmosphere",
}

FREE_COOLDOWN_SEC = float(os.environ.get("POLLINATIONS_COOLDOWN_SEC", "47.0") or "47.0")


def clean_fragment(text: str, max_len: int = 160) -> str:
    """Normalize text for prompt composition."""
    cleaned = re.sub(r"[^A-Za-z0-9\s,.:'°\-]", " ", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rsplit(" ", 1)[0].strip(" ,.-")
    return cleaned


def build_shot_prompt(script_data: dict, shot: dict, idx: int, width: int = 1080, height: int = 1920) -> str:
    """Compose a coherent dark anime/manhwa prompt with consistent character visuals."""
    series_name = clean_fragment(str(script_data.get("series_name") or "").split(":")[0], 45)
    preset = str(shot.get("preset") or "panelAction").strip()
    mood = PRESET_MOODS.get(preset, PRESET_MOODS["panelAction"])

    char_meta = script_data.get("character_metadata") or {}
    char_visuals = script_data.get("character_visuals") or {}
    char_key = str(shot.get("character_key") or "").strip()
    char_name = clean_fragment(
        (char_meta.get(char_key) or {}).get("display_name") or char_key.replace("_", " "),
        35,
    )
    char_anchor = clean_fragment(
        char_visuals.get(char_key) or (char_meta.get(char_key) or {}).get("visual_anchor") or "",
        150,
    )

    sec_key = str(shot.get("secondary_character_key") or "").strip()
    sec_name = clean_fragment(
        (char_meta.get(sec_key) or {}).get("display_name") or sec_key.replace("_", " "),
        35,
    )
    sec_anchor = clean_fragment(
        char_visuals.get(sec_key) or (char_meta.get(sec_key) or {}).get("visual_anchor") or "",
        100,
    )

    visual_prompt = clean_fragment(shot.get("visual_prompt"), 220)
    headline = clean_fragment(shot.get("headline"), 45)

    style_prefix = (
        STYLE_PREFIX.replace("vertical 9:16", "widescreen 16:9 horizontal cinematic framing")
        if width > height
        else STYLE_PREFIX
    )
    parts = [style_prefix, mood]
    if series_name:
        parts.append(series_name)
    if char_name and sec_name and preset == "characterClash":
        parts.append(f"{char_name} confronting {sec_name}")
    elif char_name:
        parts.append(char_name)
    if char_anchor:
        parts.append(char_anchor)
    if sec_anchor and preset == "characterClash":
        parts.append(sec_anchor)
    if visual_prompt:
        parts.append(visual_prompt)
    elif headline:
        parts.append(headline.lower())

    return ", ".join(p for p in parts if p)


def build_pollinations_prompt(script_data: dict, shot: dict, idx: int, width: int = 1080, height: int = 1920) -> str:
    """Compose a concise, scene-first prompt tailored for Flux / Z-Image / Sana models."""
    preset = str(shot.get("preset") or "panelAction").strip()
    char_meta = script_data.get("character_metadata") or {}
    char_visuals = script_data.get("character_visuals") or {}
    char_key = str(shot.get("character_key") or "").strip()
    char_name = clean_fragment(
        (char_meta.get(char_key) or {}).get("display_name") or char_key.replace("_", " "),
        35,
    )
    char_anchor = clean_fragment(
        char_visuals.get(char_key) or (char_meta.get(char_key) or {}).get("visual_anchor") or "",
        105,
    )
    visual_prompt = clean_fragment(shot.get("visual_prompt"), 190)
    headline = clean_fragment(shot.get("headline"), 45)
    mood_short = clean_fragment(PRESET_MOODS.get(preset, PRESET_MOODS["panelAction"]), 65)
    framing = "widescreen 16:9 wide cinematic scene" if width > height else "vertical 9:16 full-body or wide environmental scene"

    # Put SCENE & ENVIRONMENT FIRST so diffusion models render rich settings instead of studio portraits.
    # Only inject character visual details when the scene actually depicts that character.
    vp_low = visual_prompt.lower()
    name_tokens = [t for t in char_name.lower().split() if len(t) > 2]
    char_in_scene = (not visual_prompt) or any(t in vp_low for t in name_tokens) or any(
        pron in vp_low for pron in (" he ", " his ", " him ", "protagonist", "man ", "men ", "workers", "crowd")
    )

    anchor_low = char_anchor.lower()
    is_male = any(tok in anchor_low for tok in ("man", "boy", "male", "guy", "king", "warrior")) or "zhang" in char_key.lower()
    is_crowd = any(tok in anchor_low for tok in ("crowd", "neighbors", "mob", "soldiers", "army", "workers", "crew"))

    parts = [
        f"Korean manhwa webtoon illustration, clean cel-shaded anime art, crisp black ink linework, {framing}",
        visual_prompt or headline.lower() or mood_short,
    ]
    if char_in_scene:
        if is_crowd:
            parts.append(f"crowd scene, {char_anchor or char_name}")
        elif is_male:
            parts.append(f"male protagonist {char_name}, {char_anchor}" if char_anchor else f"male protagonist {char_name}")
        elif char_anchor:
            parts.append(f"{char_name}, {char_anchor}")
    parts.append(mood_short)
    parts.append("rich detailed background, dramatic cinematic lighting")
    return ", ".join(p for p in parts if p)


def build_gemini_shot_prompt(
    script_data: dict,
    shot: dict,
    idx: int,
    width: int,
    height: int,
    has_ref: bool,
) -> str:
    """Build a crisp scene direction prompt for Gemini native image generation."""
    base_prompt = build_shot_prompt(script_data, shot, idx, width=width, height=height)
    aspect_label = "16:9 widescreen cinematic" if width > height else "9:16 vertical portrait"
    lines = script_data.get("lines") or []
    line_raw = lines[idx] if idx < len(lines) else ""
    line_text = clean_fragment(
        line_raw.get("text", "") if isinstance(line_raw, dict) else str(line_raw),
        140,
    )

    ref_clause = (
        "CRITICAL REFERENCE CONSISTENCY: Match the exact character face, hair, dark ink linework, "
        "proportions, and clean cel-shaded Korean manhwa art style of the attached reference image. "
        "Adapt only the camera angle, pose, expression, outfit details (if flashback/outdoor), and environment to depict the scene below.\n"
        if has_ref
        else ""
    )

    return (
        f"Generate a {aspect_label} full-bleed anime/manhwa keyframe illustration.\n"
        f"{ref_clause}"
        f"Scene direction: {base_prompt}.\n"
        + (f"Narrative beat context: {line_text}.\n" if line_text else "")
        + "Output strictly a single unified illustration with clean edges — NO comic panels, NO split frames, "
        "NO speech bubbles, NO text overlays, and NO watermarks."
    )


def detect_image_format(data: bytes) -> str | None:
    """Identify image payload magic bytes to reject HTML/JSON error responses."""
    if len(data) < 2048:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def save_as_jpeg(
    raw_bytes: bytes,
    fmt: str,
    out_path: Path,
    width: int = 1080,
    height: int = 1920,
    crop_bottom_ratio: float = 0.0,
) -> None:
    """Persist image bytes normalized to exact target JPEG dimensions."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=f".{fmt}", delete=False) as tmp:
        tmp.write(raw_bytes)
        tmp_path = Path(tmp.name)

    try:
        crop_prefix = f"crop=iw:trunc(ih*{1.0 - crop_bottom_ratio:.4f}/2)*2:0:0," if crop_bottom_ratio > 0 else ""
        vf = f"{crop_prefix}scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(tmp_path), "-vf", vf, "-frames:v", "1", "-q:v", "2", str(out_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if proc.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
            raise RuntimeError(f"ffmpeg JPEG conversion failed: {proc.stderr.strip()}")
    finally:
        tmp_path.unlink(missing_ok=True)


def render_fallback_anime_card_jpeg(
    out_path: Path,
    shot_idx: int,
    label: str,
    accent_hex: str = "#38BDF8",
    width: int = 1080,
    height: int = 1920,
) -> None:
    """Generate a dramatic dark atmospheric fallback JPEG only if all remote image endpoints fail."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    r = int(accent_hex[1:3], 16) if len(accent_hex) == 7 and accent_hex.startswith("#") else 56
    g = int(accent_hex[3:5], 16) if len(accent_hex) == 7 and accent_hex.startswith("#") else 189
    b = int(accent_hex[5:7], 16) if len(accent_hex) == 7 and accent_hex.startswith("#") else 248

    cx = width // 2
    cy = int(height * 0.42)
    expr_r = f"clip(6+{r//7}*exp(-((X-{cx})*(X-{cx})+(Y-{cy})*(Y-{cy}))/180000),0,255)"
    expr_g = f"clip(10+{g//6}*exp(-((X-{cx})*(X-{cx})+(Y-{cy})*(Y-{cy}))/180000),0,255)"
    expr_b = f"clip(20+{b//5}*exp(-((X-{cx})*(X-{cx})+(Y-{cy})*(Y-{cy}))/180000),0,255)"
    proc = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"nullsrc=s={width}x{height}:d=0.04,geq=r='{expr_r}':g='{expr_g}':b='{expr_b}'",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(out_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Fallback JPEG generation failed for shot {shot_idx} ({label}): {proc.stderr.strip()}")


def find_curated_style_ref(char_key: str) -> Path | None:
    """Locate a committed character style reference image under assets/style_refs/."""
    if not STYLE_REFS_DIR.exists() or not char_key:
        return None
    key_low = str(char_key).strip().lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        cand = STYLE_REFS_DIR / f"{key_low}{ext}"
        if cand.is_file() and cand.stat().st_size > 2048:
            return cand
    return None


def _image_mime_for_path(p: Path) -> str:
    ext = p.suffix.lower()
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    return "image/jpeg"


def generate_gemini_shot(
    client,
    types_mod,
    prompt: str,
    out_path: Path,
    width: int,
    height: int,
    ref_path: Path | None = None,
    models: list[str] | None = None,
) -> str:
    """Generate a character-consistent anime/manhwa image via Gemini native image models."""
    model_list = models or list(DEFAULT_GEMINI_IMAGE_MODELS)
    aspect_ratio = "16:9" if width > height else "9:16"

    contents = []
    if ref_path and ref_path.is_file() and ref_path.stat().st_size > 2048:
        contents.append(
            types_mod.Part.from_bytes(
                data=ref_path.read_bytes(),
                mime_type=_image_mime_for_path(ref_path),
            )
        )
    contents.append(prompt)

    last_err = None
    for model_name in model_list:
        for attempt in range(1, 3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types_mod.GenerateContentConfig(
                        response_modalities=["IMAGE"],
                        image_config=types_mod.ImageConfig(aspect_ratio=aspect_ratio),
                    ),
                )
                img_bytes = None
                for part in (getattr(response, "parts", None) or []):
                    inline = getattr(part, "inline_data", None)
                    if inline is not None and getattr(inline, "data", None):
                        img_bytes = bytes(inline.data)
                        break

                if not img_bytes:
                    candidates = getattr(response, "candidates", None) or []
                    for cand in candidates:
                        c_parts = getattr(getattr(cand, "content", None), "parts", None) or []
                        for part in c_parts:
                            inline = getattr(part, "inline_data", None)
                            if inline is not None and getattr(inline, "data", None):
                                img_bytes = bytes(inline.data)
                                break
                        if img_bytes:
                            break

                if not img_bytes:
                    raise RuntimeError("Gemini response contained no inline image payload")

                fmt = detect_image_format(img_bytes) or "png"
                save_as_jpeg(img_bytes, fmt, out_path, width=width, height=height)
                return f"gemini:{model_name}"
            except Exception as exc:
                last_err = exc
                err_up = str(exc).upper()
                if "404" in err_up or "NOT_FOUND" in err_up:
                    print(f"[generate_anime_shots] Gemini image model {model_name} unavailable (404); trying next.", flush=True)
                    break
                if any(tok in err_up for tok in ("400", "INVALID_ARGUMENT")) and ref_path is not None and attempt == 1:
                    # Retry without reference part if model rejects image-to-image input
                    contents = [prompt]
                    continue
                if attempt < 2 and any(tok in err_up for tok in ("429", "503", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "TIMEOUT")):
                    time.sleep(5.0 * attempt)
                    continue
                print(f"[generate_anime_shots] WARN Gemini {model_name} ({out_path.name}, attempt {attempt}): {exc}", flush=True)
                break

    raise RuntimeError(f"All Gemini image models failed for {out_path.name}: {last_err}")


def _parse_retry_after(err: urllib.error.HTTPError, pre_read_body: str = "") -> float:
    """Extract wait seconds from Retry-After header or Pollinations JSON error body."""
    try:
        ra = err.headers.get("Retry-After") if err.headers else None
        if ra:
            return max(2.0, min(90.0, float(ra)))
    except ValueError:
        pass
    try:
        body = pre_read_body or err.read().decode("utf-8", "replace")
        m = re.search(r"Retry after\s+(\d+(?:\.\d+)?)\s*s", body, flags=re.IGNORECASE)
        if m:
            return max(2.0, min(90.0, float(m.group(1))))
    except Exception:
        pass
    return FREE_COOLDOWN_SEC


def _wait_cooldown(rate_state: dict, skip_cooldown: bool) -> None:
    """Respect endpoint cooldown before issuing the next HTTP request."""
    if skip_cooldown:
        return
    now = time.monotonic()
    next_ts = rate_state.get("next_ts", 0.0)
    if next_ts > now:
        wait_s = next_ts - now
        print(f"[generate_anime_shots] Waiting {wait_s:.0f}s for Pollinations cooldown...", flush=True)
        time.sleep(wait_s)


def _select_recycled_shot(
    shots_dir: Path,
    out_path: Path,
    saved_shots: list[Path] | None,
    recycle_index: int,
) -> Path | None:
    """Pick an existing generated shot from this run to reuse when a shot fails."""
    if saved_shots is not None:
        candidates = [
            p for p in saved_shots
            if p != out_path and p.is_file() and p.stat().st_size > 0
        ]
    else:
        candidates = sorted(
            p for p in shots_dir.glob("shot_*.jpg")
            if p != out_path and p.is_file() and p.stat().st_size > 0
        )
    if not candidates:
        return None
    return candidates[recycle_index % len(candidates)]


def fetch_cloudflare_shot(
    prompt: str,
    seed: int,
    out_path: Path,
    account_id: str,
    api_token: str,
    email: str = "",
    width: int = 1080,
    height: int = 1920,
    timeout_sec: int = 75,
) -> str:
    """Generate an image via Cloudflare Workers AI (10,000 free neurons/day, auto-resets daily)."""
    cf_w, cf_h = (1344, 768) if width > height else (768, 1344)
    models = [
        ("@cf/leonardo/lucid-origin", {"prompt": prompt, "width": cf_w, "height": cf_h, "seed": seed % 2_147_483_647}),
        ("@cf/black-forest-labs/flux-1-schnell", {"prompt": prompt, "steps": 6}),
    ]
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "TheManhwaVault/2.0",
    }
    if email:
        headers["X-Auth-Email"] = email
        headers["X-Auth-Key"] = api_token
    else:
        headers["Authorization"] = f"Bearer {api_token}"
    last_err = None
    for model_id, payload in models:
        url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model_id}"
        body_bytes = json.dumps(payload).encode("utf-8")
        for attempt in range(1, 3):
            try:
                req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                    raw = resp.read()
                img_bytes = None
                fmt = detect_image_format(raw)
                if fmt:
                    img_bytes = raw
                else:
                    parsed = json.loads(raw.decode("utf-8", "replace"))
                    b64 = ((parsed.get("result") or {}).get("image")) if isinstance(parsed, dict) else None
                    if not b64:
                        raise RuntimeError(f"Unexpected Cloudflare response: {str(parsed)[:200]}")
                    img_bytes = base64.b64decode(b64)
                    fmt = detect_image_format(img_bytes) or "png"
                save_as_jpeg(img_bytes, fmt, out_path, width=width, height=height)
                return f"cloudflare:{model_id.split('/')[-1]}"
            except urllib.error.HTTPError as exc:
                last_err = exc
                err_txt = ""
                try:
                    err_txt = exc.read().decode("utf-8", "replace")[:250]
                except Exception:
                    pass
                print(f"[generate_anime_shots] WARN Cloudflare {model_id} ({out_path.name}, attempt {attempt}): HTTP {exc.code} {err_txt}", flush=True)
                if exc.code == 429 and ("4006" in err_txt or "NEURON" in err_txt.upper() or "DAILY FREE" in err_txt.upper()):
                    raise RuntimeError(f"Cloudflare daily neuron quota exhausted (429/4006): {err_txt}") from exc
                if exc.code in (401, 403, 404):
                    break
                time.sleep(3.0 * attempt)
            except Exception as exc:
                last_err = exc
                print(f"[generate_anime_shots] WARN Cloudflare {model_id} ({out_path.name}, attempt {attempt}): {exc}", flush=True)
                time.sleep(3.0 * attempt)
    raise RuntimeError(f"All Cloudflare Workers AI attempts failed for {out_path.name}: {last_err}")


def fetch_pollinations_shot(
    prompt: str,
    seed: int,
    out_path: Path,
    rate_state: dict,
    timeout_sec: int = 75,
    *,
    width: int = 1080,
    height: int = 1920,
    saved_shots: list[Path] | None = None,
    recycle_index: int = 0,
    allow_gen: bool = True,
    allow_legacy: bool = True,
) -> str:
    """Download an anime frame from Pollinations (gen.pollinations.ai when key present, legacy fallback)."""
    encoded = urllib.parse.quote(prompt, safe="")
    api_key = os.environ.get("POLLINATIONS_API_KEY", "").strip()
    has_api_key = bool(api_key)

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TheManhwaVault/2.0",
        "Accept": "image/jpeg,image/png,image/webp,image/*,*/*;q=0.8",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    # gen.pollinations.ai supports modern free models (zimage, flux-2-flex, flux.1.1-pro, flux) with API key;
    # legacy image.pollinations.ai only hosts sana and ignores model=flux.
    # Request 768x1344 (vertical) or 1280x720 (horizontal) on legacy sana for faster, reliable generation
    # before save_as_jpeg upscales/normalizes to exact target width x height.
    sana_w, sana_h = (1280, 720) if width > height else (768, 1344)
    attempts_plan = []
    if allow_gen and has_api_key and not rate_state.get("skip_gen_pollinations"):
        attempts_plan.extend([
            ("https://gen.pollinations.ai/image/{encoded}?width={w}&height={h}&model={m}&nologo=true&seed={s}", "zimage", 2, timeout_sec, width, height, True),
            ("https://gen.pollinations.ai/image/{encoded}?width={w}&height={h}&model={m}&nologo=true&seed={s}", "flux-2-flex", 2, timeout_sec, width, height, True),
            ("https://gen.pollinations.ai/image/{encoded}?width={w}&height={h}&model={m}&nologo=true&seed={s}", "black-forest-labs/flux.1.1-pro", 2, timeout_sec, width, height, True),
            ("https://gen.pollinations.ai/image/{encoded}?width={w}&height={h}&model={m}&nologo=true&seed={s}", "flux", 2, timeout_sec, width, height, True),
        ])
    if allow_legacy:
        attempts_plan.extend([
            ("https://image.pollinations.ai/prompt/{encoded}?width={w}&height={h}&model={m}&nologo=true&seed={s}", "sana", 4, max(60, timeout_sec), sana_w, sana_h, False),
        ])

    last_err = None
    for url_tpl, model, attempts, t_out, req_w, req_h, is_gen_endpoint in attempts_plan:
        if is_gen_endpoint and rate_state.get("skip_gen_pollinations"):
            continue
        for attempt in range(1, attempts + 1):
            skip_cd = bool(has_api_key and is_gen_endpoint)
            _wait_cooldown(rate_state, skip_cd)
            url = url_tpl.format(encoded=encoded, w=req_w, h=req_h, m=urllib.parse.quote(model, safe=""), s=seed)
            req_headers = dict(headers)
            if not is_gen_endpoint and rate_state.get("skip_sana_auth"):
                req_headers.pop("Authorization", None)
            req = urllib.request.Request(url, headers=req_headers)
            cooldown = 3.0 if skip_cd else FREE_COOLDOWN_SEC
            rate_state["next_ts"] = time.monotonic() + cooldown
            try:
                with urllib.request.urlopen(req, timeout=t_out) as resp:
                    status = getattr(resp, "status", 200)
                    data = resp.read()
                if status != 200:
                    raise RuntimeError(f"HTTP {status}")
                fmt = detect_image_format(data)
                if not fmt:
                    raise RuntimeError(f"Non-image payload ({len(data)} bytes)")
                # Legacy sana endpoint sometimes stamps a tiny pollinations.ai logo at bottom-right.
                crop_bottom = 0.06 if not is_gen_endpoint else 0.0
                save_as_jpeg(data, fmt, out_path, width=width, height=height, crop_bottom_ratio=crop_bottom)
                rate_state["next_ts"] = time.monotonic() + cooldown
                return f"pollinations:{model}"
            except urllib.error.HTTPError as exc:
                last_err = exc
                err_body = ""
                try:
                    err_body = exc.read().decode("utf-8", "replace")[:300]
                except Exception:
                    pass
                if exc.code == 402 and is_gen_endpoint and "INSUFFICIENT_BALANCE" in err_body.upper():
                    print(
                        f"[generate_anime_shots] gen.pollinations.ai balance is empty (402); "
                        f"skipping paid/pollen endpoint and using legacy sana fallback.",
                        flush=True,
                    )
                    rate_state["skip_gen_pollinations"] = True
                    break
                if exc.code in (402, 429):
                    wait_s = _parse_retry_after(exc, err_body) + 2.0
                    rate_state["next_ts"] = time.monotonic() + wait_s
                    if not is_gen_endpoint and has_api_key and "INSUFFICIENT_BALANCE" in err_body.upper():
                        rate_state["skip_sana_auth"] = True
                    print(
                        f"[generate_anime_shots] Rate-limited on {out_path.name} "
                        f"({model}, attempt {attempt}/{attempts}, HTTP {exc.code}); retry in {wait_s:.0f}s",
                        flush=True,
                    )
                    if attempt < attempts:
                        sleep_s = min(wait_s, 15.0) if is_gen_endpoint else wait_s
                        time.sleep(sleep_s)
                else:
                    print(
                        f"[generate_anime_shots] WARN {out_path.name} ({model}, attempt {attempt}/{attempts}): HTTP {exc.code}",
                        flush=True,
                    )
                    if attempt < attempts:
                        time.sleep(min(20.0, 5.0 * attempt))
            except (urllib.error.URLError, TimeoutError, http.client.HTTPException, RuntimeError, OSError) as exc:
                last_err = exc
                print(
                    f"[generate_anime_shots] WARN {out_path.name} ({model}, attempt {attempt}/{attempts}): {exc}",
                    flush=True,
                )
                if attempt < attempts:
                    time.sleep(min(20.0, 5.0 * attempt))

    donor = _select_recycled_shot(out_path.parent, out_path, saved_shots, recycle_index)
    if donor is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(donor, out_path)
        print(
            f"[generate_anime_shots] WARN All Pollinations attempts failed for {out_path.name} ({last_err}); "
            f"reusing saved shot {donor.name} -> {out_path.name}",
            flush=True,
        )
        return f"recycled:{donor.name}"

    raise RuntimeError(f"All Pollinations attempts failed for {out_path.name}: {last_err}")


def generate_episode_shots(
    script_path: Path = DEFAULT_SCRIPT_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    shots_dir: Path = DEFAULT_SHOTS_DIR,
    allow_fallback: bool = False,
    offline: bool = False,
    width: int = 1080,
    height: int = 1920,
) -> dict:
    """Generate shot_0.jpg..shot_{N-1}.jpg and update data/assets_manifest.json."""
    if not script_path.exists():
        raise FileNotFoundError(f"Missing script.json at {script_path}")

    script_data = json.loads(script_path.read_text(encoding="utf-8"))
    shots = script_data.get("shots") or []
    lines = script_data.get("lines") or []
    if not shots and lines:
        shots = [{"lineIndex": i, "headline": line if isinstance(line, str) else line.get("text", "")} for i, line in enumerate(lines)]
    if not shots:
        raise ValueError("script.json contains no shots or lines")

    shots_dir.mkdir(parents=True, exist_ok=True)
    for stale in shots_dir.glob("shot_*.jpg"):
        stale.unlink(missing_ok=True)

    series_name = str(script_data.get("series_name") or "The Manhwa Vault").strip()
    char_meta = script_data.get("character_metadata") or {}
    seed_base_src = f"{script_data.get('sr_no', '')}|{series_name}|{script_data.get('part', '')}"
    seed_base = int(hashlib.sha256(seed_base_src.encode("utf-8")).hexdigest()[:8], 16) % 1_000_000

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    image_backend = os.environ.get("IMAGE_BACKEND", "auto").strip().lower()
    require_gemini = os.environ.get("REQUIRE_GEMINI_IMAGES", "").strip().lower() == "true"
    use_gemini = bool(gemini_key) and not offline and image_backend != "pollinations"

    if require_gemini and not offline and not use_gemini:
        raise RuntimeError(
            "REQUIRE_GEMINI_IMAGES=true but Gemini image engine is disabled or GEMINI_API_KEY is missing."
        )

    gemini_client = None
    genai_types = None
    gemini_image_models = []
    if use_gemini:
        try:
            from google import genai
            from google.genai import types as genai_types_mod

            gemini_client = genai.Client(api_key=gemini_key)
            genai_types = genai_types_mod
            raw_models = os.environ.get("GEMINI_IMAGE_MODELS", "").strip()
            gemini_image_models = [m.strip() for m in raw_models.split(",") if m.strip()] if raw_models else list(DEFAULT_GEMINI_IMAGE_MODELS)
            print(f"[generate_anime_shots] Gemini native image engine active ({gemini_image_models[0]}).", flush=True)
        except Exception as exc:
            if require_gemini:
                raise RuntimeError(f"REQUIRE_GEMINI_IMAGES=true but google-genai image client failed to initialize: {exc}") from exc
            print(f"[generate_anime_shots] WARN could not initialize google-genai image client ({exc}); using fallback.", flush=True)
            use_gemini = False

    shot_scenes = []
    char_shot_paths = {}
    char_ref_anchor = {}
    episode_style_ref: Path | None = None
    saved_shots = []
    recycle_index = 0
    rate_state = {"next_ts": 0.0}
    gemini_disabled_for_run = False

    for idx, shot in enumerate(shots):
        prompt = build_shot_prompt(script_data, shot, idx, width=width, height=height)
        seed = seed_base + idx * 137 + 17
        out_path = shots_dir / f"shot_{idx}.jpg"
        char_key = str(shot.get("character_key") or script_data.get("lead_character_key") or "protagonist").strip()

        print(f"[generate_anime_shots] Generating shot_{idx}.jpg (preset={shot.get('preset', 'panelAction')})...", flush=True)
        model_used = None
        if offline:
            accent = (char_meta.get(char_key) or {}).get("accent_color") or "#38BDF8"
            render_fallback_anime_card_jpeg(out_path, idx, shot.get("headline") or series_name, accent, width=width, height=height)
            model_used = "procedural-offline"
        else:
            if use_gemini and not gemini_disabled_for_run and gemini_client is not None:
                ref_path = char_ref_anchor.get(char_key) or find_curated_style_ref(char_key) or episode_style_ref
                gemini_prompt = build_gemini_shot_prompt(
                    script_data, shot, idx, width=width, height=height, has_ref=bool(ref_path)
                )
                try:
                    model_used = generate_gemini_shot(
                        client=gemini_client,
                        types_mod=genai_types,
                        prompt=gemini_prompt,
                        out_path=out_path,
                        width=width,
                        height=height,
                        ref_path=ref_path,
                        models=gemini_image_models,
                    )
                    saved_shots.append(out_path)
                    char_ref_anchor.setdefault(char_key, out_path)
                    if episode_style_ref is None:
                        episode_style_ref = out_path
                    if idx < len(shots) - 1:
                        time.sleep(1.2)
                except Exception as exc:
                    if os.environ.get("REQUIRE_GEMINI_IMAGES", "").strip().lower() == "true":
                        raise RuntimeError(
                            f"Gemini image generation failed for shot_{idx} with REQUIRE_GEMINI_IMAGES=true: {exc}"
                        ) from exc
                    print(f"[generate_anime_shots] WARN Gemini shot_{idx} failed ({exc}); falling back to Pollinations.", flush=True)
                    if idx == 0:
                        gemini_disabled_for_run = True

            if model_used is None:
                pollinations_prompt = build_pollinations_prompt(script_data, shot, idx, width=width, height=height)
                cf_account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
                cf_token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
                cf_email = os.environ.get("CLOUDFLARE_EMAIL", "").strip()
                has_pollinations_key = bool(os.environ.get("POLLINATIONS_API_KEY", "").strip())

                # 1) Try gen.pollinations.ai (zimage / flux-2-flex / flux.1.1-pro) while Pollen balance > 0
                if has_pollinations_key and not rate_state.get("skip_gen_pollinations"):
                    try:
                        model_used = fetch_pollinations_shot(
                            pollinations_prompt,
                            seed,
                            out_path,
                            rate_state,
                            width=width,
                            height=height,
                            saved_shots=None,
                            recycle_index=recycle_index,
                            allow_gen=True,
                            allow_legacy=False,
                        )
                        saved_shots.append(out_path)
                    except Exception as exc:
                        print(f"[generate_anime_shots] WARN gen.pollinations.ai shot_{idx} skipped ({exc}).", flush=True)

                # 2) Permanent daily-free Cloudflare Workers AI (10,000 neurons/day auto-resetting at 00:00 UTC)
                if model_used is None and cf_account and cf_token and not rate_state.get("skip_cloudflare"):
                    try:
                        model_used = fetch_cloudflare_shot(
                            pollinations_prompt,
                            seed,
                            out_path,
                            account_id=cf_account,
                            api_token=cf_token,
                            email=cf_email,
                            width=width,
                            height=height,
                        )
                        saved_shots.append(out_path)
                    except Exception as exc:
                        err_str = str(exc)
                        print(f"[generate_anime_shots] WARN Cloudflare shot_{idx} failed ({err_str}); falling back to legacy Pollinations.", flush=True)
                        if any(tok in err_str.upper() for tok in ("4006", "NEURON", "DAILY FREE", "401", "403")):
                            print("[generate_anime_shots] Disabling Cloudflare Workers AI for remaining shots in this run.", flush=True)
                            rate_state["skip_cloudflare"] = True

                # 3) Legacy Pollinations sana fallback
                if model_used is None:
                    try:
                        model_used = fetch_pollinations_shot(
                            pollinations_prompt,
                            seed,
                            out_path,
                            rate_state,
                            width=width,
                            height=height,
                            saved_shots=saved_shots,
                            recycle_index=recycle_index,
                            allow_gen=False,
                            allow_legacy=True,
                        )
                        if model_used.startswith("recycled:"):
                            recycle_index += 1
                        else:
                            saved_shots.append(out_path)
                    except Exception as exc:
                        donor = _select_recycled_shot(shots_dir, out_path, saved_shots, recycle_index)
                        if donor is not None:
                            recycle_index += 1
                            shutil.copyfile(donor, out_path)
                            model_used = f"recycled:{donor.name}"
                            print(
                                f"[generate_anime_shots] WARN Reusing saved shot {donor.name} -> {out_path.name} after error: {exc}",
                                flush=True,
                            )
                        elif allow_fallback:
                            print(f"[generate_anime_shots] WARN using procedural anime fallback for shot_{idx}.jpg: {exc}", flush=True)
                            accent = (char_meta.get(char_key) or {}).get("accent_color") or "#38BDF8"
                            render_fallback_anime_card_jpeg(out_path, idx, shot.get("headline") or series_name, accent, width=width, height=height)
                            model_used = "procedural-fallback"
                        else:
                            raise

        abs_path = str(out_path.resolve())
        print(
            f"[generate_anime_shots] Saved {out_path} ({out_path.stat().st_size} bytes, model={model_used})",
            flush=True,
        )
        shot_scenes.append({
            "shot_index": idx,
            "character_key": char_key,
            "preset": shot.get("preset", "panelAction"),
            "prompt": prompt,
            "model": model_used,
            "image_path": abs_path,
        })
        char_shot_paths.setdefault(char_key, []).append(abs_path)

    existing_manifest = {}
    if manifest_path.exists():
        try:
            existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            existing_manifest = {}

    characters = {}
    all_shot_paths = [s["image_path"] for s in shot_scenes]
    keys_needed = list(dict.fromkeys([
        *(script_data.get("allowed_character_keys") or []),
        *(s["character_key"] for s in shot_scenes),
    ]))
    for c_key in keys_needed:
        if not c_key:
            continue
        meta = char_meta.get(c_key) or {}
        paths = char_shot_paths.get(c_key) or all_shot_paths
        characters[c_key] = {
            "character_key": c_key,
            "display_name": meta.get("display_name") or c_key.replace("_", " ").title(),
            "accent_color": meta.get("accent_color") or "#38BDF8",
            "source_layer": "episode_shots",
            "primary_path": paths[0],
            "variant_paths": paths,
        }

    manifest = {
        **existing_manifest,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "series_name": series_name,
        "cover_path": all_shot_paths[0],
        "cover_source": f"{shot_scenes[0]['model']}_shot_0",
        "characters": characters,
        "shot_scenes": shot_scenes,
    }

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"[generate_anime_shots] Updated {manifest_path} with {len(shot_scenes)} shot_scenes", flush=True)
    return manifest


def main():
    parser = argparse.ArgumentParser(description="Generate character-consistent anime/manhwa illustrations")
    parser.add_argument("--script", default=str(DEFAULT_SCRIPT_PATH), help="Path to data/script.json")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST_PATH), help="Path to data/assets_manifest.json")
    parser.add_argument("--out-dir", default=str(DEFAULT_SHOTS_DIR), help="Directory for cache/episode_shots")
    parser.add_argument(
        "--allow-fallback",
        action="store_true",
        help="Allow procedural dark anime backdrop fallback if image endpoints are unreachable",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip remote API calls and render procedural offline shots immediately",
    )
    parser.add_argument("--width", type=int, default=1080)
    parser.add_argument("--height", type=int, default=1920)
    args = parser.parse_args()

    generate_episode_shots(
        script_path=Path(args.script),
        manifest_path=Path(args.manifest),
        shots_dir=Path(args.out_dir),
        allow_fallback=bool(args.allow_fallback),
        offline=bool(args.offline),
        width=max(512, args.width),
        height=max(512, args.height),
    )


if __name__ == "__main__":
    main()
