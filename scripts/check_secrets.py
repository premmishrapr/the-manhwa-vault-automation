"""Verify tracked repository files contain no leaked credentials or secret files."""

import re
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

FORBIDDEN_FILENAMES = (
    ".env",
    "client_secret",
    "service_account",
    "credentials",
    "rare-ridge",
    "earth-616-automation",
)

FORBIDDEN_EXTENSIONS = (".pem", ".key", ".p12", ".pfx")

SECRET_PATTERNS = [
    ("Google API key", re.compile(r"AIza[0-9A-Za-z\-_]{28,}")),
    ("Google OAuth client secret", re.compile(r"GOCSPX-[0-9A-Za-z\-_]{16,}")),
    ("Google OAuth refresh token", re.compile(r"\b1//[0-9A-Za-z\-_]{25,}")),
    ("Google OAuth access token", re.compile(r"\bya29\.[0-9A-Za-z\-_\.]{25,}")),
    ("Private key header", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("GitHub classic PAT", re.compile(r"\bgh[pousr]_[0-9A-Za-z]{25,}")),
    ("GitHub fine-grained PAT", re.compile(r"\bgithub_pat_[0-9A-Za-z_]{25,}")),
    ("OpenAI/Stripe style key", re.compile(r"\bsk-(?:proj-|live-|test-)?[0-9A-Za-z\-_]{24,}")),
]


def list_tracked_files() -> list[Path]:
    proc = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=str(ROOT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace"))
    raw = proc.stdout.decode("utf-8", "replace")
    return [ROOT_DIR / p for p in raw.split("\0") if p]


def scan_repo() -> list[str]:
    findings: list[str] = []
    for path in list_tracked_files():
        rel = path.relative_to(ROOT_DIR).as_posix()
        low = rel.lower()

        if any(tok in low for tok in FORBIDDEN_FILENAMES) and not rel.startswith("scripts/check_secrets"):
            if rel not in {"README.md", "scripts/get_youtube_token.py"}:
                findings.append(f"Forbidden filename pattern in tracked file: {rel}")

        if low.endswith(FORBIDDEN_EXTENSIONS):
            findings.append(f"Forbidden key/certificate extension tracked: {rel}")

        if not path.is_file():
            continue
        if path.stat().st_size > 2 * 1024 * 1024:
            continue

        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        for label, regex in SECRET_PATTERNS:
            if regex.search(content):
                findings.append(f"Potential {label} detected in {rel}")

    return findings


def main() -> int:
    findings = scan_repo()
    if findings:
        print("[check_secrets] FAILED! Potential secret exposure detected:", file=sys.stderr)
        for item in findings:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print("[check_secrets] PASSED: zero leaked secrets or forbidden credential files in tracked tree.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
