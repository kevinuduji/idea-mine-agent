from scout import relevance


class FakeDB:
    def __init__(self):
        self.updates, self.hides = [], []

    def update(self, table, match, values):
        self.updates.append((table, match, values))

    def update_in(self, table, column, values_in, values, **filters):
        self.hides.append((table, list(values_in), values, filters))


def test_only_obvious_misses_hidden_and_only_sent_ids_touched():
    db = FakeDB()
    judged = [{"id": "1", "verdict": "keep", "reason": "hook idea"},
              {"id": "2", "verdict": "unrelated", "reason": "recipe"},
              {"id": "3", "verdict": "maybe", "reason": "?"},          # anything unclear counts as keep
              {"id": "9", "verdict": "unrelated", "reason": "not ours"}]  # not in the batch: ignored
    kept, hidden = relevance.apply(db, judged, {"1", "2", "3"})
    assert (kept, hidden) == (2, 1)
    assert [u[1]["video_id"] for u in db.updates] == ["1", "2", "3"]
    assert db.hides[0][1] == ["2"] and db.hides[0][3] == {"hidden_at": "is.null"}
    assert db.hides[0][2]["hidden_reason"] == "filter: recipe"
