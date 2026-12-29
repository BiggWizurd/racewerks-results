#!/usr/bin/env python3
"""Build the Champions page (champions/index.html) from champions/champions.json.
To add a champion, put the season at the top of its series in champions.json. "champion" is a name, or a list of
names for a shared title. "start"/"end" are YYYY-MM; use "when" for free text instead when the dates aren't known."""
import html, json, re
from pathlib import Path

root = Path(__file__).resolve().parent.parent
e = html.escape
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def when(s):
    if "when" in s:
        return s["when"]
    (y1, m1), (y2, m2) = (map(int, s[k].split("-")) for k in ("start", "end"))
    a, b = MONTHS[m1 - 1], f"{MONTHS[m2 - 1]} {y2}"
    if (y1, m1) == (y2, m2):
        return b
    return f"{a} – {b}" if y1 == y2 else f"{a} {y1} – {b}"


def row(s):
    names = s["champion"] if isinstance(s["champion"], list) else [s["champion"]]
    sub = " · ".join(x for x in (s.get("car"), when(s)) if x)
    note = f'<span class="note">{e(s["note"])}</span>' if s.get("note") else ""
    return (f'<li><div class="s"><b>{e(s["season"])}</b><span>{e(sub)}</span></div>'
            f'<div class="w"><strong>{"<br>".join(map(e, names))}</strong>{note}</div></li>')


leagues = json.loads((root / "champions/champions.json").read_text())["leagues"]
nav = "".join(f'<a href="#{g["id"]}" style="--c:{g["color"]}">{e(g["name"])}</a>' for g in leagues)
body = "".join(
    f'<section id="{g["id"]}" style="--c:{g["color"]}"><h2><img src="../assets/{g["logo"]}" alt="">{e(g["name"])}</h2><div class="grid">'
    + "".join(f'<div class="card"><h3>{e(s["series"])}</h3><ul>{"".join(map(row, s["seasons"]))}</ul></div>'
              for s in g["series"])
    + "</div></section>" for g in leagues)

# The header look comes from the home page, so the two stay the same.
home = (root / "index.html").read_text()
css = re.search(r"<style>(.*?)</style>", home, re.S)[1]
page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Champions · RaceWerks</title>
<meta name="description" content="Series champions of RaceWerks, East 2 West Racing and Last Man Standing Motorsports.">
<link rel="icon" href="../assets/rw-avatar.png">
<link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700;800&family=Exo+2:ital,wght@1,900&family=Inter:wght@400;600&display=swap" rel="stylesheet">
<style>{css}
header .in,main{{max-width:1100px}}
a.back{{color:#fff;font:700 16px 'Barlow Condensed',sans-serif;letter-spacing:.08em;text-transform:uppercase;display:inline-block;margin:12px 22px 0 0}}
nav{{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 8px}}
nav a{{background:#fff;border:1px solid #CDD2D9;border-bottom:4px solid var(--c);border-radius:8px;padding:9px 16px;color:#1B1F24;text-decoration:none;font:700 18px 'Barlow Condensed',sans-serif;text-transform:uppercase}}
section{{padding-top:22px}}
section h2{{display:flex;align-items:center;gap:18px;background:#1B1F24;color:#fff;border-left:12px solid var(--c);border-radius:8px;padding:10px 18px;font:800 32px 'Barlow Condensed',sans-serif;letter-spacing:.04em;margin:0 0 14px}}
section h2 img{{height:84px;width:auto;border-radius:8px;flex:none}}
.grid{{columns:2;column-gap:16px}}
.card{{break-inside:avoid;background:#fff;border:1px solid #CDD2D9;border-radius:8px;margin:0 0 16px;overflow:hidden}}
.card h3{{margin:0;padding:12px 18px 10px;font:800 22px 'Barlow Condensed',sans-serif;text-transform:uppercase;border-bottom:3px solid var(--c)}}
.card ul{{list-style:none;margin:0;padding:0}}
.card li{{display:flex;justify-content:space-between;align-items:center;gap:14px;padding:10px 18px;border-top:1px solid #E4E7EB}}
.card li:first-child{{border-top:0}}
.s{{min-width:0}}.s b{{display:block;font-size:15px;font-weight:600}}.s span,.note{{display:block;color:#5A626C;font-size:13px;margin-top:2px}}
.w{{text-align:right;flex:0 0 46%}}.w strong{{font:800 21px/1.1 'Barlow Condensed',sans-serif}}
@media(max-width:760px){{.grid{{columns:1}}section h2{{font-size:23px;line-height:1.1;gap:12px;padding:10px 12px}}section h2 img{{height:58px}}.card li{{padding:10px 14px}}}}
</style></head>
<body><header><div class="slash" style="right:40px;opacity:.9"></div><div class="slash" style="right:96px;opacity:.6"></div><div class="slash" style="right:152px;opacity:.35"></div>
<div class="in"><img src="../assets/rw-wing-logo.png" alt="RaceWerks Sim Racing League"><div><div class="kick">RACEWERKS · EAST 2 WEST · LMS</div><h1>Champions</h1><a class="back" href="../">Results &amp; standings</a><a class="back" href="http://www.biggwizurd.com">BWTV Home</a></div></div></header>
<main><nav aria-label="Leagues">{nav}</nav>
{body}
</main></body></html>
"""
(root / "champions/index.html").write_text(page)
print(f"champions page: {sum(len(s['seasons']) for g in leagues for s in g['series'])} titles")
