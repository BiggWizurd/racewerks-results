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
MAX_SECONDS = 300            # keep the segment to about five minutes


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
            out.append((name, path, clips))
    return sorted(out)                       # names start with the date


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
    wrecks = sum(1 for l in lines if "CONTACT!" in l)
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
    if re.fullmatch(r"[\d\- _:]+", base):
        return ""
    return base.replace("_", " ")


# ------------------------------------------------------------ the segment

class HighlightShow:
    def __init__(self, say, post, wait_quiet):
        self.say, self.post, self.wait_quiet = say, post, wait_quiet
        self.cfg = load()
        self.enabled = self.cfg.get("enabled") == "yes"
        self.done_tonight = False
        self.running = False

    def maybe_start(self, s, current_folder, quiet_for):
        """Start once a night, in practice (or qualifying if there's no
        practice), when the track has been quiet for a bit."""
        if not self.enabled or self.done_tonight or self.running:
            return False
        if s.kind not in ("practice", "qualify") or s.in_replay:
            return False
        if s.kind == "practice" and s.t < 120:
            return False
        if quiet_for < 30:
            return False
        folders = [f for f in race_folders() if f[0] != current_folder]
        if not folders:
            self.done_tonight = True
            return False
        self.done_tonight = True
        self.running = True
        threading.Thread(target=self._run, args=(folders[-1], s.kind),
                         daemon=True).start()
        return True

    def _run(self, folder, kind):
        name, path, clips = folder
        cl = None
        before = None
        try:
            cl = connect(self.cfg)
            ensure_scene(cl)
            track, intro = summary(name, path)
            self.post(f"📺 Highlights from last time at {track}, coming up!")
            self.say(intro)
            self.wait_quiet()
            before = cl.get_current_program_scene().current_program_scene_name
            cl.set_current_program_scene(SCENE)
            start = time.time()
            for n, clip in enumerate(clips[:MAX_CLIPS]):
                if time.time() - start > MAX_SECONDS:
                    break
                line = clip_intro(clip)
                if line:
                    self.say(line)
                    self.wait_quiet()
                self._play(cl, os.path.join(path, clip))
            self.say(f"And that's the look back at {track}. Back to {kind} "
                     "we go!")
        except Exception as e:
            print(f"  (Highlights couldn't run: {e})")
        finally:
            try:
                if cl and before:
                    cl.set_current_program_scene(before)
            except Exception:
                pass
            self.running = False

    def _play(self, cl, path):
        cl.set_input_settings(SOURCE, {"local_file": path}, True)
        time.sleep(0.5)
        cl.trigger_media_input_action(
            SOURCE, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_RESTART")
        time.sleep(1.0)
        limit = time.time() + 120             # no single clip longer than 2 min
        while time.time() < limit:
            st = cl.get_media_input_status(SOURCE)
            if st.media_state in ("OBS_MEDIA_STATE_ENDED",
                                  "OBS_MEDIA_STATE_STOPPED",
                                  "OBS_MEDIA_STATE_ERROR"):
                break
            dur, cur = st.media_duration or 0, st.media_cursor or 0
            if dur and cur >= dur - 150:
                break
            time.sleep(0.4)
