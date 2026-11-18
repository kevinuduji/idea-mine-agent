"""Exit 0 when an active hashtag is on the watchlist, so the workflow only installs Chromium when needed."""
import sys

from . import config
from .supa import Supabase


def main():
    try:
        rows = Supabase(config.SUPABASE_URL, config.SUPABASE_KEY).select(
            "watchlist", select="id", kind="eq.hashtag", active="is.true", limit=1)
        return 0 if rows else 1
    except Exception as e:  # noqa: BLE001
        print(f"needs_browser: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
