"""Counts who led a race, two ways, from the same snapshots the caster uses.

- On track: a car that takes P1 anywhere on the lap and keeps it for HOLD
  seconds has led, and that is one lead change.
- At the line: who was first across the start/finish line each lap. This is
  how iRacing counts, so laps led here should match the official results.

Feed every live snapshot to update(). Not used by the caster yet.
"""


class LeadTracker:
    HOLD = 3.0                # same as the caster: a pass must stick this long

    def __init__(self):
        self.leader = None    # confirmed on-track leader (car idx)
        self.leaders = []     # everyone who has led, in the order they first did
        self.changes = 0      # lead changes on track
        self.laps_led = {}    # car idx -> laps led at the line
        self.line_changes = 0
        self._line = None
        self._lap = 0
        self._cand = None     # (car idx, since)
        self._done = False

    def update(self, s):
        if not s or not s.is_race or not s.cars or self._done:
            return
        if s.state not in ("racing", "checkered"):
            return
        p1 = max(s.cars, key=lambda c: c.progress)
        if p1.laps > self._lap:
            # Laps missed while not watching (a replay, a late start) stay
            # uncredited rather than guessed.
            self._lap = p1.laps
            self.laps_led[p1.idx] = self.laps_led.get(p1.idx, 0) + 1
            if self._line not in (None, p1.idx):
                self.line_changes += 1
            self._line = p1.idx
        if s.state == "checkered":
            # The winner is whoever led across the line, even if the winning
            # pass was too late to be held for HOLD seconds.
            if self._line is not None:
                self._confirm(self._line)
            self._done = True
            return
        if self.leader is None:
            self._confirm(p1.idx)
        if not self._cand or self._cand[0] != p1.idx:
            self._cand = (p1.idx, s.t)
        if p1.idx != self.leader and s.t - self._cand[1] >= self.HOLD:
            self._confirm(p1.idx)

    def _confirm(self, idx):
        if idx == self.leader:
            return
        if self.leader is not None:
            self.changes += 1
        self.leader = idx
        if idx not in self.leaders:
            self.leaders.append(idx)

    def summary(self, name):
        """One line for the end of the race. name: car idx -> driver name."""
        who = [name(i) for i in self.leaders]
        if not who:
            return ""
        if len(who) == 1:
            return f"{who[0]} led the whole way."
        times = "once" if self.changes == 1 else f"{self.changes} times"
        return (f"The lead changed hands {times} on track, between "
                + ", ".join(who[:-1]) + f" and {who[-1]}.")
