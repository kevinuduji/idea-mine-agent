"""Analyst (M3), part 1: which candidate flags predict outliers.

Runs after Scout's weekly run. For every flag it compares outliers (2x or more their creator's median views) with
flops (below the creator's median), using settled posts only (3+ days old) and leaving out Kevin's own.

The comparison happens inside each creator: a creator's outliers against that same creator's flops. Outlier scores
are relative to each creator's own median, so comparing across creators would mostly pick up creator habits (who
posts in the morning, who uses hashtags) instead of what made a video beat its creator's usual.

  number flags    rank-biserial correlation within each creator, averaged across creators
  yes/no flags    the gap between the two shares within each creator, averaged (same scale)
  category flags  each value against the rest, as a yes/no; the strongest value is the headline
                  (posting hour and weekday are treated as categories)

Creators where the flag never varies, or who have only outliers or only flops, carry no information and are left
out. The effect runs from -1 to 1 (positive = higher or more common in outliers). P-values come from a permutation
test that shuffles the outlier/flop labels within each creator (fixed seed, so the same data gives the same answer),
then Benjamini-Hochberg q-values correct for testing many flags at once.

Each night every flag gets a verdict:
  signal   q < 0.10, |effect| >= 0.20, and 4+ creators contribute
  noise    30+ outliers and 30+ flops, p >= 0.5 and |effect| < 0.10
  too_few  under 12 outliers, 12 flops or 4 creators where the flag can be compared
  weak     anything else

Status changes need the same verdict on 3 of the last 5 nights (same method version), so one lucky batch can't
promote a flag:
  candidate -> core     signal on 3 of the last 5, pointing the same way
  core -> candidate     signal on at most 1 of the last 5
  candidate -> retired  noise on 3 of the last 5 (archived, still scored)
  retired -> candidate  a signal again
"""
import argparse
import math
import sys
from collections import defaultdict

import numpy as np
from scipy.stats import rankdata

from . import config
from .supa import Supabase, SupabaseError

OUTLIER_MIN = 2.0          # outlier: views >= 2x the creator's median
FLOP_MAX = 1.0             # flop: below the creator's median
MIN_GROUP = 12
MIN_CREATORS = 4           # creators where the flag can be compared
N_PERM = 4999
SEED = 20261119
METHOD_VERSION = 2        # 1 = pooled across creators (retired 2026-11-19: confounded by creator habits)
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


def stratified(x, out, creators, rng):
    """Within-creator comparison of x between outliers (out=True) and flops.
    Returns (effect, p, n_outliers, n_flops, n_creators, diff) over the creators that carry information, where diff
    is the weighted average of each creator's (median of outliers - median of flops)."""
    strata = []
    for c in np.unique(creators):
        m = creators == c
        xs, lab = x[m], out[m]
        n1 = int(lab.sum())
        n2 = len(lab) - n1
        if n1 == 0 or n2 == 0 or np.all(xs == xs[0]):
            continue
        strata.append((rankdata(xs), lab, n1, n2, n1 * n2 / (n1 + n2),
                       float(np.median(xs[lab]) - np.median(xs[~lab]))))
    if not strata:
        return None, None, 0, 0, 0, None
    wsum = sum(st[4] for st in strata)
    obs = 0.0
    perm = np.zeros(N_PERM)
    diff = sum(st[4] * st[5] for st in strata) / wsum
    for ranks, lab, n1, n2, w, _ in strata:
        base = n1 * (n1 + 1) / 2
        obs += w * (2 * (ranks[lab].sum() - base) / (n1 * n2) - 1)
        shuffled = rng.permuted(np.tile(lab, (N_PERM, 1)), axis=1)
        perm += w * (2 * ((shuffled * ranks).sum(axis=1) - base) / (n1 * n2) - 1)
    obs /= wsum
    perm /= wsum
    p = (1 + int(np.sum(np.abs(perm) >= abs(obs) - 1e-12))) / (N_PERM + 1)
    return float(obs), float(p), sum(st[2] for st in strata), sum(st[3] for st in strata), len(strata), diff


def score_flags(rows):
    """rows: dicts with video_id, creator, outlier_score, flag_id, name, value_type, value_num, value_text.
    Returns (one score dict per flag, counts by group)."""
    rng = np.random.default_rng(SEED)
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
        vals, outs, creators = [], [], []
        n = 0
        for r in frows:
            v = value_of(r, vtype)
            if v is None:
                continue
            if name in AS_CATEGORY:
                v = AS_CATEGORY[name](v)
            n += 1
            g = groups[r["video_id"]]
            if g == "typical":
                continue
            vals.append(v)
            outs.append(g == "outlier")
            creators.append(r.get("creator") or "?")
        outs, creators = np.array(outs, dtype=bool), np.array(creators)
        s = {"flag_id": flag_id, "name": name, "kind": kind, "n": n, "n_outliers": 0, "n_flops": 0, "n_creators": 0,
             "effect": None, "p_value": None, "q_value": None, "outlier_value": None, "flop_value": None,
             "evidence": None, "detail": None}
        scores.append(s)

        if kind in ("number", "bool"):
            x = np.array([float(v) for v in vals]) if vals else np.array([])
            effect, p, n1, n2, nc, diff = stratified(x, outs, creators, rng) if len(x) else (None, None, 0, 0, 0, None)
            s.update(n_outliers=n1, n_flops=n2, n_creators=nc)
            if effect is None or n1 < MIN_GROUP or n2 < MIN_GROUP or nc < MIN_CREATORS:
                s["evidence"] = (f"too few to compare within creators: {n1} outliers and {n2} flops across {nc} "
                                 f"creators (needs {MIN_GROUP}, {MIN_GROUP} and {MIN_CREATORS})")
                continue
            s.update(effect=effect, p_value=p)
            a, b = x[outs], x[~outs]
            if kind == "number":
                ma, mb = float(np.median(a)), float(np.median(b))
                # Common-language effect: share of same-creator outlier/flop pairs where the outlier is higher
                # (ties count half). It always agrees with the effect's sign, unlike a difference of medians.
                way, share = ("higher", (1 + effect) / 2) if effect >= 0 else ("lower", (1 - effect) / 2)
                s.update(outlier_value=fmt(ma, name), flop_value=fmt(mb, name),
                         evidence=f"{way} in the outlier in {share:.0%} of same-creator outlier/flop pairs "
                                  f"({nc} creators; medians {fmt(ma, name)} vs {fmt(mb, name)} overall)")
            else:
                pa, pb = float(a.mean()), float(b.mean())
                s.update(outlier_value=f"{pa:.0%}", flop_value=f"{pb:.0%}",
                         evidence=f"true: {effect * 100:+.0f} points in outliers vs the same creator's flops "
                                  f"({nc} creators; {pa:.0%} vs {pb:.0%} overall)")
            tests.append((len(scores) - 1, None, p))
        else:
            cats = {}
            for c in sorted(set(vals)):
                x = np.array([1.0 if v == c else 0.0 for v in vals])
                if x.sum() < MIN_CATEGORY:
                    continue
                effect, p, n1, n2, nc, _ = stratified(x, outs, creators, rng)
                if effect is None or n1 < MIN_GROUP or n2 < MIN_GROUP or nc < MIN_CREATORS:
                    continue
                cats[c] = {"outliers": round(float(x[outs].mean()), 3), "flops": round(float(x[~outs].mean()), 3),
                           "effect": round(effect, 3), "p": p, "q": None, "n_outliers": n1, "n_flops": n2,
                           "creators": nc}
                tests.append((len(scores) - 1, c, p))
            s["detail"] = cats
            if not cats:
                s["evidence"] = (f"no value can be compared within {MIN_CREATORS}+ creators yet "
                                 f"(needs {MIN_CATEGORY}+ videos and {MIN_GROUP} outliers and flops)")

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
                     flop_value=f"{d['flops']:.0%}", n_outliers=d["n_outliers"], n_flops=d["n_flops"],
                     n_creators=d["creators"],
                     evidence=f"{c}: {d['effect'] * 100:+.0f} points in outliers vs the same creator's flops "
                              f"({d['creators']} creators; {d['outliers']:.0%} vs {d['flops']:.0%} overall)")
        s["verdict"] = verdict(s)
    counts = defaultdict(int)
    for g in groups.values():
        counts[g] += 1
    return scores, dict(counts)


def verdict(s):
    if (s["effect"] is None or s["n_outliers"] < MIN_GROUP or s["n_flops"] < MIN_GROUP
            or s.get("n_creators", 0) < MIN_CREATORS):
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
    rows = fetch_all(db, "analyst_rows", "video_id,creator,outlier_score,flag_id,name,value_type,value_num,value_text",
                     "video_id,flag_id")
    scores, counts = score_flags(rows)
    signals = sorted((s for s in scores if s["verdict"] == "signal"), key=lambda s: -abs(s["effect"]))
    summary = (f"{sum(counts.values())} settled videos: {counts.get('outlier', 0)} outliers, "
               f"{counts.get('flop', 0)} flops. " +
               (f"Signals: {', '.join(s['name'] for s in signals)}." if signals else "No flag has a clear signal yet."))
    analysis = db.insert("analyses", [{
        "trigger": trigger, "method_version": METHOD_VERSION, "n_videos": sum(counts.values()), "n_outliers": counts.get("outlier", 0),
        "n_flops": counts.get("flop", 0), "n_typical": counts.get("typical", 0), "summary": summary,
        "settings": {"outlier_min": OUTLIER_MIN, "flop_max": FLOP_MAX, "min_group": MIN_GROUP,
                     "min_creators": MIN_CREATORS, "permutations": N_PERM, "seed": SEED, "signal_q": SIGNAL_Q,
                     "signal_effect": SIGNAL_EFFECT, "history": HISTORY, "needed": NEEDED}}], returning=True)[0]
    db.insert("flag_scores", [{
        "analysis_id": analysis["id"], "flag_id": s["flag_id"], "n": s["n"], "n_outliers": s["n_outliers"],
        "n_flops": s["n_flops"], "n_creators": s["n_creators"], "effect": _num(s["effect"]), "p_value": _num(s["p_value"]),
        "q_value": _num(s["q_value"]), "outlier_value": s["outlier_value"], "flop_value": s["flop_value"],
        "evidence": s["evidence"], "verdict": s["verdict"], "detail": s["detail"]} for s in scores])

    # Status changes look at this night plus the previous ones.
    recent_ids = [a["id"] for a in db.select("analyses", select="id", order="id.desc", limit=HISTORY,
                                             method_version=f"eq.{METHOD_VERSION}")]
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

    # Expert claims take tonight's results; then Claude may propose new flags to test.
    from . import claims, proposer
    say = lambda m: print(f"   {m}", flush=True)  # noqa: E731
    try:
        claims.test_claims(db, analysis["id"], log=say)
    except SupabaseError as e:
        say(f"claims: skipped ({str(e)[:120]})")
    if mode in ("run", "analyze"):
        proposer.maybe_propose(db, log=say)
    return 0


if __name__ == "__main__":
    sys.exit(main())
