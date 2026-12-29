#!/usr/bin/env python3
"""Scoring for heat-format seasons (qualifying + sprint + feature), matching SimRacerHub's
Open Wheel setup: each session has its own points table and auto-bonuses.

Round files: <season>/races/round-NN.json
  {"subsession_id": N, "columns": ["cust_id","finish","start","laps","inc","best_lap","dnf"],
   "sessions": {"qualify": [[...], ...], "sprint": [...], "feature": [...]}}
  finish/start are 1-based (start 0 = no grid spot, e.g. qualifying); best_lap in 1/10000 s (0 = none);
  dnf 1 = not running at the end. Driver names: <season>/drivers.json {cust_id: name}.

Bonus rules (SimRacerHub "auto bonuses"):
  most_gained   grid position minus finish, biggest gain (>0); ties all get it
  fastest_lap   fastest lap of the session
  clean_finish  0 incidents, running at the end, completed >= clean_finish_pct % of the winner's laps
A driver with 0 laps in a session scores nothing in it.
"""
import html, json
from pathlib import Path

ORDER = ["qualify", "sprint", "feature"]


def load_round(path, names):
    d = json.loads(Path(path).read_text())
    cols = d["columns"]
    sess = {}
    for k, rows in d["sessions"].items():
        out = []
        for r in rows:
            x = dict(zip(cols, r))
            x["driver"] = names.get(str(x["cust_id"]), str(x["cust_id"]))
            out.append(x)
        sess[k] = sorted(out, key=lambda x: x["finish"])
    return d, sess


def score_session(rows, scheme, pct, is_qual=False):
    table, bonus = scheme["points"], scheme.get("bonus", {})
    res = {}
    lead = max((r["laps"] for r in rows), default=0)
    for r in rows:
        pts = table[r["finish"] - 1] if r["laps"] > 0 and r["finish"] <= len(table) else 0
        res[r["cust_id"]] = {"pts": pts, "bonus": []}
    if is_qual:
        return res
    if bonus.get("most_gained"):
        gains = {r["cust_id"]: r["start"] - r["finish"] for r in rows if r["start"] > 0 and r["laps"] > 0}
        top = max(gains.values(), default=0)
        if top > 0:
            for c, g in gains.items():
                if g == top:
                    res[c]["bonus"].append((f"Most positions gained ({g})", bonus["most_gained"]))
    if bonus.get("fastest_lap"):
        timed = [r for r in rows if r["best_lap"] > 0]
        if timed:
            f = min(timed, key=lambda r: r["best_lap"])
            res[f["cust_id"]]["bonus"].append(("Fastest lap", bonus["fastest_lap"]))
    if bonus.get("clean_finish"):
        for r in rows:
            if r["inc"] == 0 and not r["dnf"] and r["laps"] > 0 and r["laps"] >= lead * pct / 100:
                res[r["cust_id"]]["bonus"].append(("0 incidents", bonus["clean_finish"]))
    return res



def drop_rounds(per_round, raced, done, n_drop):
    """Pick the rounds a driver drops: lowest scores first among droppable rounds, missed rounds before raced ones on ties."""
    cand = sorted((per_round.get(rd["round"], 0), rd["round"] in raced, rd["round"]) for rd in done if not rd.get("no_drop"))
    return {c[2] for c in cand[:n_drop]}


def build(sd):
    sd = Path(sd)
    cfg = json.loads((sd / "season.json").read_text())
    names = json.loads((sd / "drivers.json").read_text()) if (sd / "drivers.json").exists() else {}
    pens = json.loads((sd / "penalties.json").read_text()) if (sd / "penalties.json").exists() else []
    pct = cfg.get("clean_finish_pct", 99)
    rounds = []
    for rd in cfg["rounds"]:
        n = rd["round"]
        f = sd / "races" / f"round-{n:02d}.json"
        if not f.exists():
            rounds.append({**rd, "results": None})
            continue
        meta, sess = load_round(f, names)
        over = rd.get("scheme_override", {})
        drivers = {}
        for k in ORDER:
            if k not in sess:
                continue
            scheme_name = over.get(k, k) if k in over else k
            if scheme_name is None:
                scored = {r["cust_id"]: {"pts": 0, "bonus": []} for r in sess[k]}
            else:
                scored = score_session(sess[k], cfg["sessions"][scheme_name], pct, is_qual=(scheme_name == "qualify"))
            for r in sess[k]:
                d = drivers.setdefault(r["cust_id"], {"cust_id": r["cust_id"], "driver": r["driver"], "s": {}})
                d["s"][k] = {**r, **scored[r["cust_id"]]}
        for d in drivers.values():
            d["race_pts"] = sum(s["pts"] for s in d["s"].values())
            d["bonus_pts"] = sum(p for s in d["s"].values() for _, p in s["bonus"])
            d["penalty"] = 0
            d["penalty_notes"] = []
            for p in pens:
                if p["round"] == n and (p.get("cust_id") == d["cust_id"] or p.get("driver") == d["driver"]):
                    d["penalty"] += p["points"]
                    d["penalty_notes"].append(p.get("reason", ""))
            d["total"] = d["race_pts"] + d["bonus_pts"] + d["penalty"]
            feat = d["s"].get("feature")
            d["feature_pos"] = feat["finish"] if feat else 99
        res = sorted(drivers.values(), key=lambda d: d["feature_pos"])
        rounds.append({**rd, "results": res, "subsession_id": meta.get("subsession_id")})

    done = [r for r in rounds if r["results"]]
    st = standings(cfg, done)
    add_moves(st, standings(cfg, done[:-1]))
    return cfg, rounds, st


def standings(cfg, done):
    """Championship table after the given scored rounds."""
    table = {}
    for rd in done:
        for r in rd["results"]:
            t = table.setdefault(r["cust_id"], {"key": r["cust_id"], "driver": r["driver"], "per_round": {}, "finishes": [], "bonus": 0, "raced": set()})
            t["per_round"][rd["round"]] = r["total"]
            t["bonus"] += r["bonus_pts"]
            f = r["s"].get("feature")
            if f and f["laps"] > 0:
                t["finishes"].append(f["finish"])
                t["raced"].add(rd["round"])
    keep = len(cfg["rounds"]) - cfg["drops"]
    n_drop = max(0, len(done) - keep)
    for t in table.values():
        scores = [t["per_round"].get(rd["round"], 0) for rd in done]
        t["dropped_rounds"] = drop_rounds(t["per_round"], t["raced"], done, n_drop)
        t["gross"] = sum(scores)
        t["points"] = t["gross"] - sum(t["per_round"].get(n, 0) for n in t["dropped_rounds"])
        t["dropped"] = t["gross"] - t["points"]
        t["wins"] = t["finishes"].count(1)
        t["podiums"] = sum(1 for p in t["finishes"] if p <= 3)
        t["top5"] = sum(1 for p in t["finishes"] if p <= 5)
        t["starts"] = len(t["finishes"])  # features started with at least 1 lap, like SimRacerHub
        t["counted"] = len(t["raced"] - t["dropped_rounds"])
    st = sorted(table.values(), key=lambda t: (-t["points"], -t["wins"], t["driver"]))
    for t in st:
        t["rank"] = 1 + sum(1 for o in st if o["points"] > t["points"])  # ties share a position, like SimRacerHub
        t["gap"] = st[0]["points"] - t["points"]
    return st


def add_moves(table, before):
    """Set each driver's "move": places gained (+) or lost (-) since the previous round; None if not in the standings then."""
    old = {t["key"]: t["rank"] for t in before}
    for t in table:
        t["move"] = old[t["key"]] - t["rank"] if t["key"] in old else None


MOVE_CSS = (".mv{display:inline-block;width:30px;margin-left:5px;text-align:left;font:700 12px Inter,sans-serif;white-space:nowrap}"
            ".mv.up{color:#12803A}.mv.dn{color:#C8102E}.mv.eq{color:#1259C3}.note .mv{width:auto;margin-left:0}")
MOVE_NOTE = ('<p class="note">Since the previous round: <span class="mv up">&#9650;</span> places gained · '
             '<span class="mv dn">&#9660;</span> places lost · <span class="mv eq">&#9644;</span> no change.</p>')


def move_html(m):
    """Small position-change marker shown next to the championship position."""
    if m is None:
        return '<span class="mv"></span>'  # keeps the positions lined up
    if m == 0:
        return '<span class="mv eq" role="img" aria-label="No change" title="No change since the previous round">&#9644;</span>'
    cls, arrow, word = ("up", "&#9650;", "Up") if m > 0 else ("dn", "&#9660;", "Down")
    text = f"{word} {abs(m)} since the previous round"
    return f'<span class="mv {cls}" role="img" aria-label="{text}" title="{text}">{arrow}{abs(m)}</span>'


def move_note(table):
    return MOVE_NOTE if any(t["move"] is not None for t in table) else ""


PROGRESS_CSS = "\nh2 .prog{font:600 16px Inter,sans-serif;text-transform:none;opacity:.75;white-space:nowrap}"


def progress_html(rounds):
    """"X of Y races completed" for the standings heading: rounds with results, out of all rounds in the season."""
    return f'<span class="prog">{sum(1 for r in rounds if r["results"])} of {len(rounds)} races completed</span>'


def replay_url(rd):
    """Round's YouTube replay link from season.json ("youtube": video id or full URL), or None."""
    v = (rd.get("youtube") or "").strip()
    if not v:
        return None
    return v if v.startswith("http") else f"https://www.youtube.com/watch?v={v}"


REPLAY_CSS = ("a.replay{display:inline-flex;align-items:center;gap:6px;margin-left:10px;padding:3px 10px 3px 5px;border-radius:999px;"
              "background:#FF0000;color:#fff;text-decoration:none;font:700 14px 'Barlow Condensed',sans-serif;letter-spacing:.08em;vertical-align:middle}"
              "a.replay:hover{background:#c00}.soon{color:#7a7f87;font-weight:400;font-size:13px}table.up td.rk{font-size:inherit}a.replay svg{width:20px;height:14px}"
              ".tagline{display:inline-block;margin-left:10px;font:700 16px 'Barlow Condensed',sans-serif;letter-spacing:.04em;text-transform:none;vertical-align:middle}")
REPLAY_ICON = '<svg viewBox="0 0 28 20" aria-hidden="true"><rect width="28" height="20" rx="5" fill="#fff"/><path d="M11 5.5v9l8-4.5z" fill="#FF0000"/></svg>'


def replay_button(rd):
    u = replay_url(rd)
    if not u:
        return ""
    tag = f'<span class="tagline">{html.escape(rd["tagline"])}</span>' if rd.get("tagline") else ""
    return f'<a class="replay" href="{html.escape(u)}" target="_blank" rel="noopener">{REPLAY_ICON}WATCH THE REPLAY</a>{tag}'


def upcoming_html(rounds):
    """'Upcoming races' table: rounds without results yet, with the YouTube stream link once it exists."""
    import datetime
    e = html.escape
    up = [r for r in rounds if r["results"] is None]
    if not up:
        return ""
    rows = []
    for r in up:
        d = datetime.date.fromisoformat(r["date"]).strftime("%a, %b %-d, %Y")
        u = replay_url(r)
        link = (f'<a class="replay" href="{e(u)}" target="_blank" rel="noopener">{REPLAY_ICON}WATCH LIVE</a>' if u
                else '<span class="soon">Stream link coming soon</span>')
        rows.append(f'<tr><td class="rk">R{r["round"]}</td><td>{d}</td><td class="dr">{e(r["track"])} <span class="soon">{e(r["layout"])}</span></td><td>{link}</td></tr>')
    return ('<h2>Upcoming races</h2><div class="scroll"><table class="up"><tr><th>Rd</th><th>Date</th><th>Track</th><th>YouTube stream</th></tr>'
            + "".join(rows) + '</table></div><p class="note">Streams go live on BiggWizurd TV. The same link becomes the replay after the race.</p>')


def fmt_lap(v):
    if not v or v <= 0:
        return ""
    s = v / 10000
    m, sec = divmod(s, 60)
    return f"{int(m)}:{sec:06.3f}"


def discord_text(cfg, rd, st):
    lines = [f"**{cfg['series']} · {cfg['name']} · Round {rd['round']}: {rd['track']} {rd['layout']}**", "```"]
    lines.append(f"{'Pos':>3}  {'Driver':<21}{'Q':>3}{'Spr':>4}{'Ftr':>4}{'Bns':>4}{'Tot':>5}")
    for r in rd["results"]:
        g = lambda k: r["s"][k]["pts"] if k in r["s"] else 0
        pos = r["feature_pos"] if r["feature_pos"] < 99 else "-"
        lines.append(f"{pos:>3}  {r['driver'][:20]:<21}{g('qualify'):>3}{g('sprint'):>4}{g('feature'):>4}{r['bonus_pts']:>4}{r['total']:>5}")
    lines += ["```", "**Championship**", "```", f"{'':>3}  {'Driver':<22}{'Pts':>4}  {'Gap':>4}  Raced Counted"]
    for t in st[:15]:
        lines.append(f"{t['rank']:>3}  {t['driver'][:21]:<22}{t['points']:>4}  {'-' + str(t['gap']) if t['gap'] else '':>4}  {t['starts']:>5}  {t['counted']:>3}/{len(cfg['rounds']) - cfg['drops']}")
    lines.append("```")
    if replay_url(rd):
        lines.append(f"▶ Watch the replay: <{replay_url(rd)}>")
    return "\n".join(lines)


def header_css(T):
    """Season page header: the home page's layout (index.html) in the season's own colors.
    Optional theme keys: kick (small line above the title), on_accent (text on the accent button), stripes (3 colors, right to left)."""
    a = T["accent"]
    s1, s2, s3 = T.get("stripes", [a, a, a])
    weave = "linear-gradient(45deg,rgba(255,255,255,.035) 25%,transparent 25%,transparent 75%,rgba(255,255,255,.035) 75%)"
    return f"""header{{position:relative;overflow:hidden;color:#fff;border-bottom:6px solid {a};background-color:{T['ink']};
 background-image:{weave},{weave},linear-gradient(180deg,rgba(255,255,255,.08),rgba(0,0,0,.3));background-size:12px 12px,12px 12px,100% 100%;background-position:0 0,6px 6px,0 0}}
header .in{{position:relative;max-width:1200px;margin:auto;padding:22px 20px 26px;display:flex;align-items:center;gap:26px}}
header .in>div{{flex:1;min-width:0;padding-right:230px}}
header img{{display:block;height:150px;width:auto}}
.slash{{position:absolute;top:-20px;bottom:-20px;width:34px;transform:skewX(-24deg)}}
.s1{{right:40px;opacity:.9;background:{s1}}}.s2{{right:96px;opacity:.6;background:{s2}}}.s3{{right:152px;opacity:.35;background:{s3}}}
h1{{font:italic 900 46px 'Exo 2',sans-serif;text-transform:uppercase;margin:0;line-height:1;text-shadow:0 3px 0 #000}}
.kick{{color:{T.get('kick', a)};font:700 16px 'Barlow Condensed',sans-serif;letter-spacing:.18em;margin-bottom:6px}}
.next{{margin-top:10px;font:600 18px 'Barlow Condensed',sans-serif;letter-spacing:.06em}}
.btns{{position:absolute;top:14px;right:16px;z-index:2;display:flex;flex-direction:column;align-items:flex-end;gap:11px}}
.btns a{{display:flex;align-items:center;gap:8px;background:rgba(17,19,22,.85);border:2px solid #fff;border-radius:999px;padding:7px 18px;color:#fff;text-decoration:none;font:700 16px 'Barlow Condensed',sans-serif;letter-spacing:.1em;text-transform:uppercase;box-shadow:0 2px 8px rgba(0,0,0,.5)}}
.btns a:hover{{background:#fff;color:#15181c}}
.btns a.main{{background:{a};color:{T.get('on_accent', T['ink'])}}}.btns a.main:hover{{background:#fff;color:{T['ink']}}}
.btns a.yt{{padding:6px 14px 6px 8px;font-size:15px}}.btns a.yt:hover{{background:#FF0000;border-color:#FF0000;color:#fff}}.btns svg{{width:28px;height:20px;flex:none}}
@media(max-width:860px){{.btns{{position:relative;top:auto;right:auto;flex-flow:row wrap;gap:10px;margin:14px 20px 0}}header .in>div{{padding-right:0}}.s1{{opacity:.4}}.s2{{opacity:.28}}.s3{{opacity:.18}}}}
@media(max-width:600px){{header .in{{flex-direction:column;align-items:flex-start}}}}"""


def header_html(cfg, extra=""):
    e = html.escape
    return f"""<header><div class="slash s1"></div><div class="slash s2"></div><div class="slash s3"></div>
<div class="btns"><a class="yt" href="https://tv.biggwizurd.com" target="_blank" rel="noopener" title="Watch RaceWerks races live and on replay"><svg viewBox="0 0 28 20" aria-hidden="true"><rect width="28" height="20" rx="5" fill="#FF0000"/><path d="M11 5.5v9l8-4.5z" fill="#fff"/></svg>Watch on BiggWizurd TV</a>
<a class="main" href="../">Results page</a>
<a href="http://www.biggwizurd.com">&#8962; BWTV Home</a></div>
<div class="in"><a href="../"><img src="../assets/rw-wing-logo.png" alt="RaceWerks results page"></a><div><div class="kick">RACEWERKS · {e(cfg['series']).upper()} · {e(cfg['car']).upper()}</div><h1>{e(cfg['name'])}</h1>{extra}</div></div></header>"""


def page(cfg, rounds, st):
    e = html.escape
    T = {"ink": "#2B0F4C", "accent": "#F2B705", "accent_text": "#8A6100", "bg": "#F6F3FB", "line": "#E3DCEF", **cfg.get("theme", {})}
    done = [r for r in rounds if r["results"]]
    head = "".join(f'<th title="{e(r["track"])} {e(r["layout"])}">R{r["round"]}</th>' for r in rounds)
    body = []
    for t in st:
        dcls = lambda r: ' class="drop" title="Dropped"' if r["round"] in t["dropped_rounds"] and r["round"] in t["per_round"] else ""
        cells = "".join(f"<td{dcls(r)}>{'' if r['results'] is None else t['per_round'].get(r['round'], '·')}</td>" for r in rounds)
        body.append(f'<tr><td class="rk">{t["rank"]}{move_html(t["move"])}</td><td class="dr">{e(t["driver"])}</td><td class="pt">{t["points"]}</td>'
                    f'<td>{t["gap"] or ""}</td><td>{t["wins"]}</td><td>{t["podiums"]}</td><td>{t["top5"]}</td><td>{t["starts"]}</td><td>{t["counted"]}/{len(cfg["rounds"]) - cfg["drops"]}</td>'
                    f'<td>{t["bonus"]}</td>{cells}</tr>')
    races = []
    for rd in reversed(done):
        rows = []
        for r in rd["results"]:
            s = r["s"]
            def cell(k):
                x = s.get(k)
                if not x:
                    return "<td></td>"
                return f'<td><span class="ps">P{x["finish"]}</span> {x["pts"]}</td>'
            f = s.get("feature", {})
            bon = "; ".join(f"{lab} +{p} ({cfg['sessions'][k]['label'].lower()})" for k in ORDER if k in s for lab, p in s[k]["bonus"])
            if r["penalty"]:
                bon = (bon + "; " if bon else "") + f"penalty {r['penalty']} {'; '.join(r['penalty_notes'])}"
            rows.append(f'<tr><td class="rk">{r["feature_pos"] if r["feature_pos"] < 99 else ""}</td><td class="dr">{e(r["driver"])}</td>'
                        f'{cell("qualify")}{cell("sprint")}{cell("feature")}<td>{f.get("laps", "")}</td><td>{str(f.get("inc", "")) + "x" if f else ""}</td>'
                        f'<td>{fmt_lap(f.get("best_lap"))}</td><td class="bn">{e(bon)}</td><td class="pt">{r["total"]}</td></tr>')
        note = f'<p class="note">{e(rd["note"])}</p>' if rd.get("note") else ""
        races.append(f'<section><h3><span class="rd">R{rd["round"]}</span> {e(rd["track"])} <small>{e(rd["layout"])} · {rd["date"]}</small>{replay_button(rd)}</h3>'
                     f'<div class="scroll"><table><tr><th>Pos</th><th>Driver</th><th>Qualify</th><th>Sprint</th><th>Feature</th><th>Laps</th><th>Inc</th>'
                     f'<th>Best lap</th><th>Bonus</th><th>Total</th></tr>{"".join(rows)}</table></div>{note}</section>')
    S = cfg["sessions"]
    pts = lambda k: "-".join(str(p) for p in S[k]["points"])
    nxt = next((r for r in rounds if r["results"] is None), None)
    nxt_html = f'<div class="next">Next: Round {nxt["round"]} · {e(nxt["track"])} · {nxt["date"]}</div>' if nxt else ""
    keep = len(cfg["rounds"]) - cfg["drops"]
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="../assets/rw-icon.png">
<title>{e(cfg['series'])} · {e(cfg['name'])} standings</title>
<link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700;800&family=Exo+2:ital,wght@1,900&family=Inter:wght@400;600&display=swap" rel="stylesheet">
<style>
body{{margin:0;background:{T['bg']};color:{T['ink']};font-family:Inter,sans-serif}}
{header_css(T)}
h2,h3{{font-family:'Barlow Condensed',sans-serif;text-transform:uppercase;margin:0}}
main{{max-width:1200px;margin:auto;padding:20px}} h2{{font-size:28px;margin:28px 0 10px}} h3{{font-size:22px;margin:24px 0 8px}}
h3 small{{font:400 14px Inter;color:#5b5370;text-transform:none}} .rd{{background:{T['accent']};color:{T['ink']};padding:0 8px;border-radius:4px}}
.scroll{{overflow-x:auto}} table{{border-collapse:collapse;background:#fff;width:100%;font-size:14px}}
th{{background:{T['ink']};color:#fff;font:700 14px 'Barlow Condensed';letter-spacing:.06em;padding:6px 8px}}
td{{padding:6px 8px;border-bottom:1px solid {T['line']};text-align:center;white-space:nowrap}}
td.dr{{text-align:left;font-weight:600}} td.pt{{font-weight:700;font-size:16px}} td.rk{{color:{T['accent_text']};font-weight:800}}
td.bn{{text-align:left;font-size:13px;color:#5b5370;white-space:normal;min-width:180px}} .ps{{color:#8d84a3;font-size:12px}}
td.drop{{color:#A79FB8;text-decoration:line-through}}
.note{{color:#5b5370;font-size:13px;margin-top:8px}}
{REPLAY_CSS}{MOVE_CSS}{PROGRESS_CSS}
</style></head><body>
{header_html(cfg, nxt_html)}
<main>
<h2>Championship standings&ensp;{progress_html(rounds)}</h2>
<div class="scroll"><table><tr><th>#</th><th>Driver</th><th>Pts</th><th>Gap</th><th>Wins</th><th>Podiums</th><th>Top 5</th><th title="Races started">Raced</th><th title="Races counting toward points after drops">Counted</th><th>Bonus</th>{head}</tr>
{''.join(body)}</table></div>
{move_note(st)}
<p class="note">Qualifying {pts('qualify')}. Sprint {pts('sprint')}. Feature {pts('feature')}.
Bonuses: sprint +1 most positions gained, +1 for 0 incidents; feature +1 most positions gained, +1 fastest lap, +2 for 0 incidents
(0-incident bonuses need {cfg.get('clean_finish_pct', 99)}% of the laps and still running). No points for 0 laps.
Best {keep} of {len(cfg['rounds'])} rounds count ({cfg['drops']} drops). Raced = features started; Counted = raced rounds still counting after drops; struck-through scores are dropped. Wins and podiums count the feature. Tied drivers share a position.</p>
{upcoming_html(rounds)}
<h2>Race results</h2>
{''.join(races)}
</main></body></html>"""
