# The Manhwa Vault — Automated Shorts Engine

Automated cloud YouTube Shorts production pipeline for **The Manhwa Vault** (`@ManhwaVaultDaily`).

Produces 9:16 vertical (`1080x1920`, `30 FPS`, `30–42s`) dark anime/manhwa lore Shorts part-by-part with:
- High-retention 3-stage scripting (2-second scroll-stopper hook, single-beat escalation, mid-video silent twist re-hook, seamless grammatical infinite loop)
- Broadcast-mastered voiceover (`edge-tts` `en-US-AndrewNeural` with `gTTS`/`espeak` fallback, sidechain-ducked dark tension score, heartbeat/drop/whoosh SFX)
- Full-screen 2.5D motion compositor (`compositor.html` + multi-worker headless Chrome + FFmpeg) with YouTube Shorts UI safe-zone captions, animated hook stamps, manga SFX pops, series part badges, and retention progress bar
- Per-episode YouTube SEO titles (mobile-safe hook placement), dynamic fandom hashtags, series playlist binge links, automated series playlists, and polarizing debate comments

---

## Architecture Overview

| Component | Purpose |
| --- | --- |
| `orchestrate.py` | Google Sheets queue, Next-Part Memory, US Eastern (`America/New_York`) daily cap, Gemini script director (`google-genai`) with analytics hook feedback, series playlist & YouTube upload engine |
| `voice.py` | `edge-tts` word-boundary synthesis, silence trimming, tight loop padding, FFmpeg broadcast voice mastering + multi-style dark anime/phonk BGM (`assets/bgm/` or built-in synth) + synced micro-SFX |
| `scripts/generate_anime_shots.py` | Per-shot 9:16 dark manhwa/anime scene generation (`Pollinations.ai` Flux/Turbo with coherent character visual anchors + fallback recycling) |
| `scripts/sync_analytics.py` | Syncs YouTube Shorts Views, Likes, Comments, and Engagement % into `published.json` and Google Sheets (`Performance` tab) |
| `long_saga.py` | 16:9 (`1920x1080`, `24 FPS`) Long-Form Complete Arc/Chapter Movie orchestrator with automatic YouTube Chapters & `1280x720` thumbnail |
| `long_compositor.html` | 16:9 widescreen anime documentary compositor (chapter slates, diagonal clash splits, cinematic subtitles, 1280x720 thumbnail) |
| `assets/long_sagas_catalog.json` | Curated chapter/arc roadmap for *Global Freeze* Long-Form Saga Movies (`Arc 1`–`Arc 4`) |
| `assets/character_registry.json` | Canonical character registry with aliases, theme accents, and visual consistency descriptors |
| `assets/character_engine.mjs` | AniList / Jikan / local cache fallback asset resolver |
| `compositor.html` | 9:16 HTML5 Canvas anime motion compositor (diagonal `characterClash` VS split-screens, 2s visual sub-cuts, safe-zone pop-in captions, animated hook stamps, manga SFX pops, progress bar, cover thumbnail renderer) |
| `render.mjs` | Multi-worker headless Chromium pool (`WORKERS=2`) piping JPEG frames into FFmpeg (`libx264`, `yuv420p`) muxed with mastered AAC audio |
| `scripts/get_youtube_token.py` | Local OAuth2 helper for generating `GOOGLE_REFRESH_TOKEN` with upload, playlist, and comment scopes |
| `scripts/check_secrets.py` | Secret-leak guard run in CI to verify no credentials or private key files are tracked |
| `.github/workflows/daily-shorts.yml` | US peak-hour GitHub Actions cron schedule (`schedule` + `workflow_dispatch`) |
| `.github/workflows/long-saga.yml` | Weekly Sunday `2:00 PM EST` & on-demand 16:9 Complete Arc/Chapter Movie workflow |
| `.github/workflows/sync-analytics.yml` | Daily YouTube Shorts metrics sync workflow updating `published.json` & `Performance` Sheet tab |

---

## Google Sheet Schema (`Shorts Topics`)

Create a Google Sheet tab named `Shorts Topics` (or set repo variable `SHORTS_SHEET_TAB`) with columns `A:L`:

| Col | Header | Example |
| --- | --- | --- |
| `A` | `Sr. No.` | `1` |
| `B` | `Series Name` | `Global Freeze: I Created an Apocalypse Shelter` |
| `C` | `Part` | `Part 1 of 12` |
| `D` | `Topic` | `How Betrayal in a -70°C Ice Age Awakened Zhang Yi's Spatial Power` |
| `E` | `Category` | `Global Freeze Saga` |
| `F` | `Year` | `2023` |
| `G` | `Status` | `Pending` |
| `H` | `Notes` | `Zhang Yi is killed by neighbors he saved, then reborn 1 month early...` |
| `I` | `Primary Characters` | `Zhang Yi, Greedy Neighbors` |
| `J` | `YouTube_ID` | *(filled automatically)* |
| `K` | `YouTube_URL` | *(filled automatically)* |
| `L` | `Published_At` | *(filled automatically in EST/EDT)* |

---

## Security & Public Repository Setup

This repository is safe to run **publicly** on GitHub (which also unlocks unlimited free standard GitHub Actions runner minutes) as long as all credentials stay strictly inside **GitHub Repository Secrets**:

Add these under **Settings -> Secrets and variables -> Actions -> Secrets**:

- `GEMINI_API_KEY` — Google Gemini API key
- `SHORTS_SHEET_ID` — Google Spreadsheet ID
- `GOOGLE_SERVICE_ACCOUNT_JSON` — Full JSON content of your Google Service Account (shared as Editor on your Sheet)
- `GOOGLE_CLIENT_ID` — Google Cloud OAuth 2.0 Client ID (Desktop app)
- `GOOGLE_CLIENT_SECRET` — Google Cloud OAuth 2.0 Client Secret
- `GOOGLE_REFRESH_TOKEN` — Refresh token generated for **The Manhwa Vault** YouTube channel
- `POLLINATIONS_API_KEY` *(optional)* — Removes the free-tier 47s cooldown between generated anime frames

> **Important Security Rules:**
> - Never commit `.env`, `client_secret*.json`, `service_account*.json`, or token files.
> - Keep workflows triggered only by `schedule` and `workflow_dispatch` (never `pull_request_target`), so forks cannot access secrets.
> - To enable custom thumbnails via the YouTube Data API (`thumbnails.set`), verify your YouTube channel phone number under **YouTube Studio -> Settings -> Channel -> Feature eligibility -> Intermediate features**.

### Generate `GOOGLE_REFRESH_TOKEN`

```bash
pip install -r requirements.txt
python scripts/get_youtube_token.py --client-secrets client_secret.json
```

Authorize using the Google account/Brand Account that owns **The Manhwa Vault**, then save the printed values into **GitHub Repository Secrets**.

---

## Schedule & Controls

- **Scheduled Slots (US Eastern Peak):**
  - `0 22 * * *` -> 5:00 PM EST (3:30 AM IST)
  - `30 1 * * *` -> 8:30 PM EST (7:00 AM IST)
- **Daily Cap:** Enforces `MAX_SHORTS_PER_DAY=2` per US Eastern (`America/New_York`) date in `published.json` (bypassed when `DRY_RUN=true` or `SR_NO` is explicitly set).
- **Manual Workflow Dispatch Inputs:**
  - `sr_no`: Render/publish an exact `Sr. No.` row.
  - `privacy_status`: `public`, `unlisted`, or `private`.
  - `dry_run`: Generate script, audio, video, and thumbnail artifacts without uploading or updating the Sheet.

---

## Local Verification & Offline Smoke Test

```bash
pip install -r requirements.txt
npm install

# Run secret audit + full offline end-to-end smoke test
python scripts/check_secrets.py
python orchestrate.py --offline-smoke
```

Outputs `output/short.mp4` (`1080x1920`, `30 FPS`) and `output/thumbnail.jpg`.
