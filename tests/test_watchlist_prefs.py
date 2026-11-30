from scout import config
from scout.run import Scout


class FakeDB:
    def __init__(self):
        self.calls = []

    def update_in(self, table, column, values_in, values, **filters):
        self.calls.append((table, column, list(values_in), values, filters))


def test_per_run_scales_with_weight():
    assert Scout.per_run({"max_per_run": 5, "weight": 1}) == 5
    assert Scout.per_run({"max_per_run": 5, "weight": 2}) == 10
    assert Scout.per_run({"max_per_run": 5, "weight": 0.25}) == 1   # never drops a seed to zero
    assert Scout.per_run({}) == config.PER_CREATOR                   # not on the watchlist: default


def test_mark_found_only_fills_empty_found_via():
    db = FakeDB()
    s = Scout(db, "test")
    s.mark_found(["https://www.tiktok.com/@a/video/7400000000000000001",
                  "https://www.tiktok.com/@a/photo/7400000000000000002"], {"id": 9})
    assert db.calls == [("videos", "id", ["7400000000000000001", "7400000000000000002"],
                         {"found_via": 9}, {"found_via": "is.null"})]


def test_mark_found_skips_without_a_seed():
    db = FakeDB()
    Scout(db, "test").mark_found(["https://www.tiktok.com/@a/video/7400000000000000001"], {})
    assert db.calls == []
