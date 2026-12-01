# idea-mine-agent

The engine behind Idea Mine: agents that collect short-form TikTok videos, learn what makes a video beat its creator's usual views, test experts' advice against that data, and check it all against Kevin's own posts. Two web apps sit on top.

| Live | Link |
|---|---|
| Idea Mine Engine (dashboard, live Supabase data, Log a new post) | https://idea-mine-engine.vercel.app |
| Metronome Idea Mine (research videos) | https://metronome-idea-mine.vercel.app |

| Agent | Milestone | Status |
|---|---|---|
| Scout: weekly TikTok collection + candidate flags into Supabase | M1 | live |
| MCP server: Scout as tools in Claude (`collect_video`, `collect_creator`, `collect_hashtag`, `get_new_outliers`, `get_video`, `get_flag_ranking`, `get_claims`, `log_my_post`, `get_my_posts`, `scout_status`) | M2 | live |
| Analyst: nightly flag ranking, Claude-proposed flags, expert claims tested against the data (Scholar) | M3 | live |
| Post Mortem: Kevin's posts checked at 24h and 72h; claim confidence blends market data with his own posts | M4 | live |
| Dashboards: the two sites above (`web/`), built from the claude.ai pages in `pages/` | | live |

## Scope change

My proposal was the Autopilot QA Pipeline (Notion requests in, QA-checked iOS builds out). I built Idea Mine Agent instead, starting Nov 18 at commit 531d698. Prof. Witchel approved the Idea Mine idea.

## Quick start

Requires Python 3.12 (CI uses 3.12; 3.13 also works for the tests) and ffmpeg for Whisper fallback transcripts.

```bash
git clone https://github.com/kevinuduji/idea-mine-agent && cd idea-mine-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest                      # 61 tests, no network or credentials needed
```

Running the agents against the real database needs the configuration below; the tests and both websites don't.

| Setting | Where | What for |
|---|---|---|
| `SUPABASE_URL` | env / workflow | the Supabase project (`https://vqcumbutmfeyealildby.supabase.co`) |
| `SUPABASE_SECRET_KEY` | env / GitHub secret | Scout's writes (service key, never committed) |
| `CLAUDE_CODE_OAUTH_TOKEN` | env / GitHub secret | LLM flags, Claude-proposed flags and Scholar (from `claude setup-token`) |
| `MY_HANDLES` | env / workflow | Kevin's TikTok handle(s), marks his posts for Post Mortem |
| `WHISPER_MODEL`, `MAX_NEW_VIDEOS`, ... | env | optional limits, see `scout/config.py` |
| `app_log_post_key` | Supabase Vault | the key the "Log a new post" button asks for once per browser |

```bash
export SUPABASE_URL=... SUPABASE_SECRET_KEY=...
python -m scout.run            # full Scout run (collect, transcribe, flags)
python -m scout.analyst        # rank flags and test claims
python -m scout.postmortem     # take due post checks and write reports
```

## Tests

`tests/` checks the math the project's conclusions rest on. Each expected value is computed by hand in a comment next to the assertion (or, for q-values, compared with SciPy's own Benjamini-Hochberg), so a wrong formula fails:

| File | Checks |
|---|---|
| `test_analyst.py` | outlier/flop cutoffs, within-creator effect (rank-biserial, creator weighting, creators with no information left out), q-values, verdict thresholds, status changes over 5 nights |
| `test_claims.py` | supported / contradicted / no_difference / untested rules and confidences, category claims using their own value |
| `test_personal.py` | Kevin's effect (median ratio), weight m / (m + 4), confidence target and blend |
| `test_rule_flags.py` | rule flags counted by hand on a made-up video: words, words/second, hook, CTA position, Central posting time |

Breaking the q-value formula or the m / (m + 4) weight makes 2 tests fail each.

## Demo

1. Open the Engine (https://idea-mine-engine.vercel.app): **My posts** shows each post against Kevin's usual views and the Post Mortems.
2. **+ Log a new post**: paste a TikTok link. `log-post` validates it, queues it and starts a Scout run; the reply shows the 24h and 72h check times.
3. Watch it run: GitHub Actions > scout (a few minutes), or `scout_status` in Claude.
4. **Library**: open the new video to see its transcript, hook and every flag measured on it.
5. **Flags** and **Claims**: the Analyst's ranking and the expert claims tested against it.
6. `python -m pytest` for the checks above.

## Sources and reuse

| Piece | Source | Reused / changed / built |
|---|---|---|
| Transcript core (`scout/transcribe.py`) | Kevin's earlier `transcriber/scriptbreak.py` (now in this repo under `transcriber/`) | Reused the media format, Whisper settings, junk filter and breakdown; dropped its Flask UI and SQLite |
| TikTok access | [yt-dlp](https://github.com/yt-dlp/yt-dlp), [curl_cffi](https://github.com/lexiforest/curl_cffi), [Playwright](https://playwright.dev) for hashtag pages | Used as libraries |
| Transcripts | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | Used as a library |
| Statistics | [NumPy](https://numpy.org), [SciPy](https://scipy.org) (`rankdata`) | Used as libraries; the within-creator effect, permutation test, q-values and status rules are built here |
| Database, Edge Functions, cron | [Supabase](https://supabase.com) | Hosted service; schema, SQL functions and Edge Functions built here |
| LLM labels and claim extraction | Claude, through Claude Code | Called at run time; prompts, schemas and how results are used built here |
| Charts | [d3](https://d3js.org) | Used as a library |
| Hosting | GitHub Actions, [Vercel](https://vercel.com) | Hosted services |
| Expert claims | Kallaway, Alex Hormozi, Adrian Per, Ali Abdaal (public podcasts and newsletters) | Read by the Scholar; quotes kept with each claim |

Everything else (Scout's pipeline, the flags, Analyst, Scholar, Post Mortem, MCP server, dashboards and their shims) was built for this project, with Claude as a coding agent.

## Evidence

`evidence/queries.sql` holds the queries behind every number in the final-project slides, and `evidence/results-2026-11-26.json` their output (Q8: `evidence/results-2026-11-30.json`, Q9: `evidence/results-2026-12-01.json`).

## Limits

- **YouTube** can't be read: GitHub's runners get "Sign in to confirm you're not a bot" (`probe/probe_youtube.py`), so experts' YouTube videos are skipped.
- **Slideshows** share an outlier baseline with talking videos, and speech flags don't apply to them, so slideshow results can skew video ones.
- Retention and watch time aren't public, so nothing here measures them.

## Scout

Runs on GitHub Actions once a week (`.github/workflows/scout.yml`). The clock is a Supabase pg_cron job, `scout-weekly`, that starts the workflow through GitHub's workflow_dispatch API on Mondays at 10:41 UTC, because GitHub's own scheduler skipped runs. Its GitHub token (fine-grained, this repo only, Actions read/write, expires after a year) is the Vault secret `github_dispatch_token`.

1. Queues every active `watchlist` row (creators, hashtags) in `scrape_queue`.
2. Lists each creator's latest 30 posts with yt-dlp, refreshes their counts (`video_metrics` keeps daily snapshots) and the creator's median views.
3. Queues the newest uncollected posts (`max_per_run` per creator), then puts up to 25 uncollected outliers (2x+ their creator's median, highest first) ahead of them, so the Analyst learns from what actually worked. 40 collected per run.
4. For each queued post: page JSON for metadata, TikTok's own captions when present (else download + faster-whisper `small`), a 360px WebP thumbnail in the `thumbnails` bucket, and scriptbreak's breakdown (hook, first sentence, ending, words, wpm). The MP4 is deleted right after.
5. Recomputes `outlier_score = views / creator median` (median of posts at least 3 days old).

6. Computes candidate flags (`scout/flags.py`, stored in `flags` + `video_flags`, readable through the `video_flag_values` view):
   - **Rule flags** (free): word count, words until action, seconds to value, words per second, hook words, question hook, you vs I, re-hooks, CTA and its position, grade level, hedges, caption length, hashtags, original sound, length, slideshow, posting hour and weekday. The cues are the same ones the evaluate-script skill uses.
   - **LLM flags** (on Kevin's Claude subscription, no API key): topic, hook type, contrarian level, specificity, promised payoff, seconds to first payoff, open loops, CTA type. Runs through Claude Code with a `CLAUDE_CODE_OAUTH_TOKEN` secret from `claude setup-token`; up to 60 videos per run, and it stops cleanly at a usage limit and resumes the next day.

The transcript core is ported from `transcriber/scriptbreak.py`: same media format, Whisper settings, junk filter and breakdown, minus the Flask UI and SQLite.

### Run it by hand

| Want | Do |
|---|---|
| Collect specific videos now | ask Claude (Scout connector's `collect_video`); or Actions > scout > Run workflow, paste URLs; or put URLs in `scout/run.txt` and push |
| Work only what's queued | mode `queue` (no watchlist pass; what the MCP server's collect tools start) |
| Start a run from Supabase | `select private.dispatch_scout('run');` (or `'dry-run'`, `'flags'`); GitHub's reply is in `net._http_response` (204 = started) |
| Stop or move the weekly run | `select cron.unschedule('scout-weekly');` or re-run `cron.schedule('scout-weekly', '<new cron>', ...)` |
| Test without Supabase | first line of `scout/run.txt` = `dry-run` (report lands in the run's `scout-out` artifact) |
| Only (re)compute flags | first line = `flags` |
| Only rerun the Analyst | first line = `analyze`, or `select private.dispatch_scout('analyze', 'sql');` |
| Take Kevin's due post checks now | `select private.dispatch_scout('postmortem', 'sql');` (the hourly `postmortem-tick` does this on its own) |
| Load the old transcriber data | first line = `import` (95 transcripts from `seed/transcripts_db.json`) |
| Watch a creator or hashtag | `insert into watchlist (kind, value) values ('creator', 'handle')` or `('hashtag', 'tag')` |
| Locally | `pip install -r requirements.txt`, set `SUPABASE_URL` + `SUPABASE_SECRET_KEY`, `python -m scout.run` |

### Free tiers

| Piece | Limit | How Scout stays under |
|---|---|---|
| GitHub Actions (private repo) | 2,000 min/month | ~5 to 12 min/run; captions skip Whisper; 40 videos/run cap |
| Supabase database | 500 MB | text + metadata only; worker stops collecting at 450 MB (`scout_usage()`) |
| Supabase storage | 1 GB | one ~10 KB thumbnail per video, no MP4s; stops at 900 MB |
| Supabase pausing | 7 idle days | Scholar's daily writes keep it active |

## Analyst (M3, part 1: flag ranking)

`scout/analyst.py` runs after every weekly run (and in `flags` / `analyze` runs). For each flag it compares **outliers** (2x+ their creator's median views) with **flops** (below the median), on settled posts (3+ days old, Kevin's own left out), **inside each creator**: a creator's outliers against that same creator's flops. Outlier scores are relative to each creator's median, so pooling creators mostly picks up creator habits (method 1 did, and its first "signal" was morning posts, from five creators who always post in the morning).

| Flag type | Within-creator comparison |
|---|---|
| number | rank-biserial correlation, averaged across creators; evidence: "higher in the outlier in 68% of same-creator outlier/flop pairs" |
| yes/no | gap between the two shares, averaged across creators |
| category (and posting hour, weekday) | each value against the rest, as yes/no; the strongest value is shown |

The effect runs from -1 to 1 (positive = higher or more common in outliers). P-values come from a permutation test that shuffles outlier/flop labels within each creator (fixed seed), then Benjamini-Hochberg q-values correct for testing many flags. Creators where the flag never varies, or with only outliers or only flops, are left out. Each night a flag gets a verdict: **signal** (q < 0.10, |effect| >= 0.20, 4+ creators), **noise** (30+ of each group, p >= 0.5, |effect| < 0.10), **too_few** (under 12 outliers, 12 flops or 4 creators) or **weak**. Statuses change only when 3 of the last 5 nights (same method version) agree: candidate -> core on signal, core -> candidate when it fades, candidate -> retired on noise (archived and still scored).

Results: `analyses` (one row a night), `flag_scores` (one row per flag a night), `flag_ranking` (latest night), `flags.status` / `importance`, and the `get_flag_ranking` tool.

## Claude-proposed flags (M3, part 2)

Every 3 nights (while fewer than 8 of its flags are still being tested) the Analyst gives Claude pairs of videos from the same creator, that creator's biggest outlier next to their worst flop, and asks for up to 3 new flags that might explain the gap and that no existing flag covers (`scout/proposer.py`). Each must be judgeable from a caption and transcript, precise, and a yes/no, number or category. New flags start as candidates (`proposed_by = 'analyst'`, with `instructions`, `options`, `rationale` and the example videos). `flags.py` then labels settled outliers and flops with every active proposed flag (48 videos a run, within-creator pairs first, `videos_needing_flags`), and the Analyst ranks them like any other flag.

## Scholar (M3, part 3: expert claims)

`scout/scholar.py`, its own workflow (`.github/workflows/scholar.yml`), started daily at 11:21 UTC by the pg_cron job `scholar-daily`. Sources (`scholar_sources`):

| Expert | Source | How it's read |
|---|---|---|
| Alex Hormozi | The Game podcast (episodes with content, attention or marketing titles) | audio, Whisper base.en, first 60 min |
| Ali Abdaal | Deep Dive podcast and his newsletter feed (content or creating titles) | audio / text |
| Kallaway | podcast episodes where he's a guest (Apple podcast search) | audio |
| Adrian Per | his beehiiv newsletter (sitemap) and guest episodes | text / audio |

YouTube is out: GitHub's runners get "Sign in to confirm you're not a bot" for captions and audio (`probe/probe_youtube.py`). Each run reads up to 4 new items, one per expert in turn, starting with the expert read least recently. Items are skipped (without using the expert's turn) when the title misses the source's `title_filter`, isn't in English, is a guest episode whose title doesn't name the expert, repeats an episode already read, or the text matches the source's `skip_text` (Adrian Per's `#creatorspotlight` issues). "Kallaway on the Rise" is a radio show by a different Kallaway, so his guest search excludes it. Claude pulls out checkable claims about short-form performance with the expert's exact quote and timestamp, maps each to the flag that measures it (or proposes a new one, `proposed_by = 'scholar'`, at most 3 a run), and marks repeats so `sources_count` goes up instead of duplicating. Tables: `scholar_items`, `claims`, `claim_sources`.

Claims are tested nightly against the flag ranking (`scout/claims.py`): **supported** (signal in the claimed direction, confidence 0.70, 0.85 once the flag is core), **contradicted** (signal the other way, 0.10), **no_difference** (0.15), **untested** (no flag yet, too little data, or no clear gap, 0.30) or **not_testable** (needs visuals, audio or account data).

## Post Mortem (M4: Kevin's own posts)

Kevin tells Claude he posted (Scout connector, `log_my_post` with the link). That logs the post (`my_posts`) with three checks (`post_checks`): **start** right away, then **24h** and **72h** after it went up. Scout collects the post (transcript, every flag, the Analyst's and the Scholar's included) and refreshes his profile, so his median views stay current. His whole profile is collected, since his older posts are the baseline each new one is compared with. The hourly pg_cron job `postmortem-tick` starts a `postmortem` Scout run when a check is due; every other run takes due checks too.

Each check records views, likes, comments, shares, saves and his follower count. Reports (`my_posts.report`, `get_my_posts`) show:

| Field | Meaning |
|---|---|
| `vs_your_median` | views / his median views (his latest posts that are 3+ days old) |
| `vs_your_posts_at_24h` / `_72h` | against his other logged posts at the same checkpoint, once 3 exist |
| `engagement` | likes, comments, shares and saves per 100 views, against his usual |
| `followers_per_1k_views` | followers gained since the start check per 1,000 views (approximate when posts overlap); tracks the goal of 1,000 followers |
| `claims` (72h) | the claims the post followed or went against, each with its confidence without and with this post (also written to `evidence`) |

**Verify on Kevin** (`scout/personal.py`). Once a post is 3 days old it counts toward "for you" results. For each claim, his settled posts that follow it (have the flag, more of it than his median, or the named option) are compared with the ones that don't: effect = the followers' median outlier score / the others'. Kevin's posts count for m / (m + 4) of the claim's confidence, where m is the smaller side (1 each = 20%, 4 = 50%, 12 = 75%), so a few posts can't outweigh the market data and his own results take over as they pile up:

`confidence = (1 - weight) x market confidence + weight x target(effect)`, where target runs smoothly from 0.10 (effect 0.80 or less) through 0.20 (no gap) to 0.85 (1.25 or more).

`market_confidence` keeps the Analyst's result; `mine_evidence` explains Kevin's side ("On your posts: 3 that follow it got 1.6x your median views vs 0.7x for the 2 that don't"). Flags get the same split without a confidence (`flags.mine_evidence`, shown as `for_you` in `get_flag_ranking`). Retention and watch time aren't public, so they aren't tracked.

## MCP server (M2)

Scout as tools in Claude, through a custom connector. It's a Supabase Edge Function (`supabase/functions/scout-mcp`) that wraps the `private.mcp_*` SQL functions (`supabase/migrations/20261119010000_mcp.sql`).

- **URL:** `https://vqcumbutmfeyealildby.supabase.co/functions/v1/scout-mcp`
- **Auth:** header `x-api-key` with the Vault secret `scout_mcp_key` (generated in the database, never in this repo). Claude's custom connectors only allow pre-approved header names, which is why it isn't a custom name.
- **Deploy:** `supabase functions deploy scout-mcp --no-verify-jwt` (the key is the auth, not a Supabase JWT).

| Tool | What it does |
|---|---|
| `collect_video` | Queues a TikTok link at priority 10 and starts a `queue` run; transcript, thumbnail and flags land in about 3 to 10 minutes |
| `collect_creator` | Refreshes a creator's latest 30 posts and median, collects their 5 newest uncollected videos; `watch: true` adds them to the watchlist |
| `collect_hashtag` | Lists a hashtag's top posts and collects the 5 most viewed new ones; `watch: true` adds it to the watchlist |
| `get_new_outliers` | Recent posts with the highest outlier scores (`days`, `min_score`, `limit`, `creator`) |
| `get_video` | Everything on one post: counts, transcript, hook, flags and the LLM's reasons |
| `get_flag_ranking` | The Analyst's latest ranking: which flags separate outliers from flops, with evidence and status |
| `get_claims` | Expert claims with quotes and sources, the flag that tests each, what the market data says (`market_confidence`) and what Kevin's posts say (`for_you`) |
| `log_my_post` | Kevin just posted: starts the post's Post Mortem (collects it now, checks at 24h and 72h) |
| `get_my_posts` | His logged posts with their checks and reports, his baseline, and the claims his posts moved most |
| `scout_status` | Recent runs, open queue, recent requests and GitHub's replies, totals |

On-demand runs are capped at 6 an hour (past that, targets wait in the queue for the next run) and stay short: 15 videos, each labeled by the LLM flags in the same run. The queue is the source of truth, so a run GitHub drops is still picked up by the next one.

## Engine web app (no Claude needed)

The Engine dashboard also runs as a normal website, so nothing depends on Claude to see the data or log a post.

- **Site:** Vercel project `idea-mine-engine`, root directory `web/engine`, redeploys on every push to `main`.
- **Open to anyone with the link:** viewing needs no login or key.
- **Data:** `supabase/functions/engine-data` runs one of the dashboard's fixed, read-only queries by name (`POST {"dataset": "pulse"}`); the browser can't send SQL. Deploy: `supabase functions deploy engine-data --no-verify-jwt`.
- **Logging a post:** the "Log a new post" button calls `supabase/functions/log-post`, which starts the Post Mortem. Only this writes, so it alone asks for the Vault secret `app_log_post_key` (once per browser, kept in localStorage).
- **Keeping it in sync:** `pages/engine` is the source. After changing it, run `python3 scripts/build_web.py` (rewrites `web/engine/index.html`, `vidreview.js` and `engine-data/queries.ts`), commit, and redeploy `engine-data` if a query changed. `web/engine/dash-shim.js` stands in for the Claude dashboard runtime and `theme.css` for its design tokens.

### Favorites sync (Chrome extension)

`extension/` is a Chrome extension that sends the TikToks Kevin **Favorites** or **Likes** to the Engine, read inside his own logged-in browser (his lists stay private and his login never leaves Chrome). It posts video ids to the `app-actions` Edge Function (app key `app_log_post_key`), which stores them in `my_saves`, queues them at priority 7 and starts a short Scout run. After collection, `scout/relevance.py` hides only obvious misses (lenient, via Claude Code on the subscription). Hidden videos (`videos.hidden_at`) drop out of the Engine lists and Idea Mine; the Engine's **Favorites** tab and Idea Mine's Delete button remove or restore them in both. Idea Mine adds new collected saves as videos each time it opens. Setup: `extension/README.md`.

### Metronome Idea Mine on the web

`web/idea-mine` is the Idea Mine page on Vercel (project `metronome-idea-mine`), run outside Claude by `claude-shim.js`. Its data is a copy taken at export time: the Claude page's **Export for web** button saves every collection and image as one ZIP, and `python3 scripts/build_idea_mine.py idea-mine-export.zip` turns it into `data.json` and `_blob/`. Edits made on the web copy are kept in that browser only. Uploads and Claude-written ideas are off there.

## Probe

`probe/` checked whether TikTok blocks GitHub-hosted runners (Azure IPs). It does not: metadata, downloads, thumbnails, captions, profile listing and hashtag pages all worked from two runners. Results live on the `probe-results` branch.

## Layout

- `scout/` worker (`run.py` orchestration, `tiktok.py` access, `transcribe.py` scriptbreak port, `flags.py` candidate flags, `analyst.py` flag ranking, `proposer.py` Claude-proposed flags, `scholar.py` expert claims, `claims.py` claim tests, `postmortem.py` Kevin's post checks and reports, `personal.py` what holds for him, `claude.py` Claude Code helper, `supa.py` REST client)
- `supabase/migrations/` schema (tables, queue functions, thumbnails bucket, watchlist seed, flags, daily pg_cron trigger, MCP functions, Post Mortem)
- `supabase/functions/scout-mcp/` the MCP server (M2)
- `web/engine/` the standalone Engine web app on Vercel; `scripts/build_web.py` rebuilds it from `pages/engine`
- `supabase/functions/engine-data/` and `log-post/` the web app's data and Log a post endpoints
- `tests/` pytest checks (see Tests)
- `pages/` the two claude.ai pages: `engine/` (Idea Mine Engine dashboard: page, script, live queries) and `idea-mine/` (Metronome Idea Mine); see `pages/README.md` for how they stay in sync
- `seed/` export of the old `transcripts.db`
- `probe/` blocking tests (TikTok works from GitHub runners; YouTube captions don't)
