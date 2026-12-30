#!/usr/bin/env python3
"""Fill the home page's "Next races" box with the next few unscored rounds from every season,
plus the no-points fun races in seasons/fun-races.json (they drop off the day after they run).
Usage: home_upcoming.py [count]   (default 5). Rewrites index.html between <!--UPCOMING--> and <!--/UPCOMING-->."""
import datetime, html, json, re, sys
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0, str(Path(__file__).parent))
from score_heat import REPLAY_ICON, replay_url

root = Path(__file__).resolve().parent.parent
count = int(sys.argv[1]) if len(sys.argv) > 1 else 5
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
fun = root / "seasons/fun-races.json"
if fun.exists():
    cfg = json.loads(fun.read_text())
    today = datetime.datetime.now(ZoneInfo("America/Denver")).date().isoformat()
    up += [(r["date"], 0, {**cfg, "series": "Fun race"}, r, "#C2410C", None) for r in cfg["races"] if r["date"] >= today]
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
    if slug:
        day = ""
        what = f'<a class="what" href="{slug}/">{e(cfg["series"])} · R{n} {e(r["track"])}</a>'
    else:  # fun race: no season page, no round number
        day = f' data-day="{date}"'
        what = (f'<div class="what">{e(cfg["series"])} · {e(r["track"])}</div>'
                f'<div class="soon">{e(r["note"])} · No points</div>')
    rows.append(f'<div class="race"{day} style="--c:{color}"><div><div class="when">{d}{t}</div>{what}</div>{link}</div>')
# Fun races have no results file, so the page itself hides them once their day (Mountain time) is over.
hide = ("<script>document.querySelectorAll('.race[data-day]').forEach(x=>{if(new Date().toLocaleDateString('en-CA',"
        "{timeZone:'America/Denver'})>x.dataset.day)x.remove()})</script>") if any("data-day" in x for x in rows) else ""
block = ("<!--UPCOMING-->" + (f'<h2 class="sp">Next races</h2>{"".join(rows)}{hide}' if rows else "") + "<!--/UPCOMING-->")
p = root / "index.html"
s = p.read_text()
s2 = re.sub(r"<!--UPCOMING-->.*?<!--/UPCOMING-->", lambda m: block, s, flags=re.S)
if s2 != s:
    p.write_text(s2)
print(f"home page: {len(rows)} upcoming races")
