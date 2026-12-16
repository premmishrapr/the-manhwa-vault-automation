"""Generate per-shot 9:16 dark anime/manhwa illustrations via Pollinations.ai."""

import argparse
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

STYLE_PREFIX = (
    "dark korean manhwa anime style, cinematic lighting, dramatic shadows, "
    "detailed anime character, high contrast, vertical 9:16, "
    "single full-bleed key visual, borderless, no text, no watermark"
)

PRESET_MOODS = {
    "comicSplash": "dramatic anime key visual, intense glowing eyes, dynamic low angle",
    "originFlashback": "moody cold flashback scene, icy shadows, tragic anime atmosphere",
    "panelAction": "cinematic anime action frame, sharp motion rim lighting, dark atmosphere",
    "characterClash": "intense anime standoff, rival energy clash, dramatic confrontation",
    "cosmicReveal": "ominous power awakening, glowing supernatural aura, dark fantasy sky",
    "cliffhangerPanel": "chilling cliffhanger silhouette, eerie rim light, suspenseful tension",
}

FREE_COOLDOWN_SEC = float(os.environ.get("POLLINATIONS_COOLDOWN_SEC", "47.0") or "47.0")


def clean_fragment(text: str, max_len: int = 120) -> str:
    """Normalize text for URL-safe image generation prompts."""
    cleaned = re.sub(r"[^A-Za-z0-9\s,.'-]", " ", str(text or ""))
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
        110,
    )

    sec_key = str(shot.get("secondary_character_key") or "").strip()
    sec_name = clean_fragment(
        (char_meta.get(sec_key) or {}).get("display_name") or sec_key.replace("_", " "),
        35,
    )
    sec_anchor = clean_fragment(
        char_visuals.get(sec_key) or (char_meta.get(sec_key) or {}).get("visual_anchor") or "",
        80,
    )

    visual_prompt = clean_fragment(shot.get("visual_prompt"), 160)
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
        parts.append(f"{char_name} facing {sec_name}")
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


def save_as_jpeg(raw_bytes: bytes, fmt: str, out_path: Path) -> None:
    """Persist downloaded image bytes as a valid JPEG file."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "jpg":
        out_path.write_bytes(raw_bytes)
        return

    with tempfile.NamedTemporaryFile(suffix=f".{fmt}", delete=False) as tmp:
        tmp.write(raw_bytes)
        tmp_path = Path(tmp.name)

    try:
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(tmp_path), "-frames:v", "1", "-q:v", "2", str(out_path)],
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


def _parse_retry_after(err: urllib.error.HTTPError) -> float:
    """Extract wait seconds from Retry-After header or Pollinations JSON error body."""
    try:
        ra = err.headers.get("Retry-After") if err.headers else None
        if ra:
            return max(2.0, min(90.0, float(ra)))
    except ValueError:
        pass
    try:
        body = err.read().decode("utf-8", "replace")
        m = re.search(r"Retry after\s+(\d+(?:\.\d+)?)\s*s", body, flags=re.IGNORECASE)
        if m:
            return max(2.0, min(90.0, float(m.group(1))))
    except Exception:
        pass
    return FREE_COOLDOWN_SEC


def _wait_cooldown(rate_state: dict, has_api_key: bool) -> None:
    """Respect Pollinations free-tier cooldown before issuing the next HTTP request."""
    if has_api_key:
        return
    now = time.monotonic()
    next_ts = rate_state.get("next_ts", 0.0)
    if next_ts > now:
        wait_s = next_ts - now
        print(f"[generate_anime_shots] Waiting {wait_s:.0f}s for Pollinations free-tier cooldown...", flush=True)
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
) -> str:
    """Download an anime frame from Pollinations.ai (flux with turbo fallback)."""
    encoded = urllib.parse.quote(prompt, safe="")
    models_and_retries = [
        ("flux", 3, timeout_sec),
        ("turbo", 3, max(45, timeout_sec - 15)),
    ]
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TheManhwaVault/2.0",
        "Accept": "image/jpeg,image/png,image/webp,image/*,*/*;q=0.8",
    }
    api_key = os.environ.get("POLLINATIONS_API_KEY", "").strip()
    has_api_key = bool(api_key)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    last_err = None
    for model, attempts, t_out in models_and_retries:
        for attempt in range(1, attempts + 1):
            _wait_cooldown(rate_state, has_api_key)
            url = (
                f"https://image.pollinations.ai/prompt/{encoded}"
                f"?width={width}&height={height}&model={model}&nologo=true&seed={seed}"
            )
            req = urllib.request.Request(url, headers=headers)
            rate_state["next_ts"] = time.monotonic() + FREE_COOLDOWN_SEC
            try:
                with urllib.request.urlopen(req, timeout=t_out) as resp:
                    status = getattr(resp, "status", 200)
                    data = resp.read()
                if status != 200:
                    raise RuntimeError(f"HTTP {status}")
                fmt = detect_image_format(data)
                if not fmt:
                    raise RuntimeError(f"Non-image payload ({len(data)} bytes)")
                save_as_jpeg(data, fmt, out_path)
                rate_state["next_ts"] = time.monotonic() + FREE_COOLDOWN_SEC
                return model
            except urllib.error.HTTPError as exc:
                last_err = exc
                if exc.code in (402, 429):
                    wait_s = _parse_retry_after(exc) + 2.0
                    rate_state["next_ts"] = time.monotonic() + wait_s
                    print(
                        f"[generate_anime_shots] Rate-limited on {out_path.name} "
                        f"({model}, attempt {attempt}/{attempts}, HTTP {exc.code}); retry in {wait_s:.0f}s",
                        flush=True,
                    )
                    if has_api_key:
                        time.sleep(min(wait_s, 15.0))
                else:
                    print(
                        f"[generate_anime_shots] WARN {out_path.name} ({model}, attempt {attempt}/{attempts}): HTTP {exc.code}",
                        flush=True,
                    )
                    if has_api_key:
                        time.sleep(3.0 * attempt)
            except (urllib.error.URLError, TimeoutError, http.client.HTTPException, RuntimeError, OSError) as exc:
                last_err = exc
                print(
                    f"[generate_anime_shots] WARN {out_path.name} ({model}, attempt {attempt}/{attempts}): {exc}",
                    flush=True,
                )
                if has_api_key:
                    time.sleep(3.0 * attempt)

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

    shot_scenes = []
    char_shot_paths = {}
    saved_shots = []
    recycle_index = 0
    rate_state = {"next_ts": 0.0}

    for idx, shot in enumerate(shots):
        prompt = build_shot_prompt(script_data, shot, idx, width=width, height=height)
        seed = seed_base + idx * 137 + 17
        out_path = shots_dir / f"shot_{idx}.jpg"
        char_key = str(shot.get("character_key") or script_data.get("lead_character_key") or "protagonist").strip()

        print(f"[generate_anime_shots] Generating shot_{idx}.jpg (preset={shot.get('preset', 'panelAction')})...", flush=True)
        if offline:
            accent = (char_meta.get(char_key) or {}).get("accent_color") or "#38BDF8"
            render_fallback_anime_card_jpeg(out_path, idx, shot.get("headline") or series_name, accent, width=width, height=height)
            model_used = "procedural-offline"
        else:
            try:
                model_used = fetch_pollinations_shot(
                    prompt,
                    seed,
                    out_path,
                    rate_state,
                    width=width,
                    height=height,
                    saved_shots=saved_shots,
                    recycle_index=recycle_index,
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

    # Build clean character entries backed ONLY by freshly generated shot images (never assets/characters/)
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
            "source_layer": "pollinations_episode_shots",
            "primary_path": paths[0],
            "variant_paths": paths,
        }

    manifest = {
        **existing_manifest,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "series_name": series_name,
        "cover_path": all_shot_paths[0],
        "cover_source": "pollinations_shot_0",
        "characters": characters,
        "shot_scenes": shot_scenes,
    }

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"[generate_anime_shots] Updated {manifest_path} with {len(shot_scenes)} shot_scenes", flush=True)
    return manifest


def main():
    parser = argparse.ArgumentParser(description="Generate per-shot 9:16 anime illustrations via Pollinations.ai")
    parser.add_argument("--script", default=str(DEFAULT_SCRIPT_PATH), help="Path to data/script.json")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST_PATH), help="Path to data/assets_manifest.json")
    parser.add_argument("--out-dir", default=str(DEFAULT_SHOTS_DIR), help="Directory for cache/episode_shots")
    parser.add_argument(
        "--allow-fallback",
        action="store_true",
        help="Allow procedural dark anime backdrop fallback if Pollinations.ai is unreachable",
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
