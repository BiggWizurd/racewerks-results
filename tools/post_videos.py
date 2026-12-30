#!/usr/bin/env python3
"""The BWTV follow-up post: links to the clips BiggWizurd TV put out since the season's last scored round.
publish.py sends it as its own Discord message right after a round's results. Links are in <> so Discord shows no players.
By hand, for a results post that has no round file: post_videos.py <webhook env name> "<series>"   (clips from the last 7 days)
The list comes from the BWTV stats job (public_videos.py in bwtv-analytics), which decides which series a clip belongs to."""
import json, re, sys, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

FEED = "https://analytics.biggwizurd.com/series-videos.json"
MT = ZoneInfo("America/Denver")
MAX_DAYS = 14


def clean(title):
    """Title without hashtags or the search words after a " | ", and safe to use as Discord link text."""
    t = re.sub(r"\s*#\w+", "", title.split(" | ")[0]).strip()
    return re.sub(r"([\\*_~`|>\[\]])", r"\\\1", t)


def build(series, since, feed, now):
    clips = [v for v in feed["series"].get(series, [])
             if since <= datetime.fromisoformat(v["published"].replace("Z", "+00:00")) <= now]
    if not clips:
        return None
    lines = [f"🎬 **New {series} clips on BiggWizurd TV**"]
    lines += [f"• [{clean(v['title'])}](<https://youtu.be/{v['id']}>)" for v in clips]
    return "\n".join(lines) + "\n"


def text(cfg, rnd, feed, now):
    """The message for round `rnd`, or None when there are no new clips.
    New = published after 9 PM MT on the previous round's date (about when its results went out), at most 14 days ago."""
    prev = [r["date"] for r in cfg["rounds"] if r["round"] < rnd]
    since = now - timedelta(days=MAX_DAYS)
    if prev:
        since = max(since, datetime.fromisoformat(max(prev) + "T21:00").replace(tzinfo=MT))
    return build(cfg["series"], since, feed, now)


def load():
    with urllib.request.urlopen(FEED, timeout=30) as r:
        return json.load(r)


def message(cfg, rnd):
    return text(cfg, rnd, load(), datetime.now(timezone.utc))


if __name__ == "__main__":
    from post_discord import post, webhook
    now = datetime.now(timezone.utc)
    msg = build(sys.argv[2], now - timedelta(days=7), load(), now)
    if msg:
        post(webhook(sys.argv[1]), msg)
    else:
        print("No new clips to post")
