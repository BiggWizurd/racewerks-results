"""Adds hands-free going live to rw_caster.py and rw_buttonbox.py.

    py patch_golive.py <folder with the two files> <folder for the results>

Reads the two files, writes patched copies to the other folder, and changes
nothing in the first. Every place must be found exactly once, otherwise it
stops and writes nothing: the live file is newer than the one this was built on.
"""
import os
import sys

CASTER = [
    ("from rw_ads import AdBreak\n",
     "from rw_ads import AdBreak\nfrom rw_golive import GoLive\n"),
    ("        self.guard(None, self.ads.connect)\n",
     "        self.guard(None, self.ads.connect)\n"
     "        # goes live by itself at qualifying, if Ron turned it on (rw_golive.py)\n"
     "        self.golive = GoLive(lambda: bool(show and show.running), a.sim,\n"
     "                             voice, self.join_chat, a.youtube,\n"
     "                             lambda: self.caller.finish_called)\n"),
    ("    def move_camera(self, car, group):\n",
     "    def join_chat(self, link):\n"
     "        \"\"\"The stream went live by itself: post in its chat from now on.\"\"\"\n"
     "        self.outlets.extend(make_outlets(\n"
     "            argparse.Namespace(youtube=link, discord=None)))\n\n"
     "    def move_camera(self, car, group):\n"),
    ("        calls = self.make_calls(s)\n",
     "        if self.golive.holding():            # quiet until the intro is over\n"
     "            return 0.25\n"
     "        calls = self.make_calls(s)\n"),
    ("        if s.track and s.track != self.welcomed:     # opener, once per track\n",
     "        opening = self.golive.opening()      # the intro just ran: say it now\n"
     "        if s.track and (opening or s.track != self.welcomed):   # once per track\n"),
    ("            if first_welcome(s):\n",
     "            if first_welcome(s) or opening:\n"),
    ("        s = self.source.snapshot()\n        if s is None:\n",
     "        s = self.source.snapshot()\n"
     "        self.guard(None, self.golive.update, s)\n"
     "        if s is None:\n"),
    ("        if self.show:\n            if self.guard(False, self.show.maybe_start,",
     "        if self.show and not self.golive.running():\n"
     "            if self.guard(False, self.show.maybe_start,"),
]
BOX = [
    ("        # footer\n",
     "        # going live by itself at qualifying (rw_golive.py)\n"
     "        row = tk.Frame(self, bg=BG)\n"
     "        row.pack(fill=\"x\", padx=8, pady=(3, 1))\n"
     "        self.b_golive = self._btn(row, \"\", self.golive_click, width=26)\n"
     "        self.b_golive.configure(wraplength=300)\n"
     "        self.b_golive.pack(side=\"left\", fill=\"x\", expand=True, ipady=2)\n\n"
     "        # footer\n"),
    ("    # ---- refresh\n",
     "    def golive_click(self):\n"
     "        import rw_golive\n"
     "        rw_golive.button_click()\n\n"
     "    def show_golive(self):\n"
     "        import rw_golive\n"
     "        text, look = rw_golive.button_face()\n"
     "        self.b_golive.configure(text=text)\n"
     "        self._set_base(self.b_golive, {\"off\": BTN, \"on\": ACCENT,\n"
     "                                       \"busy\": BTN, \"bad\": LIVE_RED}[look])\n\n"
     "    # ---- refresh\n"),
    ("            self.data = self.sim.read()\n",
     "            self.show_golive()\n"
     "            self.data = self.sim.read()\n"),
]


def patch(text, edits, name):
    for old, new in edits:
        if text.count(old) != 1:
            sys.exit(f"{name}: expected once, found {text.count(old)} times:\n{old}")
        text = text.replace(old, new)
    compile(text, name, "exec")
    return text


def main():
    src, out = sys.argv[1:3]
    if os.path.abspath(src) == os.path.abspath(out):
        sys.exit("Give a different folder for the results.")
    done = {}
    for name, edits in (("rw_caster.py", CASTER), ("rw_buttonbox.py", BOX)):
        with open(os.path.join(src, name), encoding="utf-8", newline="") as f:
            text = f.read()
        crlf = "\r\n" in text
        text = patch(text.replace("\r\n", "\n"), edits, name)
        done[name] = text.replace("\n", "\r\n") if crlf else text
    os.makedirs(out, exist_ok=True)
    for name, text in done.items():
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)
        print("patched", name)


if __name__ == "__main__":
    main()
