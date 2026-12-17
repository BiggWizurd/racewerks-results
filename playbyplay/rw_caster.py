"""RaceWerks live play-by-play.

Reads a live iRacing race (or a simulated one), spots the key moments and
calls them in the YouTube live chat, out loud with a computer voice, in a
Discord channel, or just in this window.

    python rw_caster.py --sim                      # practice race, prints calls
    python rw_caster.py --sim --voice              # practice race, spoken too
    python rw_caster.py --youtube <stream link>    # real race, posts to chat
    python rw_caster.py --youtube <link> --voice   # real race, chat + voice

Run with --help for every option.
"""
import argparse
import json
import os
import queue
import random
import re
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field, replace

HERE = os.path.dirname(os.path.abspath(__file__))
TAG = "🏁"
CASTER = "Merlin"            # the broadcaster's on-air name


# ---------------------------------------------------------------- snapshots

@dataclass
class Car:
    idx: int
    name: str
    number: str
    laps: int = 0            # laps completed
    pct: float = 0.0         # distance around current lap, 0..1
    on_pit: bool = False
    off_track: bool = False
    best: float = -1.0       # best lap, seconds (-1 = none)
    last: float = -1.0
    behind_leader: float = 0.0   # seconds behind the leader (estimate)
    incidents: int = -1          # -1 = iRacing isn't sharing it with us

    @property
    def progress(self):
        return self.laps + self.pct


@dataclass
class Snapshot:
    t: float                         # session time, seconds
    is_race: bool
    state: str                       # 'waiting', 'racing', 'checkered', 'done'
    green: bool = False
    white: bool = False
    caution: bool = False
    total_laps: int = 0              # 0 = timed race
    time_left: float = None          # seconds, None = unknown
    track: str = ""
    cars: list = field(default_factory=list)
    official_finish: list = field(default_factory=list)   # car idx in order
    kind: str = "race"               # 'race', 'qualify' or 'other'
    cam_car: int = -1                # car the broadcast camera is showing
    est_lap: float = 0.0             # iRacing's estimate of a lap, seconds
    grid: list = field(default_factory=list)   # starting order, car idx
    session_len: float = 0.0         # full length of this session, seconds
    track_short: str = ""            # e.g. "Lime Rock"
    race_label: str = "race"         # 'race', 'sprint' or 'feature'
    more_races: bool = False         # another race session follows this one
    grid_from_track: bool = False    # grid isn't qualifying order (e.g. feature)
    pace: bool = False               # cars are on the pace/parade laps
    in_replay: bool = False          # someone is scrubbing the replay
    league: bool = False             # a league session (vs official/test)
    session: int = 0
    replay_num: int = -1             # session the replay is showing
    entries: dict = field(default_factory=dict)   # every registered driver, idx -> name
    car_kind: str = ""               # e.g. "Super Formula Lights" (series)
    season_id: int = 0               # iRacing league season, tells series apart
    event_id: int = 0                # iRacing subsession: one per race event
    warmup: bool = False             # this session is a warmup
    warmup_ahead: bool = False       # a warmup comes later tonight
    cam_group: int = 0               # camera iRacing is using (TV1, Chase...)
    cam_groups: list = field(default_factory=list)   # (number, name)
    replay_t: float = -1.0           # and where in it, seconds


def clean_name(name):
    """iRacing adds numbers to duplicate names (Gomez5); drop them."""
    import re
    return re.sub(r"\d+$", "", name or "").strip() or name


def first(name):
    return name.split()[0] if name else name


NICKNAMES = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "nicknames.txt")
_nick = {"mtime": None, "map": {}}


def nicknames():
    """League nicknames from nicknames.txt: one 'iRacing name = nickname'
    per line. Re-read whenever Ron saves the file."""
    try:
        mt = os.path.getmtime(NICKNAMES)
    except OSError:
        return {}
    if mt != _nick["mtime"]:
        m = {}
        with open(NICKNAMES, encoding="utf-8-sig", errors="ignore") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    full, _, nick = line.partition("=")
                    if full.strip() and nick.strip():
                        m[" ".join(full.split()).lower()] = nick.strip()
        _nick.update(mtime=mt, map=m)
    return _nick["map"]


def race_name(full, everyone):
    """What Merlin calls a driver mid-race: the league nickname, else the
    first name, else the full name if two drivers share that first name."""
    nick = nicknames().get(" ".join(full.split()).lower())
    if nick:
        return nick
    first = full.split()[0] if full.split() else full
    same = sum(1 for n in everyone if n.split()[:1] == [first])
    return first if same <= 1 else full


RACE_NIGHTS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "race_nights.txt")


def race_night(day=None):
    """(series, season, round) for tonight from race_nights.txt, or None."""
    day = day or time.strftime("%Y-%m-%d")
    try:
        with open(RACE_NIGHTS, encoding="utf-8-sig", errors="ignore") as f:
            for line in f:
                if line.lstrip().startswith("#") or "=" not in line:
                    continue
                d, _, rest = line.partition("=")
                parts = [p.strip() for p in rest.split("|")]
                if d.strip() == day and len(parts) == 3 and all(parts):
                    return tuple(parts)
    except OSError:
        pass
    return None


def opener(s, league):
    """Ron's welcome: series, track, round and season when we know them."""
    text = f"Welcome race fans! This is {CASTER} on BiggWizurdTV"
    night = race_night() if league else None
    if night:
        series, season, rnd = night
        return (text + f", and I'd like to welcome everyone to another edition "
                f"of RaceWerks {series}. Tonight we're at {s.track} for round "
                f"{rnd} of {season}.")
    if league:
        return (text + ", and I'd like to welcome everyone to another night of "
                f"RaceWerks racing. Tonight we're at {s.track}.")
    return text + f". Today we're at {s.track}."


# iRacing names a few layouts in ways an announcer wouldn't say.
# name as iRacing gives it (lower case) -> (spoken name, folder name)
TRACK_NAMES = {
    "gesamtstrecke 24h": ("the Nürburgring 24 hour layout", "Nürburgring 24h"),
    "gesamtstrecke vln": ("the Nürburgring Nordschleife and GP circuit",
                          "Nürburgring Combined"),
    "gesamtstrecke short w/out arena": ("the Nürburgring Nordschleife and GP circuit",
                                        "Nürburgring Combined"),
    "nordschleife": ("the Nürburgring Nordschleife", "Nordschleife"),
    "nürburgring nordschleife": ("the Nürburgring Nordschleife", "Nordschleife"),
}


def nice_track(name, short):
    """(spoken track name, short name) with awkward iRacing names fixed."""
    for key in (name, short):
        hit = TRACK_NAMES.get((key or "").strip().lower())
        if hit:
            return hit
    for k, hit in TRACK_NAMES.items():           # e.g. "... Gesamtstrecke 24h"
        if k.startswith("gesamtstrecke") and k in (name or "").lower():
            return hit
    return name, short


def quali_left(s):
    """', with only 2 minutes left in qualifying' (empty if unknown)."""
    if s.session_len and 0 < s.session_len < 86400:
        left = s.session_len - s.t
    elif s.time_left is not None and 0 < s.time_left < 86400:
        left = s.time_left
    else:
        return ""
    if left <= 0:
        return ""
    if left < 60:
        return ", with under a minute left in qualifying"
    m = round(left / 60)
    return (f", with only {m} minute{'s' if m != 1 else ''} left in qualifying"
            if m <= 5 else f", with {m} minutes left in qualifying")


def last_name(name):
    """Short name for lists (top 5, grid): nickname, else first name.
    League sessions give names like 'Ron Bigg Wizurd', where the last word
    is the iRacing league nickname, not a surname."""
    if name in nicknames().values():      # "The Vin" stays "The Vin"
        return name
    nick = nicknames().get(" ".join(name.split()).lower())
    if nick:
        return nick
    parts = name.split()
    return parts[0] if parts else name


def fmt_lap(sec):
    if sec is None or sec <= 0:
        return "-"
    m, s = divmod(sec, 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


# ---------------------------------------------------------------- iRacing

class IracingSource:
    """Reads the live iRacing session on this PC (racing or spectating)."""

    def __init__(self):
        try:
            import irsdk
        except ImportError:
            sys.exit("pyirsdk is not installed. Run install.bat first.")
        self.irsdk = irsdk
        self.ir = irsdk.IRSDK()
        self.connected = False

    def camera(self, car, group):
        """Point iRacing's broadcast camera at a car number ('07'), or hand
        it back to iRacing's own director with FOCUS_EXCITING."""
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            if not hasattr(self, "_msg"):
                self._msg = u.RegisterWindowMessageW("IRSDK_BROADCASTMSG")

            def send(msg, v1, v2):
                u.SendNotifyMessageW(wintypes.HWND(0xFFFF), wintypes.UINT(self._msg),
                                     wintypes.WPARAM((msg & 0xFFFF) | ((v1 & 0xFFFF) << 16)),
                                     wintypes.LPARAM(v2 & 0xFFFF))
            if isinstance(car, int) and car < 0:
                send(0, car, group)              # CamSwitchPos
                send(1, car, group)              # CamSwitchNum
            else:
                send(1, self.ir._pad_car_num(car), group)
        except Exception as e:
            print(f"  (Couldn't move the camera: {e})")

    def snapshot(self):
        ir = self.ir
        if not self.connected:
            if ir.startup() and ir.is_initialized and ir.is_connected:
                self.connected = True
                print("Connected to iRacing.")
            else:
                return None
        if not (ir.is_initialized and ir.is_connected):
            print("Lost iRacing, waiting for it to come back...")
            ir.shutdown()
            self.connected = False
            return None

        ir.freeze_var_buffer_latest()
        try:
            return self._read()
        finally:
            ir.unfreeze_var_buffer_latest()

    def _read(self):
        ir, F, S = self.ir, self.irsdk.Flags, self.irsdk.SessionState
        sessions = (ir["SessionInfo"] or {}).get("Sessions") or []
        num = ir["SessionNum"] or 0
        sess = sessions[num] if num < len(sessions) else {}
        stype = str(sess.get("SessionType", "")).lower()
        sname = str(sess.get("SessionName", "")).lower()

        def racey(sd):
            t = str(sd.get("SessionType", "")).lower()
            n = str(sd.get("SessionName", "")).lower()
            return t == "race" or "heat" in t or any(
                w in n for w in ("heat", "sprint", "feature", "consolation"))
        is_race = racey(sess)
        kind = ("race" if is_race else "qualify" if "qualify" in stype
                else "practice" if "practice" in stype or "warmup" in stype
                else "other")
        label = ("sprint" if ("heat" in sname or "sprint" in sname or "heat" in stype)
                 else "feature" if "feature" in sname else "race")
        earlier_race = any(racey(x) for x in sessions[:num])
        more_races = any(racey(x) for x in sessions[num + 1:])
        warmup = "warmup" in stype or "warm" in sname
        warmup_ahead = any("warm" in str(x.get("SessionType", "")).lower()
                           or "warm" in str(x.get("SessionName", "")).lower()
                           for x in sessions[num + 1:])

        st = ir["SessionState"]
        state = {S.racing: "racing", S.checkered: "checkered",
                 S.cool_down: "done"}.get(st, "waiting")
        flags = ir["SessionFlags"] or 0

        try:                         # e.g. "900.0000 sec", or "unlimited"
            sess_len = float(str(sess.get("SessionTime", "")).split()[0])
        except (ValueError, IndexError):
            sess_len = 0.0
        laps_txt = str(sess.get("SessionLaps", ""))
        total = int(laps_txt) if laps_txt.isdigit() else 0

        drivers = (ir["DriverInfo"] or {}).get("Drivers") or []
        laps = ir["CarIdxLapCompleted"] or []
        pct = ir["CarIdxLapDistPct"] or []
        pit = ir["CarIdxOnPitRoad"] or []
        surf = ir["CarIdxTrackSurface"] or []
        best = ir["CarIdxBestLapTime"] or []
        last = ir["CarIdxLastLapTime"] or []
        f2 = ir["CarIdxF2Time"] or []

        grid = [r.get("CarIdx") for r in sorted(
            ((ir["QualifyResultsInfo"] or {}).get("Results") or []),
            key=lambda r: r.get("Position", 999)) if r.get("CarIdx") is not None]
        if not grid:          # league heat nights: no QualifyResultsInfo, so
            for sd in sessions[:num]:       # take the qualifying session's finish
                if "qualify" in str(sd.get("SessionType", "")).lower():
                    res = sd.get("ResultsPositions") or []
                    grid = [r.get("CarIdx") for r in sorted(
                        res, key=lambda r: r.get("Position", 999))
                        if r.get("CarIdx") is not None]
        inc = {}
        for r in (sess.get("ResultsPositions") or []):   # updated at the line
            if r.get("CarIdx") is not None:
                inc[r["CarIdx"]] = r.get("Incidents", -1)
        cars = []
        for d in drivers:
            i = d.get("CarIdx", -1)
            if i < 0 or d.get("CarIsPaceCar") or d.get("IsSpectator"):
                continue
            if i >= len(laps) or surf[i] == -1:     # not in the world
                continue
            cars.append(Car(
                idx=i, name=clean_name(d.get("UserName", f"Car {i}")),
                number=str(d.get("CarNumber", "")),
                laps=max(laps[i], 0), pct=max(pct[i], 0.0),
                on_pit=bool(pit[i]) or surf[i] in (1, 2),   # pit road, stall or pit entry
                off_track=surf[i] == 0,
                best=best[i], last=last[i], behind_leader=f2[i],
                incidents=max(d.get("CurDriverIncidentCount", -1),
                              inc.get(i, -1))))

        finish = []
        for r in (sess.get("ResultsPositions") or []):
            finish.append(r.get("CarIdx"))

        return Snapshot(
            t=ir["SessionTime"] or 0.0, is_race=is_race, state=state,
            est_lap=float((ir["DriverInfo"] or {}).get("DriverCarEstLapTime") or 0),
            session_len=sess_len, race_label=label, more_races=more_races,
            grid_from_track=earlier_race, warmup=warmup,
            warmup_ahead=warmup_ahead,
            pace=st == S.parade_laps,
            in_replay=((ir["WeekendInfo"] or {}).get("SimMode") == "replay"
                       or (ir["ReplayFrameNumEnd"] or 0) > 60
                       or (ir["ReplaySessionNum"] is not None
                           and ir["ReplaySessionNum"] != num)),
            track_short=nice_track(
                (ir["WeekendInfo"] or {}).get("TrackDisplayName", ""),
                (ir["WeekendInfo"] or {}).get("TrackDisplayShortName", ""))[1],
            league=bool((ir["WeekendInfo"] or {}).get("LeagueID")),
            replay_num=(ir["ReplaySessionNum"] if ir["ReplaySessionNum"]
                        is not None else -1),
            replay_t=(ir["ReplaySessionTime"] if ir["ReplaySessionTime"]
                      is not None else -1.0),
            entries={d.get("CarIdx"): clean_name(d.get("UserName", ""))
                     for d in drivers if d.get("CarIdx", -1) >= 0
                     and not d.get("CarIsPaceCar") and not d.get("IsSpectator")
                     and d.get("UserName")},
            car_kind=", ".join(sorted({d.get("CarScreenName", "") for d in drivers
                                       if d.get("CarScreenName")
                                       and not d.get("CarIsPaceCar")})),
            season_id=int((ir["WeekendInfo"] or {}).get("SeasonID") or 0),
            event_id=int((ir["WeekendInfo"] or {}).get("SubSessionID") or 0),
            cam_group=ir["CamGroupNumber"] or 0,
            cam_groups=[(g.get("GroupNum"), g.get("GroupName", "")) for g in
                        ((ir["CameraInfo"] or {}).get("Groups") or [])],
            grid=grid, kind=kind, session=num, cam_car=ir["CamCarIdx"] if ir["CamCarIdx"]
            is not None else -1,
            green=bool(flags & F.green), white=bool(flags & F.white),
            caution=bool(flags & (F.caution | F.caution_waving)),
            total_laps=total, time_left=ir["SessionTimeRemain"],
            track=nice_track(
                (ir["WeekendInfo"] or {}).get("TrackDisplayName", ""),
                (ir["WeekendInfo"] or {}).get("TrackDisplayShortName", ""))[0],
            cars=cars, official_finish=finish)


# ---------------------------------------------------------------- simulator

SIM_DRIVERS = ["Alex Driver", "Vinny Racer", "Shane Speed", "Frankie Fast",
               "Mike Apex", "Austin Late", "Michelle Brake", "Tom Draft",
               "Chris Curb", "Dave Lift"]


class SimSource:
    """A made-up Caterham race so everything can be tested without iRacing."""

    def camera(self, car, group):
        self.group = group
        if isinstance(car, int) and car < 0:
            self.focus = car
            return
        self.focus = 0
        for c in self.cars:
            if c["car"].number == str(car):
                self.cam = c["car"].idx

    def __init__(self, laps=12, speed=20.0, seed=None, clock=time.time,
                 kind="race"):
        self.clock = clock
        self.kind = kind
        self.rng = random.Random(seed)
        self.total = laps
        self.speed = speed
        self.t = 0.0
        self.real0 = clock()
        self.base = 92.0
        self.cars = []
        for i, n in enumerate(SIM_DRIVERS):
            skill = 1.0 - i * 0.0025 + self.rng.uniform(-0.002, 0.002)
            self.cars.append({"car": Car(idx=i, name=n, number=str(10 + i),
                                         pct=1 - i * 0.004),
                              "skill": skill, "lap_start": 0.0,
                              "pit_lap": None if kind != "race" else
                              self.rng.choice([None, None, None, 5, 7]),
                              "pit_left": 0.0, "off_left": 0.0,
                              "finished": False})
        for n, c in enumerate(self.cars):
            c["car"].laps = -1
            if kind == "qualify":          # spread out round the track
                c["car"].pct = 1 - self.rng.uniform(0.02, 0.6)
                c["skill"] += self.rng.uniform(-0.004, 0.004)
        self.state = "waiting"
        self.finish = []

    def snapshot(self):
        now = self.clock()
        dt = (now - self.real0) * self.speed - self.t
        wait = 200 if self.kind == "race" else 5      # time to read the grid
        if self.state == "waiting" and self.t + dt > wait:
            self.state = "racing"
        while dt > 0:
            step = min(dt, 0.5)
            self.t += step
            dt -= step
            if self.state in ("racing", "checkered"):
                self._step(step)
        leader = max(self.cars, key=lambda c: c["car"].progress)["car"]
        for c in self.cars:
            gap = (leader.progress - c["car"].progress) * self.base
            c["car"].behind_leader = max(gap, 0.0)
        if self.kind == "qualify":
            return Snapshot(t=self.t, is_race=False, kind="qualify",
                            state=self.state, green=self.state == "racing",
                            track="Lime Rock Park", session=1,
                            cam_car=getattr(self, "cam", -1),
                            cam_group=getattr(self, "group", 10),
                            cam_groups=[(10, "TV1"), (11, "Scenic"), (12, "Chase")],
                            cars=[c["car"] for c in self.cars])
        if (getattr(self, "focus", -1) == -1
                and self.t - getattr(self, "cam_t", -1e9) > 25):  # "most exciting" cam
            self.cam_t = self.t
            order = sorted(self.cars, key=lambda c: -c["car"].progress)
            gaps = [(order[i]["car"].behind_leader - order[i - 1]["car"].behind_leader,
                     order[i]["car"].idx) for i in range(3, len(order))]
            self.cam = min(gaps)[1] if gaps else 0
        return Snapshot(
            t=self.t, is_race=True, state=self.state, session=2,
            grid=[c["car"].idx for c in sorted(self.cars,
                                               key=lambda c: -c["car"].pct)],
            cam_car=getattr(self, "cam", -1),
            green=self.state == "racing",
            white=self.state == "racing" and leader.laps == self.total - 1,
            total_laps=self.total, track="Lime Rock Park",
            cars=[c["car"] for c in self.cars],
            official_finish=list(self.finish) if self.state == "done" else [])

    def _step(self, dt):
        for c in self.cars:
            car = c["car"]
            if c["finished"]:
                continue
            if c["pit_left"] > 0:
                c["pit_left"] -= dt
                if c["pit_left"] <= 0:
                    car.on_pit = False
                continue
            if c["off_left"] > 0:
                c["off_left"] -= dt
                if c["off_left"] <= 0:
                    car.off_track = False
                continue
            pace = self.base / c["skill"] * c.setdefault("form", 1.0)
            car.pct += dt / pace
            if self.rng.random() < 0.00015 * dt:
                car.off_track = True
                c["off_left"] = self.rng.uniform(3, 9)
            elif self.kind == "race" and car.laps >= 1 and \
                    self.rng.random() < 0.00005 * dt:
                c["off_left"] = self.rng.uniform(6, 14)        # spun
                car.incidents = max(car.incidents, 0) + 2
                for o in self.cars:                             # car behind hits?
                    d = car.pct - o["car"].pct
                    if o is not c and 0 < d < 0.01 and self.rng.random() < 0.6:
                        o["off_left"] = self.rng.uniform(4, 10)
                        o["car"].incidents = max(o["car"].incidents, 0) + 4
                        car.incidents += 2
            if car.pct >= 1.0:
                car.pct -= 1.0
                car.laps += 1
                if car.laps >= 1:
                    lap = self.t - c["lap_start"]
                    car.last = lap
                    if car.best < 0 or lap < car.best:
                        car.best = lap
                c["lap_start"] = self.t
                c["form"] = self.rng.uniform(0.99, 1.01)
                if self.kind == "qualify":
                    c["form"] = self.rng.uniform(0.985, 1.012)
                    if car.laps >= self.total:
                        c["finished"] = True
                    continue
                if car.laps == c["pit_lap"]:
                    car.on_pit = True
                    c["pit_left"] = 25
                if self.state == "checkered" or car.laps >= self.total:
                    if self.state == "racing":
                        self.state = "checkered"
                    c["finished"] = True
                    car.pct = 0.0
                    self.finish.append(car.idx)
        if self.state != "waiting" and all(c["finished"] for c in self.cars):
            self.state = "done"


# ---------------------------------------------------------------- the caller

@dataclass
class Call:
    text: str
    priority: int       # 3 must post, 2 important, 1 colour
    kind: str
    spoken: str = ""    # how the voice says it, if different from the chat text

    def say_text(self):
        if self.spoken:
            return re.sub(r"\bGiovo\b", "Guy-vo", self.spoken)
        return speech_text(self.text)


def say_seconds(m):
    """'0.4s' -> '0.4 seconds', and now and then 'four tenths' the way a
    commentator would say it."""
    num = m.group(1)
    v = float(num)
    if 0 < v < 1 and random.random() < 0.5:
        tenths = round(v * 10)
        if tenths >= 1:
            return f"{tenths} tenth" + ("" if tenths == 1 else "s")
        hundredths = max(1, round(v * 100))
        return f"{hundredths} hundredth" + ("" if hundredths == 1 else "s")
    if "." in num and len(num.split(".")[-1]) == 3:
        num = f"{v:.2f}".rstrip("0").rstrip(".")   # 0.546 -> 0.55
    return num + (" second" if num == "1" else " seconds")


def speech_text(text):
    """Chat shorthand to words an announcer would say."""
    import re
    text = text.replace(TAG, "").replace("BiggWizurdTV", "Big Wizard TV")
    text = text.replace("BiggWizurd", "Big Wizard")
    text = re.sub(r"\bGiovo\b", "Guy-vo", text)        # Ron: GUY-vough
    text = re.sub(r"(\d+):(\d\d)\.(\d)\d*", r"\1 \2 point \3", text)   # 1:30.115
    text = re.sub(r"(\d+(?:\.\d+)?)s\b", say_seconds, text)
    text = re.sub(r"\bP(\d+)\b", r"P \1", text)
    # "lead" in racing rhymes with "need"; voices often say the metal
    text = re.sub(r"\b([Ll])ead(s?)\b", r"\1eed\2", text)
    return text


class PracticeCaller:
    """Light-touch practice: session start, new fastest laps now and then,
    and the top three every few minutes. Voice mostly, little chat."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.started = False
        self.best = {}
        self.names = {}
        self.top_t = None
        self.fast_called = -1e9
        self.recap_t = None

    def update(self, s):
        calls = []
        if not s or s.kind != "practice":
            return calls
        for c in s.cars:
            self.names[c.idx] = c.name
        if not self.started and s.cars:
            self.started = True
            self.recap_t = s.t
            calls.append(Call(f"Practice is underway at {s.track}. Let's see "
                              "who's got the pace tonight.", 2, "practice"))
        for c in s.cars:
            if c.best > 0 and c.best < self.best.get(c.idx, 1e9) - 0.0005:
                self.best[c.idx] = c.best
        if not self.best:
            return calls
        top = sorted(self.best, key=lambda i: self.best[i])
        if top[0] != self.top_t and s.t - self.fast_called > 90:
            self.top_t = top[0]
            self.fast_called = s.t
            calls.append(Call(self.names.get(top[0], "") + " goes quickest in "
                              f"practice, {fmt_lap(self.best[top[0]])}.",
                              1, "practice"))
        if s.t - self.recap_t > 300 and len(top) >= 3:
            self.recap_t = s.t
            t3 = [last_name(self.names.get(i, "")) for i in top[:3]]
            calls.append(Call(f"Top three in practice right now: {t3[0]}, "
                              f"{t3[1]} and {t3[2]}.", 0, "practice"))
        return calls


class QualiCaller:
    """Calls qualifying: the first benchmark, new provisional poles, big jumps
    up the order, and the final top five."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.started = False
        self.best = {}            # idx -> best lap
        self.names = {}
        self.track = ""
        self.done = False
        self.time_up = False
        self.first_lap_t = 1e9
        self.jump_called = -1e9
        self.pole_wait = None     # (call, time): held so a quick string of
                                  # new poles becomes one call
        self.last_quali_call = -1e9   # any qualifying call, spoken
        self.cam_called = set()       # (car, lap) already talked about
        self.cam_since = (-1, 0.0)    # (car on camera, since when)
        self.cam_last = -1e9

    POLE_HOLD = 8             # seconds to wait for someone else to beat it
    CAM_EVERY = 45            # on-camera driver calls: at most one per this
    CAM_QUIET = 20            # ...and only when nothing else was said lately
    CAM_WATCH = 5             # camera must stay on the car this long

    def _on_camera(self, s):
        """A word about the driver the camera is showing, on a quiet track."""
        car = s.cam_car
        if car != self.cam_since[0]:
            self.cam_since = (car, s.t)
        if (car < 0 or s.state != "racing"
                or s.t - self.cam_since[1] < self.CAM_WATCH
                or s.t - self.cam_last < self.CAM_EVERY
                or s.t - self.last_quali_call < self.CAM_QUIET
                or self.pole_wait):
            return []
        c = next((x for x in s.cars if x.idx == car), None)
        if (not c or c.on_pit or c.off_track or not 0.03 < c.pct < 0.6
                or (s.total_laps > 0 and c.laps >= s.total_laps)
                or (c.idx, c.laps) in self.cam_called):
            return []
        order = self.order()
        if c.best <= 0 or c.idx not in self.best:
            if c.laps == 0:
                return []              # still on the out lap
            text = f"{c.name} is on a first flying lap now{quali_left(s)}."
        else:
            pos = order.index(c.idx) + 1
            lap = fmt_lap(self.best[c.idx])
            if pos == 1:
                text = random.choice([
                    f"{c.name} is out again, trying to go even quicker than "
                    f"the pole time of {lap}.",
                    f"Pole sitter {c.name} is on another lap, the time to beat "
                    f"is {lap}."])
            else:
                gap = self.best[c.idx] - self.best[order[0]]
                text = random.choice([
                    f"{c.name} is on a flying lap. The best so far is {lap}, "
                    f"good for P{pos}.",
                    f"{c.name} is pushing on this lap, currently P{pos}, "
                    f"{gap:.3f}s off pole."])
        self.cam_called.add((c.idx, c.laps))
        self.cam_last = s.t
        return [Call(text, 0, "quali_cam")]


    def order(self):
        return sorted(self.best, key=lambda i: self.best[i])

    def update(self, s):
        calls = []
        if not s or s.kind != "qualify":
            return calls
        self.track = s.track
        for c in s.cars:
            self.names[c.idx] = c.name
        if not self.started and s.state == "racing":
            self.started = True
            calls.append(Call(f"Qualifying is underway at {s.track}! "
                              "Who grabs pole?", 2, "quali"))
        if s.state in ("racing", "checkered"):
            for c in s.cars:
                if c.best <= 0 or c.best >= self.best.get(c.idx, 1e9) - 0.0005:
                    continue
                before = self.order()
                old_pos = before.index(c.idx) + 1 if c.idx in before else None
                pole_before = self.best[before[0]] if before else None
                self.best[c.idx] = c.best
                pos = self.order().index(c.idx) + 1
                lap = fmt_lap(c.best)
                if not before:
                    self.first_lap_t = s.t
                    calls.append(Call(f"{c.name} sets the early benchmark, "
                                      f"{lap}.", 2, "quali"))
                elif pos == 1 and (before[0] == c.idx
                                   or c.best < pole_before - 0.0005):
                    gain = pole_before - c.best
                    if before[0] == c.idx:
                        msg = f"{c.name} goes even quicker! {lap}, still on pole."
                    else:
                        msg = (f"{c.name} takes provisional pole "
                               f"with {lap}, {gain:.3f}s up on "
                               f"{self.names.get(before[0], 'the field')}!")
                    msg = msg[:-1] + quali_left(s) + msg[-1]
                    self.pole_wait = (Call(msg, 3, "pole"), s.t)
                elif (pos <= 5 and (old_pos is None or old_pos - pos >= 2)
                      and s.t - self.first_lap_t > 60
                      and s.t - self.jump_called > 30):
                    self.jump_called = s.t
                    calls.append(Call(f"{c.name} jumps up to P{pos} with "
                                      f"{lap}.", 2, "quali"))
        if self.pole_wait and s.t - self.pole_wait[1] >= self.POLE_HOLD:
            calls.append(self.pole_wait[0])
            self.pole_wait = None
        if s.state == "checkered" and not self.time_up:
            self.time_up = True
            calls.append(Call("Time's up in qualifying! Anyone still on a lap "
                              "can improve.", 2, "quali"))
        if s.state == "done":
            calls += self.wrap_up()
        if calls:
            self.last_quali_call = s.t
        else:
            calls = self._on_camera(s)
        return calls

    def wrap_up(self):
        self.pole_wait = None            # the final pole call covers it
        if self.done or not self.best:
            return []
        self.done = True
        order = self.order()
        pole = self.names.get(order[0], "")
        top = ", ".join(f"{i + 1}. {last_name(self.names.get(x, ''))}"
                        for i, x in enumerate(order[:5]))
        rest = [last_name(self.names.get(x, "")) for x in order[1:5]]
        said = (f"{pole} takes pole position with "
                f"{speech_text(fmt_lap(self.best[order[0]]))}.")
        if rest:
            said += " Behind them, " + ", ".join(rest[:-1]) + (
                f", and {rest[-1]}." if len(rest) > 1 else f"{rest[0]}.")
        return [Call(f"{pole} takes pole with {fmt_lap(self.best[order[0]])}! "
                     f"Top 5: {top}", 3, "pole", said)]


class Caller:
    """Turns a stream of snapshots into race calls."""

    BATTLE_GAP = 0.8          # seconds, for "battle for P2"
    HOLD = 3.0                # a pass must stick this long before it's called

    def __init__(self, tag=TAG, recap_every_laps=5):
        self.tag = tag
        self.recap_every = recap_every_laps
        self.reset()

    def reset(self):
        self.started = False
        self.order = []           # confirmed running order (car idx)
        self.pending = None       # (order, since)
        self.cars = {}
        self.best_lap = None      # (time, idx)
        self.leader_laps = 0
        self.last_recap_lap = 0
        self.white_called = False
        self.winner_called = False
        self.checkered_t = None
        self.finish_called = False
        self.caution = False
        self.pitting = set()
        self.off = {}
        self.battle_seen = {}
        self.fastlap_called = -1e9
        self.pair_called = {}
        self.reached = {}
        self.green_t = None
        self.grid_called = False
        self.known_names = getattr(self, "known_names", {})
        self.last_talk = 0.0
        self.now = 0.0
        self.last_pit = {}
        self.track_hist = {}
        self.pos_hist = {}
        self.slow = {}
        self.contact_called = set()
        self.inc = {}
        self.spun_at = {}
        self.cam_fight = None
        self.cam_fight_t = 0.0
        self.screen_called = {}
        self.battle_pairs = set()
        self.off_t = {}
        self.off_since = {}
        self.racing = False
        self.last_words = {}
        self.aftermath = []
        self.benefit_called = {}
        self.incident_log = []
        self.last_incident_call = -1e9
        self.chaos_called = -1e9
        self.contact_4x = []
        self.pace_map = getattr(self, "pace_map", {})   # track spot -> usual pace
        self.drop_called = {}
        self.last_lead_gap = None
        self.fill_turn = 0

    def _underway(self, s):
        """Past the opening scramble: a lap done, or 90 s in on a long lap."""
        return self.leader_laps >= 1 or (
            self.green_t is not None and s.t - self.green_t > 90)

    def resync(self, s):
        """After a replay: take the live order as it is now, so nothing that
        happened while we weren't watching gets called late."""
        live = sorted(s.cars, key=lambda c: -c.progress)
        self.order = [c.idx for c in live]
        self.pending = None
        self.track_hist, self.pos_hist, self.slow = {}, {}, {}
        self.reached = {c.idx: (c.laps, s.t) for c in s.cars}
        self.inc = {c.idx: c.incidents for c in s.cars if c.incidents >= 0}
        self.off = {c.idx: c.off_track for c in s.cars}
        self.last_talk = s.t

    def pick(self, kind, options):
        """A random wording that isn't the one used last time for this kind."""
        last = self.last_words.get(kind)
        choices = [o for o in options if o.split()[0] != last] or options
        text = random.choice(choices)
        self.last_words[kind] = text.split()[0]
        return text

    INCIDENT_KINDS = ("off", "spin", "drop", "midfield")

    def _declutter(self, calls, s):
        """Keep the commentary readable when lots is going wrong at once."""
        kept = []
        for c in calls:
            if c.kind not in self.INCIDENT_KINDS or c.priority >= 3:
                kept.append(c)
                continue
            if c.priority < 0:
                continue                         # incidents outside the top 15
            self.incident_log.append(s.t)
            spacing = 25 if s.t - self.chaos_called < 90 else 12   # busier = pickier
            if s.t - self.last_incident_call >= spacing:
                self.last_incident_call = s.t
                kept.append(c)
        self.incident_log = [t for t in self.incident_log if s.t - t < 30]
        if (len(self.incident_log) >= 5
                and s.t - self.chaos_called > 90):
            self.chaos_called = s.t
            kept.append(Call(self.pick("chaos", [
                "Cars going off all over the place, it's getting messy out there!",
                "It's chaos out there, drivers are struggling for grip everywhere!",
                "Lots of drivers finding the limit, and the runoff, right now.",
            ]), 1, "chaos"))
        return kept

    def name(self, idx):
        c = self.cars.get(idx)
        if c:
            return c.name
        return self.known_names.get(idx, f"Car {idx}")

    def _estimate_gaps(self, s):
        """Gaps from how far apart cars are on track times a typical lap.
        iRacing's own gap numbers are often 0 for spectators."""
        bests = sorted(c.best for c in s.cars if c.best > 0)
        ref = bests[len(bests) // 2] if bests else (s.est_lap or 100.0)
        if not s.cars:
            return
        lead = max(c.progress for c in s.cars)
        for c in s.cars:
            c.behind_leader = max(lead - c.progress, 0.0) * ref

    def update(self, s):
        calls = []
        if not s or not s.is_race:
            return calls
        for i, n in s.entries.items():
            self.known_names.setdefault(i, n)
        for c in s.cars:
            self.known_names[c.idx] = c.name
        if self.started and s.state == "racing":     # first names / nicknames
            names = set(self.known_names.values()) | {c.name for c in s.cars}
            s = replace(s, cars=[replace(c, name=race_name(c.name, names))
                                 for c in s.cars])
        self.cars = {c.idx: c for c in s.cars}
        self._estimate_gaps(s)
        for c in s.cars:                 # when each car completed each lap
            if self.reached.get(c.idx, (None,))[0] != c.laps:
                self.reached[c.idx] = (c.laps, s.t)
        if s.state == "racing":
            live = sorted(s.cars, key=lambda c: -c.progress)
        else:   # after the flag: most laps first, then who got there first
            live = sorted(s.cars, key=lambda c: (-c.laps,
                                                 self.reached[c.idx][1]))
        order = [c.idx for c in live]

        if not self.started:
            if s.state == "waiting" and not self.grid_called:
                calls += self._grid(s)
            if s.state == "racing" and s.green:
                self.started = True
                self.green_t = s.t
                self.order = order
                pole = self.name(order[0]) if order else "the pole sitter"
                if s.total_laps:
                    laps = f"{s.total_laps} laps"
                elif s.time_left and s.time_left > 60:
                    laps = f"{round(s.time_left / 60)} minutes on the clock"
                else:
                    laps = "a timed race"
                what = "" if s.race_label == "race" else f" for the {s.race_label}"
                calls.append(Call(f"GREEN FLAG{what} at {s.track}! {len(order)} cars, "
                                  f"{laps}. {pole} leads them into turn one!",
                                  3, "green"))
            if (s.state == "racing" and not s.pace and live
                    and live[0].progress > 0.1):
                # Merlin was started (or restarted) mid-race: pick up quietly
                self.started = True
                self.green_t = s.t
                self.order = order
                self.leader_laps = live[0].laps
                self.resync(s)
            return calls

        if s.state == "racing":
            calls += self._positions(order, s)
            if self._underway(s):
                calls += self._battles(live, s)
                calls += self._lead_watch(live, s)
        if s.state in ("racing", "checkered"):
            calls += self._laps(live, s)
            self.now = s.t
            self.racing = s.state == "racing"     # nothing after the checkered
            calls += self._pits_and_offs(live)
            if s.state == "racing":
                calls += self._incidents(live, s)
            calls += self._caution(s)
        calls += self._finish(live, s)
        calls = self._declutter(calls, s)
        if not calls and s.state == "racing" and self._underway(s):
            calls += self._on_screen(live, s)
        if calls:
            self.last_talk = s.t
        elif s.state == "racing" and s.t - self.last_talk > self.FILL_AFTER:
            self.last_talk = s.t
            calls += self._filler(live, s)
        return calls

    def _grid(self, s):
        """Read the starting order while the cars line up."""
        if s.grid_from_track:            # feature: read the grid as the cars line up
            if not s.pace:
                return []
            grid = [c.idx for c in sorted(s.cars, key=lambda c: -c.progress)
                    if not c.on_pit]
        else:      # everyone where they qualified, gridded yet or not
            grid = [i for i in s.grid if i in self.cars or i in s.entries]
            grid += sorted((i for i in s.entries if i not in grid),
                           key=lambda i: s.entries[i])   # didn't qualify
        if len(grid) < 2:
            return []
        self.grid_called = True
        names = [self.name(i) for i in grid]
        calls = [Call("Starting grid: " + ", ".join(
            f"{n + 1}. {last_name(x)}" for n, x in enumerate(names[:10])),
            2, "grid",
            f"Let's run through the starting order. On pole, {names[0]}. "
            f"Alongside, {names[1]}.")]
        rows = ["two", "three", "four", "five"]
        n = 2
        for word in rows:
            pair = names[n:n + 2]
            if not pair:
                break
            calls.append(Call(f"Row {word}: " + " and ".join(pair) + ".",
                              0, "grid"))
            n += 2
        rest = names[n:]
        while rest:
            lead = "Then" if len(rest) > 8 else "And rounding out the field"
            chunk, rest = rest[:8], rest[8:]
            calls.append(Call(f"{lead}, " + ", ".join(chunk) + ".", 0, "grid"))
        return calls

    FILL_AFTER = 40            # seconds of silence before the voice fills in

    def _on_screen(self, live, s):
        """Talk about what viewers are watching: the car on camera and
        whoever it's fighting with."""
        idxs = [c.idx for c in live]
        if s.cam_car not in idxs:
            return []
        pos = idxs.index(s.cam_car)
        cam = live[pos]
        if cam.on_pit:
            return []
        rival, ahead = None, None
        if pos > 0 and not live[pos - 1].on_pit:
            g = cam.behind_leader - live[pos - 1].behind_leader
            if 0.05 < g < 0.6:
                rival, ahead, gap = live[pos - 1], True, g
        if rival is None and pos + 1 < len(live) and not live[pos + 1].on_pit:
            g = live[pos + 1].behind_leader - cam.behind_leader
            if 0.05 < g < 0.6:
                rival, ahead, gap = live[pos + 1], False, g
        if rival is None:
            self.cam_fight = None
            return []
        key = frozenset((cam.idx, rival.idx))
        if self.cam_fight != key:
            self.cam_fight, self.cam_fight_t = key, s.t
            return []
        if (s.t - self.cam_fight_t < 4          # camera has to settle first
                or s.t - self.screen_called.get(key, -1e9) < 60
                or s.t - self.screen_called.get("any", -1e9) < 20):
            return []
        front, back = (rival, cam) if ahead else (cam, rival)
        p = pos if ahead else pos + 1          # position being fought for
        if p <= 3 and key in self.battle_pairs:
            return []                          # the podium battle call has it
        self.screen_called[key] = self.screen_called["any"] = s.t
        return [Call(random.choice([
            f"Great scrap on your screen for P{p}! {back.name} is all over "
            f"{front.name}, {gap:.1f}s apart.",
            f"Look at this fight for P{p}: {front.name} defending hard from "
            f"{back.name}, just {gap:.1f}s between them!",
            f"{back.name} is trying everything to get by {front.name} for "
            f"P{p}, just {gap:.1f}s apart!",
        ]), 1, "screen")]

    def _filler(self, live, s):
        """Something worth saying when nothing big is happening (voice only)."""
        racing = [c for c in live if not c.on_pit]
        if len(racing) < 2:
            return []
        lead, second = racing[0], racing[1]
        gap = second.behind_leader - lead.behind_leader
        ideas = []
        trend = ""
        if self.last_lead_gap is not None:
            if gap > self.last_lead_gap + 0.3:
                trend = " and pulling away"
            elif gap < self.last_lead_gap - 0.3:
                trend = f", but {first(second.name)} is closing in"
        self.last_lead_gap = gap
        ideas.append(f"{lead.name} leads {second.name} by {gap:.1f} "
                     f"seconds{trend}.")
        pairs = [(racing[i + 1].behind_leader - racing[i].behind_leader, i)
                 for i in range(1, min(len(racing) - 1, 12))]
        pairs = [p for p in pairs if 0.05 < p[0] < 1.0]
        if pairs:
            g, i = min(pairs)
            ideas.append(f"Closest fight on track right now is for P{i + 1}: "
                         f"{racing[i + 1].name} is {g:.1f} seconds behind "
                         f"{racing[i].name}.")
        if len(racing) > 2 and racing[2].behind_leader - second.behind_leader >= 0.1:
            third = racing[2]
            ideas.append(f"{third.name} holds the last podium spot, "
                         f"{third.behind_leader - second.behind_leader:.1f} "
                         f"seconds behind {first(second.name)}.")
        if s.total_laps:
            left = s.total_laps - self.leader_laps
            if left > 1:
                ideas.append(f"{left} laps to go here at {s.track}.")
        elif s.time_left and s.time_left > 60:
            ideas.append(f"About {int(s.time_left // 60)} minutes left in "
                         f"this one.")
        if self.best_lap:
            ideas.append(f"Fastest lap so far belongs to "
                         f"{self.name(self.best_lap[1])}, "
                         f"{fmt_lap(self.best_lap[0])}.")
        top = [last_name(c.name) for c in live[:5]]
        if len(top) >= 3:
            ideas.append(f"Top five right now: " + ", ".join(top[:-1])
                         + f", and {top[-1]}.")
        say = ideas[self.fill_turn % len(ideas)]
        self.fill_turn += 1
        return [Call(say, 0, "filler")]

    # -- passes and lead changes
    def _positions(self, order, s):
        if order == self.order:
            self.pending = None
            return []
        if not self.pending or self.pending[0] != order:
            self.pending = (order, s.t)
            return []
        if s.t - self.pending[1] < self.HOLD:
            return []
        old, self.order, self.pending = self.order, order, None
        calls = []
        lap = self.leader_laps + 1
        for pos in range(min(3, len(order))):
            now, before = order[pos], old[pos] if pos < len(old) else None
            if before is None or now == before:
                continue
            if self.cars[now].on_pit or now in self.pitting:
                continue
            if before in self.cars and self.cars[before].on_pit:
                continue
            a, b = self.name(now), self.name(before)
            pair = frozenset((now, before))
            if s.t - self.pair_called.get(pair, -1e9) < 45:
                continue                       # side by side, swapping back and forth
            self.pair_called[pair] = s.t
            if pos == 0:
                calls.append(Call(random.choice([
                    f"Lap {lap}: NEW LEADER! {a} gets by {b} for the lead!",
                    f"Lap {lap}: {a} takes P1 from {b}! Lead change!",
                    f"Lap {lap}: There it is! {a} into the lead, {b} drops to P2!",
                ]), 3, "lead"))
            else:
                calls.append(Call(random.choice([
                    f"Lap {lap}: {a} passes {b} for P{pos + 1}!",
                    f"Lap {lap}: {a} moves into P{pos + 1}, {b} loses a spot.",
                ]), 2, "pass"))
            break
        if not calls:                  # midfield moves: voice only
            for pos in range(3, len(order)):
                now, before = order[pos], old[pos] if pos < len(old) else None
                if before is None or now == before or now not in old:
                    continue
                if pos >= 10 and s.cam_car not in (now, before):
                    continue
                if old.index(now) <= pos or before not in order[pos + 1:]:
                    continue
                if self.cars[now].on_pit or self.cars[before].on_pit:
                    continue
                pair = frozenset((now, before))
                if s.t - self.pair_called.get(pair, -1e9) < 45:
                    continue
                self.pair_called[pair] = s.t
                calls.append(Call(random.choice([
                    f"Further back, {self.name(now)} gets by {self.name(before)} "
                    f"for P{pos + 1}.",
                    f"{self.name(now)} moves up to P{pos + 1}, and "
                    f"{self.name(before)} drops to P{pos + 2}.",
                ]), 0, "midfield"))
                break
        return calls

    PACK = {5: 3.0, 4: 2.5, 3: 1.6}   # top N covered by this many seconds

    def _pack(self, live, s):
        """Top 4 or 5 all nose to tail: one call instead of a battle call
        for every position."""
        if s.t - getattr(self, "pack_called", -1e9) < 180:
            return []
        for n in (5, 4):
            top = live[:n]
            if len(top) < n or any(c.on_pit for c in top):
                continue
            spread = top[-1].behind_leader - top[0].behind_leader
            gaps = [b.behind_leader - a.behind_leader for a, b in zip(top, top[1:])]
            if 0.3 < spread <= self.PACK[n] and max(gaps) < 1.2:
                self.pack_called = s.t
                for pos in range(n - 1):              # no per-spot battles now
                    self.battle_seen[pos] = s.t
                lead = top[0].name
                return [Call(random.choice([
                    f"{lead} out front, and the top {n} are covered by just "
                    f"{spread:.1f} seconds!",
                    f"What a train at the front! {lead} leads, with the top {n} "
                    f"separated by only {spread:.1f} seconds.",
                    f"Still nose to tail up front: {lead} leads a pack of {n} "
                    f"all within {spread:.1f} seconds." if self.leader_laps > 3
                    else f"The top {n} are bunched up behind {lead}, just "
                    f"{spread:.1f} seconds from first to {['', '', '', 'third', 'fourth', 'fifth'][n]}.",
                ]), 1, "battle")]
        return []

    LEAD_EVERY = 60          # seconds between "meanwhile up front" updates

    def _lead_watch(self, live, s):
        """Keep viewers posted on a close fight for the lead, even while the
        camera (and Merlin) are busy with the midfield."""
        if len(live) < 2 or live[0].on_pit or live[1].on_pit:
            return []
        a, b = live[0], live[1]
        gap = b.behind_leader - a.behind_leader
        last = getattr(self, "lead_watch", None)       # (time, gap, pair)
        pair = (a.idx, b.idx)
        if not 0.05 < gap < 1.2:
            return []
        if s.t - self.battle_seen.get(0, -1e9) < 45:   # just talked about it
            self.lead_watch = (s.t, gap, pair)
            return []
        if last and s.t - last[0] < self.LEAD_EVERY:
            return []
        self.lead_watch = (s.t, gap, pair)
        if s.cam_car in pair:
            return []                                  # it's on screen already
        trend = ""
        if last and last[2] == pair and abs(last[1] - gap) >= 0.15:
            trend = (" and closing" if gap < last[1] else
                     f", though {a.name} has eased out a little")
        return [Call(random.choice([
            f"Meanwhile up front, {b.name} is still all over {a.name} for the "
            f"lead, {gap:.1f}s back{trend}.",
            f"Don't forget the fight for the lead: {a.name} with {b.name} "
            f"right there, {gap:.1f}s{trend}.",
            f"At the front, {a.name} still has {b.name} for company, "
            f"gap {gap:.1f}s{trend}.",
        ]), 1, "battle")]

    def _battles(self, live, s):
        calls = self._pack(live, s)
        if calls:
            return calls
        for pos in range(min(3, len(live) - 1)):
            a, b = live[pos], live[pos + 1]
            if a.on_pit or b.on_pit:
                continue
            gap = b.behind_leader - a.behind_leader
            key = (pos, a.idx, b.idx)
            recent = s.t - self.battle_seen.get(pos, -1e9) < 180
            if 0.05 < gap < self.BATTLE_GAP:
                self.battle_pairs.add(frozenset((a.idx, b.idx)))
            if 0.05 < gap < self.BATTLE_GAP and key not in self.battle_seen \
                    and not recent:
                self.battle_seen[key] = True
                self.battle_seen[pos] = s.t
                what = "the LEAD" if pos == 0 else f"P{pos + 1}"
                calls.append(Call(random.choice([
                    f"Battle for {what}! {b.name} is right on {a.name}'s "
                    f"bumper, {gap:.1f}s back.",
                    f"{b.name} is reeling in {a.name} in the fight for {what}, "
                    f"gap just {gap:.1f}s!",
                ]), 1, "battle"))
        return calls

    def _laps(self, live, s):
        calls = []
        if not live:
            return calls
        leader = live[0]
        if leader.laps > self.leader_laps:
            self.leader_laps = leader.laps
            for c in live if s.state == "racing" else []:   # fastest lap
                if c.best > 0 and (self.best_lap is None
                                   or c.best < self.best_lap[0] - 0.001):
                    had = self.best_lap
                    self.best_lap = (c.best, c.idx)
                    if (had and self.leader_laps >= 3
                            and had[0] - c.best >= 0.05
                            and s.t - self.fastlap_called > 240):
                        self.fastlap_called = s.t
                        calls.append(Call(random.choice([
                            f"New fastest lap! {c.name} goes {fmt_lap(c.best)}.",
                            f"{c.name} sets a new fastest lap of the race, "
                            f"{fmt_lap(c.best)}.",
                            f"Fastest lap of the race now belongs to {c.name}, "
                            f"{fmt_lap(c.best)}!",
                        ]), 1, "fastlap"))
            lap = self.leader_laps
            if (self.recap_every and lap - self.last_recap_lap >= self.recap_every
                    and (not s.total_laps or lap < s.total_laps - 1)):
                self.last_recap_lap = lap
                top = ", ".join(f"{i + 1}. {last_name(c.name)}"
                                for i, c in enumerate(live[:5]))
                of = f"/{s.total_laps}" if s.total_laps else ""
                names = [last_name(c.name) for c in live[:5]]
                said = (f"After {lap} laps, it's {names[0]} out front, then "
                        + ", ".join(names[1:-1]) + f", and {names[-1]}."
                        if len(names) > 2 else f"After {lap} laps, "
                        + " leads ".join(names) + ".")
                calls.append(Call(f"Lap {lap}{of} running order: {top}", 2,
                                  "recap", said))
        last_lap = (s.white                                     # iRacing's flag
                    or (s.total_laps and leader.laps == s.total_laps - 1)
                    or (not s.total_laps and s.time_left is not None
                        and s.time_left <= 0.5
                        and self.leader_laps >= 1))           # timed race, clock ran out
        if last_lap and s.state == "racing" and not self.white_called:
            self.white_called = True
            gap = live[1].behind_leader - leader.behind_leader if len(live) > 1 else 0
            calls.append(Call(f"WHITE FLAG! Final lap. {leader.name} leads "
                              f"{live[1].name if len(live) > 1 else ''} by "
                              f"{gap:.1f}s. Can they hold on?", 3, "white"))
        return calls

    def _pits_and_offs(self, live):
        calls = []
        for pos, c in enumerate(live):
            if c.on_pit:
                self.last_pit[c.idx] = self.now
            if c.on_pit and c.idx not in self.pitting:
                self.pitting.add(c.idx)
                if pos < 6 and self.leader_laps >= 1:     # not cars leaving the pits at the start
                    calls.append(Call(f"{c.name} heads down pit road from "
                                      f"P{pos + 1}.", 1, "pit"))
            elif not c.on_pit:
                self.pitting.discard(c.idx)
            if c.off_track:
                self.off_since.setdefault(c.idx, self.now)
            else:
                self.off_since.pop(c.idx, None)
            if (c.off_track and not self.off.get(c.idx) and self.leader_laps >= 1
                    and self.racing and self.now - self.off_since[c.idx] >= 1.5):
                self.off[c.idx] = True       # off for 1.5s+, not just a wide moment
                if c.idx in self.slow:          # already called as a spin
                    continue
                self.off_t[c.idx] = self.now
                p = pos + 1
                calls.append(Call(self.pick("off", [
                    f"{c.name} runs wide and goes off from P{p}.",
                    f"Off goes {c.name}, running P{p}.",
                    f"{c.name} drops a wheel and is in the grass from P{p}.",
                    f"A moment for {c.name}, off the track in P{p}.",
                    f"{c.name} takes a trip through the runoff from P{p}.",
                ]), 2 if pos < 5 else 0 if pos < 15 else -1, "off"))
            elif not c.off_track:
                self.off[c.idx] = False
        return calls

    def _same_wreck(self, key, s):
        """True if one of these cars was just in a called contact: same wreck,
        so add them to it instead of calling it again."""
        for a in self.aftermath:
            if s.t - a["t"] < 10 and a["involved"] & set(key):
                a["involved"] |= set(key)
                a["behind"] -= set(key)
                return True
        return False

    def _watch_aftermath(self, live, s, involved):
        """After contact, watch for cars slipping past the ones involved."""
        order = [c.idx for c in live]
        worst = max(order.index(i) for i in involved if i in order)
        self.aftermath.append({"t": s.t, "involved": involved,
                               "behind": set(order[worst + 1:worst + 8]),
                               "seen": {}, "called": set()})

    def _aftermath(self, live, s):
        calls = []
        order = [c.idx for c in live]
        self.aftermath = [a for a in self.aftermath if s.t - a["t"] < 20]
        for a in self.aftermath:
            for b in a["behind"] - a["called"]:
                if b not in order or self.cars[b].on_pit:
                    continue
                if s.t - self.benefit_called.get(b, -1e9) < 20:
                    continue
                passed = [i for i in a["involved"]
                          if i in order and order.index(b) < order.index(i)]
                if not passed:
                    a["seen"].pop(b, None)
                    continue
                first_seen = a["seen"].setdefault(b, s.t)
                if s.t - first_seen < 1.5:           # make sure it sticks
                    continue
                a["called"].add(b)
                self.benefit_called[b] = s.t
                for i in passed:                     # don't call it twice
                    self.pair_called[frozenset((b, i))] = s.t
                pos = order.index(b) + 1
                who = ("both of them" if len(passed) == len(a["involved"]) > 1
                       else self.name(passed[0]))
                calls.append(Call(self.pick("aftermath", [
                    f"And {self.name(b)} slips by {who} into P{pos}!",
                    f"{self.name(b)} takes advantage, past {who} for P{pos}!",
                    f"In comes {self.name(b)} to pick up the pieces, by {who} "
                    f"for P{pos}!",
                ]), 2 if pos <= 15 else 0, "aftermath"))
                if len(a["called"]) >= 3:            # enough, let's move on
                    a["behind"] = set()
                    break
        return calls

    def _incidents(self, live, s):
        """Spins, contact and big position losses. iRacing doesn't tell a
        spectator about other drivers' incidents, so these come from cars
        suddenly slowing on track and from positions lost."""
        calls = []
        if getattr(self, "pace_track", None) != s.track:
            self.pace_track, self.pace_map = s.track, {}
        if self.leader_laps < 1:
            for c in live:
                self.track_hist[c.idx] = [(s.t, c.progress)]
            return calls
        bests = sorted(c.best for c in live if c.best > 0)
        ref = bests[len(bests) // 2] if bests else 100.0
        newly = []
        for pos, c in enumerate(live):
            h = self.track_hist.setdefault(c.idx, [])
            h.append((s.t, c.progress))
            while len(h) > 2 and s.t - h[1][0] >= 2.0:
                h.pop(0)
            span = s.t - h[0][0]
            if c.on_pit:
                self.last_pit[c.idx] = s.t        # pit stops aren't spins
                self.slow.pop(c.idx, None)
            if span < 1.5 or c.on_pit or s.t - self.last_pit.get(c.idx, -1e9) < 10:
                continue
            rate = (c.progress - h[0][1]) / span * ref   # 1.0 = normal pace
            # compare with how fast cars usually go at this spot, so a slow
            # hairpin isn't taken for a spin
            b = int((h[0][1] % 1.0) * 100) % 100
            usual = self.pace_map.get(b)
            if rate > 0.15:
                self.pace_map[b] = rate if usual is None else usual * 0.9 + rate * 0.1
            if usual:
                rate = rate / max(usual, 0.2)
            if rate < 0.3 and c.idx not in self.slow:
                self.slow[c.idx] = s.t
                newly.append((pos, c))
            elif rate > 0.6:
                self.slow.pop(c.idx, None)
        for pos, c in newly:
            ph = self.pos_hist.get(c.idx) or [(s.t, pos)]
            pos = min(pos, min(p for _, p in ph))      # where it was before
            self.spun_at[c.idx] = s.t
            partner = None
            for o in live:
                if o.idx == c.idx or o.idx not in self.slow:
                    continue
                if s.t - self.slow[o.idx] > 4:
                    continue
                d = abs(c.pct - o.pct)
                if min(d, 1 - d) < 0.012:
                    partner = o
                    break
            if partner:
                key = frozenset((c.idx, partner.idx))
                if key in self.contact_called or self._same_wreck(key, s):
                    continue
                self.contact_called.add(key)
                self._watch_aftermath(live, s, {c.idx, partner.idx})
                a, b = partner.name, c.name
                calls.append(Call(self.pick("contact2", [
                    f"CONTACT! {a} and {b} tangle, both cars slowed!",
                    f"They've touched! {a} and {b} come together!",
                    f"Oh, that's a hit! {a} and {b} make contact!",
                    f"Bump and grind! {a} and {b} rub fenders and both lose speed!",
                    f"Here's a coming together! {a} and {b} get tangled up!",
                    f"Ouch! {a} and {b} trade paint, and both cars slow!",
                ]), 3, "contact"))
            elif self.now - self.off_t.get(c.idx, -1e9) > 6:   # not just called "off"
                p = pos + 1
                calls.append(Call(self.pick("spin", [
                    f"{c.name} spins from P{p}!",
                    f"Oh, {c.name} is around! Spun from P{p}.",
                    f"Big moment for {c.name}, nearly stopped on track in P{p}.",
                    f"{c.name} gets it wrong and goes around in P{p}!",
                    f"Big slide for {c.name} in P{p}!",
                    f"Half spin for {c.name} in P{p}!",
                    f"{c.name} has lost it, facing the wrong way from P{p}!",
                    f"Whoa, {c.name} is sideways in P{p}!",
                ]), 2 if pos < 10 else 0 if pos < 15 else -1, "spin"))
        calls += self._aftermath(live, s)
        # incident points, when iRacing shares them (league admins can see them)
        jumps = []
        for c in live:
            if c.incidents < 0:
                continue
            had = self.inc.get(c.idx)
            self.inc[c.idx] = c.incidents
            if had is not None and c.incidents - had >= 2:
                jumps.append((c, c.incidents - had))
        for c, d in jumps:
            if d >= 4:
                self.contact_4x.append((s.t, c))
        self.contact_4x = [(t, c) for t, c in self.contact_4x if s.t - t < 8]
        for c, d in jumps:
            pos = [x.idx for x in live].index(c.idx) + 1
            if d >= 4:
                other = next((o for t, o in self.contact_4x
                              if o.idx != c.idx), None)
                key = frozenset((c.idx, other.idx)) if other else frozenset((c.idx,))
                if key in self.contact_called or self._same_wreck(key, s):
                    continue
                self.contact_called.add(key)
                self._watch_aftermath(live, s, set(key))
                if other:
                    a, b = other.name, c.name
                    calls.append(Call(self.pick("contact4", [
                        f"CONTACT! 4x for both {a} and {b}!",
                        f"Big hit! {a} and {b} both pick up a 4x!",
                        f"They've made contact! A 4x each for {a} and {b}.",
                        f"Oh, that hurts! {a} and {b} collide, 4x apiece!",
                    ]), 3, "contact"))
                else:
                    calls.append(Call(self.pick("contact1", [
                        f"CONTACT! {c.name} picks up a 4x running P{pos}!",
                        f"That's a hit for {c.name}! A 4x, running P{pos}.",
                        f"{c.name} has made contact, 4x, from P{pos}!",
                        f"Ouch! {c.name} takes a 4x in P{pos}!",
                    ]), 3, "contact"))
            elif s.t - self.slow.get(c.idx, -1e9) > 6:
                calls.append(Call(f"{c.name} loses it, that's a 2x, "
                                  f"running P{pos}.", 2 if pos <= 10 else 0,
                                  "spin") if pos <= 15 else None)
        calls = [c for c in calls if c]
        # big drops: 3 or more places lost in about 20 seconds, not from a pit stop
        for pos, c in enumerate(live):
            ph = self.pos_hist.setdefault(c.idx, [])
            ph.append((s.t, pos))
            while ph and s.t - ph[0][0] > 20:
                ph.pop(0)
            best_pos = min(p for _, p in ph)
            if (pos - best_pos >= 3 and not c.on_pit
                    and s.t - self.last_pit.get(c.idx, -1e9) > 60
                    and s.t - self.drop_called.get(c.idx, -1e9) > 30
                    and s.t - self.spun_at.get(c.idx, -1e9) > 20):
                self.drop_called[c.idx] = s.t
                lost = pos - best_pos
                calls.append(Call(self.pick("drop", [
                    f"{c.name} drops from P{best_pos + 1} to P{pos + 1}.",
                    f"{c.name} loses {lost} places, now down in P{pos + 1}.",
                    f"{c.name} falls back to P{pos + 1}, losing {lost} spots.",
                ]),
                                  2 if best_pos < 10 else 0 if best_pos < 15 else -1, "drop"))
        return calls

    def _caution(self, s):
        if s.caution and not self.caution:
            self.caution = True
            return [Call("CAUTION! The yellow flag is out.", 3, "caution")]
        if not s.caution and self.caution and s.green:
            self.caution = False
            return [Call("Green, green, green! We're back racing!", 3, "green")]
        return []

    def _finish(self, live, s):
        calls = []
        if s.state in ("checkered", "done") and not self.winner_called and live:
            # iRacing flips to checkered a moment before the winner's lap
            # count ticks over, so give it 2 seconds before naming him
            if self.checkered_t is None:
                self.checkered_t = s.t
            if s.state == "checkered" and s.t - self.checkered_t < 2.0:
                return calls
            self.winner_called = True
            cars = {c.idx: c for c in live}
            w = (cars.get(s.official_finish[0]) if s.official_finish
                 and s.official_finish[0] in cars else live[0])
            what = "" if s.race_label == "race" else f" the {s.race_label}"
            calls.append(Call(f"CHECKERED FLAG! {w.name} wins{what} at {s.track}!",
                              3, "win"))
        if s.state == "done" and not self.finish_called:
            self.finish_called = True
            order = s.official_finish or [c.idx for c in live]
            pod = " | ".join(f"P{i + 1} {self.name(x)}"
                             for i, x in enumerate(order[:3]))
            msg = f"Podium: {pod}."
            names = [self.name(x) for x in order[:3]]
            said = f"{names[0]} takes the win"
            if len(names) > 1:
                said += f", {names[1]} second"
            if len(names) > 2:
                said += f", and {names[2]} rounds out the podium"
            said += "."
            if self.best_lap:
                msg += (f" Fastest lap: {self.name(self.best_lap[1])} "
                        f"{fmt_lap(self.best_lap[0])}.")
                said += (f" Fastest lap goes to {self.name(self.best_lap[1])}, "
                         f"{speech_text(fmt_lap(self.best_lap[0]))}.")
            if s.more_races:
                bye = " Stay with us, the feature is coming up next!"
                calls.append(Call(msg + bye, 3, "podium", said + bye))
            else:
                calls.append(Call(msg + " Thanks for watching RaceWerks on "
                                  "BiggWizurdTV!", 3, "podium",
                                  said + " Thanks for watching RaceWerks on "
                                  "Big Wizard TV!"))
        return calls


# ---------------------------------------------------------------- outlets

class Throttle:
    """Keeps chat from being flooded: one post every N seconds, priority wins."""

    def __init__(self, gap, max_posts):
        self.gap = gap
        self.max_posts = max_posts
        self.sent = 0
        self.last = 0.0
        self.waiting = []

    def offer(self, calls):
        self.waiting += [c for c in calls if c.priority >= 1]   # 0 = voice only
        self.waiting = [c for c in self.waiting if c.priority >= 2
                        or len(self.waiting) < 4][-6:]

    def take(self):
        if not self.waiting or self.sent >= self.max_posts:
            return None
        if time.time() - self.last < self.gap:
            if max(c.priority for c in self.waiting) < 3:
                return None
        best = max(self.waiting, key=lambda c: c.priority)
        self.waiting.remove(best)
        self.sent += 1
        self.last = time.time()
        return best


class YouTubeChat:
    SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
    DAILY_UNITS = 10000
    INSERT_COST = 20

    def __init__(self, stream):
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError:
            sys.exit("Google libraries missing. Run install.bat first.")
        secret = os.path.join(HERE, "client_secret.json")
        token = os.path.join(HERE, "youtube_token.json")
        creds = None
        if os.path.exists(token):
            creds = Credentials.from_authorized_user_file(token, self.SCOPES)
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception:
                creds = None
        if not creds or not creds.valid:
            if not os.path.exists(secret):
                sys.exit("client_secret.json is missing. See SETUP.md, part 2.")
            print("A browser window will open. Sign in with the account that "
                  "should post in chat (the RaceWerks bot).")
            flow = InstalledAppFlow.from_client_secrets_file(secret, self.SCOPES)
            creds = flow.run_local_server(port=0)
            with open(token, "w") as f:
                f.write(creds.to_json())
        self.yt = build("youtube", "v3", credentials=creds)
        self.chat_id = self._find_chat(stream)
        self.units = 0
        print("YouTube chat found. Calls will post there.")

    def _find_chat(self, stream):
        vid = video_id(stream) if stream else None
        if vid:
            r = self.yt.videos().list(part="liveStreamingDetails", id=vid).execute()
            for v in r.get("items", []):
                cid = v.get("liveStreamingDetails", {}).get("activeLiveChatId")
                if cid:
                    return cid
            sys.exit("That stream has no live chat right now. Is it live, "
                     "with chat turned on?")
        r = self.yt.liveBroadcasts().list(part="snippet", broadcastStatus="active",
                                          broadcastType="all", mine=True).execute()
        for b in r.get("items", []):
            return b["snippet"]["liveChatId"]
        sys.exit("No live stream found on this account. Pass the stream link: "
                 "--youtube https://youtube.com/live/...")

    def post(self, text):
        if self.units + self.INSERT_COST > self.DAILY_UNITS * 0.9:
            print("  (YouTube daily allowance nearly used, skipping chat)")
            return
        body = {"snippet": {"liveChatId": self.chat_id,
                            "type": "textMessageEvent",
                            "textMessageDetails": {"messageText": text[:200]}}}
        try:
            self.yt.liveChatMessages().insert(part="snippet", body=body).execute()
            self.units += self.INSERT_COST
        except Exception as e:
            print(f"  (YouTube post failed: {e})")


def video_id(link):
    link = link.strip()
    for marker in ("v=", "/live/", "youtu.be/", "/shorts/"):
        if marker in link:
            return link.split(marker, 1)[1].split("&")[0].split("?")[0].split("/")[0]
    return link if len(link) == 11 else None


class Discord:
    def __init__(self, url):
        self.url = url

    def post(self, text):
        req = urllib.request.Request(
            self.url, data=json.dumps({"content": text}).encode(),
            headers={"Content-Type": "application/json",
                     "User-Agent": "RaceWerksCaster/1.0"})
        try:
            urllib.request.urlopen(req, timeout=5).read()
        except Exception as e:
            print(f"  (Discord post failed: {e})")


SETTINGS = os.path.join(HERE, "voice_settings.ini")
AZURE_VOICES = ["en-US-GuyNeural", "en-US-DavisNeural", "en-US-JasonNeural",
                "en-US-TonyNeural"]


def load_voice_settings():
    import configparser
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(SETTINGS, encoding="utf-8")
    return dict(cp["voice"]) if cp.has_section("voice") else {}


def save_voice_settings(values):
    import configparser
    cp = configparser.ConfigParser(interpolation=None)
    cp["voice"] = values
    with open(SETTINGS, "w", encoding="utf-8") as f:
        cp.write(f)


class WindowsSpeaker:
    """The free built-in Windows voice (SAPI), talked to directly."""

    def __init__(self, rate=185, hint=""):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        self.sp = comtypes.client.CreateObject("SAPI.SpVoice")
        self.sp.Rate = max(-10, min(10, round((rate - 175) / 10)))
        if hint:
            voices = self.sp.GetVoices()
            for i in range(voices.Count):
                v = voices.Item(i)
                if hint.lower() in v.GetDescription().lower():
                    self.sp.Voice = v
                    break

    def speak(self, text):
        self.sp.Speak(text, 0)          # 0 = speak now and wait until done

    def to_file(self, texts, path, gap_ms=800):
        import comtypes.client
        fmt = comtypes.client.CreateObject("SAPI.SpAudioFormat")
        fmt.Type = 22                   # 22 kHz, 16 bit, mono
        stream = comtypes.client.CreateObject("SAPI.SpFileStream")
        stream.Format = fmt
        stream.Open(path, 3)            # create for writing
        self.sp.AudioOutputStream = stream
        for t in texts:
            self.sp.Speak(t, 0)
            self.sp.Speak(f'<silence msec="{gap_ms}"/>', 8)   # 8 = XML
        stream.Close()


class AzureSpeaker:
    """Microsoft's natural neural voices (free tier: 500,000 characters a month)."""

    def __init__(self, key, region, voice="en-US-GuyNeural", style="excited",
                 speed="+8%"):
        self.key, self.region = key.strip(), region.strip().lower().replace(" ", "")
        self.voice, self.style, self.speed = voice, style, speed
        self.chars = 0

    def audio(self, text):
        from xml.sax.saxutils import escape
        ssml = (
            "<speak version='1.0' xml:lang='en-US' "
            "xmlns='http://www.w3.org/2001/10/synthesis' "
            "xmlns:mstts='https://www.w3.org/2001/mstts'>"
            f"<voice name='{self.voice}'>"
            + (f"<mstts:express-as style='{self.style}'>" if self.style else "")
            + f"<prosody rate='{self.speed}'>{escape(text)}</prosody>"
            + ("</mstts:express-as>" if self.style else "")
            + "</voice></speak>")
        req = urllib.request.Request(
            f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1",
            data=ssml.encode("utf-8"),
            headers={"Ocp-Apim-Subscription-Key": self.key,
                     "Content-Type": "application/ssml+xml",
                     "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
                     "User-Agent": "RaceWerksCaster"})
        with urllib.request.urlopen(req, timeout=10) as r:
            self.chars += len(text)
            return r.read()

    def speak(self, text):
        import winsound
        winsound.PlaySound(self.audio(text), winsound.SND_MEMORY)

    def to_file(self, texts, path, gap_ms=800):
        import io
        import wave
        out = None
        for t in texts:
            with wave.open(io.BytesIO(self.audio(t))) as w:
                if out is None:
                    out = wave.open(path, "wb")
                    out.setparams(w.getparams())
                    silence = b"\0" * int(w.getframerate() * gap_ms / 1000) \
                        * w.getsampwidth() * w.getnchannels()
                out.writeframes(w.readframes(w.getnframes()) + silence)
        if out:
            out.close()


class ChatterboxSpeaker(AzureSpeaker):
    """Merlin and Arthur voices: made on this PC's graphics card by the Chatterbox
    voice window ("14 - Start Chatterbox voices"). If that window is closed or a
    line fails, the call is spoken by the backup voice instead."""

    URL = "http://127.0.0.1:5150"

    def __init__(self, voice="Merlin", backup=None):
        self.voice, self.backup, self.chars = voice, backup, 0

    @classmethod
    def running(cls):
        try:
            with urllib.request.urlopen(cls.URL + "/ping", timeout=0.5) as r:
                return r.status == 200
        except Exception:
            return False

    @staticmethod
    def say_times(text):
        """Lap times in words the way a caller says them ('one thirteen
        point nine'), so Chatterbox doesn't read them as one big number."""
        ones = ("zero one two three four five six seven eight nine ten eleven "
                "twelve thirteen fourteen fifteen sixteen seventeen eighteen "
                "nineteen").split()
        tens = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty"}

        def words(n):
            if n < 20:
                return ones[n]
            return tens[n // 10] + ("" if n % 10 == 0 else "-" + ones[n % 10])

        def lap(m):
            mins, secs, tenth = int(m.group(1)), int(m.group(2)), int(m.group(3))
            s = ("oh " + ones[secs]) if secs < 10 else words(secs)
            return f"{words(mins)} {s} point {'oh' if tenth == 0 else ones[tenth]}"

        def tenths(m):                       # "0.4 seconds" -> "four tenths"
            t = int(m.group(1))
            if t == 0:
                h = max(1, int(m.group(2) or "0"))
                return f"{ones[h]} hundredth" + ("" if h == 1 else "s")
            return f"{ones[t]} tenth" + ("" if t == 1 else "s")

        def decimal(m):                      # "1.6" -> "one point six"
            return f"{words(int(m.group(1)))} point {ones[int(m.group(2))]}"

        text = re.sub(r"\b(\d+):(\d\d)\.(\d)\d*", r"\1 \2 point \3", text)
        text = re.sub(r"\b(\d{1,2}) (\d\d) point (\d)\b", lap, text)
        text = re.sub(r"(?<![\d.])0?\.(\d)(\d)?\d*\s*(?:s|secs?|seconds?)\b", tenths, text)
        return re.sub(r"\b([1-5]?\d)\.(\d)\d*\b", decimal, text)

    @staticmethod
    def no_shouting(text):
        """'GREEN FLAG!' gets spelled out letter by letter by Chatterbox;
        'Green flag!' is said as words (the '!' keeps the excitement)."""
        return re.sub(r"\b[A-Z]{3,}\b", lambda m: m.group(0).capitalize(), text)

    def derek(self, text):
        text = self.no_shouting(self.say_times(text))
        req = urllib.request.Request(
            self.URL + "/speak",
            data=json.dumps({"text": text, "voice": self.voice}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            self.chars += len(text)
            return r.read()

    def audio(self, text):
        try:
            return self.derek(text)
        except Exception as e:
            if not hasattr(self.backup, "audio"):
                raise
            print(f"  (Chatterbox voice unavailable: {e}; using the backup voice)")
            return self.backup.audio(text)

    @staticmethod
    def sentences(text):
        """Split a call so the first sentence can play while the rest is made."""
        parts = re.split(r"(?<=[.!?])\s+", text.strip())
        out = []
        for p in parts:                    # keep very short bits together
            if out and len(out[-1]) < 12:
                out[-1] += " " + p
            else:
                out.append(p)
        return [p for p in out if p]

    def speak(self, text):
        import winsound
        parts = self.sentences(text) or [text]
        try:
            data = self.derek(parts[0])
        except Exception as e:
            if self.backup is None:
                raise
            print(f"  (Chatterbox voice unavailable: {e}; using the backup voice)")
            return self.backup.speak(text)
        for nxt in parts[1:] + [None]:
            box = {}
            t = None
            if nxt is not None:            # make the next sentence while this one plays
                def make(n=nxt):
                    try:
                        box["d"] = self.derek(n)
                    except Exception as e:
                        box["e"] = e
                t = threading.Thread(target=make, daemon=True)
                t.start()
            winsound.PlaySound(data, winsound.SND_MEMORY)
            if t is None:
                break
            t.join()
            if "d" not in box:
                print(f"  (Chatterbox voice problem: {box.get('e')})")
                break
            data = box["d"]


def make_speaker(rate=185, hint="", chatterbox=True):
    if chatterbox and ChatterboxSpeaker.running():
        return ChatterboxSpeaker("Merlin",
                                 make_speaker(rate, hint, chatterbox=False))
    cfg = load_voice_settings()
    if cfg.get("engine", "").lower() == "azure" and cfg.get("azure_key"):
        return AzureSpeaker(cfg["azure_key"], cfg.get("azure_region", "eastus"),
                            cfg.get("azure_voice", "en-US-GuyNeural"),
                            cfg.get("azure_style", "excited"),
                            cfg.get("azure_speed", "+8%"))
    return WindowsSpeaker(rate, hint)


class Voice:
    """Speaks calls one at a time, on its own thread so the race reading never waits."""

    def __init__(self, rate=185, voice_hint=""):
        self.rate, self.hint = rate, voice_hint
        cfg = load_voice_settings()
        kind = "Azure natural voice" if cfg.get("engine") == "azure" else "Windows voice"
        if ChatterboxSpeaker.running():
            kind = f"Derek (Chatterbox), with {kind} as backup"
        print(f"Voice: {kind}.")
        self.q = queue.Queue(maxsize=8)
        self.speaking = False
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        sp = None
        fell_back = False
        while True:
            text = self.q.get()
            self.speaking = True
            try:
                if sp is None:
                    sp = make_speaker(self.rate, self.hint)
                sp.speak(text)
            except Exception as e:
                print(f"  (voice problem: {e})")
                if isinstance(sp, AzureSpeaker) and not fell_back:
                    print("  (switching to the Windows voice for now)")
                    fell_back = True
                    try:
                        sp = WindowsSpeaker(self.rate, self.hint)
                        sp.speak(text)
                    except Exception:
                        sp = None
                else:
                    sp = None              # start a fresh voice next time
            finally:
                self.speaking = False

    def say(self, text, urgent=False):
        if urgent:                     # big moments jump the line
            while not self.q.empty():
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    break
        try:
            self.q.put_nowait(text)
        except queue.Full:
            pass


SAMPLE = ("Lap 12: NEW LEADER! Vinny goes around the outside of Alex into "
          "turn one and takes the lead! Alex is right there, just 0.3 seconds back.")


def setup_azure():
    print("Paste your Azure Speech KEY 1 (right-click pastes), then press Enter:")
    key = input("> ").strip()
    print("Type the Location/Region shown next to it, for example eastus:")
    region = input("> ").strip() or "eastus"
    values = {"engine": "azure", "azure_key": key, "azure_region": region,
              "azure_voice": "en-US-GuyNeural", "azure_style": "excited",
              "azure_speed": "+8%"}
    try:
        AzureSpeaker(key, region).audio("Testing.")
    except Exception as e:
        print(f"\nThat didn't work: {e}\nCheck the key and region and try again.")
        return
    save_voice_settings(values)
    print("\nSaved. Now double-click '5 - Pick a voice.bat' to hear the voices.")


ACCENTS = {"en-US": "American", "en-GB": "British", "en-AU": "Australian"}


def azure_voice_list(cfg):
    """Male English voices that can read in an excited style, from Azure's list."""
    region = cfg["azure_region"].strip().lower().replace(" ", "")
    req = urllib.request.Request(
        f"https://{region}.tts.speech.microsoft.com/cognitiveservices/voices/list",
        headers={"Ocp-Apim-Subscription-Key": cfg["azure_key"].strip(),
                 "User-Agent": "RaceWerksCaster"})
    with urllib.request.urlopen(req, timeout=10) as r:
        voices = json.loads(r.read())
    keep = []
    for v in voices:
        if v.get("Locale") not in ACCENTS or v.get("Gender") != "Male":
            continue
        short = v.get("ShortName", "")
        if "Multilingual" in short or "Dragon" in short or ":" in short:
            continue
        excited = "excited" in (v.get("StyleList") or [])
        if not excited and short != cfg.get("azure_voice"):
            continue                       # Ron wants only excitable announcers
        keep.append((v["Locale"], short, "excited" if "excited" in
                     (v.get("StyleList") or []) else ""))
    order = {"en-GB": 0, "en-AU": 1, "en-US": 2}
    current = cfg.get("azure_voice")
    return sorted(keep, key=lambda x: (x[1] != current, order[x[0]], x[1]))


def pick_voice():
    cfg = load_voice_settings()
    if cfg.get("engine") != "azure":
        print("Set up the Azure voice first with '4 - Set up natural voice.bat'.")
        return
    try:
        voices = azure_voice_list(cfg)
    except Exception as e:
        print(f"Couldn't get Azure's voice list ({e}), using the default four.")
        voices = [("en-US", v, "excited") for v in AZURE_VOICES]
    print(f"You'll hear {len(voices)} voices. Press Ctrl+C to stop early "
          "and pick.\n")
    try:
        for n, (loc, v, style) in enumerate(voices, 1):
            name = v.split("-")[2].replace("Neural", "")
            now = "  <- your current voice" if v == cfg.get("azure_voice") else ""
            print(f"{n}. {name} ({ACCENTS[loc]}){now}")
            AzureSpeaker(cfg["azure_key"], cfg["azure_region"], v, style,
                         cfg.get("azure_speed", "+8%")).speak(
                f"This is {name}. " + SAMPLE)
    except KeyboardInterrupt:
        print()
    choice = input("\nType the number of the voice you like (Enter keeps "
                   f"{cfg.get('azure_voice')}): ").strip()
    if choice.isdigit() and 1 <= int(choice) <= len(voices):
        loc, v, style = voices[int(choice) - 1]
        cfg["azure_voice"], cfg["azure_style"] = v, style
        save_voice_settings(cfg)
    print(f"Voice set to {cfg['azure_voice']}.")


def save_practice_audio(laps=12):
    """Runs the practice race instantly and saves every spoken call to one WAV."""
    fake = [0.0]
    texts = []
    q = QualiCaller()
    src = SimSource(laps=3, speed=1.0, clock=lambda: fake[0], kind="qualify")
    while not q.done and fake[0] < 2000:
        fake[0] += 0.25
        for c in q.update(src.snapshot()):
            print(c.text)
            texts.append(c.say_text())
    fake = [0.0]
    src = SimSource(laps=laps, speed=1.0, clock=lambda: fake[0])
    caller = Caller()
    while not caller.finish_called and fake[0] < laps * 200:
        fake[0] += 0.25
        for c in caller.update(src.snapshot()):
            print(c.text)
            texts.append(c.say_text())
    path = os.path.join(HERE, "Practice race commentary.wav")
    print(f"\nRecording {len(texts)} calls, this takes a minute...")
    make_speaker().to_file(texts, path)
    print(f"\nSaved: {path}")


def list_voices():
    import comtypes.client
    sp = comtypes.client.CreateObject("SAPI.SpVoice")
    voices = sp.GetVoices()
    for i in range(voices.Count):
        print(voices.Item(i).GetDescription())


# ---------------------------------------------------------------- highlight log

def race_clock(s):
    """Time remaining as iRacing's replay shows it: the session's full length
    minus the session clock (which starts before the green flag)."""
    if s.session_len and 0 < s.session_len < 86400:
        left = s.session_len - s.t
    elif s.time_left is not None and 0 <= s.time_left < 86400:
        left = s.time_left
    else:
        return ""
    if left < 0:
        return ""
    m, sec = divmod(int(left), 60)
    h, m = divmod(m, 60)
    return (f"{h}:{m:02d}:{sec:02d} left" if h else f"{m}:{sec:02d} left")


def race_time(s, caller):
    """Time since the green flag."""
    if s.kind != "race" or caller.green_t is None:
        return ""
    m, sec = divmod(int(max(s.t - caller.green_t, 0)), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{sec:02d} in" if h else f"{m}:{sec:02d} in"


FOCUS_EXCITING = -1          # iRacing's own "Most Exciting" director


class CameraDirector:
    """Practice and qualifying: iRacing's camera would sit on an empty bit of
    track, so Merlin points it at cars that are worth watching. When a race
    session starts he hands it back to iRacing's Most Exciting camera. If
    Ron (or the button box) picks a camera, Merlin leaves it alone for a bit."""

    DWELL = 20           # seconds on one car
    BACKOFF = 120        # seconds to stay away after Ron picks a camera

    def __init__(self, send, clock=time.time):
        self.send, self.clock = send, clock
        self.manual_until = 0.0
        self.race_sessions = set()
        self.following_until = None  # race: on a car Merlin called, until then
        self.follow_pos = 99         # best position in that fight
        self.reset()

    def reset(self):
        self.car = None              # car idx we're showing
        self.since = -1e9
        self.expect = None           # (car idx, group) we asked for
        self.recent = []
        self.last_pct = {}

    def _group(self, s):
        names = dict(s.cam_groups)
        cur = names.get(s.cam_group, "")
        boring = ("scenic", "blimp", "pit lane", "pit")
        if cur and not any(b in cur.lower() for b in boring):
            return s.cam_group
        for num, name in s.cam_groups:
            if name.upper().startswith("TV"):
                return num
        return s.cam_group or 1

    def _manual(self, s, now):
        if self.expect is None or now - self.since < 4:
            return False
        car, group = self.expect
        moved = (s.cam_car >= 0 and s.cam_car != car) or (
            s.cam_group and s.cam_group != group)
        if moved:
            self.expect = None
            self.manual_until = now + self.BACKOFF
            print("(Camera picked by hand - Merlin leaves it alone for 2 minutes.)")
        return moved

    @staticmethod
    def _done(s, c):
        """Qualifying: his counted laps are done (iRacing counts from the first
        timed lap, so "lap 3 of 2" means 2 completed), so whatever he
        does now doesn't count."""
        return (s.kind == "qualify" and s.total_laps > 0
                and c.laps >= s.total_laps)

    def _pick(self, s, now):
        on = [c for c in s.cars if not c.on_pit and not c.off_track
              and not self._done(s, c)]
        moving = []
        for c in on:
            was = self.last_pct.get(c.idx)
            if was is None or (c.pct - was) % 1.0 > 0.0005:
                moving.append(c)
        self.last_pct = {c.idx: c.pct for c in s.cars}
        if not moving:
            return None

        def score(c):
            close = min(((o.pct - c.pct) % 1.0 for o in moving if o is not c),
                        default=1.0)
            battle = close < 0.012                  # someone just up the road
            pushing = c.best > 0 and 0 < c.last <= c.best * 1.01
            seen = c.idx in self.recent
            return (seen, not battle, not pushing,
                    c.best if c.best > 0 else 9999)
        return min(moving, key=score)

    def _back_to_battle(self, s):
        """The car Most Exciting was on before the last-lap switch, if it is
        still racing someone close and hasn't finished yet."""
        prev = getattr(self, "prev_cam", -1)
        cars = {c.idx: c for c in s.cars if not c.on_pit}
        car = cars.get(prev)
        if car is None:
            return None
        winner = max(c.laps for c in cars.values())
        if car.laps >= winner:
            return None                          # already home
        lap = s.est_lap or 90.0
        for o in cars.values():
            if o is not car and o.laps < winner and \
                    abs(o.progress - car.progress) * lap < 1.2:
                return car if car.progress < o.progress else o   # the chaser
        return None

    def _last_lap(self, s, now):
        """Final lap with a close fight for the win: put the camera on the
        car chasing the leader (both are in shot), then hand back to Most
        Exciting a little after the flag."""
        key = ("final", s.session)
        if getattr(self, "final_until", None) and s.state != "racing":
            if self.final_until > now + 1e8:          # flag just fell
                self.final_until = now + 8
                back = self._back_to_battle(s)
                if back is not None and now >= self.manual_until:
                    group = self._group(s)
                    self.send(back.number, group)
                    self.car, self.since = back.idx, now
                    self.expect = (back.idx, group)
                    self.battle_back = back.idx
                    print("(Leaders are home: camera back on the battle behind.)")
            follow = getattr(self, "battle_back", None)
            if follow is not None:
                car = next((c for c in s.cars if c.idx == follow), None)
                winner = max((c.laps for c in s.cars), default=0)
                if car and car.laps < winner and now < self.final_until + 90:
                    return                            # let them finish it
                self.battle_back = None
                self.final_until = min(self.final_until, now + 5)
            if now >= self.final_until:
                self.final_until = None
                if now >= self.manual_until:
                    self.send(FOCUS_EXCITING, self._group(s))
                    self.expect = None
            return
        if key in self.race_sessions or s.state != "racing" or now < self.manual_until:
            return
        live = sorted((c for c in s.cars if not c.on_pit),
                      key=lambda c: -c.progress)
        if len(live) < 2:
            return
        lead_laps = live[0].laps
        final = s.white or (s.total_laps and lead_laps == s.total_laps - 1)
        if not final:
            return
        lap = s.est_lap or 90.0
        gap = (live[0].progress - live[1].progress) * lap
        if gap > 1.2:
            return
        self.race_sessions.add(key)
        self.prev_cam = s.cam_car                # the fight we were watching
        group = self._group(s)
        self.send(live[1].number, group)
        self.car, self.since, self.expect = live[1].idx, now, (live[1].idx, group)
        self.final_until = now + 1e9            # until the flag falls
        print("(Last lap and the lead is close: camera on the fight for the win.)")

    FOLLOW = ("lead", "pass", "battle", "midfield", "contact", "spin",
              "off", "drop")
    RACE_HOLD = 20       # race: seconds before Merlin cuts to another fight
    RACE_STAY = 45       # ...and back to Most Exciting when nothing new is said

    def follow(self, calls, s, caller):
        """Race: point the camera at the cars Merlin is calling, so viewers
        see what he's talking about. Most Exciting runs the start and fills
        in when nothing is going on."""
        now = self.clock()
        if (s.kind != "race" or s.state != "racing" or s.in_replay
                or getattr(self, "final_until", None)
                or now < self.manual_until
                or caller.green_t is None or s.t - caller.green_t < 45):
            return
        following = self.following_until
        if following and now >= following:
            self.following_until = None
            self.send(FOCUS_EXCITING, self._group(s))
            self.expect = None
            print("(Quiet again: camera back on Most Exciting.)")
        cars = {c.idx: c for c in caller.cars.values() if not c.on_pit}
        for call in calls:
            if call.kind not in self.FOLLOW:
                continue
            named = []
            for c in cars.values():
                m = re.search(r"\b" + re.escape(c.name) + r"\b", call.text)
                if m:
                    named.append((m.start(), c))
            named = [c for _, c in sorted(named, key=lambda x: x[0])][:2]
            if not named:
                continue
            if s.cam_car in [c.idx for c in named]:
                self.following_until = now + self.RACE_STAY   # already there
                continue
            urgent = call.priority >= 3 or call.kind in ("contact", "lead")
            order = list(caller.order)
            pos = min((order.index(c.idx) + 1 if c.idx in order else 99)
                      for c in named)
            if self.following_until and not urgent:
                held = now - self.since
                if held < self.RACE_HOLD:
                    continue                     # don't ping-pong
                if pos > self.follow_pos and held < 2 * self.RACE_HOLD:
                    continue                     # stay with the fight further up
            car = min(named, key=lambda c: c.progress)   # the chaser: both in shot
            group = self._group(s)
            self.send(car.number, group)
            self.car, self.since, self.expect = car.idx, now, (car.idx, group)
            self.following_until = now + self.RACE_STAY
            self.follow_pos = pos
            print(f"(Camera on {car.name}: {call.kind}.)")
            return

    def update(self, s):
        now = self.clock()
        if s.in_replay:
            self.expect = None
            return
        if (s.session, s.kind) != getattr(self, "where", None):
            self.where = (s.session, s.kind)    # iRacing moves the camera itself
            self.expect = None                  # when a new session starts
            self.manual_until = 0.0
        manual = self._manual(s, now)
        if s.kind == "race":
            if s.session not in self.race_sessions and now >= self.manual_until:
                self.race_sessions.add(s.session)
                self.send(FOCUS_EXCITING, self._group(s))
                self.expect = None
                print("(Race session: camera back on Most Exciting.)")
            self._last_lap(s, now)
            return
        if s.kind not in ("practice", "qualify") or manual or now < self.manual_until:
            return
        showing = next((c for c in s.cars if c.idx == self.car), None)
        gone = showing is None or showing.on_pit or self._done(s, showing)
        if not gone and now - self.since < self.DWELL:
            return
        c = self._pick(s, now)
        if c is None or (c.idx == self.car and not gone):
            self.since = now if c else self.since
            return
        group = self._group(s)
        self.send(c.number, group)
        self.car, self.since, self.expect = c.idx, now, (c.idx, group)
        self.recent = (self.recent + [c.idx])[-4:]


def mmss(sec):
    m, sec = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def session_clock(s):
    """Session time gone out of the total, like RaceLab and the button box
    show it, e.g. '3:10 / 10:00'."""
    if s.session_len and 0 < s.session_len < 86400 and 0 <= s.t <= s.session_len:
        return f"{mmss(s.t)} / {mmss(s.session_len)}"
    return ""


def stamp(s, caller):
    clock = race_clock(s)
    if (not s.session_len and s.kind == "race"
            and (caller.white_called or s.state != "racing")):
        clock = ""                        # iRacing restarts its own countdown after the flag
    parts = [f"lap {caller.leader_laps + 1}" if s.kind == "race" else s.kind,
             race_time(s, caller), session_clock(s), clock]
    return " | ".join(p for p in parts if p)


def race_folder_name(s):
    """Ron's style: '2026-12-19 Race at Paul Ricard' for league races,
    '2026-12-13 Test at Lime Rock' for anything else."""
    name = s.track_short or s.track or "Unknown track"
    if s.track and s.track_short and (                # iRacing sometimes gives
            s.track_short.split()[0].lower()          # the layout ("Grand Prix")
            not in s.track.lower()):                  # as the short name
        name = s.track
    for junk in ("Circuit ", "Raceway", "International", "Motorsports Park",
                 " Park"):
        if name.replace(junk, "").strip():
            name = name.replace(junk, "")
    name = " ".join(name.split())
    name = "".join(ch for ch in name if ch.isalnum() or ch in " -.'")
    kind = "Race" if s.league else "Test"
    base = f"{time.strftime('%Y-%m-%d')} {kind} at {name}"
    return _event_folder(base, s.event_id)


_event_folders = {}


def _event_folder(base, event_id):
    """A second race at the same track on the same day gets its own folder
    ('... Lime Rock 2'). Each folder's log notes the iRacing event it is."""
    if not event_id:
        return base
    key = (base, event_id)
    if key in _event_folders:
        return _event_folders[key]
    root = os.path.join(HERE, "Highlights")
    n = 1
    while True:
        name = base if n == 1 else f"{base} {n}"
        folder = os.path.join(root, name)
        if not os.path.exists(folder):
            break
        try:
            with open(os.path.join(folder, "Caster log.txt"), encoding="utf-8",
                      errors="ignore") as f:
                first = f.readline()
        except OSError:
            first = ""
        if f"Event: {event_id}" in first:
            break
        if not first.startswith("Cars: ") and not os.listdir(folder):
            break                                  # empty folder, use it
        n += 1
    _event_folders[key] = name
    return name


def note_replay(s, sim=False):
    """Once a second, where the replay (or the live race) is, so highlight
    clips recorded from it can be matched to Merlin's calls later."""
    if sim:
        return
    num, t = ((s.replay_num, s.replay_t) if s.in_replay and s.replay_t >= 0
              else (s.session, s.t))
    folder = os.path.join(HERE, "Highlights")    # one file for every race:
    try:                                          # saved replays open later
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "Merlin replay notes.txt"), "a",
                  encoding="utf-8") as f:
            cam = s.entries.get(s.cam_car, "") if s.cam_car >= 0 else ""
            f.write(f"{time.time():.1f} {num} {t:.1f} "      # L = live, voice on it
                    f"{'R' if s.in_replay else 'L'} {cam.replace(' ', '_')}\n")
    except OSError:
        pass


def log_call(s, c, caller, sim=False):
    """Keeps a list of every call with the session clock and lap, so the good
    moments are easy to find in the replay afterwards."""
    if sim:
        return
    folder = os.path.join(HERE, "Highlights", race_folder_name(s))
    os.makedirs(folder, exist_ok=True)      # clips from this race go here too
    path = os.path.join(folder, "Caster log.txt")
    if not os.path.exists(path) and s.car_kind:
        with open(path, "a", encoding="utf-8") as f:     # tells series apart
            f.write(f"Cars: {s.car_kind} | Season: {s.season_id} | "
                    f"Day: {time.strftime('%A')} | Event: {s.event_id}\n")
    h, rem = divmod(int(s.t), 3600)
    m, sec = divmod(rem, 60)
    stars = {3: "***", 2: "** ", 1: "*  "}.get(c.priority, "   ")
    if c.kind in ("contact", "spin", "drop", "off", "lead", "pass", "win"):
        stars = "CLIP"
    elif c.kind in ("midfield", "aftermath"):
        stars = "+"                      # action, so highlight clips use it
    # One time, the same as the button box's big clock for that session,
    # then the lap. The bit in [] at the end is for the highlights matcher.
    label = (s.race_label if s.kind == "race" else s.kind).upper()
    lap = str(caller.leader_laps + 1) if s.kind == "race" else "-"
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{stars:<4} {label:<8} {mmss(s.t):>7}  lap {lap:<3} {c.text}"
                f"   [#{s.session} {h}:{m:02d}:{sec:02d}]\n")


# ---------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description="RaceWerks live play-by-play")
    p.add_argument("--sim", action="store_true", help="run a practice race")
    p.add_argument("--sim-speed", type=float, default=20.0,
                   help="how fast the practice race runs (20 = 20x)")
    p.add_argument("--sim-laps", type=int, default=12)
    p.add_argument("--sim-quali", action="store_true",
                   help="run a practice qualifying before the practice race")
    p.add_argument("--youtube", nargs="?", const="", default=None,
                   metavar="STREAM_LINK", help="post calls in this stream's chat")
    p.add_argument("--discord", metavar="WEBHOOK_URL",
                   help="also post calls to a Discord channel")
    p.add_argument("--voice", action="store_true",
                   help="speak calls with the Windows voice")
    p.add_argument("--voice-name", default="", help="part of a voice's name, "
                   "e.g. David or Zira (see --list-voices)")
    p.add_argument("--voice-rate", type=int, default=185)
    p.add_argument("--list-voices", action="store_true")
    p.add_argument("--setup-azure", action="store_true")
    p.add_argument("--pick-voice", action="store_true")
    p.add_argument("--setup-obs", action="store_true",
                   help="connect to OBS for Merlin's highlight segment")
    p.add_argument("--no-camera", action="store_true",
                   help="don't steer the camera in practice and qualifying")
    p.add_argument("--try-highlights", action="store_true",
                   help="play the highlight segment right now")
    p.add_argument("--save-audio", action="store_true",
                   help="save the practice race commentary as a WAV file")
    p.add_argument("--chat-gap", type=float, default=20,
                   help="seconds between chat posts (big moments skip the wait)")
    p.add_argument("--max-posts", type=int, default=120)
    p.add_argument("--recap-every", type=int, default=5,
                   help="post the running order every N laps (0 = never)")
    a = p.parse_args()

    if a.list_voices:
        return list_voices()
    if a.setup_azure:
        return setup_azure()
    if a.pick_voice:
        return pick_voice()
    if a.save_audio:
        return save_practice_audio(a.sim_laps)
    if a.setup_obs:
        import rw_highlights
        return rw_highlights.setup()

    sim_quali = a.sim and a.sim_quali
    if sim_quali:
        source = SimSource(laps=3, speed=a.sim_speed, kind="qualify")
    elif a.sim:
        source = SimSource(laps=a.sim_laps, speed=a.sim_speed)
    else:
        source = IracingSource()
    if a.sim and a.chat_gap == p.get_default("chat_gap"):
        a.chat_gap = 20 / a.sim_speed * 3   # keep the practice race lively

    outlets = []
    if a.youtube is not None:
        outlets.append(YouTubeChat(a.youtube))
    if a.discord:
        outlets.append(Discord(a.discord))
    voice = Voice(a.voice_rate, a.voice_name) if a.voice else None

    caller = Caller(recap_every_laps=a.recap_every)
    throttle = Throttle(a.chat_gap, a.max_posts)
    print("RaceWerks caster running. Press Ctrl+C to stop.")
    if not a.sim:
        print("Waiting for iRacing. Qualifying and the race are called "
              "when they start...")

    quali = QualiCaller()
    practice = PracticeCaller()
    paused = False
    show = None
    last_call_wall = time.time()

    def move_camera(car, group):
        if a.sim:
            who = next((c.name for c in s.cars if c.number == str(car)), car) \
                if car != FOCUS_EXCITING else "Most Exciting"
            print(f"   [camera -> {who}]")
        source.camera(car, group)
    director = None if a.no_camera else CameraDirector(
        move_camera, clock=(lambda: s.t) if a.sim else time.time)
    last_note = 0.0

    def say(text):
        print(f"[{time.strftime('%H:%M:%S')} | highlights] {text}")
        if voice:
            voice.say(speech_text(text))

    def post(text):
        for o in outlets:
            o.post(text)

    def wait_quiet(limit=60):
        end = time.time() + limit
        while voice and time.time() < end and (voice.speaking
                                               or not voice.q.empty()):
            time.sleep(0.2)

    try:
        import rw_highlights
        show = rw_highlights.HighlightShow(say, post, wait_quiet)
        if show.enabled:
            print("OBS highlights are on: Merlin will show the last race's clips "
                  "during practice.")
        if a.try_highlights:
            show.enabled = True
            fake = Snapshot(t=999, is_race=False, kind="practice", state="racing",
                            track="")
            if not show.maybe_start(fake, "", 999):
                print("No race folder with videos found in Highlights.")
                return
            try:
                while show.running:
                    time.sleep(0.5)
                wait_quiet()
            except KeyboardInterrupt:
                show.stop()
            return
    except ImportError:
        show = None
    welcomed = None
    last_race_key = None
    try:
        while True:
            s = source.snapshot()
            if s is None:
                time.sleep(2)
                continue
            if director:
                director.update(s)
            if time.time() - last_note >= 1.0 and s.track:
                last_note = time.time()
                note_replay(s, a.sim)
            if s.in_replay:                  # telemetry is showing the past
                if not paused:
                    paused = True
                    print("(Replay is playing - calls paused until it's back to live.)")
                time.sleep(0.5)
                continue
            if paused:
                paused = False
                caller.resync(s)
                print("(Back to live - calls resumed.)")
            if sim_quali and s.kind == "qualify" and quali.done:
                source, sim_quali = SimSource(laps=a.sim_laps,
                                              speed=a.sim_speed), None
                continue
            key = (s.kind, s.session, s.track)
            calls = []
            if key != last_race_key:
                calls += quali.wrap_up()     # qualifying ended without cool-down
                caller.reset()
                quali.reset()
                practice.reset()
                if director:
                    director.reset()
                last_race_key = key
            if s.track and s.track != welcomed:      # opener, once per track
                welcomed = s.track
                calls.append(Call(opener(s, s.league or a.sim), 3, "welcome"))
            calls += practice.update(s) + quali.update(s) + caller.update(s)
            if director:
                director.follow(calls, s, caller)
            if any(c.kind != "quali_cam" for c in calls):
                last_call_wall = time.time()   # driver-on-camera chat doesn't
            if show and show.maybe_start(s, race_folder_name(s),
                                         time.time() - last_call_wall):
                calls = []
            if show and show.running:
                for c in calls:              # keep the log, stay off the air
                    log_call(s, c, caller, a.sim)
                time.sleep(0.25)
                continue
            for c in calls:
                print(f"[{time.strftime('%H:%M:%S')} | {stamp(s, caller)}] "
                      f"{c.text}")
                log_call(s, c, caller, a.sim)
                if voice:
                    voice.say(c.say_text(), urgent=c.priority >= 3)
            throttle.offer(calls)
            c = throttle.take()
            if c:
                for o in outlets:
                    o.post(f"{TAG} {c.text}")
            if caller.finish_called and not throttle.waiting:
                if a.sim:
                    end = time.time() + 30
                    while voice and time.time() < end and (
                            voice.speaking or not voice.q.empty()):
                        time.sleep(0.2)
                    time.sleep(0.5)
                    print("Practice race over.")
                    return
            time.sleep(0.25)
    except KeyboardInterrupt:
        if show:
            show.stop()
        print("Stopped.")


if __name__ == "__main__":
    main()
