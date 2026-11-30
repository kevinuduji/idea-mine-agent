# Transcriber

Paste a TikTok, Reel, or Short link, or drop in a video/audio file, and get the transcript.

## Setup (once)

```bash
pip install -r requirements.txt
```

No ffmpeg or Homebrew needed.

## Run

```bash
python app.py
```

Then open http://localhost:5050

## Notes

- First Whisper run downloads the model (a few hundred MB), so the first video is slow.
- Transcripts are cached in `transcripts.db`, so repeat links are instant.
- Uploaded files are kept in `uploads/` so the "Play file" link works. Delete that folder anytime to free up space.
- Cookies are off by default. If Instagram links fail, set `BROWSER_COOKIES = "chrome"` in `scriptbreak.py` and click Allow on the keychain popup.
- `python scriptbreak.py urls.txt` still works for batch breakdowns.
- If downloads start failing, run `pip install -U yt-dlp`.

## Terminal shortcut

Run once:

```bash
zsh ~/"Personal Projects/transcriber/transcribe.sh" install
```

Then from anywhere:

- `transcribe` starts the app in the background and opens it in Chrome
- `transcribe stop` stops it
- `transcribe logs` shows recent output if something breaks
