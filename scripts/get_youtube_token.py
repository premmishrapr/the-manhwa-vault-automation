"""
Generate a YouTube OAuth2 refresh token for The Manhwa Vault Brand Account.

Usage:
1. Using environment variables (or interactive prompt if omitted):
       set GOOGLE_CLIENT_ID=...
       set GOOGLE_CLIENT_SECRET=...
       python scripts/get_youtube_token.py

2. Or using a downloaded Google OAuth Desktop client_secret JSON file:
       python scripts/get_youtube_token.py --client-secrets client_secret.json
"""

import argparse
import os
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

EXPECTED_CHANNEL_NAME = os.environ.get("EXPECTED_CHANNEL_NAME", "The Manhwa Vault").strip() or "The Manhwa Vault"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def main():
    parser = argparse.ArgumentParser(
        description="Obtain an offline YouTube OAuth2 refresh token for The Manhwa Vault"
    )
    parser.add_argument(
        "--client-secrets",
        default="",
        help="Optional path to downloaded Google Cloud OAuth 2.0 Desktop client_secret.json",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Local callback port (0 picks an available port automatically)",
    )
    args = parser.parse_args()

    if args.client_secrets:
        secrets_path = Path(args.client_secrets)
        if not secrets_path.exists():
            raise FileNotFoundError(f"Client secrets file not found: {secrets_path}")
        flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), scopes=SCOPES)
    else:
        client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
        client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
        if not client_id:
            client_id = input("Enter GOOGLE_CLIENT_ID: ").strip()
        if not client_secret:
            client_secret = input("Enter GOOGLE_CLIENT_SECRET: ").strip()
        if not (client_id and client_secret):
            raise RuntimeError("Both GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are required.")

        client_config = {
            "installed": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": ["http://localhost"],
            }
        }
        flow = InstalledAppFlow.from_client_config(client_config, scopes=SCOPES)

    print(f"\nOpening browser to authorize the '{EXPECTED_CHANNEL_NAME}' YouTube channel...")
    print(f"IMPORTANT: On the Google account/brand picker screen, select '{EXPECTED_CHANNEL_NAME}'!\n")

    creds = flow.run_local_server(
        port=args.port,
        access_type="offline",
        prompt="consent",
    )

    if not creds.refresh_token:
        raise RuntimeError(
            "No refresh_token returned. Revoke prior app access at https://myaccount.google.com/permissions "
            "and re-run with prompt='consent'."
        )

    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    channels_resp = youtube.channels().list(part="snippet", mine=True).execute()
    items = channels_resp.get("items") or []

    if items:
        channel_id = items[0].get("id", "<unknown>")
        channel_title = str(items[0].get("snippet", {}).get("title") or "").strip()
    else:
        channel_id = "<none>"
        channel_title = "<NO CHANNEL FOUND>"

    print("\n" + "=" * 68)
    print("  YOUTUBE OAUTH AUTHORIZATION COMPLETE")
    print("=" * 68)
    print(f"  Channel Title        : {channel_title}")
    print(f"  Channel ID           : {channel_id}")
    print("-" * 68)
    print(f"  GOOGLE_CLIENT_ID     : {creds.client_id}")
    print(f"  GOOGLE_CLIENT_SECRET : {creds.client_secret}")
    print(f"  GOOGLE_REFRESH_TOKEN : {creds.refresh_token}")
    print("=" * 68)

    if channel_title.lower() != EXPECTED_CHANNEL_NAME.lower():
        print(
            f"\nWARNING: Authenticated Channel Title {channel_title!r} does NOT match "
            f"{EXPECTED_CHANNEL_NAME!r}!\n"
            f"Do NOT save this token for production. Re-run 'python scripts/get_youtube_token.py' "
            f"and pick the '{EXPECTED_CHANNEL_NAME}' Brand Account on the Google account picker screen.\n"
        )
    else:
        print(f"\nVerified Brand Account match: {channel_title} ({channel_id}). Ready for GitHub Secrets!\n")


if __name__ == "__main__":
    main()
