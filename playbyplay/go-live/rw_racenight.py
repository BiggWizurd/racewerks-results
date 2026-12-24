"""Opens everything for a race night, in the right order, skipping whatever is
already open: OBS, RaceLab, Trading Paints, iRacing, the voices (14), the button
box (7), and last the caster (13) without a stream link. Then it clears the
view: RaceLab's and Trading Paints' own windows go to the taskbar, and the two
black windows go to the right screen, off OBS and off the screen viewers see.

It never goes live and never turns AUTO GO LIVE on: that stays Ron's button.
What's left by hand: pick tonight's stream in OBS (Manage Broadcast), join the
race in iRacing as a spectator, and turn AUTO GO LIVE on.

    py rw_racenight.py           open everything
    py rw_racenight.py --look    only say what is open and what isn't
"""
import csv
import io
import os
import subprocess
import sys
import time

import rw_golive
from rw_voice import voices_window

HERE = os.path.dirname(os.path.abspath(__file__))
OBS = r"G:\obs-studio\bin\64bit\obs64.exe"
RACELAB = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                       "racelabapps", "RacelabApps.exe")
PAINTS = r"C:\Program Files (x86)\Rhinode LLC\Trading Paints\Trading Paints.exe"
IRACING = r"G:\iRacing\ui\iRacingUI.exe"
MINIMIZE = ("Racelab", "Trading Paints")    # exact titles
PLACES = {"RaceWerks Merlin": (2580, 365),   # on the right screen
          "Chatterbox voices for Merlin and Arthur": (2580, 870)}
NEW_WINDOW = 0x00000010                     # its own black window


def open_programs():
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True,
                         text=True, errors="replace").stdout
    return {row[0].lower() for row in csv.reader(io.StringIO(out)) if row}


def windows():
    """(handle, title) of the open windows."""
    import ctypes
    from ctypes import wintypes
    found = []
    user32 = ctypes.windll.user32

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        text = ctypes.create_unicode_buffer(300)
        user32.GetWindowTextW(hwnd, text, 300)
        if text.value and user32.IsWindowVisible(hwnd):
            found.append((hwnd, text.value))
        return True
    user32.EnumWindows(each, 0)
    return found


def titles():
    return [title for _, title in windows()]


def tidy():
    """Clear the view. RaceLab's overlays are windows of their own, with other
    titles, and stay where they are."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [ctypes.c_uint]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    for hwnd, title in windows():
        if title in MINIMIZE:
            user32.ShowWindow(hwnd, 7)      # to the taskbar, no focus change
        for name, (x, y) in PLACES.items():
            # only if that screen is there (0 = no screen at that spot)
            if name in title and user32.MonitorFromPoint(wintypes.POINT(x, y), 0):
                user32.SetWindowPos(hwnd, None, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010)


def wait(what, ready, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ready():
            return True
        time.sleep(2)
    print(f"  ! {what} isn't ready after {seconds} seconds. Look at its window.")
    return False


def obs_ready():
    try:
        rw_golive.connect()
        return True
    except Exception:
        return False


def main():
    look = "--look" in sys.argv
    here = open_programs()
    ok = True

    def program(name, path, *args):
        nonlocal ok
        exe = os.path.basename(path)
        if exe.lower() in here:
            print(f"{name}: already open")
        elif look or not os.path.exists(path):
            print(f"{name}: " + ("not open" if look else f"NOT FOUND, {path}"))
            ok = ok and look
        else:
            print(f"{name}: opening")
            subprocess.Popen([path, *args], cwd=os.path.dirname(path))

    program("OBS", OBS, "--profile", "Racing", "--collection", "Racing")
    program("RaceLab", RACELAB)
    program("Trading Paints", PAINTS)        # before iRacing joins a session
    program("iRacing", IRACING)

    if voices_window() is not None:
        print("Voices (14): already open")
    elif look:
        print("Voices (14): not open")
    else:
        bat = next((f for f in os.listdir(HERE)
                    if f.startswith("14 ") and f.endswith(".bat")), None)
        if bat:
            print("Voices (14): opening, this takes a minute or two")
            subprocess.Popen(["cmd", "/c", bat], cwd=HERE, creationflags=NEW_WINDOW)
        else:
            print("Voices (14): launcher NOT FOUND")
            ok = False

    names = titles()
    if any("RaceWerks Button Box" in n for n in names):
        print("Button box (7): already open")
    elif look:
        print("Button box (7): not open")
    else:
        print("Button box (7): opening")
        subprocess.Popen(["pyw", "rw_buttonbox.py"], cwd=HERE)

    caster = any("RaceWerks Merlin" in n for n in names)
    if caster or look:
        print("Caster (13): " + ("already open" if caster else "not open"))
        if not look:
            tidy()
        return
    ok = wait("OBS", obs_ready, 90) and ok
    ok = wait("The voices window", lambda: voices_window() is not None, 240) and ok
    print("Caster (13): opening")
    subprocess.Popen(["cmd", "/k", "py", "rw_booth.py", "--voice"], cwd=HERE,
                     creationflags=NEW_WINDOW)
    time.sleep(5)                            # its window needs a moment
    tidy()
    print("\n" + ("Everything is open." if ok else "Not everything opened, see above."))
    print("Still to do: pick the stream in OBS, join the race, AUTO GO LIVE on.")


if __name__ == "__main__":
    main()
