"""Hands-free going live on race nights (Ron, Dec 23).

Ron turns AUTO GO LIVE on (button box) before he gets in the car. When
qualifying starts:
  1. the standby screen is put up, then OBS starts streaming
     (YouTube goes live by itself: that stream needs Auto-start on)
  2. the moment YouTube says the stream is live, the intro video plays, and the
     standby screen comes off under it. The show starts with that video (Ron),
     but it can't start sooner: viewers would miss the beginning
  3. the race is on screen, and Merlin opens the show as the intro ends

The PC's sound (Desktop Audio: the game, Discord, the casters) is muted in OBS
from the start until the intro ends, then put back as it was. The intro has its
own sound. If the caster is closed or crashes in between, a small helper that
runs only for those minutes puts the sound back (see Mute). Levels and the mic
are never touched.

13 is already running for all this, but silent from the moment it's turned on:
Merlin's opening is made during the last seconds of the intro, and waits for
its end. The chat link needs no pasting. It is the stream OBS itself was
started with, and it's only used once YouTube says that one is live. If OBS
doesn't know it, it's the one live stream on Ron's channel. None, or more than
one: Merlin talks but doesn't post, rather than post in the wrong chat.

It is OFF unless Ron turned it on that night, works once, and there is a
countdown with a CANCEL before anything starts. It never
starts one while OBS is already streaming, and never goes live from a practice
race. If a step fails it stops there and says so; it doesn't try again.

Unattended streams (end_by_itself = yes in the settings): a stream that
this tool started is also ended by it. A few minutes after the finish, once the
casters are done, it plays the ending clip, if one is filled in, and stops OBS.
If iRacing is gone for 15 minutes, or the stream has run for max_hours, it ends
too, so it can't stay on all night. Not for heat nights: it would end after the
first race. A stream Ron started himself is never stopped.

What it can't do: pick the YouTube stream. OBS asks for that itself (Manage
Broadcast), once each time OBS is opened. Without it OBS only shows a
message and nothing goes out.

Settings: golive_settings.ini (scene and source names).

    py rw_golive.py --check      look only: are the names right? Changes nothing
    py rw_golive.py --rehearse   standby, intro, race. OBS is NOT streaming
    py rw_golive.py --live-test  the real thing, now, without iRacing. Asks first

The button box and the caster talk through two small files: golive_on.flag
(it's turned on) and golive_state.txt (what the caster is doing about it).
"""
import configparser
import math
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "golive_settings.ini")
ON_FLAG = os.path.join(HERE, "golive_on.flag")
STATE_FILE = os.path.join(HERE, "golive_state.txt")
MUTED_FILE = os.path.join(HERE, "golive_muted.txt")

FLAG_HOURS = 20       # turned on longer ago than this: that was another night
HEARTBEAT = 5         # seconds between "the caster is running" marks
ALIVE = 15            # the button box: no mark for this long = not running
GONE = 900            # iRacing gone this long: the show is over
START_WAIT = 30       # seconds for OBS to really be sending
RESTART = "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_RESTART"
OVER = ("OBS_MEDIA_STATE_ENDED", "OBS_MEDIA_STATE_STOPPED",
        "OBS_MEDIA_STATE_ERROR")

DEFAULTS = {"profile": "Racing", "race_scene": "Scene", "standby": "",
            "intro": "", "countdown": "10", "mute": "Desktop Audio",
            "private_wait": "20",
            "intro_max": "120", "make_ahead": "12", "channel": "@BiggWizurdTV",
            "youtube_wait": "600", "end_by_itself": "no", "end_after": "240",
            "ending": "", "max_hours": "4"}


class Problem(Exception):
    """Something Ron can fix, in plain words."""


def load():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(SETTINGS, encoding="utf-8")
    cfg = dict(DEFAULTS)
    if cp.has_section("golive"):
        cfg.update(cp["golive"])
    return cfg


def connect():
    import rw_highlights
    return rw_highlights.connect()


# ---------------------------------------------------- the two small files

def turned_on():
    try:
        age = time.time() - os.path.getmtime(ON_FLAG)
    except OSError:
        return False
    if age > FLAG_HOURS * 3600:
        turn_off()
        return False
    return True


def turn_on():
    with open(ON_FLAG, "w", encoding="utf-8"):
        pass


def turn_off():
    try:
        os.remove(ON_FLAG)
    except OSError:
        pass


def write_state(state, text=""):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write(f"{state}|{text}")
    except OSError:
        pass


def read_state():
    """(state, text), or ("", "") when no caster is running."""
    try:
        if time.time() - os.path.getmtime(STATE_FILE) > ALIVE:
            return "", ""
        for _ in range(5):               # empty = caught it being written
            with open(STATE_FILE, encoding="utf-8") as f:
                state, _, text = f.read().partition("|")
            if state:
                break
            time.sleep(0.01)
        return state, text
    except OSError:
        return "", ""


def button_face():
    """For the button box: (label, look). look: off, on, busy or bad."""
    state, text = read_state()
    if state in ("standby", "starting", "intro"):
        return "GOING LIVE..." + (" " + text if text else ""), (
            "bad" if text else "busy")
    if state == "done":
        return "YOU'RE LIVE" + (f", but {text}" if text else ""), (
            "bad" if text else "busy")
    if state in ("ending", "over"):
        return "ENDING THE STREAM" if state == "ending" else "STREAM ENDED", "busy"
    if state == "failed":
        return "GO LIVE FAILED: " + text, "bad"
    if not turned_on():
        return "AUTO GO LIVE: OFF", "off"
    if not state:
        return "AUTO GO LIVE: ON, but 13 isn't running", "bad"
    if state == "problem":
        return "CAN'T GO LIVE: " + text, "bad"
    if state == "countdown":
        return f"GOING LIVE IN {text}: CLICK TO CANCEL", "bad"
    return "AUTO GO LIVE: ON (at qualifying)", "on"


def button_click():
    """On/off, or cancel in the countdown. Once it has started, a click does
    nothing, so a slip of the mouse can't end the show."""
    if read_state()[0] in ("standby", "starting", "intro", "done", "ending",
                           "over"):
        return
    if turned_on():
        turn_off()
    else:
        turn_on()


# ---------------------------------------------------- OBS

def _scenes(cl):
    return [s["sceneName"] for s in cl.get_scene_list().scenes]


def _items(cl, scene):
    return cl.get_scene_item_list(scene).scene_items


class Places:
    """Where the standby screen and the intro are. Each can be a source in a
    scene, or a scene of its own."""

    def __init__(self, cl, cfg):
        self.race = cfg["race_scene"]
        scenes = _scenes(cl)
        if self.race not in scenes:
            raise Problem(f"no scene called '{self.race}' in OBS")
        for key in ("standby", "intro"):
            if not cfg[key]:
                raise Problem(f"'{key}' isn't filled in (golive_settings.ini)")
        self.standby = cfg["standby"]
        self.standby_is_scene = (self.standby in scenes
                                 and not self._id(cl, self.race, self.standby))
        self.standby_id = None
        if not self.standby_is_scene:
            self.standby_id = self._id(cl, self.race, self.standby)
            if self.standby_id is None:
                raise Problem(f"no '{self.standby}' in '{self.race}'")
        self.intro = cfg["intro"]
        self.intro_scene = next(
            (s for s in [self.race] + [x for x in scenes if x != self.race]
             if self._id(cl, s, self.intro) is not None), None)
        if self.intro_scene is None:
            raise Problem(f"no '{self.intro}' in OBS")
        self.intro_id = self._id(cl, self.intro_scene, self.intro)
        kind = cl.get_input_settings(self.intro).input_kind
        if kind != "ffmpeg_source":
            raise Problem(f"'{self.intro}' isn't a Media Source")
        inputs = [i["inputName"] for i in cl.get_input_list().inputs]
        self.mute = mute_names(cfg)
        for name in self.mute:
            if name not in inputs:
                raise Problem(f"no '{name}' in OBS's audio mixer")

    @staticmethod
    def _id(cl, scene, name):
        return next((i["sceneItemId"] for i in _items(cl, scene)
                     if i["sourceName"] == name), None)


def check(cl, cfg):
    """Everything that can be checked before the night. Changes nothing."""
    profile = cl.get_profile_list().current_profile_name
    if cfg["profile"] and profile != cfg["profile"]:
        raise Problem(f"OBS is on the '{profile}' profile, not '{cfg['profile']}'")
    places = Places(cl, cfg)
    if cl.get_stream_status().output_active:
        turn_off()       # Ron started it himself: don't lie in wait for later
        raise Problem("OBS is already streaming")
    return places


def show_standby(cl, p):
    # the intro sits above the standby screen and may still be showing
    if p.intro_scene == p.race:
        cl.set_scene_item_enabled(p.race, p.intro_id, False)
    if p.standby_is_scene:
        cl.set_current_program_scene(p.standby)
    else:
        cl.set_scene_item_enabled(p.race, p.standby_id, True)
        cl.set_current_program_scene(p.race)


def start_stream(cl):
    """Start, and wait until video is really going out."""
    cl.start_stream()
    end = time.monotonic() + START_WAIT
    while time.monotonic() < end:
        st = cl.get_stream_status()
        if st.output_active and st.output_bytes and not st.output_reconnecting:
            return
        time.sleep(0.5)
    raise Problem("OBS didn't start, look at OBS (was a YouTube stream picked?)")


# ---------------------------------------------------- the PC's sound

def mute_names(cfg):
    return [n.strip() for n in cfg["mute"].split(",") if n.strip()]


def unmute_left():
    """Turn back on what golive_muted.txt says we muted. True when done."""
    try:
        with open(MUTED_FILE, encoding="utf-8") as f:
            names = f.read().splitlines()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        cl = connect()
        for name in names:
            cl.set_input_mute(name, False)
        os.remove(MUTED_FILE)
        return True
    except Exception:
        return False


class Mute:
    """with Mute(cl, names): the sound is off, and comes back on whatever
    happens. Only what was on is muted, so only that is turned on again.

    A note of what was muted is written first, and a helper process is started
    that hears it at once if this one dies, even if its window is closed. The
    helper, and every start of the caster, turn on whatever the note says."""

    def __init__(self, cl, names, longest):
        self.cl, self.names, self.longest = cl, names, longest
        self.helper = None

    def __enter__(self):
        self.on = [n for n in self.names
                   if not self.cl.get_input_mute(n).input_muted]
        if not self.on:
            return self
        with open(MUTED_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(self.on))
        try:
            flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0
            # its own process, so closing the caster's window doesn't close it
            self.helper = subprocess.Popen(
                [sys.executable, os.path.abspath(__file__), "--sound-back",
                 str(self.longest)], stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                cwd=HERE, creationflags=flags)
            for n in self.on:
                self.cl.set_input_mute(n, True)
        except Exception:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        for n in self.on:
            try:
                self.cl.set_input_mute(n, False)
            except Exception:
                break
        else:
            try:
                os.remove(MUTED_FILE)
            except OSError:
                pass
        if self.helper:              # it looks at the note, and stops
            try:
                self.helper.stdin.close()
            except OSError:
                pass


def sound_back(longest):
    """The helper: wait until the caster is done, gone or stuck, then make
    sure the sound is on. Keeps trying for 10 minutes if OBS doesn't answer."""
    gone = threading.Event()
    threading.Thread(target=lambda: (sys.stdin.read(), gone.set()),
                     daemon=True).start()
    gone.wait(longest)
    end = time.monotonic() + 600
    while not unmute_left() and time.monotonic() < end:
        time.sleep(1)


# ---------------------------------------------------- which YouTube stream

def youtube():
    """YouTube through the caster's own chat sign-in, or None. Never opens a
    sign-in page: that would pop up in the middle of the race."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        creds = Credentials.from_authorized_user_file(
            os.path.join(HERE, "youtube_token.json"),
            ["https://www.googleapis.com/auth/youtube.force-ssl"])
        if not creds.valid:
            creds.refresh(Request())
        return build("youtube", "v3", credentials=creds)
    except Exception:
        return None


def picked_in_obs(cl):
    """The YouTube stream OBS was started with (from Manage Broadcast), or "".
    OBS's answer also holds the stream key: only the id is taken from it."""
    settings = cl.get_stream_service_settings().stream_service_settings
    vid = str(settings.get("broadcast_id") or "")
    return vid if re.fullmatch(r"[\w-]{11}", vid) else ""


def is_live(yt, vid):
    """True or False; None if YouTube doesn't show it to us (private)."""
    items = yt.videos().list(part="snippet", id=vid).execute().get("items", [])
    return items[0]["snippet"]["liveBroadcastContent"] == "live" if items else None


def live_on_channel(yt, handle):
    """Every public stream that is live on Ron's channel now."""
    ch = yt.channels().list(part="contentDetails", forHandle=handle).execute()
    up = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    got = yt.playlistItems().list(part="contentDetails", playlistId=up,
                                  maxResults=50).execute()
    ids = [i["contentDetails"]["videoId"] for i in got.get("items", [])]
    if not ids:
        return []
    vids = yt.videos().list(part="snippet", id=",".join(ids)).execute()
    return [v["id"] for v in vids.get("items", [])
            if v["snippet"]["liveBroadcastContent"] == "live"]


def find_stream(yt, picked, handle):
    """(video id or "", what's wrong or "", worth looking again)."""
    if picked:
        live = is_live(yt, picked)
        if live:
            return picked, "", False
        if live is None:
            return "", "that stream is private, so no chat posts", False
        return "", "YouTube isn't live yet: is Auto-start on?", True
    live = live_on_channel(yt, handle)
    if len(live) == 1:
        return live[0], "", False
    if live:
        return "", f"{len(live)} streams are live, so no chat posts", False
    return "", "no live stream found on YouTube", True


def play_intro(cl, p, longest, nearly=None, ahead=0):
    """The intro, with the standby screen coming off once it is on screen.
    nearly() is called once, `ahead` seconds before its end.
    Afterwards the race scene is up and the intro item is as Ron had it."""
    was_on = cl.get_scene_item_enabled(p.intro_scene, p.intro_id).scene_item_enabled
    try:
        cl.set_current_program_scene(p.intro_scene)
        cl.set_scene_item_enabled(p.intro_scene, p.intro_id, True)
        time.sleep(0.3)               # OBS may already have started it by itself
        st = cl.get_media_input_status(p.intro)
        if st.media_state != "OBS_MEDIA_STATE_PLAYING" or (st.media_cursor or 0) > 1000:
            cl.trigger_media_input_action(p.intro, RESTART)
        end = time.monotonic() + 5
        while (cl.get_media_input_status(p.intro).media_state
               != "OBS_MEDIA_STATE_PLAYING"):
            if time.monotonic() > end:
                raise Problem("the intro video didn't play")
            time.sleep(0.1)
        time.sleep(0.5)               # its first picture is up by now
        if not p.standby_is_scene:
            cl.set_scene_item_enabled(p.race, p.standby_id, False)
        end = time.monotonic() + longest
        last = -1
        while time.monotonic() < end:
            st = cl.get_media_input_status(p.intro)
            at = st.media_cursor or 0
            if st.media_state in OVER or at < last:    # over, or looping round
                break
            last = at
            length = st.media_duration or 0
            if nearly and length and length - at <= ahead * 1000:
                nearly()
                nearly = None
            time.sleep(0.1)
    finally:
        # whatever happened: standby off, race on. Each step on its own, so
        # one that fails doesn't stop the next.
        for step in (
                lambda: p.standby_is_scene or cl.set_scene_item_enabled(
                    p.race, p.standby_id, False),
                lambda: cl.set_current_program_scene(p.race),
                lambda: cl.set_scene_item_enabled(
                    p.intro_scene, p.intro_id,
                    was_on and p.intro_scene != p.race)):
            try:
                step()
            except Exception:
                pass


# ---------------------------------------------------- the caster's part

class GoLive:
    """Looked at on every tick of the caster; the work is done on its own
    thread with its own line to OBS, so the calls never wait for it."""

    def __init__(self, busy=None, sim=False, voice=None, join=None, pasted="",
                 finished=None):
        self.busy = busy or (lambda: False)   # Merlin's highlights are on
        self.voice = voice
        self.finished = finished or (lambda: False)   # the race has been won
        self.live_t = self.finish_t = self.gone_t = None   # for the ending
        self.join = join             # join(link): start posting in that chat
        self.pasted = pasted or ""   # the link Ron gave 13, if he did
        self.link = ""
        self.nearly_over = False     # the intro: time to make the opening
        self.open_now = False        # say the opening on the next look
        self.sim = sim
        self.cfg = load()
        self.state, self.text = "idle", ""
        self.marked = self.checked = 0.0
        self.go_at = None
        self.thread = None
        if not sim:                  # a practice race leaves the button alone
            self._say("idle")
        if not sim:                  # closed in the middle of an intro?
            threading.Thread(target=unmute_left, daemon=True).start()
        if voice is not None:        # a line made during the intro waits for its end
            before = voice._before

            def wait_for_intro():
                end = time.monotonic() + 30
                while self.state == "intro" and time.monotonic() < end:
                    time.sleep(0.02)
                before()
            voice._before = wait_for_intro

    def _say(self, state, text=""):
        if (state, text) != (self.state, self.text) and state not in (
                "idle", "countdown"):
            print(f"Go live: {state}" + (f" - {text}" if text else ""))
        self.state, self.text = state, text
        self.marked = time.monotonic()
        write_state(state, text)

    def holding(self):
        """True while the casters keep quiet: from when it's turned on until
        the intro is nearly over, and from the ending clip on. If it can't go
        live, they carry on as usual."""
        if self.state in ("ending", "over"):
            return True
        if self.running():
            return not self.nearly_over
        if self.state == "idle":     # just turned on, not looked at yet
            return not self.sim and turned_on()
        return self.state in ("ready", "countdown")

    def opening(self):
        """True once, when Merlin should open the show."""
        now, self.open_now = self.open_now, False
        return now

    def _nearly(self):
        self.open_now = self.nearly_over = True

    def running(self):
        """True while it's at work: Merlin's highlights wait."""
        return self.state in ("standby", "starting", "intro", "ending")

    def update(self, s):
        if self.sim:
            return
        now = time.monotonic()
        if now - self.marked > HEARTBEAT:
            write_state(self.state, self.text)
            self.marked = now
        if self.state == "done" and self.live_t is not None:
            self._maybe_end(s, now)
        if self.running() or self.state in ("done", "failed", "ending", "over"):
            return                               # once a night
        if not turned_on():
            self.go_at = None
            if self.state != "idle":
                self._say("idle")
            return
        if self.state in ("idle", "problem"):
            # just turned on: check OBS now, while Ron is still at the PC,
            # and look again every 10 seconds until it's fixed. On its own
            # thread: a closed OBS takes seconds to say so.
            if now - self.checked > 10 or self.state == "idle":
                if not (self.thread and self.thread.is_alive()):
                    self.checked = now
                    self.thread = threading.Thread(target=self._check, daemon=True)
                    self.thread.start()
            return
        if not s or s.in_replay or not (s.kind == "qualify" or s.is_race):
            if self.go_at is not None:
                self.go_at = None
                self._say("ready")
            return
        if self.go_at is None:
            self.go_at = now + float(self.cfg["countdown"])
        left = self.go_at - now
        if left > 0:
            if str(math.ceil(left)) != self.text or self.state != "countdown":
                self._say("countdown", str(math.ceil(left)))
        elif not self.busy():
            self._say("standby")
            turn_off()                           # used: never twice
            self.thread = threading.Thread(target=self.go, daemon=True)
            self.thread.start()

    def _maybe_end(self, s, now):
        """Unattended: is the show over?"""
        if self.cfg["end_by_itself"].strip().lower() != "yes":
            return
        if self.finished() and self.finish_t is None:
            self.finish_t = now
        self.gone_t = None if s else (self.gone_t or now)
        over = self.finish_t is not None and (
            now - self.finish_t > float(self.cfg["end_after"]))
        talking = bool(self.voice and self.voice.busy())
        if over and talking and now - self.finish_t < float(self.cfg["end_after"]) + 120:
            return                               # let them finish their goodbye
        if (over or (self.gone_t and now - self.gone_t > GONE)
                or now - self.live_t > float(self.cfg["max_hours"]) * 3600):
            self._say("ending")
            self.thread = threading.Thread(target=self.end_show, daemon=True)
            self.thread.start()

    def end_show(self):
        """The casters finish what they're saying, the ending clip with the
        PC's sound off, then stop streaming, whatever happens to the clip."""
        end = time.monotonic() + 45      # nothing new is made: holding()
        quiet = 0
        while quiet < 5 and time.monotonic() < end:     # a second of silence
            talking = self.busy() or (self.voice and self.voice.busy())
            quiet = 0 if talking else quiet + 1
            time.sleep(0.2)
        try:
            mute = Mute(connect(), mute_names(self.cfg), 180)
            mute.__enter__()
        except Exception as e:           # it can still end, just less nicely
            print(f"Go live: the sound stayed on ({type(e).__name__})")
            mute = None
        try:
            self._end_show()
        finally:
            if mute:
                mute.__exit__()

    def _end_show(self):
        clip, scene = self.cfg["ending"], None
        try:
            cl = connect()
            if clip:
                scene = next(x for x in _scenes(cl)
                             if Places._id(cl, x, clip) is not None)
                cl.set_scene_item_enabled(scene, Places._id(cl, scene, clip), True)
                cl.set_current_program_scene(scene)
                cl.trigger_media_input_action(clip, RESTART)
                end = time.monotonic() + 60
                time.sleep(1)
                last = -1
                while time.monotonic() < end:
                    st = cl.get_media_input_status(clip)
                    at, length = st.media_cursor or 0, st.media_duration or 0
                    if (st.media_state in OVER or at < last      # Ron's clip loops:
                            or (length and length - at < 300)):  # once is enough
                        break
                    last = at
                    time.sleep(0.1)
        except Exception as e:
            print(f"Go live: the ending clip didn't play ({type(e).__name__})")
        for _ in range(10):
            try:
                cl = connect()
                if not cl.get_stream_status().output_active:
                    if clip and scene:           # as it was, for next time
                        cl.set_scene_item_enabled(
                            scene, Places._id(cl, scene, clip), False)
                    return self._say("over")
                cl.stop_stream()
            except Exception:
                pass
            time.sleep(3)
        self._say("failed", "the stream is still on, stop it in OBS")

    def _check(self):
        try:
            self.cfg = load()
            check(connect(), self.cfg)
            self._say("ready")
        except Problem as e:
            self._say("problem", str(e))
        except Exception:
            self._say("problem", "OBS isn't open")

    def go(self, stream=True):
        """Standby, stream, intro, race."""
        live = False
        try:
            cl = connect()
            p = check(cl, self.cfg)
            show_standby(cl, p)
            intro_max = float(self.cfg["intro_max"])
            longest = float(self.cfg["youtube_wait"]) + intro_max + 60
            with Mute(cl, p.mute, longest):
                note = ""
                if stream:
                    self._say("starting")
                    start_stream(cl)
                    live = True
                    self.live_t = time.monotonic()
                    self._say("standby")
                    note = self._find_chat(cl)
                else:
                    time.sleep(3)
                while self.busy():
                    time.sleep(0.2)
                self._say("intro")
                play_intro(cl, p, intro_max, self._nearly,
                           float(self.cfg["make_ahead"]))
            if not self.nearly_over:      # OBS didn't say how long it was
                self._nearly()
            self._say("done", note)
        except Exception as e:
            why = str(e) if isinstance(e, Problem) else f"OBS: {type(e).__name__}"
            if live and not self.nearly_over:
                self._nearly()                 # on air: Merlin opens anyway
            self._say("done" if live else "failed", why)   # live anyway: say so


    def _find_chat(self, cl):
        """Wait until YouTube says the stream is live, and join its chat.
        Returns what went wrong, or ""."""
        blind = time.monotonic() + float(self.cfg["private_wait"])

        def by_the_clock(why):       # can't see if it's live: give it a moment
            time.sleep(max(0, blind - time.monotonic()))
            return why
        yt = youtube()
        if yt is None:
            return by_the_clock("no YouTube sign-in, so no chat posts")
        end = time.monotonic() + float(self.cfg["youtube_wait"])
        why = ""
        while True:
            try:
                picked = picked_in_obs(cl)
                vid, why, again = find_stream(yt, picked, self.cfg["channel"])
            except Exception as e:
                vid, why, again = "", f"YouTube: {type(e).__name__}", True
            if vid:
                break
            if not again or time.monotonic() > end:
                return by_the_clock(why)
            if time.monotonic() > blind:       # taking long: say why on the box
                self._say("standby", why)
            time.sleep(2)
        self._say("standby")
        self.link = "https://www.youtube.com/watch?v=" + vid
        print(f"Go live: tonight's stream is {self.link}")
        if self.pasted:
            return "" if vid in self.pasted else (
                "13 was given another stream's link")
        if self.join:
            try:
                self.join(self.link)
            except (Exception, SystemExit) as e:
                return f"no chat posts ({e})"
        return ""


# ---------------------------------------------------- by hand

def show_names(cl):
    """What's in OBS, so the names can be filled in. Names only."""
    print("Profile:", cl.get_profile_list().current_profile_name)
    print("Scene collection:",
          cl.get_scene_collection_list().current_scene_collection_name)
    print("On screen now:",
          cl.get_current_program_scene().current_program_scene_name)
    for scene in _scenes(cl):
        print(f"\nScene '{scene}' (front to back):")
        for i in sorted(_items(cl, scene), key=lambda i: -i["sceneItemIndex"]):
            print(f"   {'shown ' if i['sceneItemEnabled'] else 'hidden'}  "
                  f"{i['sourceName']}  ({i.get('inputKind') or 'scene'})")


def main():
    how = sys.argv[1] if len(sys.argv) > 1 else "--check"
    if how == "--sound-back":
        return sound_back(float(sys.argv[2]))
    if how not in ("--check", "--rehearse", "--live-test"):
        return print(__doc__)
    try:
        cl = connect()
    except Exception as e:
        return print(f"OBS isn't open, or its WebSocket is off ({type(e).__name__}).")
    cfg = load()
    if how == "--check":
        show_names(cl)
        print()
    try:
        check(cl, cfg)
    except Problem as e:
        return print(f"NOT READY: {e}")
    print("READY: the names in golive_settings.ini are all there.")
    if how == "--check":
        return
    if how == "--live-test":
        print("\nThis STARTS A REAL STREAM to whatever is picked in OBS under "
              "Manage Broadcast.\nFor a test, that must be a PRIVATE stream, "
              "not one of the race streams.")
        if input("Type PRIVATE and press Enter to go: ").strip() != "PRIVATE":
            return print("Nothing started.")
    else:
        print("Rehearsal: OBS won't stream. Watch the OBS window.")
    g = GoLive(sim=True)
    g.cfg = cfg
    g.go(stream=how == "--live-test")
    if g.state == "done" and how == "--live-test":
        print("\nThe stream is still running. Stop it in OBS when you're done.")


if __name__ == "__main__":
    main()
