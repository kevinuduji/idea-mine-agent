"""Scout settings. Every value can be overridden with an environment variable."""
import os


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

# Kevin's own TikTok handles (comma-separated): their posts get is_mine = true for Post Mortem.
MY_HANDLES = {h.strip().lstrip("@").lower() for h in os.environ.get("MY_HANDLES", "").split(",") if h.strip()}

# Transcripts: TikTok's own captions when present, else Whisper (small runs ~0.2x realtime on a 2-CPU runner).
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")
HOOK_SECONDS = 3.0

# Volume caps (GitHub Actions free minutes: 2,000/month on a private repo).
MAX_NEW_VIDEOS = _int("MAX_NEW_VIDEOS", 40)   # full collections (transcript + thumbnail) per run
LIST_LIMIT = _int("LIST_LIMIT", 30)           # latest posts listed per creator (metrics + median)
PER_CREATOR = _int("PER_CREATOR", 5)          # default new videos queued per creator per run
HASHTAG_LIMIT = _int("HASHTAG_LIMIT", 30)     # videos read from a hashtag page
OUTLIERS_PER_RUN = _int("OUTLIERS_PER_RUN", 25)  # uncollected outliers collected ahead of the newest posts
OUTLIER_MIN_SCORE = 2.0                       # views / creator median that counts as an outlier
MAX_RETRIES = 3
SLEEP_RANGE = (3, 8)                          # seconds between videos, as in scriptbreak.py
MEDIAN_MIN_AGE_DAYS = 3                       # posts younger than this are still gaining views
CREATOR_REFRESH_DAYS = 7                      # re-list non-watchlist creators for their median this often

THUMB_BUCKET = "thumbnails"
THUMB_BOX = (360, 640)
THUMB_QUALITY = 70

# Free tier: 500 MB database, 1 GB storage. Stop collecting a little before either.
DB_SOFT_LIMIT = _int("DB_SOFT_LIMIT_MB", 450) * 1024 * 1024
STORAGE_SOFT_LIMIT = _int("STORAGE_SOFT_LIMIT_MB", 900) * 1024 * 1024

# Who the saved-video relevance check (scout/relevance.py) screens for. Lenient: only obvious misses get hidden.
NICHE = os.environ.get("NICHE", (
    "Kevin Uduji, a UT Austin CS student and solo founder of Metronome, an iOS productivity app. His TikToks "
    "(@kevin.metronome) cover productivity, time management, studying, self-improvement, routines and building "
    "an app as a student. He also studies short-form craft from any niche: hooks, formats, editing, storytelling "
    "and packaging."))
