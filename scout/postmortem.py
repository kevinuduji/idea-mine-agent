"""Post Mortem (M4): Kevin's own posts, checked when he logs them and 24 and 72 hours after they go up.

  log_my_post (Scout MCP)   a my_posts row and three checks: start, 24h and 72h
  Scout, every run          take_checks(): resolves the post (its id, when it went up, that it's Kevin's),
                            schedules the 24h and 72h checks from the post time, and takes the ones that are due:
                            views, likes, comments, shares, saves and Kevin's follower count
  postmortem-tick           hourly pg_cron job that starts a `postmortem` Scout run when a check is due
  this module (main)        after flags: claims and flags get their "for you" results (scout/personal.py), and
                            every 24h and 72h check gets a report on my_posts.report

Reports compare the post with Kevin's usual: views against his median, engagement rates against his other posts,
and followers gained per 1,000 views since the first check (his goal is 1,000 followers, which unlocks the bio
link). At 72h the post is settled and counts toward which claims hold for him; the report shows each claim the
post followed or went against, and its confidence without and with this post.

  python -m scout.postmortem              reports and "for you" results (what the workflow step runs)
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone
from statistics import median

from . import claims, config, personal, tiktok
from .supa import Supabase, SupabaseError

METRICS = ("views", "likes", "comments", "shares", "saves")
HOURS = {"24h": 24, "72h": 72}
MAX_ATTEMPTS = 24        # about a day of hourly runs before a check gives up
SNAPSHOT_EARLY = timedelta(minutes=30)   # a listing snapshot this close before the due time still counts
LATE = timedelta(hours=2)                 # past this, a check prefers the snapshot nearest its due time
FRESH = timedelta(hours=2)                # Kevin's follower count is only current, so use it for fresh snapshots
REPORT_CLAIMS = 12


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ts(x):
    return datetime.fromisoformat(str(x).replace("Z", "+00:00")) if x else None


def my_handles(db):
    rows = db.select("my_accounts", select="handle")
    return {r["handle"].lower() for r in rows} | set(config.MY_HANDLES)


# ---------- checks (called by Scout, scout/run.py) ----------

def resolve(db, p, handles, log):
    """Fill in the post's id and post time, and make sure it's Kevin's. Returns the updated post or None."""
    v = None
    if p.get("video_id"):
        rows = db.select("videos", select="id,url,posted_at,creator", id=f"eq.{p['video_id']}")
        v = rows[0] if rows and rows[0].get("posted_at") else None
    if v is None:
        item, _ = tiktok.fetch_video(p["url"])
        row = tiktok.parse_item(item)[0]
        row["is_mine"] = (row.get("creator") or "").lower() in handles
        db.upsert("videos", [{k: row[k] for k in ("id", "platform", "url", "creator", "title", "posted_at", "duration_s",
                                                  *METRICS, "creator_followers", "is_mine")}], on_conflict="id")
        v = row
    if (v.get("creator") or "").lower() not in handles:
        db.update("my_posts", {"id": p["id"]}, {"status": "not_mine", "video_id": v["id"], "updated_at": now(),
                                               "status_note": f"posted by @{v.get('creator')}, not one of your accounts"})
        log(f"post mortem: {p['url']} is by @{v.get('creator')}, not Kevin; not tracking it")
        return None
    db.update("videos", {"id": v["id"]}, {"is_mine": True})
    posted = ts(v["posted_at"])
    db.update("my_posts", {"id": p["id"]}, {"video_id": v["id"], "posted_at": posted.isoformat(), "status": "tracking",
                                           "updated_at": now()})
    for cp, h in HOURS.items():
        db.update("post_checks", {"post_id": p["id"], "checkpoint": cp}, {"due_at": (posted + timedelta(hours=h)).isoformat()})
    return dict(p, video_id=v["id"], posted_at=posted.isoformat(), status="tracking", url=v.get("url") or p["url"])


def take_checks(db, log=print):
    """Resolve newly logged posts and take every check that's due. Returns the checks taken."""
    try:
        posts = {p["id"]: p for p in db.select("my_posts", select="id,url,video_id,posted_at,status",
                                               status="in.(waiting,tracking)")}
    except SupabaseError as e:
        if any(k in str(e) for k in ("PGRST205", "Could not find the table", "-> 404")):
            return []
        raise
    if not posts:
        return []
    handles = my_handles(db)
    for pid, p in list(posts.items()):
        if p["status"] == "tracking" and p.get("posted_at"):
            continue
        try:
            got = resolve(db, p, handles, log)
            posts[pid] = got
            if got is None:
                posts.pop(pid)
        except tiktok.TikTokGone as e:
            db.update("my_posts", {"id": pid}, {"status": "failed", "status_note": str(e)[:300], "updated_at": now()})
            posts.pop(pid)
            log(f"post mortem: {p['url']}: {e}")
        except Exception as e:  # noqa: BLE001 - try again next run
            posts.pop(pid)
            log(f"post mortem: couldn't resolve {p['url']} yet ({str(e)[:150]})")
    due = db.select("post_checks", select="post_id,checkpoint,due_at,attempts", taken_at="is.null",
                    due_at=f"lte.{now()}", attempts=f"lt.{MAX_ATTEMPTS}", order="due_at")
    taken = []
    for c in due:
        p = posts.get(c["post_id"])
        if not p:
            continue
        key = {"post_id": c["post_id"], "checkpoint": c["checkpoint"]}
        # A check that's hours late reads better from the snapshot taken nearest its due time than from today.
        if c.get("due_at") and datetime.now(timezone.utc) - ts(c["due_at"]) > LATE:
            snap = from_snapshot(db, p, c)
            if snap and datetime.now(timezone.utc) - ts(snap["taken_at"]) > LATE:
                db.update("post_checks", key, {**snap, "attempts": (c.get("attempts") or 0) + 1, "last_error": None})
                taken.append(dict(key, video_id=p["video_id"]))
                log(f"post mortem: late {c['checkpoint']} check on {p['video_id']} from the snapshot nearest its due "
                    f"time ({snap['taken_at']}): {snap.get('views')} views")
                continue
        try:
            item, _ = tiktok.fetch_video(p["url"])
            row = tiktok.parse_item(item)[0]
            stamp = now()
            snap = {k: row.get(k) for k in METRICS}
            db.update("post_checks", key, {**snap, "followers": row.get("creator_followers"), "taken_at": stamp,
                                           "last_error": None, "attempts": (c.get("attempts") or 0) + 1})
            db.update("videos", {"id": row["id"]}, {**snap, "creator_followers": row.get("creator_followers"),
                                                    "metrics_at": stamp})
            db.insert("video_metrics", [{"video_id": row["id"], **snap}])
            late = (ts(stamp) - ts(c["due_at"])).total_seconds() / 3600 if c.get("due_at") else 0
            taken.append(dict(key, video_id=row["id"]))
            log(f"post mortem: {c['checkpoint']} check on {row['id']}: {row.get('views')} views, "
                f"{row.get('creator_followers')} followers" + (f" ({late:.0f}h late)" if late >= 2 else ""))
        except Exception as e:  # noqa: BLE001
            snap = from_snapshot(db, p, c)
            if snap:
                db.update("post_checks", key, {**snap, "attempts": (c.get("attempts") or 0) + 1,
                                               "last_error": f"detail page failed, used profile listing: {str(e)[:200]}"})
                late = (ts(snap["taken_at"]) - ts(c["due_at"])).total_seconds() / 3600
                taken.append(dict(key, video_id=p["video_id"]))
                log(f"post mortem: {c['checkpoint']} check on {p['video_id']} from the profile listing "
                    f"(detail page failed): {snap.get('views')} views" + (f" ({late:.0f}h late)" if late >= 2 else ""))
                continue
            db.update("post_checks", key, {"attempts": (c.get("attempts") or 0) + 1, "last_error": str(e)[:300]})
            log(f"post mortem: {c['checkpoint']} check on {p['url']} failed ({str(e)[:150]})")
    return taken


def from_snapshot(db, p, c):
    """Fallback when TikTok's detail page won't serve the post (it happens with slideshows for logged-out
    visitors): every run lists Kevin's profile first, which stores a video_metrics snapshot. Use the first snapshot
    at or after the due time. Followers come from his profile only when the snapshot is fresh (there is no
    follower history to look back on). Returns check values or None."""
    if not p.get("video_id") or not c.get("due_at"):
        return None
    since = (ts(c["due_at"]) - SNAPSHOT_EARLY).isoformat()
    rows = db.select("video_metrics", select="captured_at," + ",".join(METRICS), video_id=f"eq.{p['video_id']}",
                     captured_at=f"gte.{since}", order="captured_at", limit=1)
    if not rows:
        return None
    snap = rows[0]
    followers = None
    if datetime.now(timezone.utc) - ts(snap["captured_at"]) <= FRESH:
        you = db.select("creators", select="followers", handle=f"in.({','.join(sorted(my_handles(db)))})")
        followers = you[0].get("followers") if you else None
    return {**{k: snap.get(k) for k in METRICS}, "followers": followers, "taken_at": snap["captured_at"]}


# ---------- reports (after flags, in the Post Mortem workflow step) ----------

def rate(n, views):
    return None if n is None or not views else n / views


def pct(x):
    return None if x is None else round(100 * x, 2)


def build_report(db, cp, check, start, post, video, you, others, peers, mine, claim_rows):
    views = check.get("views")
    med = you.get("median_views")
    taken, posted = ts(check["taken_at"]), ts(post.get("posted_at"))
    r = {"checkpoint": cp, "taken_at": check["taken_at"],
         "hours_after_post": round((taken - posted).total_seconds() / 3600, 1) if taken and posted else None,
         **{k: check.get(k) for k in METRICS},
         "vs_your_median": round(views / med, 2) if views is not None and med else None,
         "your_median_views": med}
    same = [o[cp] for o in peers if o.get(cp) is not None]
    if len(same) >= 3:
        r[f"vs_your_posts_at_{cp}"] = round(views / median(same), 2) if median(same) else None
    usual = {}
    for k in ("likes", "comments", "shares", "saves"):
        rates = [x for o in others if (x := rate(o.get(k), o.get("views"))) is not None]
        mine_rate = rate(check.get(k), views)
        if mine_rate is not None:
            usual[f"{k}_per_100_views"] = {"this_post": pct(mine_rate),
                                           "your_usual": pct(median(rates)) if rates else None}
    r["engagement"] = usual
    f0, f1 = (start or {}).get("followers"), check.get("followers")
    if f0 is not None and f1 is not None:
        gained = f1 - f0
        r["followers_gained"] = gained
        r["followers_per_1k_views"] = round(gained / views * 1000, 1) if views else None
        overlap = [o for o in peers if o.get("posted_at") and posted and o["video_id"] != post["video_id"]
                   and abs((ts(o["posted_at"]) - posted).total_seconds()) < 72 * 3600]
        if overlap:
            r["followers_note"] = (f"approximate: {len(overlap)} other logged post(s) went up within 72 hours of this "
                                   "one, and their new followers count here too")
    if cp == "72h" and post.get("video_id") in mine["ratio"]:
        vid = post["video_id"]
        rows = []
        for c in claim_rows:
            f, followed = personal.claim_values(c, mine)
            if f is None or vid not in followed:
                continue
            market = float(c.get("market_confidence") if c.get("market_confidence") is not None else c["confidence"])
            before = personal.combine(market, personal.claim_result(c, mine, exclude=vid))
            after_r = personal.claim_result(c, mine)
            after = personal.combine(market, after_r)
            rows.append({"claim_id": c["id"], "claim": c["text"], "flag": f["name"], "followed": followed[vid],
                         "confidence_before": before, "confidence_after": after,
                         "weight": after_r["weight"] if after_r else 0, "for_you": after_r and after_r["text"]})
        rows.sort(key=lambda x: (-abs(x["confidence_after"] - x["confidence_before"]), not x["followed"]))
        r["claims"] = {"followed": sum(x["followed"] for x in rows), "went_against": sum(not x["followed"] for x in rows),
                       "biggest_moves": rows[:REPORT_CLAIMS]}
        db.upsert("evidence", [{"video_id": vid, "claim_id": x["claim_id"],
                                "flag_id": next((c["flag_id"] for c in claim_rows if c["id"] == x["claim_id"]), None),
                                "checkpoint": "72h", "followed": x["followed"], "ratio": mine["ratio"].get(vid),
                                "confidence_before": x["confidence_before"], "confidence_after": x["confidence_after"],
                                "weight": x["weight"]} for x in rows], on_conflict="video_id,claim_id,checkpoint")
    elif cp == "72h":
        r["claims"] = {"note": "Not counted yet: the post needs an outlier score (your median) and 3 days online."}
    r["summary"] = summary(r, video)
    return r


def summary(r, video):
    bits = [f"{r['checkpoint']}: {r['views']:,} views" if r.get("views") is not None else f"{r['checkpoint']}: no views yet"]
    if r.get("vs_your_median") is not None:
        bits[0] += f" ({r['vs_your_median']:g}x your median of {r['your_median_views']:,})"
    if r.get("followers_gained") is not None:
        per = r.get("followers_per_1k_views")
        bits.append(f"{r['followers_gained']:+,} followers" + (f" ({per:g} per 1,000 views)" if per is not None else ""))
    c = r.get("claims") or {}
    if c.get("biggest_moves"):
        top = c["biggest_moves"][0]
        moved = top["confidence_after"] != top["confidence_before"]
        bits.append(f"followed {c['followed']} claims and went against {c['went_against']}; " +
                    (f"biggest move: \"{top['claim'][:80]}\" {top['confidence_before']:g} to {top['confidence_after']:g}"
                     if moved else "no claim's confidence moved with it yet"))
    return "; ".join(bits) + "."


def write_reports(db, mine, log=print):
    pending = db.select("post_checks", select="post_id,checkpoint,taken_at,views,likes,comments,shares,saves,followers",
                        taken_at="not.is.null", reported_at="is.null")
    if not pending:
        return 0
    stamp = now()
    handles = my_handles(db)
    you = (db.select("creators", select="handle,median_views,followers", handle=f"in.({','.join(sorted(handles))})")
           or [{}])[0]
    posts = {p["id"]: p for p in db.select("my_posts", select="id,url,video_id,posted_at,status,report",
                                           id=f"in.({','.join(str(c['post_id']) for c in pending)})")}
    all_checks = db.select("post_checks", select="post_id,checkpoint,views,followers,taken_at")
    by_post = {}
    for c in all_checks:
        by_post.setdefault(c["post_id"], {})[c["checkpoint"]] = c
    logged = db.select("my_posts", select="id,video_id,posted_at", status="in.(tracking,done)")
    others_cut = (datetime.now(timezone.utc) - timedelta(days=personal.SETTLE_DAYS)).isoformat()
    others = db.select("videos", select="id,views,likes,comments,shares,saves", is_mine="is.true",
                       posted_at=f"lte.{others_cut}")
    claim_rows = db.select("claims", select="id,text,testable,flag_id,flag_value,direction,confidence,market_confidence",
                           flag_id="not.is.null")
    n = 0
    for c in pending:
        p = posts.get(c["post_id"])
        key = {"post_id": c["post_id"], "checkpoint": c["checkpoint"]}
        if not p or c["checkpoint"] == "start":
            db.update("post_checks", key, {"reported_at": stamp})
            continue
        peers = [dict(video_id=o["video_id"], posted_at=o["posted_at"],
                      **{cp: (by_post.get(o["id"], {}).get(cp) or {}).get("views") for cp in HOURS})
                 for o in logged if o["id"] != p["id"]]
        video = (db.select("videos", select="id,title,outlier_score", id=f"eq.{p['video_id']}") or [{}])[0]
        rep = build_report(db, c["checkpoint"], c, by_post.get(p["id"], {}).get("start"), p, video, you,
                           [o for o in others if o["id"] != p["video_id"]], peers, mine, claim_rows)
        report = dict(p.get("report") or {})
        report[c["checkpoint"]] = rep
        values = {"report": report, "updated_at": stamp}
        if c["checkpoint"] == "72h":
            values["status"] = "done"
        db.update("my_posts", {"id": p["id"]}, values)
        db.update("post_checks", key, {"reported_at": stamp})
        p["report"] = report
        n += 1
        log(f"post mortem: {rep['summary']}")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trigger", default="local")
    args = ap.parse_args(argv)
    from .run import resolve_mode
    mode = resolve_mode(args.trigger)[0]
    if mode in ("dry-run",):
        print(f"post mortem: skipped in {mode} mode", flush=True)
        return 0
    say = lambda m: print(m, flush=True)  # noqa: E731
    try:
        db = Supabase(config.SUPABASE_URL, config.SUPABASE_KEY)
        mine = personal.load(db)
    except SupabaseError as e:
        if any(k in str(e) for k in ("PGRST205", "PGRST204", "Could not find", "-> 404", "42703")):
            say("post mortem: tables missing; apply supabase/migrations/20261119080000_post_mortem.sql first. Skipping.")
            return 0
        raise
    say(f"post mortem: {len(mine['ratio'])} of your posts are settled (3+ days old, with your median)")
    claims.test_claims(db, log=lambda m: say(f"post mortem: {m}"), mine=mine)
    n = personal.save_flag_results(db, mine, now())
    say(f"post mortem: {n} flags can be compared on your posts")
    write_reports(db, mine, log=say)
    return 0


if __name__ == "__main__":
    sys.exit(main())
