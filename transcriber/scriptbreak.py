"""
scriptbreak.py - pull transcripts from TikTok / Reels / Shorts and break down the script.

Usage:
  python scriptbreak.py urls.txt            # one URL per line
  python scriptbreak.py <url> <url> ...     # or pass URLs directly

Output:
  out/<video_id>.md     breakdown for each video
  out/all_scripts.md    every script in one file, ready to paste into Claude
"""

import json, os, random, re, sqlite3, sys, time
import yt_dlp

# ---------- settings ----------
WHISPER_MODEL = "small"          # "medium" = more accurate, slower
BROWSER_COOKIES = None           # set to "chrome" if Instagram links fail (macOS will ask for your password once)
SLEEP_RANGE = (3, 8)             # seconds between videos
HOOK_SECONDS = 3.0
OUT_DIR = "out"
DB_PATH = "transcripts.db"
# ------------------------------

_model = None


def whisper():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel(WHISPER_MODEL, compute_type="int8")
    return _model


def db():
    con = sqlite3.connect(DB_PATH)
    con.execute("""CREATE TABLE IF NOT EXISTS videos (
        id TEXT PRIMARY KEY, url TEXT, title TEXT, uploader TEXT,
        views INTEGER, duration REAL, source TEXT, segments TEXT)""")
    # drop any cached junk results (e.g. a lone "Thank you.")
    for vid, segs in con.execute("SELECT id, segments FROM videos").fetchall():
        if is_junk(json.loads(segs)):
            con.execute("DELETE FROM videos WHERE id=?", (vid,))
    con.commit()
    return con


def ydl_opts(**extra):
    opts = {"quiet": True, "no_warnings": True}
    if BROWSER_COOKIES:
        opts["cookiesfrombrowser"] = (BROWSER_COOKIES,)
    opts.update(extra)
    return opts


def with_backoff(fn, tries=4):
    for i in range(tries):
        try:
            return fn()
        except yt_dlp.utils.DownloadError as e:
            if i == tries - 1:
                raise
            wait = 30 * (2 ** i)
            print(f"   ! error ({str(e)[:80]}), waiting {wait}s")
            time.sleep(wait)


def parse_vtt(path):
    segs, last = [], None
    with open(path, encoding="utf-8") as f:
        blocks = f.read().split("\n\n")
    for b in blocks:
        m = re.search(r"(\d+:)?(\d+):(\d+)\.(\d+) -->", b)
        if not m:
            continue
        h = int(m.group(1)[:-1]) if m.group(1) else 0
        start = h * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000
        lines = [l for l in b.splitlines() if "-->" not in l and l.strip()]
        text = re.sub(r"<[^>]+>", "", " ".join(lines)).strip()
        if text and text != last:
            segs.append({"start": start, "text": text})
            last = text
    return segs


# Prefer a normal video file (voice + music mixed). TikTok's audio-only
# format is often just the background song, which made Whisper output junk.
MEDIA_FORMAT = ("b[acodec!=none][vcodec!=none][height<=720]/"
                "b[acodec!=none][vcodec!=none]/ba/b")

# Phrases Whisper invents when it hears music or silence.
JUNK = {"thank you.", "thank you", "thanks for watching!", "thanks for watching.",
        "thank you for watching.", "you", "bye.", "bye!", ".", ""}


def is_junk(segs):
    text = " ".join(s["text"] for s in segs).strip().lower()
    return text in JUNK


class NoSpeech(Exception):
    pass


def _noop(*a, **k):
    pass


def fetch(url, progress=_noop):
    """progress(stage, pct, partial_text=None); pct is 0-100 or None."""
    progress("Looking up video", None)
    info = with_backoff(lambda: yt_dlp.YoutubeDL(ydl_opts()).extract_info(url, download=False))
    vid = info["id"]
    os.makedirs("tmp", exist_ok=True)
    for f in os.listdir("tmp"):                     # clear old files for this video
        if f.startswith(vid + "."):
            os.remove(f"tmp/{f}")

    # 1. creator-provided captions, if any
    subs = info.get("subtitles") or {}
    lang = next((l for l in subs if l.startswith("en")), None)
    if lang:
        with_backoff(lambda: yt_dlp.YoutubeDL(ydl_opts(
            skip_download=True, writesubtitles=True, subtitleslangs=[lang],
            subtitlesformat="vtt", outtmpl=f"tmp/{vid}.%(ext)s")).download([url]))
        vtt = next((f"tmp/{f}" for f in os.listdir("tmp") if f.startswith(vid) and f.endswith(".vtt")), None)
        if vtt:
            segs = parse_vtt(vtt)
            if segs:
                return info, segs, "captions"

    # 2. otherwise download the video and run Whisper
    # (no ffmpeg needed: faster-whisper decodes mp4/m4a/webm itself)
    def hook(d):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            pct = 100 * d.get("downloaded_bytes", 0) / total if total else None
            progress("Downloading", pct)

    progress("Downloading", 0)
    with_backoff(lambda: yt_dlp.YoutubeDL(ydl_opts(
        format=MEDIA_FORMAT, outtmpl=f"tmp/{vid}.%(ext)s",
        progress_hooks=[hook])).download([url]))
    media = next(f"tmp/{f}" for f in os.listdir("tmp")
                 if f.startswith(vid + ".") and not f.endswith((".vtt", ".part")))

    try:
        segs, _ = transcribe_media(media, progress, info.get("duration"))
    finally:
        try:
            os.remove(media)
        except OSError:
            pass
    return info, segs, "whisper"


def transcribe_media(path, progress=_noop, duration=None):
    """Run Whisper on any local audio/video file. Returns (segs, duration)."""
    progress("Loading Whisper (first run downloads it, can take a few min)", None)
    model = whisper()

    progress("Transcribing", 0)
    segments, tinfo = model.transcribe(path, vad_filter=True,
                                       condition_on_previous_text=False)
    total = tinfo.duration or duration or 0
    segs = []
    for s in segments:
        segs.append({"start": s.start, "text": s.text.strip()})
        pct = min(100, 100 * s.end / total) if total else None
        progress("Transcribing", pct, " ".join(x["text"] for x in segs))

    if is_junk(segs):
        raise NoSpeech("No speech detected. This video might be music only.")
    return segs, total


def ts(sec):
    return f"{int(sec // 60)}:{int(sec % 60):02d}"


def breakdown(row):
    vid, url, title, uploader, views, duration, source, segs = row
    segs = json.loads(segs)
    full = " ".join(s["text"] for s in segs)
    words = len(full.split())
    wpm = round(words / (duration / 60)) if duration else "?"
    hook = " ".join(s["text"] for s in segs if s["start"] < HOOK_SECONDS) or (segs[0]["text"] if segs else "")
    first_sentence = re.split(r"(?<=[.!?])\s", full, maxsplit=1)[0] if full else ""
    ending = segs[-1]["text"] if segs else ""
    timeline = "\n".join(f"[{ts(s['start'])}] {s['text']}" for s in segs)

    return f"""# {title or vid}

- Creator: {uploader}
- Views: {views:,} | Length: {ts(duration or 0)} | Words: {words} | Pace: {wpm} wpm
- Source: {source} | {url}

## Hook (first {HOOK_SECONDS:g}s)
{hook}

## First sentence
{first_sentence}

## Ending / CTA
{ending}

## Full script
{full}

## Timeline
{timeline}
"""


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    if len(args) == 1 and os.path.isfile(args[0]):
        with open(args[0]) as f:
            urls = [l.strip() for l in f if l.strip() and not l.startswith("#")]
    else:
        urls = args

    con = db()
    os.makedirs(OUT_DIR, exist_ok=True)
    done = []

    for i, url in enumerate(urls, 1):
        print(f"[{i}/{len(urls)}] {url}")
        row = con.execute("SELECT * FROM videos WHERE url=?", (url,)).fetchone()
        if row:
            print("   cached")
        else:
            try:
                info, segs, source = fetch(url)
            except Exception as e:
                print(f"   x skipped: {str(e)[:120]}")
                continue
            row = (info["id"], url, info.get("title"), info.get("uploader"),
                   info.get("view_count") or 0, info.get("duration") or 0,
                   source, json.dumps(segs))
            con.execute("INSERT OR REPLACE INTO videos VALUES (?,?,?,?,?,?,?,?)", row)
            con.commit()
            print(f"   ok via {source}")
            if i < len(urls):
                time.sleep(random.uniform(*SLEEP_RANGE))

        md = breakdown(row)
        with open(f"{OUT_DIR}/{row[0]}.md", "w") as f:
            f.write(md)
        done.append(md)

    with open(f"{OUT_DIR}/all_scripts.md", "w") as f:
        f.write("Below are short-form video scripts with view counts. Compare them: "
                "what hook patterns, structures, pacing, and CTAs show up in the "
                "highest-viewed ones vs the rest?\n\n---\n\n")
        f.write("\n\n---\n\n".join(done))
    print(f"\nDone. {len(done)} breakdowns in {OUT_DIR}/")


if __name__ == "__main__":
    main()
