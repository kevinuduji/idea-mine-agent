"""Exit 0 when a hashtag or keyword search needs Chromium this run (one is on the active watchlist, or queued),
so the workflow only installs it when needed."""
import sys

from . import config
from .supa import Supabase


def main():
    try:
        db = Supabase(config.SUPABASE_URL, config.SUPABASE_KEY)
        watched = db.select("watchlist", select="id", kind="in.(hashtag,keyword)", active="is.true", limit=1)
        queued = db.select("scrape_queue", select="id", kind="in.(hashtag,search)", status="in.(pending,running)", limit=1)
        return 0 if watched or queued else 1
    except Exception as e:  # noqa: BLE001
        print(f"needs_browser: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
