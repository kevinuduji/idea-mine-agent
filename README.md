# idea-mine-agent

The engine behind Idea Mine: agents that collect short-form videos, learn what works, and test it against real posts. Idea Mine (the claude.ai artifact) stays the dashboard and reads from Supabase.

| Agent | Milestone | Status |
|---|---|---|
| Scout: daily TikTok collection into Supabase | M1 | collection live; candidate flags next |
| MCP server (`collect_creator`, `collect_hashtag`, `get_new_outliers`) | M2 | planned |
| Analyst | M3 | planned |
| Post Mortem | M4 | planned |

## Scout

Runs on GitHub Actions every morning (`.github/workflows/scout.yml`, 10:41 UTC).

1. Queues every active `watchlist` row (creators, hashtags) in `scrape_queue`.
2. Lists each creator's latest 30 posts with yt-dlp, refreshes their counts (`video_metrics` keeps daily snapshots) and the creator's median views.
3. Queues the newest uncollected posts (`max_per_run` per creator, 40 per run total).
4. For each queued post: page JSON for metadata, TikTok's own captions when present (else download + faster-whisper `small`), a 360px WebP thumbnail in the `thumbnails` bucket, and scriptbreak's breakdown (hook, first sentence, ending, words, wpm). The MP4 is deleted right after.
5. Recomputes `outlier_score = views / creator median` (median of posts at least 3 days old).

The transcript core is ported from `transcriber/scriptbreak.py`: same media format, Whisper settings, junk filter and breakdown, minus the Flask UI and SQLite.

### Run it by hand

| Want | Do |
|---|---|
| Collect specific videos now | Actions > scout > Run workflow, paste URLs; or put URLs in `scout/run.txt` and push |
| Test without Supabase | first line of `scout/run.txt` = `dry-run` (report lands in the run's `scout-out` artifact) |
| Load the old transcriber data | first line = `import` (95 transcripts from `seed/transcripts_db.json`) |
| Watch a creator or hashtag | `insert into watchlist (kind, value) values ('creator', 'handle')` or `('hashtag', 'tag')` |
| Locally | `pip install -r requirements.txt`, set `SUPABASE_URL` + `SUPABASE_SECRET_KEY`, `python -m scout.run` |

### Free tiers

| Piece | Limit | How Scout stays under |
|---|---|---|
| GitHub Actions (private repo) | 2,000 min/month | ~5 to 12 min/run; captions skip Whisper; 40 videos/run cap |
| Supabase database | 500 MB | text + metadata only; worker stops collecting at 450 MB (`scout_usage()`) |
| Supabase storage | 1 GB | one ~10 KB thumbnail per video, no MP4s; stops at 900 MB |
| Supabase pausing | 7 idle days | daily writes keep it active |

## Probe

`probe/` checked whether TikTok blocks GitHub-hosted runners (Azure IPs). It does not: metadata, downloads, thumbnails, captions, profile listing and hashtag pages all worked from two runners. Results live on the `probe-results` branch.

## Layout

- `scout/` worker (`run.py` orchestration, `tiktok.py` access, `transcribe.py` scriptbreak port, `supa.py` REST client)
- `supabase/migrations/` schema (tables, queue functions, thumbnails bucket, watchlist seed)
- `seed/` export of the old `transcripts.db`
- `probe/` blocking test
