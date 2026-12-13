#!/usr/bin/env python3
"""Post a text/markdown file to a Discord webhook.
Usage: post_discord.py <ENV_VAR_NAME or webhook-file> <message-file>
The webhook URL is a secret: keep it in a GitHub Actions secret (or a local file that is never committed)."""
import json, os, sys, urllib.request

NAME = "RaceWerks Results"
AVATAR = "https://results.biggwizurd.com/assets/rw-avatar.png"


def post(url, text):
    chunks, cur = [], ""
    for line in text.splitlines(keepends=True):  # Discord allows 2000 chars per message
        if len(cur) + len(line) > 1900:
            chunks.append(cur); cur = ""
        cur += line
    chunks.append(cur)
    for c in chunks:
        req = urllib.request.Request(url + "?wait=true",
                                     data=json.dumps({"content": c, "username": NAME, "avatar_url": AVATAR, "allowed_mentions": {"parse": []}}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "RaceWerksResults/1.0"})
        with urllib.request.urlopen(req) as r:
            print("Discord:", r.status)


def webhook(ref):
    if os.environ.get(ref):
        return os.environ[ref].strip()
    if os.path.exists(ref):
        return open(ref).read().strip()
    raise SystemExit(f"No webhook found for {ref}")


if __name__ == "__main__":
    post(webhook(sys.argv[1]), open(sys.argv[2]).read())
