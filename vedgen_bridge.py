import json
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
VEDGEN_DIR = ROOT_DIR / "external" / "vedGen"
LOCAL_VAULT_DIR = ROOT_DIR / "assets" / "characters"
DEFAULT_OUT_PLAN = ROOT_DIR / "data" / "vedgen_plan.json"


def _list_character_scenes(char_key):
    if not LOCAL_VAULT_DIR.exists():
        return []
    exts = (".png", ".jpg", ".jpeg", ".webp")
    key_low = str(char_key or "").lower()
    primary = []
    variants = []
    for ext in exts:
        exact = LOCAL_VAULT_DIR / f"{key_low}{ext}"
        if exact.exists() and exact.stat().st_size > 0:
            primary.append(str(exact.resolve()))
    for p in sorted(LOCAL_VAULT_DIR.iterdir()):
        if not p.is_file() or p.suffix.lower() not in exts:
            continue
        stem = p.stem.lower()
        if stem.startswith(f"{key_low}_"):
            suffix = stem[len(key_low) + 1 :]
            if suffix.isdigit() and p.stat().st_size > 0:
                variants.append(str(p.resolve()))
    return primary + variants


def detect_vedgen_status():
    repo_present = VEDGEN_DIR.exists() and any(VEDGEN_DIR.iterdir()) if VEDGEN_DIR.exists() else False
    has_gpu = bool(os.environ.get("CUDA_VISIBLE_DEVICES", "").strip()) or os.path.exists("/usr/local/cuda")
    comfy_url = os.environ.get("COMFYUI_URL", "").strip()
    return {
        "repo_present": repo_present,
        "vedgen_path": str(VEDGEN_DIR),
        "has_gpu": has_gpu,
        "comfyui_configured": bool(comfy_url),
        "mode": "gpu_comfyui_bridge" if (repo_present and has_gpu and comfy_url) else "cpu_storyboard_motion_bridge",
    }


def build_vedgen_plan(script_data, out_plan_path=DEFAULT_OUT_PLAN):
    status = detect_vedgen_status()
    shots = script_data.get("shots") or []
    lines = script_data.get("lines") or []
    count = max(len(shots), len(lines))

    motion_styles = [
        "anime_pan_left_push",
        "anime_pan_right_drift",
        "anime_dramatic_zoom_in",
        "anime_pull_back_reveal",
    ]

    scene_tracks = []
    for idx in range(count):
        shot = shots[idx] if idx < len(shots) and isinstance(shots[idx], dict) else {}
        char_key = str(shot.get("character_key") or script_data.get("lead_character_key") or "zhang_yi").strip()
        line_text = str(lines[idx]).strip() if idx < len(lines) else ""
        pool = _list_character_scenes(char_key)
        assigned_scene = pool[idx % len(pool)] if pool else None

        scene_tracks.append({
            "shot_index": idx,
            "character_key": char_key,
            "preset": shot.get("preset") or "panelAction",
            "motion_style": motion_styles[idx % len(motion_styles)],
            "narration": line_text,
            "keyframe_path": assigned_scene,
            "pool_count": len(pool),
        })

    plan = {
        "bridge": "HarisUmer/vedGen",
        "status": status,
        "series_name": script_data.get("series_name") or "",
        "part": script_data.get("part") or "",
        "scene_count": count,
        "scenes": scene_tracks,
    }

    out_path = Path(out_plan_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return plan


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Bridge HarisUmer/vedGen storyboard & scene plan into The Manhwa Vault")
    parser.add_argument("--script", default=str(ROOT_DIR / "data" / "script.json"), help="Input script.json path")
    parser.add_argument("--out", default=str(DEFAULT_OUT_PLAN), help="Output vedgen_plan.json path")
    args = parser.parse_args()

    script_path = Path(args.script)
    if not script_path.exists():
        print(f"[vedgen_bridge] Missing script file: {script_path}", file=sys.stderr)
        sys.exit(1)

    script_data = json.loads(script_path.read_text(encoding="utf-8"))
    plan = build_vedgen_plan(script_data, args.out)
    print(
        f"[vedgen_bridge] Built {plan['scene_count']} shot(s) via {plan['status']['mode']} "
        f"(repo_present={plan['status']['repo_present']}) -> {args.out}"
    )


if __name__ == "__main__":
    main()
