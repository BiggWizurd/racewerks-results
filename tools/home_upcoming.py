#!/usr/bin/env python3
"""Fill the home page's "Next races" box with the next few unscored rounds from every season.
Usage: home_upcoming.py [count]   (default 3). Rewrites index.html between <!--UPCOMING--> and <!--/UPCOMING-->."""
import datetime, html, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from score_heat import REPLAY_ICON, replay_url

root = Path(__file__).resolve().parent.parent
count = int(sys.argv[1]) if len(sys.argv) > 1 else 3
e = html.escape
up = []
for sd in sorted((root / "seasons").iterdir()):
    f = sd / "season.json"
    if not f.exists():
        continue
    cfg = json.loads(f.read_text())
    color = cfg.get("theme", {}).get("ink") or cfg.get("home_color", "#1B1F24")
    for r in cfg["rounds"]:
        if any((sd / "races" / f"round-{r['round']:02d}.{x}").exists() for x in ("json", "csv")):
            continue
        up.append((r["date"], r["round"], cfg, r, color, sd.name))
up.sort(key=lambda x: (x[0], x[2]["series"]))
rows = []
for date, n, cfg, r, color, slug in up[:count]:
    d = datetime.date.fromisoformat(date).strftime("%a, %b %-d")
    u = replay_url(r)
    link = (f'<a class="live" href="{e(u)}" target="_blank" rel="noopener">{REPLAY_ICON}WATCH LIVE</a>' if u
            else '<span class="soon">Stream link coming soon</span>')
    # race_time = when drivers join in iRacing; stream_time = when the broadcast starts for fans.
    race, stream = cfg.get("race_time"), cfg.get("stream_time")
    if race and stream and race != stream:
        t = f' · Race {e(race)}</div><div class="when">Stream {e(stream)}'
    else:
        t = f' · {e(race or stream)}' if race or stream else ""
    rows.append(f'<div class="race" style="--c:{color}"><div><div class="when">{d}{t}</div>'
                f'<a class="what" href="{slug}/">{e(cfg["series"])} · R{n} {e(r["track"])}</a></div>{link}</div>')
block = ("<!--UPCOMING-->" + (f'<h2 class="sp">Next races</h2>{"".join(rows)}' if rows else "") + "<!--/UPCOMING-->")
p = root / "index.html"
s = p.read_text()
s2 = re.sub(r"<!--UPCOMING-->.*?<!--/UPCOMING-->", lambda m: block, s, flags=re.S)
if s2 != s:
    p.write_text(s2)
print(f"home page: {len(rows)} upcoming races")
