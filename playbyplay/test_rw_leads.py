"""Run with: python -m unittest test_rw_leads"""
import unittest
from types import SimpleNamespace as NS

from rw_leads import LeadTracker


def snap(t, state="racing", **progress):
    return NS(t=t, is_race=True, state=state, cars=[
        NS(idx=n, laps=int(p), progress=p) for n, p in progress.items()])


def run(*snaps):
    lt = LeadTracker()
    for s in snaps:
        lt.update(s)
    return lt


class Leads(unittest.TestCase):
    def test_mid_lap_lead_counts_on_track_but_not_at_the_line(self):
        lt = run(snap(0, tj=.10, ron=.09), snap(10, tj=.20, ron=.21),
                 snap(14, tj=.24, ron=.25), snap(20, tj=.41, ron=.40),
                 snap(24, tj=.45, ron=.44), snap(90, tj=1.01, ron=1.0))
        self.assertEqual((lt.changes, lt.line_changes), (2, 0))
        self.assertEqual(lt.leaders, ["tj", "ron"])
        self.assertEqual(lt.laps_led, {"tj": 1})
        self.assertEqual(lt.summary(str.upper), "The lead changed hands 2 "
                         "times on track, between TJ and RON.")

    def test_a_nose_in_front_does_not_count(self):
        lt = run(snap(0, tj=.10, ron=.09), snap(10, tj=.20, ron=.21),
                 snap(12, tj=.23, ron=.22), snap(20, tj=.30, ron=.29))
        self.assertEqual((lt.changes, lt.leaders), (0, ["tj"]))

    def test_pass_at_the_flag_counts(self):
        lt = run(snap(0, tj=.10, ron=.09), snap(90, tj=.99, ron=.98),
                 snap(91, "checkered", tj=.999, ron=1.0),
                 snap(99, "checkered", tj=1.2, ron=1.1))
        self.assertEqual((lt.changes, lt.leaders), (1, ["tj", "ron"]))
        self.assertEqual(lt.laps_led, {"ron": 1})

    def test_leading_all_the_way(self):
        lt = run(snap(0, tj=.1, ron=.0), snap(90, tj=1.1, ron=1.0))
        self.assertEqual(lt.summary(str), "tj led the whole way.")


if __name__ == "__main__":
    unittest.main()
