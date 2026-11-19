"""Analyst (M3), part 1: which candidate flags predict outliers.

Runs after Scout's daily run. For every flag it compares outliers (2x or more their creator's median views) with
flops (below the creator's median), using settled posts only (3+ days old) and leaving out Kevin's own:

  number flags    medians in each group, Mann-Whitney test
  yes/no flags    share that's true in each group, Fisher exact test
  category flags  each value against the rest (Fisher); the strongest value is the headline
                  (posting hour and weekday are treated as categories)

The effect is the rank-biserial correlation, from -1 to 1. Positive means higher, or more common, in outliers.
For a yes/no flag it is simply the gap between the two shares (72% vs 31% -> 0.41). P-values are corrected for
testing many flags at once (Benjamini-Hochberg q-values).

Each night every flag gets a verdict:
  signal   q < 0.10 and |effect| >= 0.20
  noise    30+ outliers and 30+ flops, p >= 0.5 and |effect| < 0.10
  too_few  under 12 outliers or 12 flops have this flag
  weak     anything else

Status changes need the same verdict on 3 of the last 5 nights, so one lucky batch can't promote a flag:
  candidate -> core     signal on 3 of the last 5, pointing the same way
  core -> candidate     signal on at most 1 of the last 5
  candidate -> retired  noise on 3 of the last 5 (archived, still scored)
  retired -> candidate  a signal again
"""
import argparse
import math
import sys
from collections import defaultdict
from statistics import median

from scipy.stats import fisher_exact, mannwhitneyu

from . import config
from .supa import Supabase, SupabaseError

OUTLIER_MIN = 2.0          # outlier: views >= 2x the creator's median
FLOP_MAX = 1.0             # flop: below the creator's median
MIN_GROUP = 12
SIGNAL_Q, SIGNAL_EFFECT = 0.10, 0.20
NOISE_N, NOISE_P, NOISE_EFFECT = 30, 0.5, 0.10
MIN_CATEGORY = 8           # a category value needs this many videos (outliers + flops) to be tested
HISTORY = 5                # nights looked at for status changes
NEEDED = 3                 # of those, how many must agree

UNITS = {"words_per_second": " words/s", "seconds_to_value": "s", "seconds_to_first_word": "s",
         "seconds_to_first_payoff": "s", "duration_s": "s", "cta_position_pct": "%", "complex_words_pct": "%"}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def hour_bucket(h):
    h = int(h)
    return "night (0-5)" if h < 6 else "morning (6-11)" if h < 12 else "afternoon (12-17)" if h < 18 else "evening (18-23)"


AS_CATEGORY = {"post_hour_ct": hour_bucket, "post_weekday_ct": lambda d: WEEKDAYS[int(d) % 7]}


def group_of(score):
    return "outlier" if score >= OUTLIER_MIN else "flop" if score < FLOP_MAX else "typical"


def fmt(x, name=""):
    if x is None:
        return "n/a"
    s = f"{x:.0f}" if abs(x) >= 100 or float(x).is_integer() else f"{x:.1f}" if abs(x) >= 10 else f"{x:.2f}"
    return s + UNITS.get(name, "")


def bh(pvals):
    """Benjamini-Hochberg q-values, same order as the input."""
    n = len(pvals)
    order = sorted(range(n), key=lambda i: pvals[i])
    q = [0.0] * n
    running = 1.0
    for rank in range(n, 0, -1):
        i = order[rank - 1]
        running = min(running, pvals[i] * n / rank)
        q[i] = min(running, 1.0)
    return q


def value_of(row, vtype):
    """The flag value as Python: float for numbers, bool for yes/no, str for categories (None when missing)."""
    if vtype == "number":
        return None if row.get("value_num") is None else float(row["value_num"])
    if vtype == "bool":
        if row.get("value_text") in ("true", "false"):
            return row["value_text"] == "true"
        return None if row.get("value_num") is None else float(row["value_num"]) >= 0.5
    v = (row.get("value_text") or "").strip().lower()
    return v or None


def _shares(a, b):
    return (sum(a) / len(a) if a else 0.0), (sum(b) / len(b) if b else 0.0)


def _fisher(a, b):
    t1, t2 = sum(a), sum(b)
    return fisher_exact([[t1, len(a) - t1], [t2, len(b) - t2]])[1]


def score_flags(rows):
    """rows: dicts with video_id, outlier_score, flag_id, name, value_type, value_num, value_text.
    Returns (one score dict per flag, counts by group)."""
    groups = {}
    by_flag = defaultdict(list)
    meta = {}
    for r in rows:
        if r.get("outlier_score") is None:
            continue
        groups[r["video_id"]] = group_of(float(r["outlier_score"]))
        by_flag[r["flag_id"]].append(r)
        meta[r["flag_id"]] = (r["name"], r["value_type"])

    scores, tests = [], []   # tests: (score index, category or None, p) for the q-value pass
    for flag_id, frows in sorted(by_flag.items()):
        name, vtype = meta[flag_id]
        kind = "category" if name in AS_CATEGORY else vtype
        vals = {"outlier": [], "flop": []}
        n = 0
        for r in frows:
            v = value_of(r, vtype)
            if v is None:
                continue
            if name in AS_CATEGORY:
                v = AS_CATEGORY[name](v)
            n += 1
            g = groups[r["video_id"]]
            if g in vals:
                vals[g].append(v)
        a, b = vals["outlier"], vals["flop"]
        s = {"flag_id": flag_id, "name": name, "kind": kind, "n": n, "n_outliers": len(a), "n_flops": len(b),
             "effect": None, "p_value": None, "q_value": None, "outlier_value": None, "flop_value": None,
             "evidence": None, "detail": None}
        scores.append(s)
        if len(a) < MIN_GROUP or len(b) < MIN_GROUP:
            s["evidence"] = f"too few so far: {len(a)} outliers and {len(b)} flops have it (needs {MIN_GROUP} each)"
            continue

        if kind == "number":
            if len(set(a + b)) == 1:
                s.update(effect=0.0, p_value=1.0)
            else:
                u, p = mannwhitneyu(a, b, alternative="two-sided")
                s.update(effect=2 * u / (len(a) * len(b)) - 1, p_value=float(p))
            ma, mb = median(a), median(b)
            s.update(outlier_value=fmt(ma, name), flop_value=fmt(mb, name),
                     evidence=f"median {fmt(ma, name)} in outliers vs {fmt(mb, name)} in flops")
            tests.append((len(scores) - 1, None, s["p_value"]))
        elif kind == "bool":
            pa, pb = _shares(a, b)
            s.update(effect=pa - pb, p_value=float(_fisher(a, b)), outlier_value=f"{pa:.0%}", flop_value=f"{pb:.0%}",
                     evidence=f"true in {pa:.0%} of outliers vs {pb:.0%} of flops")
            tests.append((len(scores) - 1, None, s["p_value"]))
        else:
            cats = {}
            for c in sorted(set(a) | set(b)):
                ia, ib = [x == c for x in a], [x == c for x in b]
                if sum(ia) + sum(ib) < MIN_CATEGORY:
                    continue
                pa, pb = _shares(ia, ib)
                cats[c] = {"outliers": round(pa, 3), "flops": round(pb, 3), "effect": round(pa - pb, 3),
                           "p": float(_fisher(ia, ib)), "q": None}
                tests.append((len(scores) - 1, c, cats[c]["p"]))
            s["detail"] = cats
            if not cats:
                s["evidence"] = f"no single value is common enough yet (needs {MIN_CATEGORY} videos)"

    qs = bh([t[2] for t in tests]) if tests else []
    for (i, cat, _), q in zip(tests, qs):
        if cat is None:
            scores[i]["q_value"] = q
        else:
            scores[i]["detail"][cat]["q"] = q

    for s in scores:
        if s["kind"] == "category" and s["detail"]:
            c, d = min(s["detail"].items(), key=lambda kv: (kv[1]["q"], -abs(kv[1]["effect"])))
            s.update(effect=d["effect"], p_value=d["p"], q_value=d["q"], outlier_value=f"{d['outliers']:.0%}",
                     flop_value=f"{d['flops']:.0%}",
                     evidence=f"{c} in {d['outliers']:.0%} of outliers vs {d['flops']:.0%} of flops")
        s["verdict"] = verdict(s)
    counts = defaultdict(int)
    for g in groups.values():
        counts[g] += 1
    return scores, dict(counts)


def verdict(s):
    if s["n_outliers"] < MIN_GROUP or s["n_flops"] < MIN_GROUP or s["effect"] is None:
        return "too_few"
    e, q, p = abs(s["effect"]), s["q_value"], s["p_value"]
    if q is not None and q < SIGNAL_Q and e >= SIGNAL_EFFECT:
        return "signal"
    if s["n_outliers"] >= NOISE_N and s["n_flops"] >= NOISE_N and p is not None and p >= NOISE_P and e < NOISE_EFFECT:
        return "noise"
    return "weak"


def next_status(status, history):
    """history: (verdict, effect) for the last nights, newest first, including tonight. Returns (status, reason)."""
    recent = history[:HISTORY]
    signals = [e for v, e in recent if v == "signal"]
    noise = sum(1 for v, _ in recent if v == "noise")
    same_way = signals and (all(e > 0 for e in signals) or all(e < 0 for e in signals))
    if status == "candidate" and len(signals) >= NEEDED and same_way:
        return "core", f"signal on {len(signals)} of the last {len(recent)} nights"
    if status == "core" and len(recent) >= HISTORY and len(signals) <= 1:
        return "candidate", f"signal on only {len(signals)} of the last {len(recent)} nights"
    if status == "candidate" and noise >= NEEDED:
        return "retired", f"no difference between outliers and flops on {noise} of the last {len(recent)} nights"
    if status == "retired" and recent and recent[0][0] == "signal":
        return "candidate", "showed a signal again"
    return status, None


def fetch_all(db, table, select, order, page=1000):
    out, offset = [], 0
    while True:
        rows = db.select(table, select=select, order=order, limit=page, offset=offset)
        out += rows
        if len(rows) < page:
            return out
        offset += page


def analyze(db, trigger="local"):
    rows = fetch_all(db, "analyst_rows", "video_id,outlier_score,flag_id,name,value_type,value_num,value_text",
                     "video_id,flag_id")
    scores, counts = score_flags(rows)
    signals = sorted((s for s in scores if s["verdict"] == "signal"), key=lambda s: -abs(s["effect"]))
    summary = (f"{sum(counts.values())} settled videos: {counts.get('outlier', 0)} outliers, "
               f"{counts.get('flop', 0)} flops. " +
               (f"Signals: {', '.join(s['name'] for s in signals)}." if signals else "No flag has a clear signal yet."))
    analysis = db.insert("analyses", [{
        "trigger": trigger, "n_videos": sum(counts.values()), "n_outliers": counts.get("outlier", 0),
        "n_flops": counts.get("flop", 0), "n_typical": counts.get("typical", 0), "summary": summary,
        "settings": {"outlier_min": OUTLIER_MIN, "flop_max": FLOP_MAX, "min_group": MIN_GROUP, "signal_q": SIGNAL_Q,
                     "signal_effect": SIGNAL_EFFECT, "history": HISTORY, "needed": NEEDED}}], returning=True)[0]
    db.insert("flag_scores", [{
        "analysis_id": analysis["id"], "flag_id": s["flag_id"], "n": s["n"], "n_outliers": s["n_outliers"],
        "n_flops": s["n_flops"], "effect": _num(s["effect"]), "p_value": _num(s["p_value"]),
        "q_value": _num(s["q_value"]), "outlier_value": s["outlier_value"], "flop_value": s["flop_value"],
        "evidence": s["evidence"], "verdict": s["verdict"], "detail": s["detail"]} for s in scores])

    # Status changes look at this night plus the previous ones.
    recent_ids = [a["id"] for a in db.select("analyses", select="id", order="id.desc", limit=HISTORY)]
    history = defaultdict(list)
    for r in db.select("flag_scores", select="analysis_id,flag_id,verdict,effect",
                       analysis_id=f"in.({','.join(map(str, recent_ids))})", order="analysis_id.desc"):
        history[r["flag_id"]].append((r["verdict"], float(r["effect"]) if r["effect"] is not None else 0.0))
    flags = {f["id"]: f for f in db.select("flags", select="id,name,status")}
    changes = []
    for s in scores:
        f = flags.get(s["flag_id"])
        if not f:
            continue
        new, reason = next_status(f["status"], history[s["flag_id"]])
        values = {"importance": _num(s["effect"]) if s["verdict"] != "too_few" else None}
        if new != f["status"]:
            values.update(status=new, status_reason=reason, status_changed_at=analysis["run_at"])
            changes.append(f"{f['name']}: {f['status']} -> {new} ({reason})")
        db.update("flags", {"id": s["flag_id"]}, values)
    return analysis, scores, changes


def _num(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), 4)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trigger", default="local")
    args = ap.parse_args(argv)
    from .run import resolve_mode
    mode = resolve_mode(args.trigger)[0]
    if mode not in ("run", "flags", "analyze"):
        print(f"analyst: skipped in {mode} mode", flush=True)
        return 0
    try:
        db = Supabase(config.SUPABASE_URL, config.SUPABASE_KEY)
        analysis, scores, changes = analyze(db, args.trigger)
    except SupabaseError as e:
        if any(k in str(e) for k in ("PGRST205", "Could not find the table", "-> 404")):
            print("analyst: tables missing; apply supabase/migrations/20261119030000_analyst.sql first. Skipping.",
                  flush=True)
            return 0
        raise
    print(f"analyst: {analysis['summary']}", flush=True)
    for s in sorted(scores, key=lambda s: -abs(s["effect"] or 0)):
        if s["verdict"] != "too_few":
            print(f"   {s['verdict']:>6}  {s['name']:<24} effect {s['effect']:+.2f}  q {s['q_value']:.3f}  "
                  f"{s['evidence']}", flush=True)
    for c in changes:
        print(f"   status: {c}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
