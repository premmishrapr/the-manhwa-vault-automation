"""Sync YouTube Shorts views/likes/comments into published.json and Google Sheets 'Performance' tab."""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from orchestrate import (  # noqa: E402
    EST_TZ,
    PUBLISHED_PATH,
    build_sheets_service,
    build_youtube_service,
    load_published_records,
)

PERFORMANCE_HEADERS = [
    "Rank",
    "Sr. No.",
    "Series Name",
    "Part",
    "Topic",
    "Views",
    "Likes",
    "Comments",
    "Engagement %",
    "YouTube_URL",
    "Last Synced (EST)",
]


def fetch_video_statistics(youtube, video_ids):
    stats_map = {}
    unique_ids = [vid for vid in dict.fromkeys(video_ids) if vid]
    for i in range(0, len(unique_ids), 50):
        batch = unique_ids[i : i + 50]
        resp = youtube.videos().list(part="statistics", id=",".join(batch)).execute()
        for item in resp.get("items") or []:
            vid = item.get("id", "")
            raw_stats = item.get("statistics") or {}
            views = int(raw_stats.get("viewCount") or 0)
            likes = int(raw_stats.get("likeCount") or 0)
            comments = int(raw_stats.get("commentCount") or 0)
            eng_pct = round(((likes + comments) / views) * 100.0, 2) if views > 0 else 0.0
            stats_map[vid] = {
                "views": views,
                "likes": likes,
                "comments": comments,
                "engagement_pct": eng_pct,
            }
    return stats_map


def ensure_sheet_tab_exists(sheets_service, sheet_id, tab_name):
    meta = sheets_service.spreadsheets().get(spreadsheetId=sheet_id).execute()
    existing_titles = {
        str(s.get("properties", {}).get("title") or "").strip()
        for s in (meta.get("sheets") or [])
    }
    if tab_name in existing_titles:
        return
    sheets_service.spreadsheets().batchUpdate(
        spreadsheetId=sheet_id,
        body={"requests": [{"addSheet": {"properties": {"title": tab_name}}}]},
    ).execute()
    print(f"[sync_analytics] Created Google Sheet tab '{tab_name}'")


def sync_performance_sheet(sheets_service, sheet_id, tab_name, records, sync_ts):
    ensure_sheet_tab_exists(sheets_service, sheet_id, tab_name)
    ranked = sorted(records, key=lambda r: int(r.get("views") or 0), reverse=True)
    rows = [PERFORMANCE_HEADERS]
    for idx, rec in enumerate(ranked, start=1):
        vid = str(rec.get("youtube_id") or "").strip()
        clean_url = f"https://www.youtube.com/shorts/{vid}" if vid else str(rec.get("youtube_url") or "")
        rows.append([
            idx,
            str(rec.get("sr_no") or ""),
            str(rec.get("series_name") or ""),
            str(rec.get("part") or ""),
            str(rec.get("topic") or ""),
            int(rec.get("views") or 0),
            int(rec.get("likes") or 0),
            int(rec.get("comments") or 0),
            f"{float(rec.get('engagement_pct') or 0.0):.2f}%",
            clean_url,
            str(rec.get("stats_updated_at_est") or sync_ts),
        ])

    sheets_service.spreadsheets().values().clear(
        spreadsheetId=sheet_id,
        range=f"'{tab_name}'!A:Z",
    ).execute()
    sheets_service.spreadsheets().values().update(
        spreadsheetId=sheet_id,
        range=f"'{tab_name}'!A1",
        valueInputOption="USER_ENTERED",
        body={"values": rows},
    ).execute()
    print(f"[sync_analytics] Updated '{tab_name}' tab with {len(ranked)} ranked episode(s).")


def sync_analytics(dry_run=False, performance_tab="Performance"):
    records = load_published_records()
    if not records:
        print("[sync_analytics] No published records found; nothing to sync.")
        return records

    now_est = datetime.now(EST_TZ).strftime("%Y-%m-%d %H:%M:%S %Z")
    video_ids = [str(r.get("youtube_id") or "").strip() for r in records if r.get("youtube_id")]

    if dry_run:
        print(f"[sync_analytics] DRY RUN: {len(video_ids)} published video IDs loaded from {PUBLISHED_PATH.name}")
        return records

    youtube = build_youtube_service()
    stats_map = fetch_video_statistics(youtube, video_ids)

    updated_count = 0
    for rec in records:
        vid = str(rec.get("youtube_id") or "").strip()
        if not vid:
            continue
        rec["youtube_url"] = f"https://www.youtube.com/shorts/{vid}"
        if vid in stats_map:
            rec.update(stats_map[vid])
            rec["stats_updated_at_est"] = now_est
            updated_count += 1

    PUBLISHED_PATH.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    print(f"[sync_analytics] Refreshed stats for {updated_count}/{len(records)} video(s) -> {PUBLISHED_PATH.name}")

    sheet_id = os.environ.get("SHORTS_SHEET_ID", "").strip()
    if sheet_id and os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip():
        sheets_service = build_sheets_service()
        sync_performance_sheet(sheets_service, sheet_id, performance_tab, records, now_est)
    else:
        print("[sync_analytics] SHORTS_SHEET_ID or GOOGLE_SERVICE_ACCOUNT_JSON unset; skipped Sheet sync.")

    return records


def main():
    parser = argparse.ArgumentParser(description="Sync YouTube video metrics into published.json and Google Sheets")
    parser.add_argument("--dry-run", action="store_true", help="Inspect published.json without remote API calls")
    parser.add_argument("--tab", default=os.environ.get("PERFORMANCE_SHEET_TAB", "Performance"))
    args = parser.parse_args()
    sync_analytics(dry_run=args.dry_run, performance_tab=args.tab)


if __name__ == "__main__":
    main()
