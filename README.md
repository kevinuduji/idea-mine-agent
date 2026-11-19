# idea-mine-agent

The engine behind Idea Mine: agents that collect short-form videos, learn what works, and test it against real posts. Idea Mine (the claude.ai artifact) stays the dashboard and reads from Supabase.

| Agent | Milestone | Status |
|---|---|---|
| Scout: daily TikTok collection + candidate flags into Supabase | M1 | live |
| MCP server (`collect_creator`, `collect_hashtag`, `get_new_outliers`) | M2 | planned |
| Analyst | M3 | planned |
| Post Mortem | M4 | planned |

## Scout

Runs on GitHub Actions every morning (`.github/workflows/scout.yml`). The clock is a Supabase pg_cron job, `scout-daily`, that starts the workflow through GitHub's workflow_dispatch API at 10:41 UTC, because GitHub's own scheduler skipped runs. Its GitHub token (fine-grained, this repo only, Actions read/write, expires after a year) is the Vault secret `github_dispatch_token`.

1. Queues every active `watchlist` row (creators, hashtags) in `scrape_queue`.
2. Lists each creator's latest 30 posts with yt-dlp, refreshes their counts (`video_metrics` keeps daily snapshots) and the creator's median views.
3. Queues the newest uncollected posts (`max_per_run` per creator, 40 per run total).
4. For each queued post: page JSON for metadata, TikTok's own captions when present (else download + faster-whisper `small`), a 360px WebP thumbnail in the `thumbnails` bucket, and scriptbreak's breakdown (hook, first sentence, ending, words, wpm). The MP4 is deleted right after.
5. Recomputes `outlier_score = views / creator median` (median of posts at least 3 days old).

6. Computes candidate flags (`scout/flags.py`, stored in `flags` + `video_flags`, readable through the `video_flag_values` view):
   - **Rule flags** (free): word count, words until action, seconds to value, words per second, hook words, question hook, you vs I, re-hooks, CTA and its position, grade level, hedges, caption length, hashtags, original sound, length, slideshow, posting hour and weekday. The cues are the same ones the evaluate-script skill uses.
   - **LLM flags** (on Kevin's Claude subscription, no API key): topic, hook type, contrarian level, specificity, promised payoff, seconds to first payoff, open loops, CTA type. Runs through Claude Code with a `CLAUDE_CODE_OAUTH_TOKEN` secret from `claude setup-token`; up to 60 videos per run, and it stops cleanly at a usage limit and resumes the next day.

The transcript core is ported from `transcriber/scriptbreak.py`: same media format, Whisper settings, junk filter and breakdown, minus the Flask UI and SQLite.

### Run it by hand

| Want | Do |
|---|---|
| Collect specific videos now | Actions > scout > Run workflow, paste URLs; or put URLs in `scout/run.txt` and push |
| Start a run from Supabase | `select private.dispatch_scout('run');` (or `'dry-run'`, `'flags'`); GitHub's reply is in `net._http_response` (204 = started) |
| Stop or move the daily run | `select cron.unschedule('scout-daily');` or re-run `cron.schedule('scout-daily', '<new cron>', ...)` |
| Test without Supabase | first line of `scout/run.txt` = `dry-run` (report lands in the run's `scout-out` artifact) |
| Only (re)compute flags | first line = `flags` |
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
- `supabase/migrations/` schema (tables, queue functions, thumbnails bucket, watchlist seed, flags, daily pg_cron trigger)
- `seed/` export of the old `transcripts.db`
- `probe/` blocking test
