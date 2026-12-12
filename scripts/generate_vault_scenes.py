import argparse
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
    if scene_idx == 1:
        return (
            "color=c=#050b18:s=1080x1920:d=0.1,"
            "geq="
            "r='clip(24+65*sin(X*0.008)+35*cos(Y*0.005),0,255)':"
            "g='clip(48+70*cos(X*0.006)+30*sin(Y*0.007),0,255)':"
            "b='clip(95+95*sin(Y*0.006)+40*cos(X*0.004),0,255)',"
            "drawgrid=width=96:height=192:thickness=2:color=#e0f2fe@0.10,"
            "drawbox=x=0:y=1420:w=1080:h=500:color=#040812@0.85:t=fill,"
            "drawbox=x=44:y=56:w=992:h=1808:color=#38bdf8@0.35:t=3,"
            "eq=contrast=1.20:saturation=1.25,vignette=PI/4,format=rgba"
        )

    if scene_idx == 2:
        return (
            "color=c=#090407:s=1080x1920:d=0.1,"
            "geq="
            "r='clip(55+110*sin(X*0.012)+45*cos(Y*0.010),0,255)':"
            "g='clip(14+28*cos(X*0.009),0,255)':"
            "b='clip(24+55*sin(Y*0.008),0,255)',"
            "drawgrid=width=108:height=108:thickness=2:color=#fb7185@0.16,"
            "drawbox=x=120:y=360:w=840:h=1020:color=#f43f5e@0.22:t=3,"
            "drawbox=x=150:y=390:w=780:h=6:color=#fda4af@0.35:t=fill,"
            "drawbox=x=150:y=1344:w=780:h=6:color=#fda4af@0.35:t=fill,"
            "gblur=sigma=2.0,eq=contrast=1.22:saturation=1.28,vignette=PI/3.8,format=rgba"
        )

    if scene_idx == 3:
        return (
            "color=c=#060412:s=1080x1920:d=0.1,"
            "geq="
            "r='clip(35+95*sin((X-540)*0.014)*cos((Y-840)*0.014),0,255)':"
            "g='clip(24+85*cos((X-540)*0.011)+40*sin((Y-840)*0.012),0,255)':"
            "b='clip(85+135*sin((X+Y)*0.007),0,255)',"
            "drawgrid=width=120:height=120:thickness=2:color=#a855f7@0.12,"
            "gblur=sigma=2.5,eq=contrast=1.22:saturation=1.30,vignette=PI/4,format=rgba"
        )

    return (
        "color=c=#040914:s=1080x1920:d=0.1,"
        "geq="
        "r='clip(18+65*cos(Y*0.006)+35*sin(X*0.005),0,255)':"
        "g='clip(42+95*sin(X*0.007)+35*cos(Y*0.004),0,255)':"
        "b='clip(82+110*cos(X*0.005+Y*0.004),0,255)',"
        "drawbox=x=0:y=1080:w=1080:h=840:color=#060b16@0.72:t=fill,"
        "drawbox=x=44:y=56:w=992:h=1808:color=#22d3ee@0.28:t=3,"
        "gblur=sigma=1.8,eq=contrast=1.20:saturation=1.24,vignette=PI/4,format=rgba"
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
