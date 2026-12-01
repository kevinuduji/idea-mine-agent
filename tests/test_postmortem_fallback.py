from datetime import datetime, timedelta, timezone

from scout import postmortem


class FakeDB:
    def __init__(self, snaps, followers=500):
        self.snaps, self.followers, self.calls = snaps, followers, []

    def select(self, table, **q):
        self.calls.append((table, q))
        if table == "video_metrics":
            since = q["captured_at"][4:]
            return [s for s in sorted(self.snaps, key=lambda s: s["captured_at"]) if s["captured_at"] >= since][:1]
        if table == "creators":
            return [{"followers": self.followers}]
        if table == "my_accounts":
            return [{"handle": "kevin.metronome"}]
        return []


def iso(dt):
    return dt.isoformat()


def test_old_check_uses_first_snapshot_after_due_without_followers():
    due = datetime(2026, 11, 28, 15, 59, tzinfo=timezone.utc)
    db = FakeDB([{"captured_at": iso(due - timedelta(hours=5)), "views": 300},
                 {"captured_at": iso(due + timedelta(minutes=8)), "views": 338, "likes": 27},
                 {"captured_at": iso(due + timedelta(days=2)), "views": 444}])
    got = postmortem.from_snapshot(db, {"video_id": "1"}, {"due_at": iso(due)})
    assert got["views"] == 338 and got["likes"] == 27 and got["followers"] is None
    assert got["taken_at"] == iso(due + timedelta(minutes=8))


def test_fresh_snapshot_gets_current_followers():
    now = datetime.now(timezone.utc)
    db = FakeDB([{"captured_at": iso(now - timedelta(minutes=5)), "views": 50}])
    got = postmortem.from_snapshot(db, {"video_id": "1"}, {"due_at": iso(now - timedelta(minutes=10))})
    assert got["views"] == 50 and got["followers"] == 500


def test_no_snapshot_no_fallback():
    db = FakeDB([])
    assert postmortem.from_snapshot(db, {"video_id": "1"}, {"due_at": iso(datetime.now(timezone.utc))}) is None
    assert postmortem.from_snapshot(db, {}, {"due_at": "x"}) is None
