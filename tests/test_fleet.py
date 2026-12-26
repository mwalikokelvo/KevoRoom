import unittest

from kevoroom.fleet import (Decision, Job, Machine, access_matrix,
                            fleet_summary, render_board, route, route_all)


def fleet():
    return [
        Machine("laptop", role="controller", os="macos", arch="arm64",
                apple_silicon=True, awake=False,
                capabilities=frozenset({"agent-thread", "ios-build"})),
        Machine("mini", os="macos", arch="arm64", apple_silicon=True,
                always_on=True,
                capabilities=frozenset({"agent-thread", "ios-build",
                                        "macos-vm", "overflow-compute"})),
        Machine("linux-box", always_on=True,
                capabilities=frozenset({"agent-thread", "ci", "windows-vm",
                                        "linux-vm", "overflow-compute"})),
        Machine("win-vm", kind="virtual", os="windows",
                capabilities=frozenset({"ci"})),
    ]


class FleetRouting(unittest.TestCase):
    def test_sleeping_controller_gets_zero_jobs(self):
        d = route(Job("t1", "agent-thread"), fleet())
        self.assertNotEqual(d.machine_id, "laptop")
        self.assertIn("asleep", d.rejected["laptop"])

    def test_ci_and_vms_go_to_linux_box(self):
        for kind in ("ci", "windows-vm", "linux-vm"):
            self.assertEqual(route(Job("j", kind), fleet()).machine_id,
                             "linux-box", kind)

    def test_apple_work_needs_apple_silicon_even_if_claimed(self):
        liar = Machine("linux-box", always_on=True,
                       capabilities=frozenset({"ios-build", "macos-vm"}))
        d = route(Job("j", "ios-build"), [liar])
        self.assertIsNone(d.machine_id)
        self.assertIn("Apple-silicon", d.rejected["linux-box"])
        self.assertEqual(route(Job("j", "ios-build"), fleet()).machine_id, "mini")

    def test_worker_reading_controller_needs_approval(self):
        d = route(Job("j", "ci", needs_controller_data=True), fleet())
        self.assertTrue(d.approval_required)
        self.assertFalse(route(Job("j", "ci"), fleet()).approval_required)

    def test_no_eligible_machine_queues_instead_of_misplacing(self):
        only_asleep = [Machine("laptop", role="controller", awake=False,
                               capabilities=frozenset({"ci"}))]
        d = route(Job("j", "ci"), only_asleep)
        self.assertIsNone(d.machine_id)
        self.assertIn("queued", d.reasons[0])
        self.assertIsNone(route(Job("j", "ci"), []).machine_id)

    def test_batch_balances_load_and_is_deterministic(self):
        jobs = [Job(f"j{i}", "overflow-compute") for i in range(4)]
        first = [d.machine_id for d in route_all(jobs, fleet())]
        again = [d.machine_id for d in route_all(jobs, fleet())]
        self.assertEqual(first, again)
        self.assertEqual(sorted(first), ["linux-box", "linux-box", "mini", "mini"])

    def test_access_is_asymmetric(self):
        m = access_matrix(fleet())
        self.assertEqual(m["laptop"]["linux-box"], "full")
        self.assertEqual(m["linux-box"]["laptop"], "read-only+approval")
        self.assertEqual(m["linux-box"]["mini"], "none")
        self.assertEqual(m["mini"]["mini"], "full")

    def test_summary_counts_real_virtual_and_asleep(self):
        s = fleet_summary(fleet())
        self.assertEqual((s["total"], s["real"], s["virtual"]), (4, 3, 1))
        self.assertEqual(s["asleep"], ["laptop"])

    def test_validation_rejects_unknowns(self):
        with self.assertRaises(ValueError):
            Machine("x", capabilities=frozenset({"teleport"}))
        with self.assertRaises(ValueError):
            Job("j", "teleport")
        with self.assertRaises(ValueError):
            Machine("x", role="boss")

    def test_board_renders_escaped_and_honest(self):
        machines = fleet() + [Machine("<script>", capabilities=frozenset({"ci"}))]
        board = render_board(machines, [route(Job("j", "ci"), fleet()),
                                        Decision("lost", None, reasons=["queued"])])
        self.assertIn("Fleet board", board)
        self.assertIn("asleep · 0 jobs", board)
        self.assertIn("queued — no eligible machine", board)
        self.assertNotIn("<script>", board)
        self.assertIn("&lt;script&gt;", board)


if __name__ == "__main__":
    unittest.main()
