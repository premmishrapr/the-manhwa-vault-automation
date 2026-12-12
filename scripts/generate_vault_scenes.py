import argparse
import os
import subprocess
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT_DIR / "assets" / "characters"


def run_ffmpeg(args, label):
    proc = subprocess.run(["ffmpeg", "-y", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed:\n{proc.stderr.strip()}")


def build_scenes(char_key="zhang_yi", out_dir=OUT_DIR, force=False):
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    key = str(char_key or "zhang_yi").strip().lower()

    scenes = [
        (
            f"{key}.png",
            "0.25*sin(X/140)*cos(Y/180)+0.15*sin((X+Y)/90)",
            "geq=r='clip(180+75*sin(X*0.008)+40*cos(Y*0.005),0,255)':g='clip(110+65*cos(X*0.006)+35*sin(Y*0.007),0,255)':b='clip(150+95*sin(Y*0.006),0,255)',gblur=sigma=28,vignette=PI/4",
        ),
        (
            f"{key}_2.png",
            "0.20*sin(X/60)*sin(Y/60)",
            "geq=r='clip(190+60*sin(X*0.02)+30*sin(Y*0.02),0,255)':g='clip(45+35*cos(X*0.015),0,255)':b='clip(75+80*sin(Y*0.012),0,255)',drawgrid=width=120:height=120:thickness=2:color=white@0.12,gblur=sigma=10,vignette=PI/3.5",
        ),
        (
            f"{key}_3.png",
            "0.30*cos(hypot(X-540,Y-820)/55)",
            "geq=r='clip(75+95*sin(hypot(X-540,Y-820)*0.025),0,255)':g='clip(95+110*cos(atan2(Y-820,X-540)*6),0,255)':b='clip(210+45*sin(hypot(X-540,Y-820)*0.015),0,255)',gblur=sigma=14,vignette=PI/4",
        ),
        (
            f"{key}_4.png",
            "0.18*cos(X/120)+0.18*sin(Y/150)",
            "geq=r='clip(55+60*cos(Y*0.006),0,255)':g='clip(135+85*sin(X*0.007),0,255)':b='clip(195+60*cos(X*0.005+Y*0.004),0,255)',gblur=sigma=18,vignette=PI/3.8",
        ),
    ]

    created = []
    for filename, _, vf_expr in scenes:
        out_path = target_dir / filename
        if out_path.exists() and out_path.stat().st_size > 0 and not force:
            created.append(str(out_path))
            continue
        run_ffmpeg(
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=#070b14:s=1080x1920:d=0.1",
                "-vf",
                f"{vf_expr},eq=contrast=1.18:saturation=1.25,format=rgba",
                "-frames:v",
                "1",
                str(out_path),
            ],
            f"generate scene {filename}",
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
