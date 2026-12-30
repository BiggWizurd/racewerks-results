#!/usr/bin/env python3
"""Rebuild every season page, and post newly added rounds to Discord.
Usage: publish.py [new result files...]   (paths like seasons/<season>/races/round-03.json)"""
import json, re, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from post_discord import post, webhook
import post_videos

root = Path(__file__).resolve().parent.parent
for sd in sorted((root / "seasons").iterdir()):
    if (sd / "season.json").exists():
        subprocess.run([sys.executable, str(root / "tools/score.py"), str(sd)], check=True)
        (root / sd.name).mkdir(exist_ok=True)
        shutil.copy(sd / "out/index.html", root / sd.name / "index.html")

subprocess.run([sys.executable, str(root / "tools/home_upcoming.py")], check=True)
subprocess.run([sys.executable, str(root / "tools/champions.py")], check=True)

for f in sys.argv[1:]:
    m = re.match(r"seasons/([^/]+)/races/round-(\d+)\.(json|csv)$", f)
    if not m:
        continue
    sd = root / "seasons" / m[1]
    cfg = json.loads((sd / "season.json").read_text())
    if not cfg.get("discord_webhook_secret"):
        print(f"{m[1]}: no Discord webhook set, not posting")
        continue
    msg = (sd / f"out/discord-round-{int(m[2]):02d}.md").read_text()
    msg += f"\nFull standings: {cfg.get('page_url', '')}\n"
    post(webhook(cfg["discord_webhook_secret"]), msg)
    try:  # a bonus: trouble here must never fail a results run that has already posted
        extra = post_videos.message(cfg, int(m[2]))
        if extra:
            post(webhook(cfg["discord_webhook_secret"]), extra)
        else:
            print("No new clips to post")
    except (Exception, SystemExit) as e:
        print(f"::warning::BWTV clips not posted: {type(e).__name__}")
