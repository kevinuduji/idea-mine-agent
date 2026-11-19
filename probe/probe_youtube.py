"""One-off probe for the Scholar: can GitHub-hosted runners read what the four expert sources publish?

YouTube (channel listing, channel RSS, captions through yt-dlp and through youtube-transcript-api),
plus the fallbacks: podcast RSS feeds with downloadable audio, and newsletter feeds. Prints one JSON report.
"""
import json
import re
import sys
import time

import requests

CHANNELS = {
    "kallaway": "https://www.youtube.com/@kallawaymarketing",
    "hormozi": "https://www.youtube.com/@AlexHormozi",
    "adrian_per": "https://www.youtube.com/@omgadrian",
    "ali_abdaal": "https://www.youtube.com/@aliabdaal",
}
PODCAST_SEARCH = {"hormozi": "The Game Alex Hormozi", "ali_abdaal": "Deep Dive with Ali Abdaal",
                  "kallaway": "Kallaway"}
NEWSLETTER_PAGES = {"adrian_per": "https://omgadrian.beehiiv.com", "ali_abdaal": "https://aliabdaal.com/newsletter/"}
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}


def timed(fn, *a):
    t = time.time()
    try:
        out = fn(*a)
        out["ok"] = out.get("ok", True)
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    out["seconds"] = round(time.time() - t, 1)
    return out


def listing(url):
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True, "playlistend": 8, "skip_download": True}) as y:
        info = y.extract_info(url + "/videos", download=False)
    entries = [{"id": e.get("id"), "title": e.get("title"), "duration": e.get("duration")} for e in info.get("entries") or []]
    return {"channel_id": info.get("channel_id"), "channel": info.get("channel"), "entries": entries}


def channel_rss(channel_id):
    r = requests.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}", headers=UA, timeout=20)
    return {"status": r.status_code, "videos": len(re.findall(r"<yt:videoId>", r.text)),
            "latest": re.findall(r"<title>([^<]+)</title>", r.text)[1:3]}


def captions_ytdlp(video_id):
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as y:
        info = y.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    tracks = (info.get("subtitles") or {}).get("en") or (info.get("automatic_captions") or {}).get("en") or []
    fmt = next((t for t in tracks if t.get("ext") == "json3"), None) or next(iter(tracks), None)
    if not fmt:
        return {"ok": False, "error": "no English captions listed", "duration": info.get("duration")}
    r = requests.get(fmt["url"], headers=UA, timeout=30)
    words = 0
    if fmt.get("ext") == "json3" and r.ok:
        for ev in r.json().get("events") or []:
            for seg in ev.get("segs") or []:
                words += len((seg.get("utf8") or "").split())
    else:
        words = len(re.sub(r"<[^>]+>", " ", r.text).split())
    return {"ok": r.ok and words > 50, "status": r.status_code, "ext": fmt.get("ext"), "words": words,
            "duration": info.get("duration")}


def captions_api(video_id):
    from youtube_transcript_api import YouTubeTranscriptApi
    t = YouTubeTranscriptApi().fetch(video_id, languages=["en"])
    words = sum(len(s.text.split()) for s in t)
    return {"ok": words > 50, "words": words}


def podcast(term):
    r = requests.get("https://itunes.apple.com/search", params={"term": term, "entity": "podcast", "limit": 3}, timeout=20)
    hits = r.json().get("results") or []
    if not hits:
        return {"ok": False, "error": "no podcast found"}
    feed = hits[0].get("feedUrl")
    f = requests.get(feed, headers=UA, timeout=30)
    audio = re.findall(r'<enclosure[^>]+url="([^"]+)"', f.text)
    head = requests.head(audio[0], headers=UA, timeout=30, allow_redirects=True) if audio else None
    return {"ok": bool(head and head.ok), "podcast": hits[0].get("collectionName"), "feed": feed,
            "feed_status": f.status_code, "episodes": len(audio), "audio_status": head.status_code if head else None,
            "audio_bytes": head.headers.get("content-length") if head else None}


def newsletter(url):
    r = requests.get(url, headers=UA, timeout=20)
    feeds = re.findall(r'<link[^>]+type="application/(?:rss|atom)\+xml"[^>]+href="([^"]+)"', r.text)
    out = {"status": r.status_code, "feeds": feeds[:3], "page_words": len(re.sub(r"<[^>]+>", " ", r.text).split())}
    if feeds:
        f = requests.get(feeds[0], headers=UA, timeout=20)
        out.update(feed_status=f.status_code, items=len(re.findall(r"<item>|<entry>", f.text)),
                   latest=re.findall(r"<title>(?:<!\[CDATA\[)?([^<\]]+)", f.text)[1:3])
    out["ok"] = r.ok
    return out


def main():
    report = {"youtube": {}, "podcasts": {}, "newsletters": {}}
    for name, url in CHANNELS.items():
        ch = timed(listing, url)
        res = {"listing": ch}
        if ch.get("ok") and ch.get("channel_id"):
            res["rss"] = timed(channel_rss, ch["channel_id"])
            vid = next((e["id"] for e in ch["entries"] if e.get("id")), None)
            if vid:
                res["captions_ytdlp"] = timed(captions_ytdlp, vid)
                res["captions_api"] = timed(captions_api, vid)
        report["youtube"][name] = res
        time.sleep(2)
    for name, term in PODCAST_SEARCH.items():
        report["podcasts"][name] = timed(podcast, term)
    for name, url in NEWSLETTER_PAGES.items():
        report["newsletters"][name] = timed(newsletter, url)
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
