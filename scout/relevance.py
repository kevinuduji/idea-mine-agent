"""Relevance check for videos Kevin saved on TikTok (Favorites and Liked, sent by the Chrome extension).

Lenient on purpose: a saved video is kept unless it obviously can't help Kevin's content (an accidental save,
a meme with nothing to learn, a cooking clip). Anything with a usable hook, format, edit, story or topic stays.
The obvious misses get hidden (videos.hidden_at), never deleted, and Kevin can restore them from the Engine or
Idea Mine. Without the Claude subscription token nothing is judged and saves stay unchecked for the next run.

  python -m scout.relevance
"""
import argparse
import sys
from datetime import datetime, timezone

from . import claude, config
from .supa import Supabase

BATCH = 20
MAX_PER_RUN = 100

PROMPT = """You screen TikToks a creator saved (Favorites or Liked) before they go into his research library.

The creator: {niche}
Creators and topics he already studies: {seeds}

For each video in the JSON on stdin, decide "keep" or "unrelated".
Be LENIENT. Choose "unrelated" ONLY when it is obvious the video gives him nothing to learn from: no link to his
topics AND no hook, format, editing, storytelling or packaging idea worth copying (for example an accidental save,
a random meme, a recipe, sports highlights, a friend's personal post). If there is any plausible lesson, or you
are unsure, choose "keep". Give a short reason (under 15 words) for every video."""

SCHEMA = {
    "type": "object",
    "properties": {"videos": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "verdict": {"type": "string", "enum": ["keep", "unrelated"]},
                       "reason": {"type": "string"}},
        "required": ["id", "verdict", "reason"]}}},
    "required": ["videos"],
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def payload(v):
    return {"id": v["id"], "creator": v.get("creator"), "caption": (v.get("title") or "")[:500],
            "transcript": (v.get("transcript") or "")[:1200], "is_slideshow": bool(v.get("is_photo")),
            "views": v.get("views")}


def apply(db, judged, ids):
    """Write verdicts. Only ids we sent are touched, and a video Kevin already hid or restored is left alone."""
    stamp = now()
    kept = hidden = 0
    for j in judged:
        vid = str(j.get("id") or "")
        if vid not in ids:
            continue
        verdict = "unrelated" if j.get("verdict") == "unrelated" else "keep"
        reason = (j.get("reason") or "")[:200]
        db.update("my_saves", {"video_id": vid},
                  {"relevance": verdict, "relevance_reason": reason, "checked_at": stamp})
        if verdict == "unrelated":
            db.update_in("videos", "id", [vid], {"hidden_at": stamp, "hidden_reason": f"filter: {reason}"},
                         hidden_at="is.null")
            hidden += 1
        else:
            kept += 1
    return kept, hidden


def run(db, log=print):
    if not claude.available():
        log("relevance: no Claude subscription token; saved videos stay unchecked")
        return 0
    saves = db.select("my_saves", select="video_id", relevance="eq.unchecked", order="first_seen_at",
                      limit=MAX_PER_RUN * 3)
    if not saves:
        log("relevance: nothing new to check")
        return 0
    ids = [s["video_id"] for s in saves]
    videos = db.select("videos", select="id,creator,title,transcript,is_photo,views",
                       id=f"in.({','.join(ids)})", collected_at="not.is.null", limit=MAX_PER_RUN)
    if not videos:
        log(f"relevance: {len(ids)} saved videos waiting to be collected first")
        return 0
    seeds = ", ".join(sorted({w["value"] for w in db.select("watchlist", select="value", active="is.true")}))[:1500]
    prompt = PROMPT.format(niche=config.NICHE, seeds=seeds or "none yet")
    kept = hidden = 0
    for i in range(0, len(videos), BATCH):
        batch = videos[i:i + BATCH]
        try:
            judged = claude.ask_json(prompt, SCHEMA, [payload(v) for v in batch]).get("videos") or []
        except Exception as e:  # noqa: BLE001
            log(f"relevance: batch failed ({str(e)[:160]}); those stay unchecked")
            continue
        k, h = apply(db, judged, {v["id"] for v in batch})
        kept, hidden = kept + k, hidden + h
    log(f"relevance: {kept} kept, {hidden} hidden as obviously unrelated (restore any from the Engine or Idea Mine)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trigger", default="local")
    ap.parse_args(argv)
    try:
        db = Supabase(config.SUPABASE_URL, config.SUPABASE_KEY)
    except Exception as e:  # noqa: BLE001
        print(f"! {e}")
        return 0
    return run(db)


if __name__ == "__main__":
    sys.exit(main())
