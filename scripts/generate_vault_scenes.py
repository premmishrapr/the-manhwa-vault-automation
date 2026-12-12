import argparse
import os
import subprocess
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT_DIR / "assets" / "characters"


def run_ffmpeg(args, label):
    proc = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed:\n{proc.stderr.strip()}")


def _scene_filter(scene_idx):
    """
    Build 1080x1920 multi-layer anime/manhwa keyframe visual using FFmpeg filters:
    - Layered sky/atmosphere + directional light shafts/rings
    - Silhouette horizon / tactical grid / energy core depth
    - Crisp anime contrast + subtle film grain + vignette
    """
    if scene_idx == 1:
        # Scene 1: Frozen Blizzard & Warm Survival Core
        return (
            "color=c=#050b18:s=1080x1920:d=0.1,"
            "geq="
            "r='clip(18+48*exp(-((Y-1380)^2)/260000)*exp(-((X-540)^2)/320000)+28*sin(X*0.008+Y*0.004),0,255)':"
            "g='clip(36+52*exp(-((Y-1380)^2)/260000)*exp(-((X-540)^2)/320000)+42*cos(X*0.006-Y*0.005),0,255)':"
            "b='clip(78+95*(1-Y/1920)+55*sin(Y*0.007),0,255)',"
            "drawgrid=width=90:height=180:thickness=2:color=#e0f2fe@0.09,"
            "geq="
            "r='clip(R(X,Y)+70*gt(abs(sin((X*0.75+Y*0.35)*0.025+(X-Y)*0.004)),0.985),0,255)':"
            "g='clip(G(X,Y)+85*gt(abs(sin((X*0.75+Y*0.35)*0.025+(X-Y)*0.004)),0.985),0,255)':"
            "b='clip(B(X,Y)+105*gt(abs(sin((X*0.75+Y*0.35)*0.025+(X-Y)*0.004)),0.985),0,255)',"
            "drawbox=x=0:y=1420:w=1080:h=500:color=#040812@0.85:t=fill,"
            "drawbox=x=44:y=56:w=992:h=1808:color=#38bdf8@0.35:t=3,"
            "eq=contrast=1.22:saturation=1.28:brightness=0.02,vignette=PI/4.2,format=rgba"
        )

    if scene_idx == 2:
        # Scene 2: Tactical Bunker Radar & Crimson Alert Grid
        return (
            "color=c=#090407:s=1080x1920:d=0.1,"
            "geq="
            "r='clip(38+125*exp(-((hypot(X-540,Y-860)-340)^2)/18000)+45*sin(Y*0.015),0,255)':"
            "g='clip(10+26*exp(-((hypot(X-540,Y-860)-340)^2)/18000),0,255)':"
            "b='clip(18+42*exp(-((hypot(X-540,Y-860)-560)^2)/24000),0,255)',"
            "drawgrid=width=108:height=108:thickness=2:color=#fb7185@0.16,"
            "drawbox=x=120:y=360:w=840:h=1020:color=#f43f5e@0.22:t=3,"
            "drawbox=x=150:y=390:w=780:h=6:color=#fda4af@0.35:t=fill,"
            "drawbox=x=150:y=1344:w=780:h=6:color=#fda4af@0.35:t=fill,"
            "gblur=sigma=2.2,eq=contrast=1.25:saturation=1.32,vignette=PI/3.8,format=rgba"
        )

    if scene_idx == 3:
        # Scene 3: Spatial Storage Vortex & Dimensional Rift
        return (
            "color=c=#060412:s=1080x1920:d=0.1,"
            "geq="
            "r='clip(24+110*exp(-((hypot(X-540,Y-840)-260)^2)/14000)+65*abs(sin(atan2(Y-840,X-540)*6)),0,255)':"
            "g='clip(16+95*exp(-((hypot(X-540,Y-840)-410)^2)/20000)+55*abs(cos(atan2(Y-840,X-540)*4)),0,255)':"
            "b='clip(58+165*exp(-((X-540)^2+(Y-840)^2)/190000)+80*cos(hypot(X-540,Y-840)*0.03),0,255)',"
            "gblur=sigma=3.5,eq=contrast=1.24:saturation=1.35:brightness=0.02,vignette=PI/4.0,format=rgba"
        )

    # Scene 4: Wasteland Ridge & Dawn Horizon Rim
    return (
        "color=c=#040914:s=1080x1920:d=0.1,"
        "geq="
        "r='clip(14+55*exp(-((Y-1020)^2)/95000)+32*sin(X*0.005),0,255)':"
        "g='clip(34+92*exp(-((Y-1020)^2)/95000)+45*cos(X*0.004+Y*0.003),0,255)':"
        "b='clip(68+115*(1-Y/1920)+50*sin(Y*0.006),0,255)',"
        "geq="
        "r='clip(R(X,Y)*(1-gt(Y,1040+140*sin(X*0.007)+85*cos(X*0.017)))+8*gt(Y,1040+140*sin(X*0.007)+85*cos(X*0.017)),0,255)':"
        "g='clip(G(X,Y)*(1-gt(Y,1040+140*sin(X*0.007)+85*cos(X*0.017)))+14*gt(Y,1040+140*sin(X*0.007)+85*cos(X*0.017)),0,255)':"
        "b='clip(B(X,Y)*(1-gt(Y,1040+140*sin(X*0.007)+85*cos(X*0.017)))+26*gt(Y,1040+140*sin(X*0.007)+85*cos(X*0.017)),0,255)',"
        "gblur=sigma=1.8,eq=contrast=1.22:saturation=1.26,vignette=PI/4.0,format=rgba"
    )


def build_scenes(char_key="zhang_yi", out_dir=OUT_DIR, force=False):
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    key = str(char_key or "zhang_yi").strip().lower()

    targets = [
        (f"{key}.png", 1),
        (f"{key}_2.png", 2),
        (f"{key}_3.png", 3),
        (f"{key}_4.png", 4),
    ]

    created = []
    for filename, scene_idx in targets:
        out_path = target_dir / filename
        if out_path.exists() and out_path.stat().st_size > 0 and not force:
            created.append(str(out_path))
            continue

        run_ffmpeg(
            [
                "-vf",
                _scene_filter(scene_idx),
                "-frames:v",
                "1",
                str(out_path),
            ],
            f"generate anime scene {filename}",
        )
        created.append(str(out_path))

    return created


def main():
    parser = argparse.ArgumentParser(description="Generate local 9:16 anime/manhwa scene keyframes into assets/characters")
    parser.add_argument("--character", default="zhang_yi", help="Character key (default: zhang_yi)")
    parser.add_argument("--out-dir", default=str(OUT_DIR), help="Output directory")
    parser.add_argument("--force", action="store_true", help="Overwrite existing scene files")
    args = parser.parse_args()

    files = build_scenes(args.character, args.out_dir, force=args.force)
    print(f"[generate_vault_scenes] Ready {len(files)} scene(s) for '{args.character}' in {args.out_dir}")
    for f in files:
        print(f"  - {f}")


if __name__ == "__main__":
    main()
