import pathlib
import unittest

from kevoroom.outreach_desk import Desk, Draft, Prospect, cohort, dry_run_demo, pre_send_gate


def p(addr="a@x.example.test", verified=True, signals=None):
    return Prospect("Ana Ruiz", "Ruiz Plumbing", addr, signals or {}, verified)


def good(prospect=None):
    return Draft(prospect or p(), "Bookings",
                 "Hi Ana, phone-only booking on your site. Worth a look? Reply opt out to stop.",
                 why="phone-only booking (their site, read today)")


class Cohort(unittest.TestCase):
    def test_must_disqualify_confidence(self):
        a = p(signals={"phone_only": (1, "site", 0.9)})
        b = p("b@x.example.test", signals={"phone_only": (1, "site", 0.9), "online": (1, "s", 0.9)})
        c = p("c@x.example.test", signals={"phone_only": (1, "site", 0.3)})
        self.assertEqual(cohort([a, b, c], must=("phone_only",), disqualify=("online",)), [a])


class Gate(unittest.TestCase):
    def test_good_passes(self):
        self.assertEqual(pre_send_gate(good()), [])

    def test_holds(self):
        d = good(p(verified=False)); d.body = "Hi {{name}}, guaranteed! https://evil.example/x"
        holds = pre_send_gate(d)
        for h in ("unfilled placeholder", "banned phrase", "address not verified", "no opt-out line"):
            self.assertIn(h, holds)
        self.assertTrue(any(h.startswith("foreign link") for h in holds))

    def test_no_why_held(self):
        d = good(); d.why = ""
        self.assertIn("no why-picked source", pre_send_gate(d))


class DeskTests(unittest.TestCase):
    def test_one_at_a_time_and_counts(self):
        desk = Desk(); desk.add(good()); desk.add(good(p("b@x.example.test")))
        self.assertEqual(desk.counts()["waiting"], 2)
        desk.decide(True, hour=10)
        self.assertEqual(desk.counts(), {"waiting": 1, "approved": 1, "rejected": 0, "held": 0})
        desk.decide(False)
        self.assertIsNone(desk.current())

    def test_cap_window_pause(self):
        desk = Desk(daily_cap=1)
        desk.add(good()); desk.add(good(p("b@x.example.test")))
        self.assertEqual(desk.decide(True, hour=3).holds, ["outside send window"])
        desk.decide(True, hour=10)
        self.assertEqual(desk.decide(True, hour=10).holds, ["daily cap reached"])
        desk2 = Desk(); desk2.add(good()); desk2.pause()
        self.assertEqual(desk2.decide(True, hour=10).holds, ["paused (kill switch)"])

    def test_opt_out_suppresses_queued_and_future(self):
        desk = Desk(); desk.add(good())
        desk.opt_out("A@x.example.test")
        self.assertEqual(desk.counts()["held"], 1)
        self.assertEqual(desk.add(good()).status, "held")

    def test_demo_dry_run_zero_send_path(self):
        desk = dry_run_demo()
        # cohort picks 2 of 3; unverified one held, verified one waiting
        self.assertEqual(desk.counts(), {"waiting": 1, "approved": 0, "rejected": 0, "held": 1})
        import kevoroom.outreach_desk as m
        src = pathlib.Path(m.__file__).read_text()
        for banned in ("smtplib", "requests", "urllib", "socket"):
            self.assertNotIn(banned, src)


if __name__ == "__main__":
    unittest.main()
