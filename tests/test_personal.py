"""Post Mortem's "does it hold for Kevin" math (scout/personal.py).

Expected values come from the formulas in the module docstring:
  effect = median outlier score of posts that follow a claim / median of the posts that don't
  weight = m / (m + 4), m = posts on the smaller side
  target(effect) = 0.10 at <= 0.80, 0.20 at 1.0, 0.85 at >= 1.25, straight lines in between
  confidence = (1 - weight) * market + weight * target(effect)
"""
import pytest

from scout.personal import claim_result, combine, compare, target


@pytest.mark.parametrize("effect, expected", [
    (1.0, 0.20),     # no gap
    (1.25, 0.85),    # works line
    (2.0, 0.85),     # capped
    (0.80, 0.10),    # backfires line
    (0.5, 0.10),     # capped
    (1.125, 0.525),  # halfway from 1.0 to 1.25: 0.20 + 0.65 / 2
    (0.9, 0.15),     # halfway from 1.0 to 0.80: 0.20 - 0.10 / 2
])
def test_target(effect, expected):
    assert target(effect) == pytest.approx(expected)


def test_compare_hand_computed():
    # follow it: 1.0, 2.0, 3.0 -> median 2.0; don't: 0.5, 1.0 -> median 0.75
    # effect = 2.0 / 0.75 = 2.667 -> works (>= 1.25); m = 2 -> weight 2 / 6 = 0.333
    r = compare([2.0, 1.0, 3.0], [1.0, 0.5])
    assert r["effect"] == pytest.approx(2.667, abs=1e-3)
    assert r["verdict"] == "works"
    assert r["weight"] == pytest.approx(0.333)


def test_compare_needs_both_sides():
    r = compare([2.0, 3.0], [])
    assert r["verdict"] == "too_few" and r["weight"] == 0.0


def test_combine_blends_with_weight():
    # one post on each side: weight 1 / 5 = 0.2; effect 1.25 -> target 0.85
    # 0.8 * 0.30 + 0.2 * 0.85 = 0.24 + 0.17 = 0.41
    r = compare([1.25], [1.0])
    assert r["weight"] == pytest.approx(0.2)
    assert combine(0.30, r) == pytest.approx(0.41)


def test_combine_ignores_too_few():
    assert combine(0.30, compare([2.0], [])) == pytest.approx(0.30)


def test_claim_result_on_number_flag():
    # claim: "more words works" (direction 1) on a number flag
    # Kevin's word counts 100, 200, 300, 50 -> his median is 150; above it follows the claim (b, c)
    # follow: outlier scores 2.0, 3.0 -> median 2.5; don't: 1.0, 0.5 -> median 0.75
    # effect = 2.5 / 0.75 = 3.333 -> works, weight 2 / 6
    mine = {"ratio": {"a": 1.0, "b": 2.0, "c": 3.0, "d": 0.5},
            "values": {9: {"a": 100.0, "b": 200.0, "c": 300.0, "d": 50.0}},
            "flags": {9: {"id": 9, "name": "word_count", "value_type": "number"}}}
    r = claim_result({"testable": True, "flag_id": 9, "direction": 1}, mine)
    assert (r["n_yes"], r["n_no"]) == (2, 2)
    assert r["effect"] == pytest.approx(3.333, abs=1e-3)
    assert r["verdict"] == "works"
    # leaving one post out (Post Mortem compares a new post against the others) changes the split
    r2 = claim_result({"testable": True, "flag_id": 9, "direction": 1}, mine, exclude="c")
    assert r2["n_yes"] + r2["n_no"] == 3
