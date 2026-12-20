#!/usr/bin/env python3
"""RaceWerks custom scoring.

Usage:  python3 score.py seasons/<season-folder>

Reads   <season>/season.json          (points table, bonuses, drops, rounds)
        <season>/races/round-NN.json  (iRacing subsession result JSON, as returned by
                                       the /data/results/get API or saved from the results page)
        <season>/races/round-NN.csv   (fallback, typed by hand: pos,driver,start,laps,inc,best_lap,status[,pts])
                                       pts = iRacing's own "Champ Pts", used when season.json has "official_points": true
        <season>/penalties.json       (optional: [{"round":3,"driver":"Name","points":-3,"reason":"..."}])
Writes  <season>/out/standings.json, <season>/out/index.html, <season>/out/discord-round-NN.md
"""
import csv, html, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from score_heat import REPLAY_CSS, replay_button, replay_url, upcoming_html  # shared YouTube replay link helpers


# ---------------------------------------------------------------- loading results
def lap_secs(v):
    """iRacing lap times are in 1/10000 s; -1 or 0 means no lap."""
    if v in (None, "", -1, 0):
        return None
    if isinstance(v, str):
        if ":" in v:
            m, s = v.split(":")
            return int(m) * 60 + float(s)
        return float(v)
    return v / 10000.0


def load_iracing_json(path):
    data = json.loads(Path(path).read_text())
    data = data.get("data", data)
    race = None
    for s in data["session_results"]:
        if s.get("simsession_type_name", "").lower() == "race" or s.get("simsession_name", "").upper() == "RACE":
            race = s  # last race session = feature
    if race is None:
        raise SystemExit(f"{path}: no race session found")
    rows = []
    for r in race["results"]:
        rows.append({
            "cust_id": r.get("cust_id"),
            "driver": r["display_name"],
            "car_number": r.get("livery", {}).get("car_number") or r.get("car_number"),
            "pos": r["finish_position"] + 1,
            "start": (r["starting_position"] + 1) if r.get("starting_position", -1) >= 0 else None,
            "laps": r.get("laps_complete", 0),
            "inc": r.get("incidents", 0),
            "best": lap_secs(r.get("best_lap_time")),
            "status": r.get("reason_out", "Running"),
        })
    meta = {
        "subsession_id": data.get("subsession_id"),
        "track": (data.get("track") or {}).get("track_name"),
        "layout": (data.get("track") or {}).get("config_name"),
        "start_time": data.get("start_time"),
    }
    return rows, meta


def load_csv(path):
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            rows.append({
                "cust_id": None, "driver": r["driver"].strip(), "car_number": None,
                "pos": int(r["pos"]), "start": int(r["start"]) if r.get("start") else None,
                "laps": int(r["laps"]), "inc": int(r.get("inc") or 0),
                "best": lap_secs(r.get("best_lap")), "status": r.get("status") or "Running",
                "official": int(r["pts"]) if (r.get("pts") or "").strip() else None,
            })
    return rows, {}


# ---------------------------------------------------------------- scoring one race
def score_race(rows, cfg, mult=1):
    """mult = multiplier for finishing-position points (e.g. 2 for a double-points finale); bonuses stay at face value."""
    table = [p * mult for p in cfg["points"]]
    bonus = cfg["bonus"]
    rows = sorted(rows, key=lambda r: r["pos"])
    lead_laps = max((r["laps"] for r in rows), default=0)
    ran = [r for r in rows if r["laps"] > 0]           # 0 laps = no points at all
    timed = [r for r in ran if r["best"]]
    fastest = min(timed, key=lambda r: r["best"]) if timed else None
    pole = next((r for r in ran if r["start"] == 1), None)
    if cfg.get("official_points"):  # iRacing league scoring: take its Champ Pts as is, no bonuses
        for r in rows:
            r["base"] = r["total"] = r.get("official") or 0
            r["bonuses"], r["penalty"], r["penalty_notes"] = [], 0, []
        return rows
    for r in rows:
        r["base"] = table[r["pos"] - 1] if r["laps"] > 0 and r["pos"] <= len(table) else 0
        r["bonuses"] = []
        if r["laps"] > 0:
            if r is pole:
                r["bonuses"].append(("Pole", bonus["pole"]))
            if r is fastest:
                r["bonuses"].append(("Fastest lap", bonus["fastest_lap"]))
            running = str(r["status"]).lower() in ("running", "")
            if running and r["laps"] == lead_laps and r["inc"] == 0:
                r["bonuses"].append(("Clean, lead lap", bonus["clean_lead_lap"]))
        r["penalty"] = 0
        r["penalty_notes"] = []
        r["total"] = r["base"] + sum(p for _, p in r["bonuses"])
    return rows



def drop_rounds(per_round, raced, done, n_drop):
    """Pick the rounds a driver drops: lowest scores first among droppable rounds, missed rounds before raced ones on ties."""
    cand = sorted((per_round.get(rd["round"], 0), rd["round"] in raced, rd["round"]) for rd in done if not rd.get("no_drop"))
    return {c[2] for c in cand[:n_drop]}


# ---------------------------------------------------------------- season
def build(season_dir):
    sd = Path(season_dir)
    cfg = json.loads((sd / "season.json").read_text())
    pens = json.loads((sd / "penalties.json").read_text()) if (sd / "penalties.json").exists() else []
    rounds = []
    for rd in cfg["rounds"]:
        n = rd["round"]
        j, c = sd / "races" / f"round-{n:02d}.json", sd / "races" / f"round-{n:02d}.csv"
        if j.exists():
            rows, meta = load_iracing_json(j)
        elif c.exists():
            rows, meta = load_csv(c)
        else:
            rounds.append({**rd, "results": None})
            continue
        rows = score_race(rows, cfg, rd.get("multiplier", 1))
        for p in pens:
            if p["round"] == n:
                for r in rows:
                    if r["driver"] == p["driver"] or r["cust_id"] == p.get("cust_id"):
                        r["penalty"] += p["points"]
                        r["penalty_notes"].append(p.get("reason", ""))
                        r["total"] += p["points"]
        rounds.append({**rd, "results": rows, "meta": meta})

    # standings
    drivers = {}
    done = [r for r in rounds if r["results"]]
    for rd in done:
        for r in rd["results"]:
            key = r["cust_id"] or r["driver"]
            d = drivers.setdefault(key, {"driver": r["driver"], "per_round": {}, "finishes": [], "raced": set()})
            d["driver"] = r["driver"]  # latest spelling
            d["per_round"][rd["round"]] = r["total"]
            if r["laps"] > 0:
                d["finishes"].append(r["pos"])
                d["raced"].add(rd["round"])
    keep = len(cfg["rounds"]) - cfg["drops"]
    for d in drivers.values():
        scores = [d["per_round"].get(rd["round"], 0) for rd in done]
        # drops only start once more rounds are run than are kept; rounds marked no_drop can't be dropped
        n_drop = max(0, len(done) - keep)
        if cfg.get("drop_mode") == "always":  # iRacing style: always drop the worst N rounds run so far
            n_drop = min(cfg["drops"], max(0, len(done) - 1))
        d["dropped_rounds"] = drop_rounds(d["per_round"], d["raced"], done, n_drop)
        d["gross"] = sum(scores)
        d["points"] = d["gross"] - sum(d["per_round"].get(n, 0) for n in d["dropped_rounds"])
        d["dropped"] = d["gross"] - d["points"]
        d["wins"] = d["finishes"].count(1)
        d["podiums"] = sum(1 for p in d["finishes"] if p <= 3)
        d["starts"] = len(d["finishes"])
        d["counted"] = len(d["raced"] - d["dropped_rounds"])
    tiebreak = lambda d: (-d["points"], *[-d["finishes"].count(p) for p in range(1, 41)])
    table = sorted(drivers.values(), key=tiebreak)
    for i, d in enumerate(table):
        d["rank"] = i + 1
        d["gap"] = table[0]["points"] - d["points"]
    return cfg, rounds, table


# ---------------------------------------------------------------- outputs
def fmt_lap(s):
    if not s:
        return ""
    m, sec = divmod(s, 60)
    return f"{int(m)}:{sec:06.3f}"


def discord_text(cfg, rd, table):
    dbl = " · DOUBLE POINTS" if rd.get("multiplier", 1) == 2 else ""
    lines = [f"**{cfg['series']} · {cfg['name']} · Round {rd['round']}: {rd['track']} {rd['layout']}{dbl}**", "```"]
    lines.append(f"{'Pos':>3}  {'Driver':<22}{'Pts':>4}  Bonus")
    for r in rd["results"]:
        if r["laps"] == 0:
            continue
        b = ", ".join(n for n, _ in r["bonuses"])
        if r["penalty"]:
            b = (b + ", " if b else "") + f"penalty {r['penalty']}"
        lines.append(f"{r['pos']:>3}  {r['driver'][:21]:<22}{r['total']:>4}  {b}")
    lines += ["```", "**Championship**", "```", f"{'':>3}  {'Driver':<22}{'Pts':>4}  {'Gap':>4}  Raced Counted"]
    for d in table[:15]:
        lines.append(f"{d['rank']:>3}  {d['driver'][:21]:<22}{d['points']:>4}  {'-' + str(d['gap']) if d['gap'] else '':>4}  {d['starts']:>5}  {d['counted']:>3}/{len(cfg['rounds']) - cfg['drops']}")
    lines.append("```")
    if replay_url(rd):
        lines.append(f"▶ Watch the replay: <{replay_url(rd)}>")
    return "\n".join(lines)


def page(cfg, rounds, table):
    e = html.escape
    done = [r for r in rounds if r["results"]]
    head = "".join(f'<th title="{e(r["track"])} {e(r["layout"])}">R{r["round"]}{" ×2" if r.get("multiplier", 1) == 2 else ""}</th>' for r in rounds)
    body = []
    for d in table:
        cells = []
        for r in rounds:
            v = d["per_round"].get(r["round"])
            cls = ' class="drop" title="Dropped"' if r["round"] in d["dropped_rounds"] and v is not None else ""
            cells.append(f"<td{cls}>{'' if r['results'] is None else (v if v is not None else '·')}</td>")
        body.append(f'<tr><td class="rk">{d["rank"]}</td><td class="dr">{e(d["driver"])}</td>'
                    f'<td class="pt">{d["points"]}</td><td>{d["gap"] or ""}</td>'
                    f'<td>{d["wins"]}</td><td>{d["podiums"]}</td><td>{d["starts"]}</td><td>{d["counted"]}/{len(cfg["rounds"]) - cfg["drops"]}</td>{"".join(cells)}</tr>')
    races = []
    for r in reversed(done):
        rows = "".join(
            f'<tr><td class="rk">{x["pos"]}</td><td class="dr">{e(x["driver"])}</td><td>{x["start"] or ""}</td>'
            f'<td>{x["laps"]}</td><td>{x["inc"]}x</td><td>{fmt_lap(x["best"])}</td><td>{x["base"]}</td>'
            f'<td>{e(", ".join(f"{n} +{p}" for n, p in x["bonuses"]))}'
            f'{e(" · penalty " + str(x["penalty"]) + " " + "; ".join(x["penalty_notes"])) if x["penalty"] else ""}</td>'
            f'<td class="pt">{x["total"]}</td></tr>' for x in r["results"])
        races.append(f'<section><h3><span class="rd">R{r["round"]}</span> {e(r["track"])} '
                     f'<small>{e(r["layout"])} · {r["date"]}{" · double points" if r.get("multiplier", 1) == 2 else ""}</small>{replay_button(r)}</h3><div class="scroll"><table>'
                     f'<tr><th>Pos</th><th>Driver</th><th>Start</th><th>Laps</th><th>Inc</th><th>Best lap</th>'
                     f'<th>Pts</th><th>Bonus</th><th>Total</th></tr>{rows}</table></div></section>')
    extra = "".join(f" <b>Round {r['round']} ({e(r['track'])} {e(r['layout'])}) pays {'double' if r.get('multiplier') == 2 else str(r.get('multiplier')) + 'x'} finishing points (bonuses stay +1){', and can’t be dropped' if r.get('no_drop') else ''}.</b>"
                    for r in rounds if r.get("multiplier", 1) != 1)
    pts = " · ".join(f"{i+1}st {p}" if i == 0 else f"{p}" for i, p in enumerate(cfg["points"]))
    kept = len(cfg["rounds"]) - cfg["drops"]
    if cfg.get("official_points"):
        rules = (f"Points are iRacing's official league points ({cfg.get('scoring_name', 'Club Racing')}): {pts}, no bonus points. "
                 f"Each driver's worst {cfg['drops']} rounds are dropped, as in iRacing's season standings. "
                 "Raced = races started; Counted = raced rounds still counting after drops; struck-through scores are dropped.")
    else:
        rules = (f"Points: {pts}. Bonus +1 each for pole, fastest race lap, and a clean (0x) finish on the lead lap. "
                 f"No points for 0 laps completed. Best {kept} of {len(cfg['rounds'])} rounds count ({cfg['drops']} drops). "
                 "Raced = races started; Counted = raced rounds still counting after drops; struck-through scores are dropped.")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(cfg['series'])} · {e(cfg['name'])} standings</title>
<link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700;800&family=Inter:wght@400;600&display=swap" rel="stylesheet">
<style>
body{{margin:0;background:#F4F6FA;color:#012169;font-family:Inter,sans-serif}}
header{{background:#012169;color:#fff;padding:24px 20px;border-bottom:6px solid #C8102E}}
header>div{{max-width:1200px;margin:auto;display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap}}
header img{{height:96px;width:auto}}
h1,h2,h3{{font-family:'Barlow Condensed',sans-serif;text-transform:uppercase;margin:0}}
h1{{font-size:44px;font-weight:800;line-height:1}} .kick{{color:#ff8a9b;font:700 16px 'Barlow Condensed';letter-spacing:.18em}}
main{{max-width:1200px;margin:auto;padding:20px}} h2{{font-size:28px;margin:28px 0 10px}} h3{{font-size:22px;margin:24px 0 8px}}
h3 small{{font:400 14px Inter;color:#4B5875;text-transform:none}} .rd{{background:#C8102E;color:#fff;padding:0 8px;border-radius:4px}}
.scroll{{overflow-x:auto}} table{{border-collapse:collapse;background:#fff;width:100%;font-size:14px}}
th{{background:#012169;color:#fff;font:700 14px 'Barlow Condensed';letter-spacing:.06em;padding:6px 8px}}
td{{padding:6px 8px;border-bottom:1px solid #E1E6EF;text-align:center;white-space:nowrap}}
td.dr{{text-align:left;font-weight:600}} td.pt{{font-weight:700;font-size:16px}} td.rk{{color:#C8102E;font-weight:700}}
tr:nth-child(2) td.rk,tr:nth-child(3) td.rk,tr:nth-child(4) td.rk{{font-size:18px}}
td.drop{{color:#9AA3B5;text-decoration:line-through}}
.note{{color:#4B5875;font-size:13px;margin-top:8px}}
.home{{display:inline-block;margin-bottom:12px;padding:6px 14px;border:2px solid #fff;border-radius:6px;color:#fff;text-decoration:none;font:700 16px 'Barlow Condensed';letter-spacing:.12em}} .home:hover{{background:#fff;color:#012169}}
{REPLAY_CSS}
</style></head><body>
<header><div><div><a class="home" href="../">&#8962; HOME</a><div class="kick">RACEWERKS · {e(cfg['series']).upper()} · {e(cfg['car']).upper()}</div><h1>{e(cfg['name'])}</h1></div><a href="../"><img src="../assets/rw-wing-logo.png" alt="RaceWerks home"></a></div></header>
<main>
<h2>Championship standings</h2>
<div class="scroll"><table><tr><th>#</th><th>Driver</th><th>Pts</th><th>Gap</th><th>Wins</th><th>Podiums</th><th title="Races started">Raced</th><th title="Races counting toward points after drops">Counted</th>{head}</tr>
{''.join(body) or '<tr><td colspan="30">No races yet. First race: ' + e(rounds[0]['date']) + '</td></tr>'}</table></div>
<p class="note">{rules}{extra}</p>
{upcoming_html(rounds)}
<h2>Race results</h2>
{''.join(races)}
</main></body></html>"""


def main():
    sd = Path(sys.argv[1])
    if json.loads((sd / "season.json").read_text()).get("format") == "heat":
        sys.path.insert(0, str(Path(__file__).parent))
        import score_heat as fmt  # qualifying + sprint + feature (SimRacerHub Open Wheel scoring)
        cfg, rounds, table = fmt.build(sd)
        out = sd / "out"
        out.mkdir(exist_ok=True)
        (out / "standings.json").write_text(json.dumps({"season": cfg["name"], "standings": table}, indent=1, default=str))
        (out / "index.html").write_text(fmt.page(cfg, rounds, table))
        for r in rounds:
            if r["results"]:
                (out / f"discord-round-{r['round']:02d}.md").write_text(fmt.discord_text(cfg, r, table))
        for d in table:
            print(f"{d['rank']:>3} {d['driver']:<24}{d['points']:>5}  (dropped {d['dropped']})")
        return
    cfg, rounds, table = build(sd)
    out = sd / "out"
    out.mkdir(exist_ok=True)
    (out / "standings.json").write_text(json.dumps(
        {"season": cfg["name"], "standings": table,
         "rounds": [{k: v for k, v in r.items()} for r in rounds]}, indent=1, default=str))
    (out / "index.html").write_text(page(cfg, rounds, table))
    for r in rounds:
        if r["results"]:
            (out / f"discord-round-{r['round']:02d}.md").write_text(discord_text(cfg, r, table))
    for d in table:
        print(f"{d['rank']:>3} {d['driver']:<24}{d['points']:>5}  (dropped {d['dropped']})")


if __name__ == "__main__":
    main()
