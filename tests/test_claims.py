"""Expert claims (scout/claims.py): a claim takes its flag's latest result.

Expected statuses and confidences come from the rules in the module docstring and the README:
supported 0.70 (0.85 once the flag is core), contradicted 0.10, no_difference 0.15, untested 0.30.
"""
import pytest

from scout.claims import judge

FLAG = {"name": "hook_is_question", "status": "candidate"}


def score(effect, q=0.01, p=0.01, n=40, creators=6, verdict="signal"):
    return {"effect": effect, "q_value": q, "p_value": p, "n_outliers": n, "n_flops": n, "n_creators": creators,
            "verdict": verdict, "evidence": "test", "detail": None}


def claim(direction=1, value=None, testable=True):
    return {"testable": testable, "flag_id": 7, "flag_value": value, "direction": direction}


def test_supported_when_signal_agrees():
    assert judge(claim(1), score(0.3), FLAG)[:2] == ("supported", 0.70)


def test_supported_core_flag_is_more_confident():
    assert judge(claim(1), score(0.3), {**FLAG, "status": "core"})[:2] == ("supported", 0.85)


def test_contradicted_when_signal_points_the_other_way():
    # the claim says "do more of it" (direction 1) but outliers have less of it (negative effect)
    assert judge(claim(1), score(-0.3), FLAG)[:2] == ("contradicted", 0.10)
    # and a "do less of it" claim with a negative effect is supported
    assert judge(claim(-1), score(-0.3), FLAG)[0] == "supported"


def test_noise_means_no_difference():
    assert judge(claim(1), score(0.02, q=0.9, p=0.8, verdict="noise"), FLAG)[:2] == ("no_difference", 0.15)


@pytest.mark.parametrize("sc", [score(0.3, verdict="too_few"), score(0.15, q=0.3, verdict="weak"), None])
def test_untested_until_the_data_is_clear(sc):
    assert judge(claim(1), sc, FLAG)[:2] == ("untested", 0.30)


def test_not_testable_and_no_flag():
    assert judge(claim(testable=False), score(0.3), FLAG)[0] == "not_testable"
    assert judge({**claim(1), "flag_id": None}, score(0.3), None)[0] == "untested"


def test_category_value_uses_that_values_own_result():
    # hook_type's headline might be another value; a claim about hook_type = question must use the
    # "question" row: effect 0.35, q 0.02 with 40/40 across 6 creators -> signal -> supported
    detail = {"question": {"effect": 0.35, "q": 0.02, "p": 0.004, "n_outliers": 40, "n_flops": 40, "creators": 6},
              "statement": {"effect": -0.35, "q": 0.02, "p": 0.004, "n_outliers": 40, "n_flops": 40, "creators": 6}}
    sc = {**score(-0.35), "detail": detail}
    flag = {"name": "hook_type", "status": "core"}
    status, conf, _ = judge(claim(1, value="question"), sc, flag)
    assert (status, conf) == ("supported", 0.70)   # 0.70, not 0.85: core applies to the whole flag only
    assert judge(claim(1, value="list"), sc, flag)[0] == "untested"   # no row for that value yet
