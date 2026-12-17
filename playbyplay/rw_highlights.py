"""Merlin's highlight segment: plays the last race's clips through OBS.

The caster calls HighlightShow.maybe_start() during quiet practice (or
qualifying). It speaks a short look-back built from that race's Caster log,
switches OBS to the "RW Highlights" scene, plays each video in the newest race
folder, then switches back to the scene that was on before.

OBS is controlled through its built-in WebSocket server (Tools > WebSocket
Server Settings). Setup is one launcher: "9 - Set up OBS highlights.bat".
"""
import configparser
import os
import re
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "obs_settings.ini")
SCENE = "RW Highlights"
SOURCE = "RW Highlight Clip"
VIDEO_EXT = (".mkv", ".mp4", ".mov", ".flv", ".webm")
MAX_CLIPS = 8
CALL_EARLY = 2.5          # live calls come a moment after the action
MAX_SECONDS = 300            # keep the segment to about five minutes


LOG = os.path.join(HERE, "highlights_log.txt")


def hlog(text):
    """What happened in OBS, step by step, for troubleshooting."""
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")
    except OSError:
        pass


def obs_report(cl):
    try:
        hlog(f"OBS {cl.get_version().obs_version}, studio mode "
             f"{cl.get_studio_mode_enabled().studio_mode_enabled}, program "
             f"'{cl.get_current_program_scene().current_program_scene_name}'")
        items = cl.get_scene_item_list(SCENE).scene_items
        for it in items:
            tr = cl.get_scene_item_transform(SCENE, it["sceneItemId"]).scene_item_transform
            hlog(f"  item {it.get('sourceName')} kind={it.get('inputKind')} "
                 f"enabled={it.get('sceneItemEnabled')} pos=({tr.get('positionX')},"
                 f"{tr.get('positionY')}) size=({tr.get('width')}x{tr.get('height')}) "
                 f"bounds={tr.get('boundsType')} {tr.get('boundsWidth')}x"
                 f"{tr.get('boundsHeight')} scale=({tr.get('scaleX')},{tr.get('scaleY')})")
        v = cl.get_video_settings()
        hlog(f"  canvas {v.base_width}x{v.base_height}")
    except Exception as e:
        hlog(f"  (report failed: {e!r})")


def load():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(SETTINGS, encoding="utf-8")
    return dict(cp["obs"]) if cp.has_section("obs") else {}


def save(values):
    cp = configparser.ConfigParser(interpolation=None)
    cp["obs"] = values
    with open(SETTINGS, "w", encoding="utf-8") as f:
        cp.write(f)


def connect(cfg=None):
    import obsws_python as obs
    cfg = cfg or load()
    return obs.ReqClient(host=cfg.get("host", "localhost"),
                         port=int(cfg.get("port", 4455)),
                         password=cfg.get("password", ""), timeout=5)


def ensure_scene(cl):
    """Make the highlights scene and its video source if they aren't there."""
    scenes = [s["sceneName"] for s in cl.get_scene_list().scenes]
    if SCENE not in scenes:
        cl.create_scene(SCENE)
    inputs = [i["inputName"] for i in cl.get_input_list().inputs]
    if SOURCE not in inputs:
        item = cl.create_input(SCENE, SOURCE, "ffmpeg_source",
                               {"local_file": "", "looping": False,
                                "restart_on_activate": False,
                                "close_when_inactive": True}, True)
        v = cl.get_video_settings()
        cl.set_scene_item_transform(SCENE, item.scene_item_id, {
            "positionX": 0, "positionY": 0,
            "boundsType": "OBS_BOUNDS_SCALE_INNER",
            "boundsWidth": v.base_width, "boundsHeight": v.base_height})


def setup():
    print("In OBS: Tools > WebSocket Server Settings.")
    print("  1. Tick 'Enable WebSocket server'.")
    print("  2. Click 'Show Connect Info', then 'Copy' next to the password.")
    print("  3. Click OK.\n")
    pw = input("Right-click here to paste the password, then press Enter:\n> ").strip()
    cfg = {"host": "localhost", "port": "4455", "password": pw,
           "enabled": "yes"}
    try:
        cl = connect(cfg)
        ensure_scene(cl)
    except Exception as e:
        print(f"\nCouldn't reach OBS ({e}).\nIs OBS open, and is the WebSocket "
              "server ticked? Then run this again.")
        return
    save(cfg)
    print(f"\nConnected. I added a scene called '{SCENE}' to OBS for the clips.")
    print("Merlin will play the last race's highlights during practice.")


# ------------------------------------------------------------ the race log

def race_folders():
    root = os.path.join(HERE, "Highlights")
    if not os.path.isdir(root):
        return []
    out = []
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if not os.path.isdir(path):
            continue
        clips = sorted(f for f in os.listdir(path)
                       if f.lower().endswith(VIDEO_EXT))
        if clips:
            newest = max(os.path.getmtime(os.path.join(path, c)) for c in clips)
            out.append((name[:10], newest, name, path, clips))
    out.sort()               # by the date in the name, then newest clips
    return [(n, p, c) for _, _, n, p, c in out]


def folder_info(path):
    """What the first line of a race's Caster log says about its series:
    {'Cars': ..., 'Season': ..., 'Day': ...}, or {} for older logs."""
    try:
        with open(os.path.join(path, "Caster log.txt"), encoding="utf-8",
                  errors="ignore") as f:
            first = f.readline().strip()
    except OSError:
        return {}
    if not first.startswith("Cars: "):
        return {}
    out = {}
    for part in first.split(" | "):
        k, _, v = part.partition(": ")
        out[k] = v
    return out


def same_series(folders, s):
    """Last race of the same series: same iRacing league season first, then
    the same cars, then the same weekday (Piston Cup Saturdays, Open Wheel
    midweek). Seasons and cars change, so each is only a hint."""
    season = str(getattr(s, "season_id", 0) or "")
    cars = getattr(s, "car_kind", "")
    day = time.strftime("%A")
    tests = [lambda i: season and i.get("Season") == season,
             lambda i: cars and i.get("Cars") == cars,
             lambda i: i.get("Day") == day]
    infos = [(f, folder_info(f[1])) for f in folders]
    if getattr(s, "league", False):
        # League night: only that series' own races, never a test session.
        # No match (e.g. the first night with Merlin) = no highlights.
        infos = [(f, i) for f, i in infos if " Test" not in f[0][10:16]]
        tests = tests[:2]
    for test in tests:
        hits = [f for f, i in infos if test(i)]
        if hits:
            return hits
    return [] if getattr(s, "league", False) else folders


def summary(folder_name, path):
    """A short look-back built from that race's Caster log."""
    m = re.search(r" at (.+)$", folder_name)
    track = m.group(1) if m else "our last race"
    lines = []
    log = os.path.join(path, "Caster log.txt")
    if os.path.exists(log):
        with open(log, encoding="utf-8", errors="ignore") as f:
            lines = f.read().splitlines()
    podium = next((l for l in reversed(lines) if "Podium:" in l), "")
    leads = sum(1 for l in lines if "NEW LEADER" in l or "takes P1" in l
                or "into the lead" in l)
    wrecks = sum(1 for l in lines if re.search(
        r"CONTACT!|They've touched|that's a hit|Bump and grind|coming together"
        r"|trade paint|Big hit|made contact|that hurts|takes a 4x", l))
    names = re.findall(r"P\d ([^|.]+?)(?= \||\.)", podium)
    text = f"Before we go on, let's look back at last time out at {track}."
    if names:
        text += f" {names[0].strip()} took the win"
        if len(names) >= 3:
            text += f", with {names[1].strip()} and {names[2].strip()} on the podium"
        text += "."
    if leads:
        text += f" The lead changed hands {leads} times"
        text += f", and there were {wrecks} bits of contact." if wrecks else "."
    text += " Here are the highlights."
    return track, text


def clip_intro(filename):
    """If Ron named the clip (e.g. 'Lap 8 lead change.mkv'), say the name.
    OBS's own timestamp names are skipped."""
    base = os.path.splitext(filename)[0]
    left = re.sub(r"(?i)^replay\b|\d{4}-\d\d-\d\d[ _T]\d\d[-.:]\d\d[-.:]\d\d",
                  "", base)
    if re.fullmatch(r"[\d\- _:.]*", left):
        return ""
    return base.replace("_", " ")



# ------------------------------------------------- what each clip shows
#
# While the caster runs it writes "Merlin replay notes.txt" into the
# Highlights folder: once a second, the clock time and where the replay (or the live
# race) is. A clip's OBS name gives the clock time it was recorded, so the
# notes tell which part of the race it shows, and the Caster log tells what
# Merlin called at that moment.

NOTES = "Merlin replay notes.txt"
LEAD_INS = ["Take a look at this one.", "Here's another moment from that race.",
            "Keep an eye on this one.", "Here's a good one.", "Watch this."]


def read_notes(path=None):
    """Kept in the Highlights folder itself, since a saved replay can be
    opened any day after the race."""
    out = []
    try:
        with open(os.path.join(HERE, "Highlights", NOTES), encoding="utf-8") as f:
            for line in f:
                p = line.split()
                if 3 <= len(p) <= 5:       # + live flag, + car on camera
                    try:
                        out.append((float(p[0]), int(p[1]), float(p[2]),
                                    len(p) > 3 and p[3] == "L",
                                    p[4].replace("_", " ") if len(p) > 4 else ""))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def read_calls(path):
    """(session #, session seconds, lap text, call) from the Caster log.
    Only lines written since the log carried the session number."""
    out = []
    try:
        with open(os.path.join(path, "Caster log.txt"), encoding="utf-8",
                  errors="ignore") as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    for line in lines:
        if not line[:4].strip():                # skip unstarred filler
            continue
        m = re.search(r"lap (\S+)\s+(.*?)\s+\[#(\d+) (\d+):(\d\d):(\d\d)\]$",
                      line)                      # since 2026-12-17
        if m:
            lap, text, num, h, mi, se = m.groups()
            lap = lap if lap.isdigit() else ""
        else:
            m = re.search(r"session (\d+):(\d\d):(\d\d) #(\d+)\s+(.*)$", line)
            if not m:
                continue
            h, mi, se, num, text = m.groups()
            lap = re.search(r"lap (\d+)", line[:60])
            lap = lap.group(1) if lap else ""
        out.append((int(num), int(h) * 3600 + int(mi) * 60 + int(se),
                    lap, text.strip()))
    return out


def clip_window(filename, seconds):
    """Clock times (start, end) the clip covers, from OBS's file name.
    Recordings are named when they start, replay-buffer saves when they end."""
    m = re.search(r"(\d{4})-(\d\d)-(\d\d)[ _T](\d\d)[-.:](\d\d)[-.:](\d\d)",
                  filename)
    if not m:
        return None
    t = time.mktime(tuple(int(x) for x in m.groups()) + (0, 0, -1))
    if filename.lower().startswith("replay"):
        return t - seconds, t
    return t, t + seconds


def recorded_live(notes, start, end):
    """True if the clip was saved during the live race (OBS replay buffer):
    Merlin's own voice is already on it, so he mustn't talk over himself."""
    inside = [n[3] for n in notes if start <= n[0] <= end]
    return bool(inside) and sum(inside) > len(inside) / 2


def mentions(text, names):
    """Does a call name one of these drivers (full, first, last or nickname)?"""
    import rw_caster
    words = set(re.findall(r"[\w'-]+", text.lower()))
    low = text.lower()
    for full in names:
        parts = full.lower().split()
        nick = rw_caster.nicknames().get(" ".join(parts), "").lower()
        if full.lower() in low or (nick and nick in low):
            return True
        if parts and (parts[0] in words or parts[-1] in words):
            return True
    return False


def match_calls(notes, calls, start, end):
    """Calls that happen inside the clip, as (seconds into clip, lap, text)."""
    found = []
    seen = set()
    for (w0, n0, r0, *_), (w1, n1, r1, *_) in zip(notes, notes[1:]):
        if w1 < start - 2 or w0 > end or n0 != n1 or not 0 < r1 - r0 < 6:
            continue                              # skip jumps in the replay
        for i, (num, t, lap, text) in enumerate(calls):
            if i in seen or num != n0 or not r0 <= t <= r1:
                continue
            at = w0 + (t - r0) / (r1 - r0) * (w1 - w0) - start
            if -1 <= at <= end - start:
                seen.add(i)
                found.append((max(at, 0.0), lap, text))
    found.sort()
    # Only what's on screen: if we know which car the camera showed, keep the
    # calls that mention it (a lead change up front isn't in a midfield clip).
    cams = {n[4] for n in notes if len(n) > 4 and n[4] and start <= n[0] <= end}
    if cams:
        found = [f for f in found if mentions(f[2], cams)]
    keep = []                                     # at most 3, 4s apart
    for f in found:
        if len(keep) < 3 and (not keep or f[0] - keep[-1][0] >= 4):
            keep.append(f)
    return keep

# ------------------------------------------- going back without the intro

def _videos_in(cl, scene, depth=0):
    """Names of the video/media sources in a scene (and scenes inside it)."""
    out = []
    try:
        items = cl.get_scene_item_list(scene).scene_items
    except Exception:
        try:
            items = cl.get_group_scene_item_list(scene).scene_items
        except Exception:
            return out
    for it in items:
        kind = it.get("inputKind") or ""
        name = it.get("sourceName")
        if kind in ("ffmpeg_source", "vlc_source"):
            out.append((name, kind))
        elif depth < 3 and (it.get("isGroup")
                            or it.get("sourceType") == "OBS_SOURCE_TYPE_SCENE"):
            out += _videos_in(cl, name, depth + 1)
    return out


def idle_videos(cl, scene):
    """Videos in the live scene that aren't playing right now, like an intro
    that already ran. They must not start over when we switch back."""
    idle = []
    for name, kind in _videos_in(cl, scene):
        try:
            state = cl.get_media_input_status(name).media_state
        except Exception:
            continue
        if state != "OBS_MEDIA_STATE_PLAYING":
            idle.append((name, kind))
    return idle


def return_quietly(cl, scene, idle):
    """Switch back to Ron's scene without his intro (or any video that had
    finished) starting over: mute it, switch, stop it, unmute it."""
    muted = []
    for name, _ in idle:
        try:
            if not cl.get_input_mute(name).input_muted:
                cl.set_input_mute(name, True)
                muted.append(name)
        except Exception:
            pass
    cl.set_current_program_scene(scene)
    end = time.time() + 2.0
    while time.time() < end:
        for name, _ in idle:
            try:
                if (cl.get_media_input_status(name).media_state
                        == "OBS_MEDIA_STATE_PLAYING"):
                    cl.trigger_media_input_action(
                        name, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP")
            except Exception:
                pass
        time.sleep(0.05)
    for name in muted:
        try:
            cl.set_input_mute(name, False)
        except Exception:
            pass


# ------------------------------------------------------------ the segment

def _on_console_close(fn):
    """Windows: run fn when the black window is closed with the X."""
    if os.name != "nt":
        return
    try:
        import ctypes
        HANDLER = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

        def handler(event):
            try:
                fn()
            except Exception:
                pass
            return 0                       # let Windows carry on closing
        _on_console_close.keep = HANDLER(handler)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(_on_console_close.keep, True)
    except Exception:
        pass


class HighlightShow:
    def __init__(self, say, post, wait_quiet):
        self.say, self.post, self.wait_quiet = say, post, wait_quiet
        self.cfg = load()
        self.enabled = self.cfg.get("enabled") == "yes"
        self.done_tonight = False
        self.running = False
        self._back = None          # (scene, idle videos) while clips are on air
        import atexit
        atexit.register(self.stop)
        _on_console_close(self.stop)

    def maybe_start(self, s, current_folder, quiet_for):
        """Start once a night, in practice (or qualifying if there's no
        practice), when the track has been quiet for a bit."""
        if not self.enabled or self.done_tonight or self.running:
            return False
        if s.kind not in ("practice", "qualify") or s.in_replay:
            return False
        warmup = getattr(s, "warmup", False)
        if getattr(s, "warmup_ahead", False) and not warmup:
            return False          # heat nights: save it for the warmup
        if warmup:                # short break before the feature: go now
            if s.t < 5:
                return False
        elif s.kind == "practice" and s.t < 120:
            return False
        elif quiet_for < 30:
            return False
        folders = [f for f in race_folders() if f[0] != current_folder]
        folders = same_series(folders, s)  # Open Wheel nights show Open Wheel
        if not folders:
            self.done_tonight = True
            return False
        self.done_tonight = True
        self.running = True
        self.max_clips = 5 if warmup else MAX_CLIPS   # fits a 3 minute warmup
        threading.Thread(target=self._run, args=(folders[-1], s.kind),
                         daemon=True).start()
        return True

    def _run(self, folder, kind):
        name, path, clips = folder
        cl = None
        before = None
        try:
            hlog(f"--- start: folder '{name}', {len(clips)} clips")
            cl = connect(self.cfg)
            ensure_scene(cl)
            obs_report(cl)
            track, intro = summary(name, path)
            self.post(f"📺 Highlights from last time at {track}, coming up!")
            self.say(intro)
            self.wait_quiet()
            before = cl.get_current_program_scene().current_program_scene_name
            idle = idle_videos(cl, before)
            cl.set_current_program_scene(SCENE)
            self._back = (before, idle)
            hlog(f"switched from '{before}' to '{SCENE}', now "
                 f"'{cl.get_current_program_scene().current_program_scene_name}'")
            start = time.time()
            notes, calls = read_notes(path), read_calls(path)
            self.lead = 0
            for n, clip in enumerate(clips[:getattr(self, "max_clips", MAX_CLIPS)]):
                if time.time() - start > MAX_SECONDS:
                    break
                self._play(cl, path, clip, notes, calls)
            self.say(f"And that's the look back at {track}. Back to {kind} "
                     "we go!")
        except Exception as e:
            import traceback
            hlog("ERROR " + traceback.format_exc())
            print(f"  (Highlights couldn't run: {e})")
        finally:
            try:
                if cl and self._back:
                    self._back = None
                    return_quietly(cl, before, idle)
            except Exception:
                pass
            self.running = False

    def stop(self):
        """Merlin was closed mid-segment: put Ron's scene back."""
        back, self._back = self._back, None
        if not back:
            return
        try:
            cl = connect(self.cfg)
            try:
                cl.trigger_media_input_action(
                    SOURCE, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP")
            except Exception:
                pass
            cl.set_current_program_scene(back[0])
            hlog(f"stopped early, back to '{back[0]}'")
        except Exception as e:
            hlog(f"stopped early, couldn't restore scene: {e!r}")

    def _play(self, cl, folder, clip, notes, calls):
        A = "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_"
        cl.set_input_settings(SOURCE, {"local_file": os.path.join(folder, clip)},
                              True)
        time.sleep(0.5)
        cl.trigger_media_input_action(SOURCE, A + "RESTART")
        time.sleep(0.3)
        cl.trigger_media_input_action(SOURCE, A + "PAUSE")   # hold 1st frame
        dur = 0
        for _ in range(10):
            dur = cl.get_media_input_status(SOURCE).media_duration or 0
            if dur:
                break
            time.sleep(0.2)
        try:
            full = os.path.join(folder, clip)
            st0 = cl.get_media_input_status(SOURCE)
            set_now = cl.get_input_settings(SOURCE).input_settings.get("local_file")
            hlog(f"clip {clip}: exists={os.path.exists(full)} "
                 f"size={os.path.getsize(full) if os.path.exists(full) else 0} "
                 f"state={st0.media_state} duration={dur} source_file={set_now}")
        except Exception as e:
            hlog(f"clip {clip}: (status failed: {e!r})")
        win = clip_window(clip, dur / 1000) if dur else None
        live = bool(win) and recorded_live(notes, *win)
        lines = match_calls(notes, calls, *win) if win and not live else []

        intro = clip_intro(clip)
        if not intro and lines and lines[0][1]:
            intro = f"Lap {lines[0][1]}."
        if not intro and not lines and not live:
            intro = LEAD_INS[self.lead % len(LEAD_INS)]
            self.lead += 1
        if intro:
            self.say(intro)
            self.wait_quiet()
        cl.trigger_media_input_action(SOURCE, A + "PLAY")

        limit = time.time() + 120             # no single clip longer than 2 min
        while time.time() < limit:
            st = cl.get_media_input_status(SOURCE)
            cur = (st.media_cursor or 0) / 1000
            while lines and cur >= lines[0][0] - CALL_EARLY:
                self.say(lines.pop(0)[2])     # call it as it happens
            if st.media_state in ("OBS_MEDIA_STATE_ENDED",
                                  "OBS_MEDIA_STATE_STOPPED",
                                  "OBS_MEDIA_STATE_ERROR"):
                hlog(f"  ended: {st.media_state} at {cur:.1f}s")
                break
            d = st.media_duration or 0
            if d and st.media_cursor and st.media_cursor >= d - 150:
                break
            time.sleep(0.25)
        self.wait_quiet(15)


def back_to_my_scene():
    """Put OBS back on the scene Ron was on before the highlights."""
    scene = None
    try:
        with open(LOG, encoding="utf-8", errors="ignore") as f:
            for line in f:
                m = re.search(r"switched from '(.+?)' to", line)
                if m:
                    scene = m.group(1)
    except OSError:
        pass
    cl = connect()
    names = [x["sceneName"] for x in cl.get_scene_list().scenes]
    if scene not in names:
        scene = next((n for n in names if n != SCENE), None)
    if not scene:
        print("Couldn't find your scene in OBS.")
        return
    try:
        cl.trigger_media_input_action(SOURCE,
                                      "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP")
    except Exception:
        pass
    cl.set_current_program_scene(scene)
    print(f"OBS is back on '{scene}'.")


if __name__ == "__main__":
    import sys
    if "--back" in sys.argv:
        back_to_my_scene()
