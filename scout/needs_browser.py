"""Exit 0 when a hashtag needs Chromium this run (one is on the active watchlist, or one was queued on demand),
so the workflow only installs it when needed."""
import sys

from . import config
from .supa import Supabase


def main():
    try:
        db = Supabase(config.SUPABASE_URL, config.SUPABASE_KEY)
        watched = db.select("watchlist", select="id", kind="eq.hashtag", active="is.true", limit=1)
        queued = db.select("scrape_queue", select="id", kind="eq.hashtag", status="in.(pending,running)", limit=1)
        return 0 if watched or queued else 1
    except Exception as e:  # noqa: BLE001
        print(f"needs_browser: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
