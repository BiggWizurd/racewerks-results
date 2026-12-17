"""RaceWerks Button Box

A small always-on-top window that drives iRacing's spectator camera and
replay, so the iRacing overlay never has to appear on stream.

    py rw_buttonbox.py          connect to iRacing on this PC
    py rw_buttonbox.py --demo   try the buttons without iRacing

Uses the iRacing SDK broadcast messages (camera switch, replay speed,
replay search) and live telemetry (clock, laps, camera, car).
"""

import argparse
import configparser
import os
import re
import sys
import time

try:
    import tkinter as tk
    from tkinter import ttk
except ImportError:
    sys.exit("This Python has no tkinter. Reinstall Python from python.org "
             "with the default options.")

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "buttonbox_settings.ini")

MAX_SPEED = 16          # iRacing's fastest replay speed
FPS = 60                # replay frames per second

# iRacing "focus" modes, sent in place of a car number (irsdk_csMode)
FOCUS_INCIDENT = -3
FOCUS_LEADER = -2
FOCUS_EXCITING = -1

# Replay search modes (irsdk_RpySrchMode)
SRCH_TO_END = 1
SRCH_PREV_LAP = 4
SRCH_NEXT_LAP = 5
SRCH_PREV_INCIDENT = 8
SRCH_NEXT_INCIDENT = 9


LOG = os.path.join(HERE, "buttonbox_log.txt")


def log(text):
    """Short log of what the box sent and what iRacing showed after."""
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 200_000:
            os.replace(LOG, LOG + ".old")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + text + "\n")
    except OSError:
        pass


def fail(message):
    """Show a problem in a pop-up (the launcher hides the console)."""
    try:
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("RaceWerks Button Box", message)
    finally:
        sys.exit(message)


def clean_name(name):
    """iRacing adds numbers to duplicate names (Gomez5); drop them."""
    return re.sub(r"\d+$", "", name or "").strip() or name


def parse_secs(text):
    """'900.0000 sec' -> 900.0; 'unlimited' -> None."""
    m = re.match(r"\s*([\d.]+)", str(text or ""))
    return float(m.group(1)) if m else None


def parse_laps(value):
    try:
        n = int(str(value).strip())
        return n if 0 < n < 10000 else None
    except ValueError:
        return None


def clock(secs):
    secs = max(0, int(secs))
    h, rest = divmod(secs, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ---------------------------------------------------------------- Merlin log

HIGHLIGHTS = os.path.join(HERE, "Highlights")
MOMENT_RE = re.compile(
    r"^(?P<tag>CLIP|\*{1,3})?\s*(?P<clock>\d\d:\d\d:\d\d)\s+(?P<where>.*?)\s*"
    r"session (?P<h>\d+):(?P<m>\d\d):(?P<s>\d\d) #(?P<num>\d+)\s+(?P<text>.*)$")


def newest_caster_log():
    """The most recently written Highlights/<race folder>/Caster log.txt."""
    best = None
    try:
        for name in os.listdir(HIGHLIGHTS):
            f = os.path.join(HIGHLIGHTS, name, "Caster log.txt")
            if os.path.isfile(f) and (best is None or
                                      os.path.getmtime(f) > os.path.getmtime(best)):
                best = f
    except OSError:
        pass
    return best


def read_moments(path, everything=False):
    """[(session_num, session_secs, lap_text, text, tag)] from a Merlin log."""
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    for line in lines:
        m = MOMENT_RE.match(line)
        if not m:
            continue
        tag = m.group("tag") or ""
        if not everything and tag not in ("CLIP", "***"):
            continue
        secs = int(m.group("h")) * 3600 + int(m.group("m")) * 60 + int(m.group("s"))
        where = m.group("where").split("|")[0].strip()
        if not where.startswith("lap"):
            where = ""
        out.append((int(m.group("num")), secs, where, m.group("text").strip(), tag))
    return out


# ---------------------------------------------------------------- iRacing

class Iracing:
    """Reads iRacing's telemetry and sends it camera/replay commands."""

    demo = False

    def __init__(self):
        try:
            import irsdk
        except ImportError:
            fail("pyirsdk is not installed. Double-click install.bat first.")
        self.ir = irsdk.IRSDK()
        self.connected = False

    # -- reading
    def read(self):
        ir = self.ir
        if not self.connected:
            if ir.startup() and ir.is_initialized and ir.is_connected:
                self.connected = True
            else:
                return None
        if not (ir.is_initialized and ir.is_connected):
            ir.shutdown()
            self.connected = False
            return None
        ir.freeze_var_buffer_latest()
        try:
            names = ("CamCarIdx", "CamGroupNumber", "ReplayPlaySpeed",
                     "ReplayPlaySlowMotion", "ReplayFrameNumEnd",
                     "ReplaySessionTime", "ReplaySessionNum", "SessionNum",
                     "SessionTime", "CarIdxLap", "CarIdxLapCompleted",
                     "CarIdxPosition", "SessionState",
                     "CarIdxLapDistPct", "IsReplayPlaying")
            t = {n: ir[n] for n in names}
        finally:
            ir.unfreeze_var_buffer_latest()
        t["SessionInfo"] = ir["SessionInfo"] or {}
        t["DriverInfo"] = ir["DriverInfo"] or {}
        t["CameraInfo"] = ir["CameraInfo"] or {}
        return t

    # -- commands
    def camera(self, car, group):
        """car: car number as text ('07') or a FOCUS_* mode."""
        if isinstance(car, int) and car < 0:
            # Hand the car choice to iRacing's director (Most Exciting,
            # Leader, Incidents). Send it both ways the SDK accepts so
            # iRacing keeps following its own pick, not the last driver.
            self._send(0, car, group)   # CamSwitchPos
            self._send(1, car, group)   # CamSwitchNum
        else:
            self.ir.cam_switch_num(car, group, 0)
        log(f"camera car={car} group={group}")

    def _send(self, msg, var1, var2=0, var3=0):
        """Broadcast an SDK message with each value packed as 16 bits."""
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        if not hasattr(self, "_msg_id"):
            self._msg_id = user32.RegisterWindowMessageW("IRSDK_BROADCASTMSG")
        wparam = (msg & 0xFFFF) | ((var1 & 0xFFFF) << 16)
        lparam = (var2 & 0xFFFF) | ((var3 & 0xFFFF) << 16)
        user32.SendNotifyMessageW(wintypes.HWND(0xFFFF), wintypes.UINT(self._msg_id),
                                  wintypes.WPARAM(wparam), wintypes.LPARAM(lparam))

    def speed(self, speed):
        self.ir.replay_set_play_speed(speed, False)

    def search(self, mode):
        self.ir.replay_search(mode)

    def jump_to(self, session_num, session_time):
        self.ir.replay_search_session_time(session_num, int(session_time * 1000))


class DemoIracing:
    """A pretend iRacing session, so the box can be tried with no sim."""

    demo = True
    connected = True

    NAMES = ["Ron Giovo", "Alex Bishop", "Vinny Russo", "Shane Winemiller",
             "Frankie Spaulding", "Michael Mooney", "Austin Ahlman",
             "Michelle Giovo", "Tom Hardy", "Ken Block"]
    GROUPS = ["Nose", "Gearbox", "Roll Bar", "LF Susp", "Chase", "Far Chase",
              "Cockpit", "Blimp", "Chopper", "TV1", "TV2", "TV3", "Scenic"]

    def __init__(self):
        self.start = time.time()
        self.live_t = 0.0           # live session time
        self.rp_t = 0.0             # replay session time
        self.spd = 1
        self.last = time.time()
        self.cam_car = 0
        self.group = 10
        self.focus = FOCUS_EXCITING
        self.laptime = [62 + i * 0.6 for i in range(len(self.NAMES))]

    def _tick(self):
        now = time.time()
        dt, self.last = now - self.last, now
        self.live_t += dt * 3       # demo runs 3x real time
        self.rp_t = min(self.live_t, max(0.0, self.rp_t + dt * 3 * self.spd))
        if self.rp_t >= self.live_t and self.spd > 1:
            self.spd = 1

    def _laps(self, t):
        return [t / lt for lt in self.laptime]

    def read(self):
        self._tick()
        prog = self._laps(self.rp_t)
        order = sorted(range(len(prog)), key=lambda i: -prog[i])
        pos = [0] * len(prog)
        for p, i in enumerate(order, 1):
            pos[i] = p
        if self.focus == FOCUS_LEADER:
            self.cam_car = order[0]
        elif self.focus in (FOCUS_EXCITING, FOCUS_INCIDENT):
            self.cam_car = order[int(self.rp_t / 20) % 4 + 1]
        behind = int((self.live_t - self.rp_t) * FPS)
        return {
            "CamCarIdx": self.cam_car, "CamGroupNumber": self.group,
            "ReplayPlaySpeed": self.spd, "ReplayPlaySlowMotion": False,
            "ReplayFrameNumEnd": behind, "ReplaySessionTime": self.rp_t,
            "ReplaySessionNum": 2, "SessionNum": 2,
            "SessionTime": self.live_t,
            "CarIdxLap": [int(p) + 1 for p in prog],
            "CarIdxLapCompleted": [int(p) for p in prog],
            "CarIdxPosition": pos,
            "CarIdxLapDistPct": [p % 1 for p in prog],
            "IsReplayPlaying": True,
            "SessionInfo": {"Sessions": [
                {"SessionNum": 0, "SessionType": "Practice", "SessionName": "PRACTICE",
                 "SessionTime": "900.0000 sec", "SessionLaps": "unlimited"},
                {"SessionNum": 1, "SessionType": "Lone Qualify", "SessionName": "QUALIFY",
                 "SessionTime": "600.0000 sec", "SessionLaps": "unlimited"},
                {"SessionNum": 2, "SessionType": "Race", "SessionName": "HEAT 1",
                 "SessionTime": "1200.0000 sec", "SessionLaps": "12"},
                {"SessionNum": 3, "SessionType": "Race", "SessionName": "FEATURE",
                 "SessionTime": "2700.0000 sec", "SessionLaps": "unlimited"}]},
            "DriverInfo": {"Drivers": [
                {"CarIdx": i, "UserName": n, "CarNumber": str(i * 7 + 3),
                 "CarIsPaceCar": 0, "IsSpectator": 0}
                for i, n in enumerate(self.NAMES)]},
            "CameraInfo": {"Groups": [
                {"GroupNum": i + 1, "GroupName": g}
                for i, g in enumerate(self.GROUPS)]},
        }

    def camera(self, car, group):
        self.group = group
        if isinstance(car, int) and car < 0:
            self.focus = car
            return
        self.focus = None
        for i in range(len(self.NAMES)):
            if str(i * 7 + 3) == str(car):
                self.cam_car = i

    def speed(self, speed):
        self.spd = speed

    def search(self, mode):
        if mode == SRCH_TO_END:
            self.rp_t, self.spd = self.live_t, 1
        elif mode == SRCH_PREV_LAP:
            self.rp_t = max(0.0, self.rp_t - 62)
        elif mode == SRCH_NEXT_LAP:
            self.rp_t = min(self.live_t, self.rp_t + 62)
        elif mode == SRCH_PREV_INCIDENT:
            self.rp_t = max(0.0, self.rp_t - 45)
        elif mode == SRCH_NEXT_INCIDENT:
            self.rp_t = min(self.live_t, self.rp_t + 45)

    def jump_to(self, session_num, session_time):
        self.rp_t = max(0.0, min(self.live_t, session_time))


# ---------------------------------------------------------------- window

BG = "#12161d"
PANEL = "#1b212b"
BTN = "#2a3240"
BTN_HOT = "#3a4558"
ACCENT = "#ff7a1a"          # RaceWerks orange
LIVE_RED = "#e63946"
TEXT = "#e8ecf2"
DIM = "#8a95a8"


class ButtonBox(tk.Tk):
    def __init__(self, sim):
        super().__init__()
        self.sim = sim
        self.cfg = configparser.ConfigParser()
        self.cfg.read(SETTINGS)
        self.data = None
        self.groups = []            # [(num, name)]
        self.drivers = []           # [dict(idx, num, name)] sorted by position
        self.focus_mode = FOCUS_EXCITING   # Ron normally runs Most Exciting
        self.sent_speed = None
        self.sent_at = 0.0

        self.title("RaceWerks Button Box" + ("  (demo)" if sim.demo else ""))
        self.configure(bg=BG)
        self.resizable(False, False)
        self.attributes("-topmost", True)
        geo = self.cfg.get("window", "position", fallback="")
        if re.fullmatch(r"[+-]\d+[+-]\d+", geo):
            self.geometry(geo)
        self.protocol("WM_DELETE_WINDOW", self.quit_box)

        self._style()
        self._build()
        self.after(50, self._apply_no_focus)
        self.after(100, self.tick)

    # ---- layout
    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("TCombobox", fieldbackground=PANEL, background=BTN,
                    foreground=TEXT, arrowcolor=TEXT, bordercolor=BTN)
        s.map("TCombobox", fieldbackground=[("readonly", PANEL)],
              foreground=[("readonly", TEXT)],
              selectbackground=[("readonly", PANEL)],
              selectforeground=[("readonly", TEXT)])
        self.option_add("*TCombobox*Listbox.background", PANEL)
        self.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.font", ("Segoe UI", 10))

    def _btn(self, parent, text, cmd, width=4, big=False, color=BTN):
        b = tk.Button(parent, text=text, command=cmd, width=width,
                      font=("Segoe UI Symbol", 13 if big else 10, "bold"),
                      bg=color, fg=TEXT, activebackground=BTN_HOT,
                      activeforeground=TEXT, relief="flat", bd=0,
                      highlightthickness=0, cursor="hand2", takefocus=0)
        b.bind("<Enter>", lambda e: b.configure(bg=BTN_HOT))
        b.bind("<Leave>", lambda e: b.configure(bg=b.base))
        b.base = color
        return b

    def _set_base(self, b, color):
        if b.base != color:
            b.base = color
            b.configure(bg=color)

    def _build(self):
        pad = dict(padx=8, pady=3)

        # info panel
        info = tk.Frame(self, bg=PANEL)
        info.pack(fill="x", padx=8, pady=(8, 4))
        top = tk.Frame(info, bg=PANEL)
        top.pack(fill="x", padx=10, pady=(8, 0))
        self.lbl_session = tk.Label(top, text="Waiting for iRacing...", bg=PANEL,
                                    fg=DIM, font=("Segoe UI", 10, "bold"))
        self.lbl_session.pack(side="left")
        self.lbl_live = tk.Label(top, text="", bg=PANEL, fg=TEXT,
                                 font=("Segoe UI", 10, "bold"), padx=6)
        self.lbl_live.pack(side="right")

        mid = tk.Frame(info, bg=PANEL)
        mid.pack(fill="x", padx=10)
        self.lbl_clock = tk.Label(mid, text="--:--", bg=PANEL, fg=TEXT,
                                  font=("Consolas", 26, "bold"))
        self.lbl_clock.pack(side="left")
        self.lbl_clock_sub = tk.Label(mid, text="", bg=PANEL, fg=DIM,
                                      font=("Segoe UI", 10))
        self.lbl_clock_sub.configure(justify="left")
        self.lbl_clock_sub.pack(side="left", anchor="s", pady=(0, 6), padx=(4, 0))
        self.lbl_lap = tk.Label(mid, text="Lap -", bg=PANEL, fg=ACCENT,
                                font=("Segoe UI", 18, "bold"))
        self.lbl_lap.pack(side="right")

        self.lbl_watch = tk.Label(info, text="", bg=PANEL, fg=TEXT, anchor="w",
                                  font=("Segoe UI", 10))
        self.lbl_watch.pack(fill="x", padx=10, pady=(0, 4))

        # session list (QUALIFY / HEAT 1 / FEATURE ...), current one lit
        self.sess_frame = tk.Frame(info, bg=PANEL)
        self.sess_frame.pack(fill="x", padx=10, pady=(0, 8))
        self.sess_rows = []         # [(num, name_label, len_label)]
        self.sess_key = None

        # camera row
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", **pad)
        tk.Label(row, text="CAMERA", width=7, anchor="w", bg=BG, fg=DIM,
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        self._btn(row, "◀", lambda: self.step_camera(-1), width=3).pack(side="left")
        self.cam_var = tk.StringVar()
        self.cam_box = ttk.Combobox(row, textvariable=self.cam_var, state="readonly",
                                    width=17, font=("Segoe UI", 10), takefocus=0)
        self.cam_box.pack(side="left", padx=4, ipady=2)
        self.cam_box.bind("<<ComboboxSelected>>", self.pick_camera)
        self._btn(row, "▶", lambda: self.step_camera(1), width=3).pack(side="left")

        # driver row
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", **pad)
        tk.Label(row, text="DRIVER", width=7, anchor="w", bg=BG, fg=DIM,
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        self._btn(row, "◀", lambda: self.step_driver(-1), width=3).pack(side="left")
        self.drv_var = tk.StringVar()
        self.drv_box = ttk.Combobox(row, textvariable=self.drv_var, state="readonly",
                                    width=17, font=("Segoe UI", 10), takefocus=0)
        self.drv_box.pack(side="left", padx=4, ipady=2)
        self.drv_box.bind("<<ComboboxSelected>>", self.pick_driver)
        self._btn(row, "▶", lambda: self.step_driver(1), width=3).pack(side="left")

        # focus modes
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", **pad)
        self.b_exciting = self._btn(row, "Most Exciting",
                                    lambda: self.set_focus(FOCUS_EXCITING), width=12)
        self.b_leader = self._btn(row, "Leader",
                                  lambda: self.set_focus(FOCUS_LEADER), width=8)
        self.b_incident = self._btn(row, "Incidents",
                                    lambda: self.set_focus(FOCUS_INCIDENT), width=9)
        for b in (self.b_exciting, self.b_leader, self.b_incident):
            b.pack(side="left", padx=(0, 4), ipady=3)

        # transport
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", padx=8, pady=(8, 3))
        self.b_rew = self._btn(row, "◀◀", lambda: self.step_speed(-1), big=True)
        self.b_pause = self._btn(row, "❚❚", self.pause, big=True)
        self.b_play = self._btn(row, "▶", self.play, big=True)
        self.b_ff = self._btn(row, "▶▶", lambda: self.step_speed(1), big=True)
        self.b_live = self._btn(row, "LIVE", self.go_live, big=True, width=5,
                                color=LIVE_RED)
        for b in (self.b_rew, self.b_pause, self.b_play, self.b_ff, self.b_live):
            b.pack(side="left", padx=(0, 4), ipady=4)

        # jumps
        for buttons in ((("◀ Lap −", lambda: self.sim.search(SRCH_PREV_LAP), 8),
                         ("Lap + ▶", lambda: self.sim.search(SRCH_NEXT_LAP), 8),
                         ("Back 10s", lambda: self.jump(-10), 9)),
                        (("◀ Incident", lambda: self.sim.search(SRCH_PREV_INCIDENT), 12),
                         ("Incident ▶", lambda: self.sim.search(SRCH_NEXT_INCIDENT), 12)),
                        (("★ Merlin moments", self.open_moments, 26),)):
            row = tk.Frame(self, bg=BG)
            row.pack(fill="x", padx=8, pady=(3, 1))
            for text, cmd, w in buttons:
                self._btn(row, text, cmd, width=w).pack(side="left", padx=(0, 4), ipady=2)

        # footer
        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=8, pady=(2, 8))
        self.keep_front = tk.BooleanVar(
            value=self.cfg.getboolean("window", "keep_iracing_in_front", fallback=True))
        tk.Checkbutton(foot, text="Keep iRacing in front when I click",
                       variable=self.keep_front, command=self._apply_no_focus,
                       bg=BG, fg=DIM, selectcolor=PANEL, activebackground=BG,
                       activeforeground=TEXT, font=("Segoe UI", 8), bd=0,
                       highlightthickness=0, takefocus=0).pack(side="left")
        self.lbl_speed = tk.Label(foot, text="", bg=BG, fg=ACCENT,
                                  font=("Segoe UI", 10, "bold"))
        self.lbl_speed.pack(side="right")

    def _apply_no_focus(self):
        """On Windows, stop the box taking focus from iRacing when clicked
        (a full-screen iRacing would otherwise minimise)."""
        if os.name != "nt":
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = int(self.wm_frame(), 16)
            GWL_EXSTYLE, WS_EX_NOACTIVATE = -20, 0x08000000
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if self.keep_front.get():
                style |= WS_EX_NOACTIVATE
            else:
                style &= ~WS_EX_NOACTIVATE
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        except Exception:
            pass

    # ---- helpers
    def _group(self):
        return (self.data or {}).get("CamGroupNumber") or (
            self.groups[0][0] if self.groups else 1)

    def _speed(self):
        if self.sent_speed is not None and time.time() - self.sent_at < 0.6:
            return self.sent_speed
        d = self.data or {}
        if d.get("ReplayPlaySlowMotion"):
            return 0
        return d.get("ReplayPlaySpeed") or 0

    def _send_speed(self, speed):
        self.sent_speed, self.sent_at = speed, time.time()
        self.sim.speed(speed)

    # ---- actions
    def step_camera(self, direction):
        if not self.groups:
            return
        nums = [g[0] for g in self.groups]
        cur = self._group()
        i = nums.index(cur) if cur in nums else 0
        self._switch(group=nums[(i + direction) % len(nums)])

    def pick_camera(self, _e=None):
        i = self.cam_box.current()
        if 0 <= i < len(self.groups):
            self._switch(group=self.groups[i][0])

    def step_driver(self, direction):
        if not self.drivers:
            return
        cam = (self.data or {}).get("CamCarIdx", -1)
        idxs = [d["idx"] for d in self.drivers]
        i = idxs.index(cam) if cam in idxs else (-1 if direction > 0 else 0)
        self.focus_mode = None
        self._switch(car=self.drivers[(i + direction) % len(self.drivers)]["num"])

    def pick_driver(self, _e=None):
        i = self.drv_box.current()
        if 0 <= i < len(self.drivers):
            self.focus_mode = None
            self._switch(car=self.drivers[i]["num"])

    def set_focus(self, mode):
        self.focus_mode = mode
        before = (self.data or {}).get("CamCarIdx", -1)
        self._switch(car=mode)
        self.after(2000, lambda: log(
            f"  focus {mode}: car idx {before} -> {(self.data or {}).get('CamCarIdx', -1)}"))

    def _switch(self, car=None, group=None):
        """Change car and/or camera, keeping whichever one isn't given."""
        if group is None:
            group = self._group()
        if car is None:
            if self.focus_mode is not None:
                car = self.focus_mode
            else:
                cam = (self.data or {}).get("CamCarIdx", -1)
                match = [d for d in self.drivers if d["idx"] == cam]
                car = match[0]["num"] if match else FOCUS_EXCITING
        self.sim.camera(car, group)

    def step_speed(self, direction):
        """One click 2x, two clicks 4x ... up to 16x, either way."""
        cur = self._speed()
        if cur * direction >= 2:
            new = min(abs(cur) * 2, MAX_SPEED) * direction
        else:
            new = 2 * direction
        self._send_speed(new)

    def play(self):
        self._send_speed(1)

    def pause(self):
        self._send_speed(0)

    def go_live(self):
        self.sent_speed = None
        self.sim.search(SRCH_TO_END)
        self.sim.speed(1)

    def jump(self, secs):
        d = self.data or {}
        self.sim.jump_to(d.get("ReplaySessionNum", 0),
                         max(0.0, (d.get("ReplaySessionTime") or 0) + secs))

    # ---- Merlin moments
    def open_moments(self):
        if getattr(self, "mom_win", None) and self.mom_win.winfo_exists():
            self.mom_win.lift()
            self.load_moments()
            return
        w = self.mom_win = tk.Toplevel(self)
        w.title("Merlin moments")
        w.configure(bg=BG)
        w.attributes("-topmost", True)
        geo = self.cfg.get("window", "moments_position", fallback="")
        w.geometry("560x420" + (geo if re.fullmatch(r"[+-]\d+[+-]\d+", geo) else ""))
        top = tk.Frame(w, bg=BG)
        top.pack(fill="x", padx=8, pady=(8, 4))
        self.mom_title = tk.Label(top, text="", bg=BG, fg=TEXT, anchor="w",
                                  font=("Segoe UI", 9, "bold"))
        self.mom_title.pack(side="left", fill="x", expand=True)
        self.mom_all = tk.BooleanVar(value=False)
        tk.Checkbutton(top, text="Show everything", variable=self.mom_all,
                       command=self.load_moments, bg=BG, fg=DIM, selectcolor=PANEL,
                       activebackground=BG, activeforeground=TEXT,
                       font=("Segoe UI", 8), bd=0, highlightthickness=0).pack(side="right")
        self._btn(top, "Reload", self.load_moments, width=7).pack(side="right", padx=4)
        box = tk.Frame(w, bg=BG)
        box.pack(fill="both", expand=True, padx=8)
        sb = tk.Scrollbar(box)
        sb.pack(side="right", fill="y")
        self.mom_list = tk.Listbox(box, bg=PANEL, fg=TEXT, selectbackground=ACCENT,
                                   font=("Segoe UI", 10), activestyle="none", bd=0,
                                   highlightthickness=0, yscrollcommand=sb.set)
        self.mom_list.pack(side="left", fill="both", expand=True)
        sb.configure(command=self.mom_list.yview)
        self.mom_list.bind("<<ListboxSelect>>", self.jump_to_moment)
        tk.Label(w, text="Click a moment: the replay jumps there (5 seconds early) "
                         "on that driver and plays.", bg=BG, fg=DIM,
                 font=("Segoe UI", 8)).pack(fill="x", padx=8, pady=(4, 8))
        self.load_moments()

    def load_moments(self):
        path = newest_caster_log()
        self.moments = read_moments(path, self.mom_all.get()) if path else []
        names = {num: (s.get("SessionName") or s.get("SessionType") or f"#{num}").upper()
                 for num, s in ((x.get("SessionNum"), x) for x in
                                ((self.data or {}).get("SessionInfo", {}) or {})
                                .get("Sessions", []))}
        self.mom_title.configure(
            text=os.path.basename(os.path.dirname(path)) if path else
            "No Merlin log found in the Highlights folder yet")
        self.mom_list.delete(0, "end")
        for num, secs, where, text, tag in self.moments:
            star = "🎬" if tag == "CLIP" else "★" if tag == "***" else " "
            sess = names.get(num, f"#{num}")
            self.mom_list.insert("end", f"{star} {sess:<8} {clock(secs):>6}  {where:<6} {text}")
        log(f"moments: {len(self.moments)} from {path}")

    def _car_in(self, text):
        """Car number of the first driver the text mentions, or None."""
        best = None
        low = text.lower()
        for x in self.drivers:
            for word in set(x["name"].split()):
                if len(word) < 2:
                    continue
                m = re.search(r"\b" + re.escape(word.lower()) + r"\b", low)
                if m and (best is None or m.start() < best[0]):
                    best = (m.start(), x["num"])
        return best[1] if best else None

    def jump_to_moment(self, _e=None):
        sel = self.mom_list.curselection()
        if not sel or sel[0] >= len(self.moments):
            return
        num, secs, where, text, tag = self.moments[sel[0]]
        car = self._car_in(text)
        self.sent_speed = None
        self.sim.jump_to(num, max(0, secs - 5))
        if car is not None:
            self.focus_mode = None
            self._switch(car=car)
        self.after(300, lambda: self._send_speed(1))
        log(f"moment: session {num} at {secs - 5}s car {car}: {text[:60]}")

    def quit_box(self):
        if not self.cfg.has_section("window"):
            self.cfg.add_section("window")
        self.cfg.set("window", "position", f"+{self.winfo_x()}+{self.winfo_y()}")
        self.cfg.set("window", "keep_iracing_in_front", str(self.keep_front.get()))
        w = getattr(self, "mom_win", None)
        if w is not None and w.winfo_exists():
            self.cfg.set("window", "moments_position", f"+{w.winfo_x()}+{w.winfo_y()}")
        try:
            with open(SETTINGS, "w") as f:
                self.cfg.write(f)
        except OSError:
            pass
        self.destroy()

    # ---- refresh
    def tick(self):
        try:
            self.data = self.sim.read()
            self.refresh()
        except Exception as e:     # never let one bad read kill the box
            self.lbl_session.configure(text=f"Read error: {e}"[:60], fg=DIM)
        self.after(150, self.tick)

    def _session_list(self, sessions, current):
        """iRacing-style list: QUALIFY 9 Min, 4L / HEAT 1 20 Min, 12L ..."""
        items = []
        for num in sorted(k for k in sessions if k is not None):
            ss = sessions[num]
            name = (ss.get("SessionName") or ss.get("SessionType") or "").upper()
            secs = parse_secs(ss.get("SessionTime"))
            laps = parse_laps(ss.get("SessionLaps"))
            parts = []
            if secs and secs < 100000:
                parts.append(f"{round(secs / 60)} Min")
            if laps:
                parts.append(f"{laps}L")
            items.append((num, name, ", ".join(parts)))
        if items != self.sess_key:
            self.sess_key = items
            for w in self.sess_frame.winfo_children():
                w.destroy()
            self.sess_rows = []
            for r, (num, name, length) in enumerate(items):
                a = tk.Label(self.sess_frame, text=name, bg=PANEL, anchor="w",
                             font=("Segoe UI", 9, "bold"))
                b = tk.Label(self.sess_frame, text=length, bg=PANEL, anchor="w",
                             font=("Segoe UI", 9))
                a.grid(row=r, column=0, sticky="w")
                b.grid(row=r, column=1, sticky="w", padx=(16, 0))
                self.sess_rows.append((num, a, b))
        for num, a, b in self.sess_rows:
            if num == current:
                a.configure(fg="#ffc629"); b.configure(fg=TEXT)
            else:
                a.configure(fg="#6b7280"); b.configure(fg="#6b7280")

    def refresh(self):
        d = self.data
        if not d:
            self.lbl_session.configure(text="Waiting for iRacing...", fg=DIM)
            self.lbl_live.configure(text="", bg=PANEL)
            return

        # sessions, cameras, drivers (lists refresh only when they change)
        sessions = {s.get("SessionNum"): s for s in d["SessionInfo"].get("Sessions", [])}
        groups = [(g["GroupNum"], g["GroupName"]) for g in d["CameraInfo"].get("Groups", [])]
        if groups != self.groups:
            self.groups = groups
            self.cam_box.configure(values=[g[1] for g in groups])

        pos = d.get("CarIdxPosition") or []
        laps = d.get("CarIdxLap") or []
        dist = d.get("CarIdxLapDistPct") or []
        drivers = []
        for drv in d["DriverInfo"].get("Drivers", []):
            if drv.get("CarIsPaceCar") or drv.get("IsSpectator"):
                continue
            i = drv["CarIdx"]
            p = pos[i] if i < len(pos) else 0
            drivers.append(dict(idx=i, num=str(drv.get("CarNumber", "")),
                                name=clean_name(drv.get("UserName", "")), pos=p))

        def order(x):
            i = x["idx"]
            if x["pos"] > 0:
                return (0, x["pos"])
            prog = (laps[i] if i < len(laps) else 0) + (dist[i] if i < len(dist) else 0)
            return (1, -prog)
        drivers.sort(key=order)
        labels = [f"{'P%d' % x['pos'] if x['pos'] > 0 else '  '}  #{x['num']}  {x['name']}"
                  for x in drivers]
        if labels != list(self.drv_box.cget("values") or ()):
            self.drv_box.configure(values=labels)
        self.drivers = drivers

        # camera + car being shown
        cur_group = d.get("CamGroupNumber")
        names = dict(self.groups)
        if self.cam_var.get() != names.get(cur_group, ""):
            self.cam_var.set(names.get(cur_group, ""))
        cam = d.get("CamCarIdx", -1)
        shown = [(n, x) for n, x in enumerate(drivers) if x["idx"] == cam]
        if shown:
            n, x = shown[0]
            if self.drv_box.current() != n:
                self.drv_box.current(n)
            lap = laps[cam] if 0 <= cam < len(laps) else 0
            if (lap or 0) <= 0 and 0 <= cam < len(d.get("CarIdxLapCompleted") or []):
                lap = (d["CarIdxLapCompleted"][cam] or 0) + 1
            where = f"P{x['pos']}  " if x["pos"] > 0 else ""
            self.lbl_watch.configure(
                text=f"Watching  {where}#{x['num']} {x['name']}" +
                     (f"   lap {lap}" if lap > 0 else ""))
        else:
            self.lbl_watch.configure(text="")
        for b, mode in ((self.b_exciting, FOCUS_EXCITING), (self.b_leader, FOCUS_LEADER),
                        (self.b_incident, FOCUS_INCIDENT)):
            self._set_base(b, ACCENT if self.focus_mode == mode else BTN)

        # session + clock (replay clock, which equals live when live)
        snum = d.get("ReplaySessionNum", d.get("SessionNum", 0))
        sess = sessions.get(snum, {})
        self._session_list(sessions, snum)
        stype = (sess.get("SessionName") or sess.get("SessionType") or "Session").upper()
        self.lbl_session.configure(text=stype, fg=TEXT)
        t = d.get("ReplaySessionTime") or 0.0
        if t <= 0 and snum == d.get("SessionNum", snum):
            t = d.get("SessionTime") or 0.0     # replay clock not filled in
        now = time.time()
        if now - getattr(self, "_logged", 0) > 5:
            self._logged = now
            log(f"clock: replay session {snum} time {d.get('ReplaySessionTime')} | "
                f"live session {d.get('SessionNum')} time {d.get('SessionTime')} | "
                f"frames behind {d.get('ReplayFrameNumEnd')} speed {d.get('ReplayPlaySpeed')} | "
                f"length {sess.get('SessionTime')} shown {clock(t)}")
        length = parse_secs(sess.get("SessionTime"))
        if length and length < 100000:
            # elapsed / total, like the RaceLab overlay; time left below
            self.lbl_clock.configure(text=clock(t))
            self.lbl_clock_sub.configure(
                text=f"/ {clock(length)}\n{clock(length - t)} left")
        else:
            self.lbl_clock.configure(text=clock(t))
            self.lbl_clock_sub.configure(text="elapsed")

        # leader's lap (fall back to laps completed + 1 when iRacing
        # leaves the lap count empty in a replay)
        done = d.get("CarIdxLapCompleted") or []

        def lap_of(i):
            lap = laps[i] if 0 <= i < len(laps) else -1
            if (lap is None or lap <= 0) and 0 <= i < len(done) and done[i] is not None \
                    and done[i] >= 0:
                lap = done[i] + 1
            return lap if lap is not None else -1
        leader = [x["idx"] for x in drivers if x["pos"] == 1]
        lead_lap = lap_of(leader[0]) if leader else -1
        if lead_lap <= 0:
            lead_lap = max([lap_of(x["idx"]) for x in drivers] or [-1])
        total = parse_laps(sess.get("SessionLaps"))
        if lead_lap > 0:
            self.lbl_lap.configure(text=f"Lap {lead_lap}" + (f"/{total}" if total else ""))
        elif lead_lap == 0:
            self.lbl_lap.configure(text="Lap 0")
        else:
            self.lbl_lap.configure(text="Lap -")
        if now - getattr(self, "_lap_logged", 0) > 5:
            self._lap_logged = now
            cam_i = d.get("CamCarIdx", -1)
            log(f"laps: leader {leader[:1]} shown {lead_lap} | cam car {cam_i} "
                f"lap {laps[cam_i] if 0 <= cam_i < len(laps) else None} "
                f"done {done[cam_i] if 0 <= cam_i < len(done) else None} | "
                f"max lap {max(laps) if laps else None} state {d.get('SessionState')}")

        # live or replay, and play speed
        behind = (d.get("ReplayFrameNumEnd") or 0) / FPS
        if snum != d.get("SessionNum", snum):
            behind = max(behind, 1e9)
        speed = d.get("ReplayPlaySpeed") or 0
        slow = d.get("ReplayPlaySlowMotion")
        if behind < 1.5 and speed == 1:
            self.lbl_live.configure(text=" ● LIVE ", bg=LIVE_RED, fg="white")
        elif behind >= 1e8:
            self.lbl_live.configure(text=" REPLAY ", bg=BTN, fg=TEXT)
        else:
            self.lbl_live.configure(text=f" REPLAY  -{clock(behind)} ", bg=BTN, fg=TEXT)

        if slow and speed:
            self.lbl_speed.configure(text=f"slow-mo 1/{speed + 1}")
        elif speed == 0:
            self.lbl_speed.configure(text="❚❚ paused")
        elif speed == 1:
            self.lbl_speed.configure(text="▶ 1x")
        elif speed > 1:
            self.lbl_speed.configure(text=f"▶▶ {speed}x")
        else:
            self.lbl_speed.configure(text=f"◀◀ {abs(speed)}x")
        for b, on in ((self.b_rew, speed < 0), (self.b_pause, speed == 0),
                      (self.b_play, speed == 1 and not slow), (self.b_ff, speed > 1)):
            self._set_base(b, ACCENT if on else BTN)


def main():
    ap = argparse.ArgumentParser(description="RaceWerks Button Box")
    ap.add_argument("--demo", action="store_true", help="pretend race, no iRacing")
    args = ap.parse_args()
    sim = DemoIracing() if args.demo else Iracing()
    ButtonBox(sim).mainloop()


if __name__ == "__main__":
    main()
