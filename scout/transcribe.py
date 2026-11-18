"""Transcript core, ported from transcriber/scriptbreak.py.

Kept: caption parsing, the media format choice, faster-whisper settings, the junk filter and the
script breakdown. Dropped: the Flask UI, SQLite, progress callbacks and markdown output.
"""
import os
import re

from . import config

# Prefer a normal video file (voice + music mixed). TikTok's audio-only format is often
# just the background song, which made Whisper output junk.
MEDIA_FORMAT = ("b[acodec!=none][vcodec!=none][height<=720]/"
                "b[acodec!=none][vcodec!=none]/ba/b")

# Phrases Whisper invents when it hears music or silence.
JUNK = {"thank you.", "thank you", "thanks for watching!", "thanks for watching.",
        "thank you for watching.", "you", "bye.", "bye!", ".", ""}


class NoSpeech(Exception):
    pass


def is_junk(segs):
    return " ".join(s["text"] for s in segs).strip().lower() in JUNK


def parse_vtt(text):
    """WebVTT text -> [{start, end, text}], dropping repeated cue text."""
    segs, last = [], None
    for block in text.replace("\r\n", "\n").split("\n\n"):
        m = re.search(r"(?:(\d+):)?(\d+):(\d+)\.(\d+)\s*-->\s*(?:(\d+):)?(\d+):(\d+)\.(\d+)", block)
        if not m:
            continue
        g = [int(x) if x else 0 for x in m.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        lines = [ln for ln in block.splitlines() if "-->" not in ln and ln.strip()
                 and not ln.strip().isdigit() and not ln.startswith(("WEBVTT", "NOTE"))]
        txt = re.sub(r"<[^>]+>", "", " ".join(lines)).strip()
        if txt and txt != last:
            segs.append({"start": round(start, 2), "end": round(end, 2), "text": txt})
            last = txt
    return segs


_model = None


def whisper():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel(config.WHISPER_MODEL, compute_type="int8", cpu_threads=os.cpu_count() or 2)
    return _model


def decode_audio(path, sr=16000):
    """16 kHz mono float32 via PyAV. faster-whisper's own decoder passes a kwarg newer PyAV removed."""
    import av
    import numpy as np
    chunks = []
    with av.open(str(path)) as container:
        if not container.streams.audio:
            raise NoSpeech("Video has no audio track.")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=sr)
        for frame in container.decode(container.streams.audio[0]):
            chunks.extend(f.to_ndarray() for f in resampler.resample(frame))
        chunks.extend(f.to_ndarray() for f in resampler.resample(None))
    if not chunks:
        raise NoSpeech("Empty audio track.")
    return np.concatenate(chunks, axis=1).flatten().astype(np.float32) / 32768.0


def transcribe_media(path):
    """Run Whisper on a local audio/video file. Returns [{start, end, text}] or raises NoSpeech."""
    segments, _ = whisper().transcribe(decode_audio(path), vad_filter=True, condition_on_previous_text=False)
    segs = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()} for s in segments]
    if is_junk(segs):
        raise NoSpeech("No speech detected. This video might be music only.")
    return segs


def full_text(segs):
    return " ".join(s["text"] for s in segs or []).strip()


def breakdown(segs, duration):
    """scriptbreak.py's breakdown as data: hook, first sentence, ending, pace."""
    full = full_text(segs)
    words = len(full.split())
    return {
        "words": words,
        "wpm": round(words / (duration / 60)) if duration else None,
        "hook": " ".join(s["text"] for s in segs if s["start"] < config.HOOK_SECONDS) or (segs[0]["text"] if segs else ""),
        "hook_seconds": config.HOOK_SECONDS,
        "first_sentence": re.split(r"(?<=[.!?])\s", full, maxsplit=1)[0] if full else "",
        "ending": segs[-1]["text"] if segs else "",
    }
