"""Scout run: watchlist -> scrape_queue -> videos (metadata, transcript, thumbnail) in Supabase.

  python -m scout.run                                  weekly run (what the cron does)

Watchlist seeds are creators, hashtags and keywords (TikTok search). Each seed queues round(max_per_run * weight)
new videos a run; Kevin's 👍/👎 on videos a seed found move its weight (refresh_watchlist_weights).
  python -m scout.run --url URL [URL ...]              collect specific videos now
  python -m scout.run --mode dry-run --handle H --url U   no Supabase; writes out/report.json + thumbnails
  python -m scout.run --mode import                    load seed/transcripts_db.json, then a normal run

On GitHub, pushing scout/run.txt starts a run: its first line is the mode (run | dry-run | import |
flags), any later lines that are URLs get collected. Candidate flags run after every collection
(scout/flags.py); "flags" skips collection and only computes them.
"""
import argparse
import json
import os
import random
import statistics
import sys
import tempfile
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, tiktok
from .supa import Supabase
from .transcribe import NoSpeech, breakdown, full_text, transcribe_media

META_KEYS = ("id", "url", "creator", "title", "posted_at", "duration_s",
             "views", "likes", "comments", "shares", "saves")
METRIC_KEYS = ("views", "likes", "comments", "shares", "saves")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(msg):
    print(msg, flush=True)


def median_views(entries):
    """Creator median over posts old enough to have settled; falls back to every listed post."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=config.MEDIAN_MIN_AGE_DAYS)
    counted = [e for e in entries if e.get("views") is not None]
    settled = [e["views"] for e in counted
               if e.get("posted_at") and datetime.fromisoformat(e["posted_at"]) <= cutoff]
    pool = settled if len(settled) >= 5 else [e["views"] for e in counted]
    return (int(statistics.median(pool)), len(pool)) if pool else (None, 0)


def collect_video(url, workdir, need_transcript=True, on_meta=None):
    """Metadata, transcript and thumbnail for one post. Store-agnostic so dry runs share it.
    on_meta(row, thumb), if given, gets the metadata and cover as soon as they are in, before the transcript,
    so an on-demand video can show up in Library while Whisper is still running."""
    item, _ = tiktok.fetch_video(url)
    row, cover_url, subtitle_infos = tiktok.parse_item(item)
    thumb, media = None, None
    try:
        if cover_url:
            try:
                thumb = tiktok.thumbnail_from_url(cover_url)
            except Exception as e:  # noqa: BLE001
                log(f"   cover failed ({str(e)[:80]}); using a frame instead")
        if need_transcript and on_meta:
            try:
                on_meta({**row, "collected_at": now(), "metrics_at": now()}, thumb)
            except Exception as e:  # noqa: BLE001
                log(f"   early save skipped ({str(e)[:80]})")
        if need_transcript:
            segs, _ = tiktok.fetch_captions(subtitle_infos)
            source = "tiktok_captions" if segs else "none"
            if not segs and not row["is_photo"]:
                media = tiktok.download_media(row["url"], workdir)
                try:
                    segs, source = transcribe_media(media), "whisper"
                except NoSpeech:
                    segs, source = [], "none"
            segs = segs or []
            row.update({
                "segments": segs,
                "transcript": full_text(segs),
                "transcript_source": source,
                "no_speech": not segs,
                "breakdown": breakdown(segs, row["duration_s"]) if segs else None,
            })
        if thumb is None and not row["is_photo"]:
            media = media or tiktok.download_media(row["url"], workdir)
            thumb = tiktok.thumbnail_from_media(media)
    finally:
        if media is not None:
            Path(media).unlink(missing_ok=True)  # MP4s are deleted after transcription
    row["collected_at"] = row["metrics_at"] = now()
    return row, thumb


class Scout:
    def __init__(self, db, trigger):
        self.db, self.trigger = db, trigger
        self.stats = {k: 0 for k in ("profiles", "hashtags", "searches", "listed", "queued", "collected", "captions",
                                     "whisper", "no_speech", "failed", "gone", "source_errors")}
        self.errors = []
        self.run_id = None
        self.t0 = time.time()
        self._creators_checked = set()
        self._mine = None

    # ----- bookkeeping -----

    def start(self):
        rows = self.db.insert("runs", [{"trigger": self.trigger, "github_run_id": os.environ.get("GITHUB_RUN_ID")}],
                              returning=True)
        self.run_id = rows[0]["id"]
        stale = self.db.rpc("requeue_stale")
        if stale:
            log(f"requeued {stale} stale jobs")

    def finish(self, status, error=None):
        self.stats["minutes"] = round((time.time() - self.t0) / 60, 1)
        self.stats["errors"] = self.errors[:25]
        if self.run_id:
            self.db.update("runs", {"id": self.run_id},
                           {"finished_at": now(), "status": status, "stats": self.stats, "error": error})
        log(f"run {status}: " + json.dumps({k: v for k, v in self.stats.items() if k != 'errors'}, default=str))

    def usage_ok(self):
        usage = self.db.rpc("scout_usage") or {}
        self.stats["usage"] = usage
        ok = (usage.get("db_bytes") or 0) < config.DB_SOFT_LIMIT and \
             (usage.get("storage_bytes") or 0) < config.STORAGE_SOFT_LIMIT
        if not ok:
            log("! close to the Supabase free-tier limits; skipping new collection this run")
        return ok

    # ----- queue -----

    def done(self, q):
        self.db.update("scrape_queue", {"id": q["id"]}, {"status": "handled", "handled_at": now(), "last_error": None})

    def fail(self, q, err, permanent=False):
        retries = (q.get("retries") or 0) + 1
        final = permanent or retries >= config.MAX_RETRIES
        self.db.update("scrape_queue", {"id": q["id"]}, {
            "status": "failed" if final else "pending", "retries": retries,
            "last_error": str(err)[:500], "handled_at": now() if final else None})
        self.errors.append(f"{q['kind']} {q['url']}: {str(err)[:160]}")

    def enqueue(self, urls, source, priority=0):
        urls = list(dict.fromkeys(u for u in urls if u))
        if not urls:
            return 0
        n = self.db.rpc("enqueue", p_urls=urls, p_kind="video", p_source=source, p_priority=priority,
                        p_skip_failed=source != "manual") or 0
        self.stats["queued"] += n
        return n

    def queue_outliers(self):
        """Listed posts that beat their creator's median but have no transcript yet go to the front of the
        queue (priority 5, under on-demand requests at 10), so the Analyst learns from what actually worked."""
        self.db.rpc("refresh_outliers")  # scores from today's listings
        n = self.db.rpc("enqueue_outliers", p_min_score=config.OUTLIER_MIN_SCORE,
                        p_limit=config.OUTLIERS_PER_RUN, p_priority=5) or 0
        self.stats["outliers_queued"] = n
        log(f"outliers: {n} uncollected posts at {config.OUTLIER_MIN_SCORE:g}x+ go first")

    def collected_ids(self, ids):
        if not ids:
            return set()
        rows = self.db.select("videos", select="id", id=f"in.({','.join(ids)})", collected_at="not.is.null")
        return {r["id"] for r in rows}

    # ----- watchlist preferences -----

    def watch(self, kind):
        """Watchlist entries of one kind, keyed by value."""
        return {w["value"]: w for w in self.db.select("watchlist", select="id,value,max_per_run,weight,format",
                                                       kind=f"eq.{kind}")}

    @staticmethod
    def per_run(w):
        """How many new videos a seed queues this run: max_per_run scaled by the weight Kevin's ratings gave it."""
        base = w.get("max_per_run") or config.PER_CREATOR
        return max(1, round(base * float(w.get("weight") or 1)))

    def mark_found(self, urls, w):
        """Remember which seed found these videos, so ratings on them move that seed's weight."""
        ids = [i for i in (tiktok.video_id(u) for u in urls) if i]
        if w.get("id") and ids:
            self.db.update_in("videos", "id", ids, {"found_via": w["id"]}, found_via="is.null")

    # ----- creators -----

    def save_creator(self, handle, entries, stats=None):
        med, n = median_views(entries)
        row = {"handle": handle, "median_views": med, "median_sample": n, "updated_at": now()}
        if stats:
            row.update({k: stats.get(k) for k in ("sec_uid", "nickname", "followers", "hearts", "video_count")})
        self.db.upsert("creators", [row], on_conflict="handle")

    def save_listing(self, entries, followers=None):
        """Upsert counts for listed posts (never touches transcript columns) and snapshot metrics."""
        stamp = now()
        rows = []
        mine = self.my_handles()
        for e in entries:
            r = {k: e.get(k) for k in META_KEYS}
            r.update(platform="tiktok", metrics_at=stamp, is_mine=(e.get("creator") or "").lower() in mine)
            if followers is not None:
                r["creator_followers"] = followers
            rows.append(r)
        self.db.upsert("videos", rows, on_conflict="id")
        self.db.insert("video_metrics", [{"video_id": e["id"], **{k: e.get(k) for k in METRIC_KEYS}} for e in entries])

    def ensure_creator(self, handle):
        """Creators outside the watchlist still need a median for outlier scores."""
        if not handle or handle in self._creators_checked:
            return
        self._creators_checked.add(handle)
        rows = self.db.select("creators", select="updated_at", handle=f"eq.{handle}")
        cutoff = datetime.now(timezone.utc) - timedelta(days=config.CREATOR_REFRESH_DAYS)
        if rows and rows[0].get("updated_at") and datetime.fromisoformat(rows[0]["updated_at"]) > cutoff:
            return
        try:
            entries = tiktok.list_profile(handle, config.LIST_LIMIT)
            try:
                stats = tiktok.profile_stats(handle)
            except Exception:  # noqa: BLE001
                stats = None
            self.save_creator(handle, entries, stats)
        except Exception as e:  # noqa: BLE001
            log(f"   median for @{handle} failed: {str(e)[:120]}")

    def my_handles(self):
        """Kevin's accounts: the MY_HANDLES env var plus the my_accounts table (Post Mortem)."""
        if self._mine is None:
            self._mine = set(config.MY_HANDLES)
            try:
                self._mine |= {r["handle"].lower() for r in self.db.select("my_accounts", select="handle")}
            except Exception:  # noqa: BLE001 - table not there yet
                pass
        return self._mine

    def queue_my_profile(self, always=False):
        """Before Post Mortem checks, refresh Kevin's own listing: his median views and follower count."""
        try:
            due = always or self.db.select("post_checks", select="post_id", taken_at="is.null",
                                           due_at=f"lte.{now()}", limit=1) or \
                self.db.select("my_posts", select="id", status="eq.waiting", limit=1)
        except Exception:  # noqa: BLE001 - Post Mortem tables not there yet
            return
        if due:
            n = self.db.rpc("enqueue", p_urls=[f"https://www.tiktok.com/@{h}" for h in sorted(self.my_handles())],
                            p_kind="profile", p_source="postmortem", p_priority=10)
            log(f"post mortem: your profile queued for a fresh median ({n or 0} new)")

    # ----- handlers -----

    def process_profiles(self):
        watch = self.watch("creator")
        for q in self.db.rpc("claim_queue", p_kind="profile", p_limit=500) or []:
            handle = q["url"].rstrip("/").rsplit("@", 1)[-1]
            try:
                try:
                    stats = tiktok.profile_stats(handle)
                except tiktok.TikTokGone:
                    raise
                except Exception as e:  # noqa: BLE001
                    stats = None
                    log(f"   @{handle} stats failed: {str(e)[:100]}")
                entries = tiktok.list_profile(handle, config.LIST_LIMIT, (stats or {}).get("sec_uid"))
                self.save_creator(handle, entries, stats)
                self.save_listing(entries, (stats or {}).get("followers"))
                self._creators_checked.add(handle)
                have = self.collected_ids([e["id"] for e in entries])
                w = watch.get(handle) or {}
                # format=slideshow on the watchlist: only photo posts are queued from this creator
                fresh = [e["url"] for e in entries if e["id"] not in have
                         and (w.get("format") != "slideshow" or e.get("is_photo") is not False)]
                if handle.lower() in self.my_handles():
                    # Kevin's own posts are all collected: they're the baseline Post Mortem compares against.
                    n = self.enqueue(fresh, source="profile", priority=8)
                else:
                    picked = fresh[:self.per_run(w)]
                    n = self.enqueue(picked, source="profile", priority=q.get("priority") or 0)  # on-demand stays on top
                    self.mark_found(picked, w)
                self.db.update("watchlist", {"kind": "creator", "value": handle}, {"last_scouted_at": now()})
                self.done(q)
                self.stats["profiles"] += 1
                self.stats["listed"] += len(entries)
                log(f"@{handle}: {len(entries)} listed, {n} queued")
            except tiktok.TikTokGone as e:
                # Renamed or deleted: pause the watchlist entry so it stops failing every day.
                self.stats["source_errors"] += 1
                self.fail(q, e, permanent=True)
                self.db.update("watchlist", {"kind": "creator", "value": handle},
                               {"active": False, "notes": f"paused {now()[:10]}: {e}. Check the handle."})
                log(f"{e}; paused on the watchlist")
            except Exception as e:  # noqa: BLE001
                self.stats["source_errors"] += 1
                self.fail(q, e)
                log(f"@{handle}: failed {str(e)[:160]}")
            time.sleep(random.uniform(1, 3))

    def process_hashtags(self):
        self._process_listing("hashtag", "hashtag", tiktok.list_hashtag, "#", "hashtags")

    def process_searches(self):
        self._process_listing("search", "keyword", tiktok.list_search, "search: ", "searches")

    def _process_listing(self, queue_kind, watch_kind, fetch, label, stat):
        """Hashtag pages and keyword searches: list the top posts, queue the most viewed ones Scout doesn't have."""
        claimed = self.db.rpc("claim_queue", p_kind=queue_kind, p_limit=50) or []
        if not claimed:
            return
        watch = self.watch(watch_kind)
        for q in claimed:
            if queue_kind == "search":
                from urllib.parse import parse_qs, urlparse
                value = (parse_qs(urlparse(q["url"]).query).get("q") or [""])[0]
            else:
                value = q["url"].rstrip("/").rsplit("/", 1)[-1]
            try:
                rows = [tiktok.parse_item(it)[0] for it in fetch(value, config.HASHTAG_LIMIT)]
                self.save_listing(rows)
                have = self.collected_ids([r["id"] for r in rows])
                w = watch.get(value) or {}
                top = sorted((r for r in rows if r["id"] not in have and r.get("views")
                              and (w.get("format") != "slideshow" or r.get("is_photo"))), key=lambda r: -r["views"])
                picked = [r["url"] for r in top[:self.per_run(w)]]
                n = self.enqueue(picked, source=f"{watch_kind}:{value}", priority=q.get("priority") or 0)
                self.mark_found(picked, w)
                self.db.update("watchlist", {"kind": watch_kind, "value": value}, {"last_scouted_at": now()})
                self.done(q)
                self.stats[stat] += 1
                self.stats["listed"] += len(rows)
                log(f"{label}{value}: {len(rows)} listed ({sum(1 for r in rows if r.get('is_photo'))} slideshows), {n} queued")
            except Exception as e:  # noqa: BLE001
                self.stats["source_errors"] += 1
                self.fail(q, e)
                log(f"{label}{value}: failed {str(e)[:160]}")

    def process_videos(self):
        if not self.usage_ok():
            return False
        claimed = self.db.rpc("claim_queue", p_kind="video", p_limit=config.MAX_NEW_VIDEOS) or []
        claimed.sort(key=lambda q: (-(q.get("priority") or 0), q.get("enqueued_at") or ""))
        ids = [i for i in (tiktok.video_id(q["url"]) for q in claimed) if i]
        has_transcript = {r["id"] for r in self.db.select(
            "videos", select="id", id=f"in.({','.join(ids)})", transcript="not.is.null")} if ids else set()
        with tempfile.TemporaryDirectory() as tmp:
            for i, q in enumerate(claimed):
                log(f"[{i + 1}/{len(claimed)}] {q['url']}")
                try:
                    known = tiktok.video_id(q["url"]) in has_transcript
                    early = {}

                    def save_meta(meta, cover):
                        # on-demand only: Library shows the video before its transcript is done
                        if (q.get("priority") or 0) < 10:
                            return
                        if cover:
                            meta["thumb_path"] = early["thumb_path"] = self.db.upload(
                                config.THUMB_BUCKET, f"tiktok/{meta['id']}.webp", cover, "image/webp")
                        meta["flags_rule_v"] = None
                        self.db.upsert("videos", [meta], on_conflict="id")
                        log("   in Library (metadata + thumbnail); transcript next")

                    row, thumb = collect_video(q["url"], tmp, need_transcript=not known, on_meta=save_meta)
                    if early.get("thumb_path"):
                        row["thumb_path"] = early["thumb_path"]
                    elif thumb:
                        row["thumb_path"] = self.db.upload(config.THUMB_BUCKET, f"tiktok/{row['id']}.webp",
                                                           thumb, "image/webp")
                    row["flags_rule_v"] = None   # metadata may be new (post time, length): recompute the rule flags
                    self.db.upsert("videos", [row], on_conflict="id")
                    self.db.insert("video_metrics", [{"video_id": row["id"], **{k: row[k] for k in METRIC_KEYS}}])
                    self.ensure_creator(row["creator"])
                    self.done(q)
                    self.stats["collected"] += 1
                    src = row.get("transcript_source", "kept")
                    key = {"tiktok_captions": "captions", "whisper": "whisper", "none": "no_speech"}.get(src)
                    if key:
                        self.stats[key] += 1
                    log(f"   ok: {row['views']} views, transcript {src}, thumbnail {len(thumb or b'') // 1024} KB")
                except tiktok.TikTokGone as e:
                    self.stats["gone"] += 1
                    self.fail(q, e, permanent=True)
                    log(f"   gone: {e}")
                except Exception as e:  # noqa: BLE001
                    self.stats["failed"] += 1
                    self.fail(q, e)
                    log(f"   failed: {str(e)[:200]}")
                if i < len(claimed) - 1:
                    time.sleep(random.uniform(*config.SLEEP_RANGE))
        return True

    def maybe_import_seed(self, path="seed/transcripts_db.json"):
        """First real run only: load the old transcriber's transcripts (skipped once they are in)."""
        p = Path(path)
        if not p.exists():
            return
        sample = [r["id"] for r in json.loads(p.read_text())[:5]]
        if self.db.select("videos", select="id", id=f"in.({','.join(sample)})", limit=1):
            return
        n, queued = import_seed(self.db, p)
        self.stats["imported"] = n
        log(f"imported {n} transcripts from the old transcriber; {queued} queued for metadata + thumbnails")

    def run(self, urls=None, watchlist=True, postmortem=False):
        """watchlist=False is the on-demand `queue` mode: skip the weekly watchlist pass and only work what's
        queued (collect_video / collect_creator / collect_hashtag from the MCP server queue at priority 10).
        postmortem=True is the hourly Post Mortem run: Kevin's profile, a few queued videos, then the checks due.
        Every mode ends by taking the Post Mortem checks that are due (scout/postmortem.py)."""
        from . import postmortem as pm
        self.start()
        try:
            if urls:
                self.enqueue(urls, source="manual", priority=10)
            elif watchlist:
                self.maybe_import_seed()
                try:
                    self.db.rpc("refresh_watchlist_weights")  # Kevin's 👍/👎 since the last run reweight each seed
                except Exception as e:  # noqa: BLE001
                    log(f"   watchlist weights not refreshed: {str(e)[:120]}")
                log(f"watchlist: {self.db.rpc('enqueue_watchlist') or 0} profiles/hashtags queued")
            self.queue_my_profile(always=postmortem)
            self.process_profiles()
            if not postmortem:
                self.process_hashtags()
                self.process_searches()
            if watchlist and not urls:
                self.queue_outliers()
            within_limits = self.process_videos()
            self.stats["post_checks"] = len(pm.take_checks(self.db, log))
            self.stats["outliers_updated"] = self.db.rpc("refresh_outliers")
            clean = within_limits and not self.stats["failed"] and not self.stats["source_errors"]
            self.finish("ok" if clean else "partial")  # gone (deleted/private) posts alone don't count
            return 0
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.finish("failed", f"{type(e).__name__}: {str(e)[:400]}")
            return 1


def import_seed(db, path):
    """Load transcripts from the old transcriber SQLite export; Scout fills in metadata + thumbnails later."""
    data = json.loads(Path(path).read_text())
    rows = []
    for r in data:
        segs = r.get("segments") or []
        rows.append({
            "id": r["id"], "platform": "tiktok", "url": tiktok.canonical_url(r["uploader"], r["id"]),
            "creator": r["uploader"], "title": r.get("title") or "", "views": r.get("views"),
            "is_mine": r["uploader"].lower() in config.MY_HANDLES,
            "duration_s": r.get("duration"), "segments": segs, "transcript": full_text(segs),
            "transcript_source": "whisper", "no_speech": not segs,
            "breakdown": breakdown(segs, r.get("duration")) if segs else None,
        })
    db.upsert("videos", rows, on_conflict="id")
    queued = db.rpc("enqueue", p_urls=[r["url"] for r in rows], p_kind="video", p_source="import",
                    p_priority=-1, p_skip_failed=True)
    return len(rows), queued


def dry_run(handles, urls, out_dir, per_creator=2):
    """Exercise collection end to end without Supabase."""
    out = Path(out_dir)
    (out / "thumbs").mkdir(parents=True, exist_ok=True)
    report = {"started": now(), "profiles": [], "videos": [], "errors": []}
    urls = list(urls)
    for h in handles:
        try:
            entries = tiktok.list_profile(h, config.LIST_LIMIT)
            med, n = median_views(entries)
            report["profiles"].append({"handle": h, "stats": tiktok.profile_stats(h), "listed": len(entries),
                                       "median_views": med, "median_sample": n, "latest": entries[:3]})
            urls += [e["url"] for e in entries[:per_creator]]
        except Exception as e:  # noqa: BLE001
            report["errors"].append({"profile": h, "error": f"{type(e).__name__}: {str(e)[:300]}"})
    with tempfile.TemporaryDirectory() as tmp:
        for i, u in enumerate(urls):
            t0 = time.time()
            try:
                row, thumb = collect_video(u, tmp)
                if thumb:
                    (out / "thumbs" / f"{row['id']}.webp").write_bytes(thumb)
                row.update(seconds=round(time.time() - t0, 1), thumb_bytes=len(thumb or b""))
                report["videos"].append(row)
                log(f"{row['id']} @{row['creator']}: {row['views']} views, {row['transcript_source']}, "
                    f"{(row.get('breakdown') or {}).get('words', 0)} words, thumb {row['thumb_bytes']} B, {row['seconds']}s")
            except Exception as e:  # noqa: BLE001
                report["errors"].append({"url": u, "error": f"{type(e).__name__}: {str(e)[:300]}"})
                log(f"{u}: FAILED {str(e)[:200]}")
            if i < len(urls) - 1:
                time.sleep(random.uniform(*config.SLEEP_RANGE))
    report["finished"] = now()
    (out / "report.json").write_text(json.dumps(report, indent=2, default=str))
    log(f"dry run: {len(report['videos'])} videos, {len(report['errors'])} errors -> {out / 'report.json'}")
    return 0


def resolve_mode(trigger, mode=None, urls=(), handles=()):
    """(mode, urls, handles) for this run. Pushes read scout/run.txt; the Actions tab passes inputs."""
    urls, handles = list(urls), list(handles)
    run_file = Path("scout/run.txt")
    if trigger == "push" and run_file.exists():
        lines = [ln.strip() for ln in run_file.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
        if lines and not lines[0].startswith(("http", "@")):
            mode = mode or lines[0].split()[0]
        urls += [ln for ln in lines if ln.startswith("http")]
        handles += [ln.lstrip("@") for ln in lines if ln.startswith("@")]
    if trigger == "workflow_dispatch":
        mode = mode or os.environ.get("INPUT_MODE") or None
        urls += os.environ.get("INPUT_URLS", "").split()
    return mode or "run", urls, handles


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["run", "queue", "dry-run", "import", "flags", "analyze", "postmortem"])
    ap.add_argument("--url", nargs="*", default=[])
    ap.add_argument("--handle", nargs="*", default=[])
    ap.add_argument("--seed", default="seed/transcripts_db.json")
    ap.add_argument("--trigger", default="local")
    ap.add_argument("--out", default="out")
    args = ap.parse_args(argv)

    mode, urls, handles = resolve_mode(args.trigger, args.mode, args.url, args.handle)
    log(f"scout: mode={mode} trigger={args.trigger} urls={len(urls)}")
    if mode in ("flags", "analyze"):
        log(f"{mode}-only run: skipping collection")
        return 0

    if mode == "dry-run":
        return dry_run(handles or ([] if urls else ["6ixncxrlo"]), urls, args.out)

    try:
        db = Supabase(config.SUPABASE_URL, config.SUPABASE_KEY)
    except Exception as e:  # noqa: BLE001
        log(f"! {e}")
        return 2
    if mode == "import":
        n, queued = import_seed(db, args.seed)
        log(f"imported {n} transcripts; {queued} queued for metadata + thumbnails")
    return Scout(db, args.trigger).run(urls=urls or None, watchlist=mode not in ("queue", "postmortem"),
                                       postmortem=mode == "postmortem")


if __name__ == "__main__":
    sys.exit(main())
