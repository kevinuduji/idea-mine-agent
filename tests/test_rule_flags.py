"""Rule flags (scout/flags.py): values Scout measures from a video's caption, transcript and timing.

The video below is made up so every expected value can be counted by hand.
"""
import pytest

from scout.flags import rule_flags

VIDEO = {
    "title": "How I study #study #focus",       # 25 characters, 2 hashtags
    "hashtags": ["study", "focus"],
    "sound_original": True,
    "duration_s": 10,
    "is_photo": False,
    "posted_at": "2026-11-20T15:00:00Z",          # 9:00 AM Central (UTC-6 in November), a Friday
    "segments": [
        {"start": 0.4, "end": 3.0, "text": "Why can't you focus?"},
        {"start": 3.0, "end": 7.0, "text": "Here's how to fix it in one week."},
        {"start": 7.0, "end": 10.0, "text": "Follow for more."},
    ],
}


@pytest.fixture(scope="module")
def flags():
    return rule_flags(VIDEO)


def test_caption_and_packaging(flags):
    assert flags["caption_chars"] == len("How I study #study #focus") == 25
    assert flags["hashtag_count"] == 2
    assert flags["is_slideshow"] is False
    assert flags["original_sound"] is True


def test_posting_time_in_central(flags):
    assert flags["post_hour_ct"] == 9       # 15:00 UTC - 6 hours
    assert flags["post_weekday_ct"] == 4    # Monday = 0, so Friday = 4


def test_word_counts(flags):
    # "Why can't you focus?" (4) + "Here's how to fix it in one week." (8) + "Follow for more." (3) = 15 words
    assert flags["word_count"] == 15
    assert flags["words_per_second"] == pytest.approx(15 / 10)
    assert flags["hook_words"] == 4          # the first sentence


def test_hook_and_cta(flags):
    assert flags["hook_is_question"] is True
    assert flags["seconds_to_first_word"] == pytest.approx(0.4)
    assert flags["has_cta"] is True          # "Follow for"
    # the CTA sentence starts after 4 + 8 = 12 of the 15 words -> 80%
    assert flags["cta_position_pct"] == pytest.approx(80.0)
    assert flags["seconds_to_value"] == pytest.approx(3.0)   # "Here's how" in the second segment


def test_slideshow_without_speech_only_gets_packaging_flags():
    out = rule_flags({**VIDEO, "segments": [], "transcript": "", "is_photo": True})
    assert out["is_slideshow"] is True
    assert "word_count" not in out           # nothing spoken, so no script flags
