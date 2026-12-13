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
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
TAG = "🏁"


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
    time_left: float = -1.0
    track: str = ""
    cars: list = field(default_factory=list)
    official_finish: list = field(default_factory=list)   # car idx in order


def first(name):
    return name.split()[0] if name else name


def last_name(name):
    parts = name.split()
    return parts[-1] if parts else name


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
        is_race = str(sess.get("SessionType", "")).lower() == "race"

        st = ir["SessionState"]
        state = {S.racing: "racing", S.checkered: "checkered",
                 S.cool_down: "done"}.get(st, "waiting")
        flags = ir["SessionFlags"] or 0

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

        cars = []
        for d in drivers:
            i = d.get("CarIdx", -1)
            if i < 0 or d.get("CarIsPaceCar") or d.get("IsSpectator"):
                continue
            if i >= len(laps) or surf[i] == -1:     # not in the world
                continue
            cars.append(Car(
                idx=i, name=d.get("UserName", f"Car {i}"),
                number=str(d.get("CarNumber", "")),
                laps=max(laps[i], 0), pct=max(pct[i], 0.0),
                on_pit=bool(pit[i]), off_track=surf[i] == 0,
                best=best[i], last=last[i], behind_leader=f2[i]))

        finish = []
        for r in (sess.get("ResultsPositions") or []):
            finish.append(r.get("CarIdx"))

        return Snapshot(
            t=ir["SessionTime"] or 0.0, is_race=is_race, state=state,
            green=bool(flags & F.green), white=bool(flags & F.white),
            caution=bool(flags & (F.caution | F.caution_waving)),
            total_laps=total, time_left=ir["SessionTimeRemain"] or -1,
            track=(ir["WeekendInfo"] or {}).get("TrackDisplayName", ""),
            cars=cars, official_finish=finish)


# ---------------------------------------------------------------- simulator

SIM_DRIVERS = ["Alex Driver", "Vinny Racer", "Shane Speed", "Frankie Fast",
               "Mike Apex", "Austin Late", "Michelle Brake", "Tom Draft",
               "Chris Curb", "Dave Lift"]


class SimSource:
    """A made-up Caterham race so everything can be tested without iRacing."""

    def __init__(self, laps=12, speed=20.0, seed=None):
        self.rng = random.Random(seed)
        self.total = laps
        self.speed = speed
        self.t = 0.0
        self.real0 = time.time()
        self.base = 92.0
        self.cars = []
        for i, n in enumerate(SIM_DRIVERS):
            skill = 1.0 - i * 0.0025 + self.rng.uniform(-0.002, 0.002)
            self.cars.append({"car": Car(idx=i, name=n, number=str(10 + i),
                                         pct=1 - i * 0.004),
                              "skill": skill, "lap_start": 0.0,
                              "pit_lap": self.rng.choice([None, None, None, 5, 7]),
                              "pit_left": 0.0, "off_left": 0.0,
                              "finished": False})
        for c in self.cars:
            c["car"].laps = -1
        self.state = "waiting"
        self.finish = []

    def snapshot(self):
        now = time.time()
        dt = (now - self.real0) * self.speed - self.t
        self.t += dt
        if self.state == "waiting" and self.t > 5:
            self.state = "racing"
        while dt > 0 and self.state in ("racing", "checkered"):
            self._step(min(dt, 0.5))
            dt -= 0.5
        leader = max(self.cars, key=lambda c: c["car"].progress)["car"]
        for c in self.cars:
            gap = (leader.progress - c["car"].progress) * self.base
            c["car"].behind_leader = max(gap, 0.0)
        return Snapshot(
            t=self.t, is_race=True, state=self.state,
            green=self.state == "racing",
            white=self.state == "racing" and leader.laps == self.total - 1,
            total_laps=self.total, track="Lime Rock Park (simulated)",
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
                if car.laps == c["pit_lap"]:
                    car.on_pit = True
                    c["pit_left"] = 25
                if self.state == "checkered" or car.laps >= self.total:
                    if self.state == "racing":
                        self.state = "checkered"
                    c["finished"] = True
                    car.pct = 0.0
                    self.finish.append(car.idx)
        if self.state == "checkered" and all(c["finished"] for c in self.cars):
            self.state = "done"


# ---------------------------------------------------------------- the caller

@dataclass
class Call:
    text: str
    priority: int       # 3 must post, 2 important, 1 colour
    kind: str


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
        self.finish_called = False
        self.caution = False
        self.pitting = set()
        self.off = {}
        self.battle_seen = {}
        self.fastlap_called = -1e9
        self.pair_called = {}
        self.reached = {}

    def name(self, idx):
        c = self.cars.get(idx)
        return c.name if c else f"Car {idx}"

    def update(self, s):
        calls = []
        if not s or not s.is_race:
            return calls
        self.cars = {c.idx: c for c in s.cars}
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
            if s.state == "racing" and s.green:
                self.started = True
                self.order = order
                pole = self.name(order[0]) if order else "the pole sitter"
                laps = f"{s.total_laps} laps" if s.total_laps else "the clock"
                calls.append(Call(f"GREEN FLAG at {s.track}! {len(order)} cars, "
                                  f"{laps}. {pole} leads them into turn one!",
                                  3, "green"))
            return calls

        if s.state == "racing":
            calls += self._positions(order, s)
            if self.leader_laps >= 1:
                calls += self._battles(live, s)
        if s.state in ("racing", "checkered"):
            calls += self._laps(live, s)
            calls += self._pits_and_offs(live)
            calls += self._caution(s)
        calls += self._finish(live, s)
        return calls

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
        return calls

    def _battles(self, live, s):
        calls = []
        for pos in range(min(3, len(live) - 1)):
            a, b = live[pos], live[pos + 1]
            if a.on_pit or b.on_pit:
                continue
            gap = b.behind_leader - a.behind_leader
            key = (pos, a.idx, b.idx)
            recent = s.t - self.battle_seen.get(pos, -1e9) < 180
            if 0 < gap < self.BATTLE_GAP and key not in self.battle_seen \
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
            for c in live:          # fastest lap of the race
                if c.best > 0 and (self.best_lap is None
                                   or c.best < self.best_lap[0] - 0.001):
                    had = self.best_lap
                    self.best_lap = (c.best, c.idx)
                    if (had and self.leader_laps >= 3
                            and had[0] - c.best >= 0.05
                            and s.t - self.fastlap_called > 240):
                        self.fastlap_called = s.t
                        calls.append(Call(
                            f"Purple lap! {c.name} sets the fastest lap of "
                            f"the race, {fmt_lap(c.best)}.", 1, "fastlap"))
            lap = self.leader_laps
            if (self.recap_every and lap - self.last_recap_lap >= self.recap_every
                    and (not s.total_laps or lap < s.total_laps - 1)):
                self.last_recap_lap = lap
                top = ", ".join(f"{i + 1}. {last_name(c.name)}"
                                for i, c in enumerate(live[:5]))
                of = f"/{s.total_laps}" if s.total_laps else ""
                calls.append(Call(f"Lap {lap}{of} running order: {top}", 2,
                                  "recap"))
        if s.white and not self.white_called:
            self.white_called = True
            gap = live[1].behind_leader - leader.behind_leader if len(live) > 1 else 0
            calls.append(Call(f"WHITE FLAG! Final lap. {leader.name} leads "
                              f"{live[1].name if len(live) > 1 else ''} by "
                              f"{gap:.1f}s. Can they hold on?", 3, "white"))
        return calls

    def _pits_and_offs(self, live):
        calls = []
        for pos, c in enumerate(live[:6]):
            if c.on_pit and c.idx not in self.pitting:
                self.pitting.add(c.idx)
                calls.append(Call(f"{c.name} heads down pit road from "
                                  f"P{pos + 1}.", 1, "pit"))
            elif not c.on_pit:
                self.pitting.discard(c.idx)
            if c.off_track and not self.off.get(c.idx) \
                    and self.leader_laps >= 1 and pos < 5:
                self.off[c.idx] = True
                calls.append(Call(random.choice([
                    f"Trouble! {c.name} goes off from P{pos + 1}!",
                    f"{c.name} puts two wheels off and is in the grass, "
                    f"running P{pos + 1}!",
                ]), 2, "off"))
            elif not c.off_track:
                self.off[c.idx] = False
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
            self.winner_called = True
            w = live[0]
            calls.append(Call(f"CHECKERED FLAG! {w.name} wins at {s.track}!",
                              3, "win"))
        if s.state == "done" and not self.finish_called:
            self.finish_called = True
            order = s.official_finish or [c.idx for c in live]
            pod = " | ".join(f"P{i + 1} {self.name(x)}"
                             for i, x in enumerate(order[:3]))
            msg = f"Podium: {pod}."
            if self.best_lap:
                msg += (f" Fastest lap: {self.name(self.best_lap[1])} "
                        f"{fmt_lap(self.best_lap[0])}.")
            calls.append(Call(msg + " Thanks for watching RaceWerks!", 3,
                              "podium"))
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
        self.waiting += calls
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


class Voice:
    """Speaks calls with the free built-in Windows voice, one at a time.

    Talks to Windows speech (SAPI) directly: pyttsx3's runAndWait() often goes
    quiet after the first line on Windows."""

    def __init__(self, rate=185, voice_hint=""):
        try:
            import comtypes.client  # noqa: F401  (installed with pyttsx3)
        except ImportError:
            sys.exit("Windows speech support is missing. Run install.bat first.")
        self.rate = max(-10, min(10, round((rate - 175) / 10)))
        self.hint = voice_hint.lower()
        self.q = queue.Queue(maxsize=3)
        self.speaking = False
        threading.Thread(target=self._run, daemon=True).start()

    def _engine(self):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        sp = comtypes.client.CreateObject("SAPI.SpVoice")
        sp.Rate = self.rate
        if self.hint:
            voices = sp.GetVoices()
            for i in range(voices.Count):
                v = voices.Item(i)
                if self.hint in v.GetDescription().lower():
                    sp.Voice = v
                    break
        return sp

    def _run(self):
        sp = None
        while True:
            text = self.q.get()
            try:
                if sp is None:
                    sp = self._engine()
                self.speaking = True
                sp.Speak(text, 0)          # 0 = speak now and wait until done
            except Exception as e:
                print(f"  (voice problem: {e})")
                sp = None                  # start a fresh voice next time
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


def list_voices():
    import comtypes.client
    sp = comtypes.client.CreateObject("SAPI.SpVoice")
    voices = sp.GetVoices()
    for i in range(voices.Count):
        print(voices.Item(i).GetDescription())


# ---------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description="RaceWerks live play-by-play")
    p.add_argument("--sim", action="store_true", help="run a practice race")
    p.add_argument("--sim-speed", type=float, default=20.0,
                   help="how fast the practice race runs (20 = 20x)")
    p.add_argument("--sim-laps", type=int, default=12)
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
    p.add_argument("--chat-gap", type=float, default=20,
                   help="seconds between chat posts (big moments skip the wait)")
    p.add_argument("--max-posts", type=int, default=120)
    p.add_argument("--recap-every", type=int, default=5,
                   help="post the running order every N laps (0 = never)")
    a = p.parse_args()

    if a.list_voices:
        return list_voices()

    source = SimSource(laps=a.sim_laps, speed=a.sim_speed) if a.sim else IracingSource()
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
        print("Waiting for iRacing and the race session to go green...")

    last_race_key = None
    try:
        while True:
            s = source.snapshot()
            if s is None:
                time.sleep(2)
                continue
            key = (s.is_race, s.track)
            if key != last_race_key:
                caller.reset()
                last_race_key = key
            calls = caller.update(s)
            for c in calls:
                print(f"[{time.strftime('%H:%M:%S')}] {c.text}")
                if voice:
                    voice.say(c.text, urgent=c.priority >= 3)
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
        print("Stopped.")


if __name__ == "__main__":
    main()
