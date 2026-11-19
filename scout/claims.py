"""Expert claims, tested against the Analyst's flag ranking (nightly, and after each Scholar run).

A claim tied to a flag takes that flag's latest within-creator result:
  supported      signal in the claimed direction        confidence 0.70 (0.85 once the flag is core)
  contradicted   signal in the opposite direction       confidence 0.10
  no_difference  noise: no gap between outliers and flops  confidence 0.15
  untested       no flag yet, too little data, or no clear gap yet   0.30 (an expert claim's starting point)
  not_testable   needs visuals, audio or account data Scout doesn't collect
For a claim about one value of a category flag (hook_type = question), that value's own result is used.
"""
from datetime import datetime, timezone

from .analyst import verdict

CONFIDENCE = {"supported": 0.70, "supported_core": 0.85, "contradicted": 0.10, "no_difference": 0.15,
              "untested": 0.30, "not_testable": 0.30}


def judge(claim, score, flag):
    """claim: dict with testable, flag_id, flag_value, direction. score: the flag's latest flag_scores row or None.
    flag: dict with name and status, or None. Returns (status, confidence, evidence)."""
    if not claim.get("testable"):
        return "not_testable", CONFIDENCE["not_testable"], "Needs visuals, audio or account data Scout doesn't collect yet."
    if not claim.get("flag_id") or not flag:
        return "untested", CONFIDENCE["untested"], "No flag measures this yet."
    if score is None:
        return "untested", CONFIDENCE["untested"], f"{flag['name']} hasn't been scored yet."
    name = flag["name"]
    s = dict(score)
    value = (claim.get("flag_value") or "").strip().lower()
    if value:
        d = (s.get("detail") or {}).get(value)
        if not d:
            return "untested", CONFIDENCE["untested"], f"Not enough videos with {name} = {value} to compare yet."
        s.update(effect=d["effect"], q_value=d["q"], p_value=d["p"], n_outliers=d.get("n_outliers", 0),
                 n_flops=d.get("n_flops", 0), n_creators=d.get("creators", 0),
                 evidence=f"{value}: {d['effect'] * 100:+.0f} points in outliers vs the same creator's flops")
        s["verdict"] = verdict(s)
        name = f"{name} = {value}"
    v, effect = s.get("verdict"), s.get("effect")
    if v == "too_few" or effect is None:
        return "untested", CONFIDENCE["untested"], (
            f"{name}: not enough data yet ({s.get('n_outliers') or 0} outliers, {s.get('n_flops') or 0} flops "
            f"across {s.get('n_creators') or 0} creators).")
    effect, q = float(effect), float(s.get("q_value") or 1)
    agrees = (effect > 0) == (claim.get("direction") == 1)
    line = f"{name}: {s.get('evidence')} (effect {effect:+.2f}, q {q:.3f})"
    if v == "signal":
        if agrees:
            core = flag.get("status") == "core" and not value
            return "supported", CONFIDENCE["supported_core" if core else "supported"], line + "."
        return "contradicted", CONFIDENCE["contradicted"], line + ", the opposite of the claim."
    if v == "noise":
        return "no_difference", CONFIDENCE["no_difference"], line + ": no real gap between outliers and flops."
    lean = "leans toward the claim" if agrees else "leans against it"
    return "untested", CONFIDENCE["untested"], line + f": the data {lean} but isn't clear yet."


def test_claims(db, analysis_id=None, log=print):
    claims = db.select("claims", select="id,testable,flag_id,flag_value,direction,status,confidence,evidence")
    if not claims:
        return {}
    if analysis_id is None:
        latest = db.select("analyses", select="id", order="id.desc", limit=1)
        analysis_id = latest[0]["id"] if latest else None
    scores = {}
    if analysis_id is not None:
        for r in db.select("flag_scores", select="flag_id,verdict,effect,p_value,q_value,n_outliers,n_flops,n_creators,"
                                                 "evidence,detail", analysis_id=f"eq.{analysis_id}"):
            scores[r["flag_id"]] = r
    flags = {f["id"]: f for f in db.select("flags", select="id,name,status")}
    counts = {}
    for c in claims:
        status, conf, evidence = judge(c, scores.get(c.get("flag_id")), flags.get(c.get("flag_id")))
        counts[status] = counts.get(status, 0) + 1
        if (status, round(conf, 2), evidence) != (c["status"], round(float(c["confidence"]), 2), c.get("evidence")):
            db.update("claims", {"id": c["id"]}, {"status": status, "confidence": conf, "evidence": evidence,
                                                  "updated_at": datetime.now(timezone.utc).isoformat()})
    log("claims: " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())))
    return counts
