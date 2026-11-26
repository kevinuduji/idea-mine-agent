"""Analyst (scout/analyst.py): which flags separate outliers from flops.

Every expected value below is worked out by hand in the comment next to it, so a wrong formula
(wrong rank-biserial, wrong creator weighting, wrong q-values, wrong thresholds) fails a test.
"""
import numpy as np
import pytest

from scout import analyst
from scout.analyst import bh, group_of, next_status, stratified, verdict


# ---------- outlier / flop groups ----------

@pytest.mark.parametrize("score, group", [
    (2.0, "outlier"),   # exactly 2x the creator's median counts as an outlier (>= 2)
    (1.99, "typical"),
    (1.0, "typical"),   # at the median is not a flop (flop is strictly below)
    (0.99, "flop"),
    (0.0, "flop"),
])
def test_group_of_boundaries(score, group):
    assert group_of(score) == group


# ---------- Benjamini-Hochberg q-values ----------

def test_bh_hand_computed():
    # p sorted: 0.005 (rank 1), 0.01 (2), 0.03 (3), 0.04 (4); n = 4
    # raw p*n/rank: 0.02, 0.02, 0.04, 0.04; running minimum from the top keeps them: 0.02, 0.02, 0.04, 0.04
    # back in input order [0.01, 0.04, 0.03, 0.005] -> [0.02, 0.04, 0.04, 0.02]
    assert bh([0.01, 0.04, 0.03, 0.005]) == pytest.approx([0.02, 0.04, 0.04, 0.02])


def test_bh_matches_scipy():
    # independent reference: SciPy's own Benjamini-Hochberg implementation
    from scipy.stats import false_discovery_control
    p = [0.001, 0.2, 0.03, 0.04, 0.5, 0.012, 0.9]
    assert bh(p) == pytest.approx(list(false_discovery_control(p, method="bh")))


def test_bh_never_above_one():
    assert max(bh([0.9, 0.95, 0.99])) <= 1.0


# ---------- within-creator effect ----------

def run(x, out, creators):
    rng = np.random.default_rng(analyst.SEED)
    return stratified(np.array(x, dtype=float), np.array(out, dtype=bool), np.array(creators), rng)


def test_effect_perfect_separation_one_creator():
    # outliers 3, 4 and flops 1, 2: ranks of the outliers are 3 + 4 = 7, base n1(n1+1)/2 = 3, n1*n2 = 4
    # rank-biserial = 2 * (7 - 3) / 4 - 1 = +1 (every outlier is above every flop)
    effect, p, n1, n2, nc, diff = run([1, 2, 3, 4], [False, False, True, True], ["a"] * 4)
    assert effect == pytest.approx(1.0)
    assert (n1, n2, nc) == (2, 2, 1)
    assert diff == pytest.approx(2.0)   # median 3.5 - median 1.5


def test_effect_flips_sign_when_outliers_are_lower():
    effect, *_ = run([1, 2, 3, 4], [True, True, False, False], ["a"] * 4)
    assert effect == pytest.approx(-1.0)


def test_effect_weights_each_creator():
    # creator a: outliers 3, 4 vs flops 1, 2 -> effect +1, weight n1*n2/(n1+n2) = 2*2/4 = 1
    # creator b: outlier 1 vs flops 2, 3     -> effect -1, weight 1*2/3 = 2/3
    # weighted mean = (1*1 + (2/3)*(-1)) / (1 + 2/3) = (1/3) / (5/3) = 0.2
    effect, p, n1, n2, nc, _ = run([1, 2, 3, 4, 1, 2, 3],
                                   [False, False, True, True, True, False, False],
                                   ["a"] * 4 + ["b"] * 3)
    assert effect == pytest.approx(0.2)
    assert (n1, n2, nc) == (3, 4, 2)   # outliers 2 + 1, flops 2 + 2


def test_creators_without_information_are_left_out():
    # creator c has only outliers and creator d's flag never varies: neither can compare anything,
    # so the result is exactly creator a's (+1 across 1 creator)
    effect, p, n1, n2, nc, _ = run([1, 2, 3, 4, 9, 9, 5, 5, 5],
                                   [False, False, True, True, True, True, True, False, False],
                                   ["a"] * 4 + ["c"] * 2 + ["d"] * 3)
    assert effect == pytest.approx(1.0)
    assert (n1, n2, nc) == (2, 2, 1)


def test_no_creator_with_information():
    assert run([1, 1], [True, False], ["a", "a"])[0] is None


def test_permutation_p_is_reproducible():
    # fixed seed: the same data gives the same p every night
    args = ([1, 2, 3, 4, 5, 6], [False, False, False, True, True, True], ["a"] * 6)
    assert run(*args)[1] == run(*args)[1]


# ---------- verdicts and status changes ----------

def s(effect, q, p, n_out=40, n_flop=40, creators=6):
    return {"effect": effect, "q_value": q, "p_value": p, "n_outliers": n_out, "n_flops": n_flop,
            "n_creators": creators}


@pytest.mark.parametrize("score, expected", [
    (s(0.30, 0.05, 0.01), "signal"),               # q < 0.10, |effect| >= 0.20, 4+ creators
    (s(-0.25, 0.09, 0.01), "signal"),              # negative effects count too
    (s(0.15, 0.05, 0.01), "weak"),                 # clear but too small
    (s(0.30, 0.20, 0.05), "weak"),                 # big but not clear
    (s(0.05, 0.90, 0.70), "noise"),                # 30+ each, p >= 0.5, |effect| < 0.10
    (s(0.05, 0.90, 0.70, n_out=20), "weak"),       # same, but under 30 outliers: can't call it noise
    (s(0.50, 0.01, 0.01, n_out=11), "too_few"),    # under 12 outliers
    (s(0.50, 0.01, 0.01, creators=3), "too_few"),  # under 4 creators
    (s(None, None, None), "too_few"),
])
def test_verdict(score, expected):
    assert verdict(score) == expected


def test_candidate_becomes_core_after_three_signals_same_way():
    history = [("signal", 0.3), ("weak", 0.1), ("signal", 0.25), ("signal", 0.4), ("weak", 0.0)]
    assert next_status("candidate", history)[0] == "core"


def test_mixed_direction_signals_do_not_promote():
    history = [("signal", 0.3), ("signal", -0.3), ("signal", 0.4)]
    assert next_status("candidate", history)[0] == "candidate"


def test_core_falls_back_when_signal_fades():
    history = [("weak", 0.1)] * 4 + [("signal", 0.3)]
    assert next_status("core", history)[0] == "candidate"


def test_candidate_retired_after_three_noise_nights():
    assert next_status("candidate", [("noise", 0.0)] * 3)[0] == "retired"


def test_retired_flag_comes_back_on_a_signal():
    assert next_status("retired", [("signal", 0.3)])[0] == "candidate"
