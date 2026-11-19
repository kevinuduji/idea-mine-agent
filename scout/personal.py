"""Post Mortem, part 2: does a flag or claim hold for Kevin? (the spec's "Verify on Kevin")

Uses Kevin's settled posts (3+ days old, the same rule as the Analyst). Each post's result is its outlier score:
its views divided by Kevin's median views, so "1.6x" means 60% more views than his usual.

Claims. Posts that do what a claim recommends (have the flag; clearly more of it than his usual, meaning above his
median, for numbers; or the named option for categories) are compared with the posts that don't:
  effect         the followers' median outlier score / the others' median
  works          effect >= 1.25 (posts that follow it got 25%+ more views, relative to his usual)
  backfires      effect <= 0.80
  no_difference  in between
  too_few        no settled post on one of the two sides yet
Kevin's posts count for m / (m + 4) of a claim's confidence, where m is the number of posts on the smaller side
(1 on each side = 20%, 4 = 50%, 12 = 75%). A handful of posts can't outweigh the market data, and his own results
take over as they pile up (spec: "Kevin's own results: highest, once enough posts exist"):
  confidence = (1 - weight) x market confidence + weight x target(effect)
  target(effect) runs smoothly from 0.10 (effect 0.80 or less) through 0.20 (no gap, 1.0) to 0.85 (1.25 or more),
  so every post that shifts the medians moves the confidence a little, with no cliff at the verdict lines.

Flags get the same split with no confidence ("for you"): posts with the flag against posts without it (above vs
at or below his median for numbers, each option against the rest for categories).
"""
import math
from datetime import datetime, timedelta, timezone
from statistics import median

from .analyst import AS_CATEGORY, fmt, value_of

SETTLE_DAYS = 3
PRIOR = 4
WORKS, BACKFIRES = 1.25, 0.80
HIGH, FLAT, LOW = 0.85, 0.20, 0.10   # confidence targets at effect >= WORKS, 1.0 and <= BACKFIRES
WORDS = {"works": "So far it works for you", "backfires": "So far it does the opposite for you",
         "no_difference": "No clear difference yet"}


def target(effect):
    """Kevin's effect (followers' median / others') as a confidence target."""
    if effect >= 1:
        return FLAT + (HIGH - FLAT) * min(1.0, (effect - 1) / (WORKS - 1))
    return FLAT - (FLAT - LOW) * min(1.0, (1 - effect) / (1 - BACKFIRES))


def kind_of(flag):
    return "category" if flag["name"] in AS_CATEGORY else flag["value_type"]


def load(db):
    """Kevin's settled posts and their flag values:
    {"ratio": {video_id: outlier score}, "values": {flag_id: {video_id: value}}, "flags": {flag_id: row}}"""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=SETTLE_DAYS)).isoformat()
    posts = db.select("videos", select="id,outlier_score", is_mine="is.true", posted_at=f"lte.{cutoff}",
                      outlier_score="not.is.null")
    ratio = {p["id"]: float(p["outlier_score"]) for p in posts}
    flags = {f["id"]: f for f in db.select("flags", select="id,name,value_type,status,options,mine_verdict,"
                                                               "mine_effect,mine_n,mine_evidence")}
    values, ids = {}, sorted(ratio)
    for i in range(0, len(ids), 50):
        for r in db.select("video_flags", select="video_id,flag_id,value_num,value_text",
                           video_id=f"in.({','.join(ids[i:i + 50])})"):
            f = flags.get(r["flag_id"])
            v = value_of(r, f["value_type"]) if f else None
            if v is None:
                continue
            if f["name"] in AS_CATEGORY:
                v = AS_CATEGORY[f["name"]](v)
            values.setdefault(r["flag_id"], {})[r["video_id"]] = v
    return {"ratio": ratio, "values": values, "flags": flags}


def compare(yes, no):
    """yes, no: outlier scores of the two groups."""
    m = min(len(yes), len(no))
    out = {"n_yes": len(yes), "n_no": len(no), "weight": round(m / (m + PRIOR), 3) if m else 0.0,
           "effect": None, "yes_x": None, "no_x": None, "verdict": "too_few"}
    if not m:
        return out
    a, b = median(yes), median(no)
    effect = a / b if b > 0 else (9.99 if a > 0 else 1.0)
    out.update(yes_x=round(a, 2), no_x=round(b, 2), effect=round(min(effect, 9.99), 3),
               verdict="works" if effect >= WORKS else "backfires" if effect <= BACKFIRES else "no_difference")
    return out


def follows(claim, flag, v, med):
    """Did a post with value v do what the claim recommends? None when it can't tell."""
    up = claim.get("direction") == 1
    kind = kind_of(flag)
    if kind == "bool":
        return bool(v) if up else not bool(v)
    if kind == "number":   # clearly more (or less) than his usual follows it; at the median doesn't
        if med is None:
            return None
        return v > med if up else v < med
    option = (claim.get("flag_value") or "").strip().lower()
    if not option:
        return None
    return (v == option) if up else (v != option)


def claim_values(claim, mine, exclude=None):
    """{video_id: followed?} for Kevin's settled posts that have the claim's flag."""
    f = mine["flags"].get(claim.get("flag_id"))
    if not claim.get("testable") or not f or claim.get("direction") not in (1, -1):
        return None, None
    vals = {k: v for k, v in mine["values"].get(f["id"], {}).items() if k != exclude and k in mine["ratio"]}
    med = median(vals.values()) if kind_of(f) == "number" and vals else None
    out = {}
    for vid, v in vals.items():
        fl = follows(claim, f, v, med)
        if fl is not None:
            out[vid] = fl
    return f, out


def claim_result(claim, mine, exclude=None):
    """Kevin's posts on one claim, or None when the claim has no flag to check them with."""
    f, followed = claim_values(claim, mine, exclude)
    if f is None:
        return None
    r = compare([mine["ratio"][k] for k, fl in followed.items() if fl],
                [mine["ratio"][k] for k, fl in followed.items() if not fl])
    if r["verdict"] == "too_few":
        n = r["n_yes"] + r["n_no"]
        r["text"] = ("None of your settled posts can be checked against this yet." if not n else
                     "Only one of your settled posts can be checked against this so far, and it follows it." if n == 1 and r["n_yes"] else
                     "Only one of your settled posts can be checked against this so far, and it doesn't follow it." if n == 1 else
                     f"All {n} of your settled posts that can be checked follow it, so there's nothing to compare yet."
                     if r["n_yes"] else
                     f"None of your settled posts follows it yet ({n} don't), so there's nothing to compare.")
    else:
        r["text"] = (f"On your posts: {r['n_yes']} that follow it got {r['yes_x']:g}x your median views vs "
                     f"{r['no_x']:g}x for the {r['n_no']} that don't. {WORDS[r['verdict']]} "
                     f"(your posts count for {r['weight']:.0%} of the confidence).")
    return r


def combine(market, result):
    """Blend the market confidence with Kevin's posts."""
    market = float(market)
    if not result or result["verdict"] == "too_few" or not result["weight"]:
        return round(market, 2)
    w = result["weight"]
    return round((1 - w) * market + w * target(result["effect"]), 2)


def flag_result(flag, mine):
    """Kevin's posts with and without one flag."""
    vals = {k: v for k, v in mine["values"].get(flag["id"], {}).items() if k in mine["ratio"]}
    if not vals:
        return {"verdict": "too_few", "effect": None, "n": 0, "text": "None of your settled posts has this flag yet."}
    kind, ratio = kind_of(flag), mine["ratio"]
    if kind == "bool":
        splits = [("With it", "without it", [ratio[k] for k, v in vals.items() if v],
                   [ratio[k] for k, v in vals.items() if not v])]
    elif kind == "number":
        med = median(vals.values())
        splits = [(f"Above your median ({fmt(med, flag['name'])})", "at or below it",
                   [ratio[k] for k, v in vals.items() if v > med], [ratio[k] for k, v in vals.items() if v <= med])]
    else:
        splits = [(str(o), "the rest", [ratio[k] for k, v in vals.items() if v == o],
                   [ratio[k] for k, v in vals.items() if v != o]) for o in sorted(set(vals.values()), key=str)]
    results = []
    for label, rest, yes, no in splits:
        r = compare(yes, no)
        r.update(label=label, rest=rest)
        results.append(r)
    comparable = [r for r in results if r["verdict"] != "too_few"]
    if not comparable:
        return {"verdict": "too_few", "effect": None, "n": 0,
                "text": "Only one of your settled posts has this flag so far, so there's nothing to compare yet."
                        if len(vals) == 1 else
                        f"All {len(vals)} of your settled posts have the same value, so there's nothing to compare yet."}
    best = max(comparable, key=lambda r: (abs(math.log(r["effect"])) if r["effect"] > 0 else 0, r["weight"]))
    verdict = {"works": "helps", "backfires": "hurts", "no_difference": "no_difference"}[best["verdict"]]
    return {"verdict": verdict, "effect": best["effect"], "n": min(best["n_yes"], best["n_no"]),
            "text": f"{best['label']}: {best['n_yes']} of your posts got {best['yes_x']:g}x your median views; "
                    f"{best['rest']}: {best['n_no']} got {best['no_x']:g}x."}


def save_flag_results(db, mine, stamp):
    """Write each flag's "for you" result. Returns how many flags have a comparison."""
    n = 0
    for f in mine["flags"].values():
        r = flag_result(f, mine)
        n += r["verdict"] != "too_few"
        old = (f.get("mine_verdict"), None if f.get("mine_effect") is None else round(float(f["mine_effect"]), 3),
               f.get("mine_n"), f.get("mine_evidence"))
        if old != (r["verdict"], r["effect"], r["n"], r["text"]):
            db.update("flags", {"id": f["id"]}, {"mine_verdict": r["verdict"], "mine_effect": r["effect"],
                                                 "mine_n": r["n"], "mine_evidence": r["text"], "mine_updated_at": stamp})
    return n
