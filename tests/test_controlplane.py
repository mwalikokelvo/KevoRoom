import unittest

from kevoroom.controlplane import (ControlSession, bench_report,
                                   doctor_report, mcp_dispatch, roi_diff,
                                   route_plan)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def fresh(**kw):
    s = ControlSession(now=Clock(), **kw)
    s.observe((0, 0, 1920, 1080), monitor_id="m1")
    return s


class EnvelopeTest(unittest.TestCase):
    def test_stale_envelope_refused(self):
        s = fresh()
        env = s.envelope()
        s.observe((0, 0, 1280, 720), monitor_id="m1")
        out = s.act({"kind": "click", "x": 1, "y": 2}, envelope=env)
        self.assertEqual(out["reason"], "stale-envelope")

    def test_current_envelope_acts_and_bumps_revision(self):
        s = fresh()
        rev = s.revision
        out = s.act({"kind": "click", "x": 1, "y": 2}, envelope=s.envelope())
        self.assertTrue(out["ok"])
        self.assertEqual(s.revision, rev + 1)

    def test_hud_exclusion_fail_closed(self):
        s = ControlSession(now=Clock())
        out = s.observe((0, 0, 800, 600), hud_excluded=False)
        self.assertEqual(out["reason"], "hud-exclusion-unproven")
        self.assertEqual(s.revision, 0)


class TakeoverTest(unittest.TestCase):
    def test_physical_input_pauses_and_releases(self):
        s = fresh()
        s.act({"kind": "key", "hold": "shift"}, envelope=s.envelope())
        out = s.physical_input(dx=100, dy=0)
        self.assertTrue(out["paused"])
        self.assertEqual(out["released"], ["shift"])
        blocked = s.act({"kind": "click"}, envelope=s.envelope())
        self.assertEqual(blocked["reason"], "paused-takeover")

    def test_small_movement_inside_deadband_keeps_running(self):
        s = fresh()
        self.assertFalse(s.physical_input(dx=3, dy=4)["paused"])

    def test_resume_owner_only_and_stop_releases(self):
        s = fresh()
        s.physical_input(key=True)
        self.assertFalse(s.resume(actor="mcp")["ok"])
        self.assertTrue(s.resume(actor="owner")["ok"])
        s.act({"kind": "key", "hold": "ctrl"}, envelope=s.envelope())
        out = s.stop()
        self.assertEqual(out["released"], ["ctrl"])
        self.assertEqual(s.act({"kind": "status"})["ok"], True)
        self.assertEqual(s.act({"kind": "observe"})["ok"], False)
        self.assertEqual(
            s.act({"kind": "click"}, envelope=s.envelope())["reason"],
            "terminated")


class CapabilityTest(unittest.TestCase):
    def test_no_takeover_means_read_only(self):
        s = fresh(capabilities={"takeover": False})
        out = s.act({"kind": "click"}, envelope=s.envelope())
        self.assertEqual(out["reason"], "read-only-backend")
        self.assertTrue(s.act({"kind": "observe"})["ok"])
        self.assertTrue(s.act({"kind": "wait"})["ok"])

    def test_no_hud_means_read_only(self):
        s = fresh(capabilities={"hud": False})
        self.assertFalse(s.mutating_allowed)


class ConfirmTest(unittest.TestCase):
    def test_destructive_parks_and_mcp_cannot_confirm(self):
        s = fresh()
        out = s.act({"kind": "click", "label": "Reset"},
                    envelope=s.envelope(), destructive=True)
        self.assertEqual(out["reason"], "confirm-required")
        self.assertFalse(s.confirm(actor="mcp", via="mcp")["ok"])
        self.assertFalse(s.confirm(actor="owner", via="mcp")["ok"])
        self.assertTrue(s.confirm(actor="owner", via="local")["ok"])

    def test_repeat_loop_guard_parks_in_reviewing(self):
        s = fresh(repeat_limit=2)
        for _ in range(2):
            self.assertTrue(s.act({"kind": "click", "x": 5, "y": 5},
                                  envelope=s.envelope())["ok"])
        out = s.act({"kind": "click", "x": 5, "y": 5},
                    envelope=s.envelope())
        self.assertEqual(out["reason"], "repeat-loop-guard")
        self.assertEqual(s.state, "reviewing")


class RoutingTest(unittest.TestCase):
    def test_tier_b_private_refused(self):
        self.assertEqual(route_plan(provider="gemini")["reason"],
                         "tier-b-private-refused")
        self.assertTrue(route_plan(provider="gemini", private=False)["ok"])

    def test_live_cloud_private_refused_local_ok(self):
        self.assertFalse(route_plan(brain="live", provider="google")["ok"])
        self.assertTrue(route_plan(brain="local", provider="ollama")["ok"])

    def test_deadline_bounded_and_verify_escalation(self):
        plan = route_plan(verify="os_then_visual", deadline_s=99999)
        self.assertEqual(plan["deadline_s"], 600)
        self.assertTrue(plan["visual_verify_only_if_inconclusive"])
        self.assertEqual(route_plan(deadline_s=1)["deadline_s"], 5)


class RoiTest(unittest.TestCase):
    def test_changed_unchanged_flicker(self):
        self.assertEqual(roi_diff([0, 10], [0, 200])["verdict"], "changed")
        self.assertEqual(roi_diff([0, 10], [1, 12])["verdict"], "unchanged")
        out = roi_diff([0, 10], [0, 200], flicker_cells=[1])
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertEqual(roi_diff([0], [0, 1])["verdict"], "inconclusive")


class DoctorBenchTest(unittest.TestCase):
    def test_doctor_fix_lines_and_probe_disclosure(self):
        out = doctor_report([
            {"name": "display", "ok": True},
            {"name": "model host", "ok": False, "fix": "start local model",
             "network_probe": "tcp 127.0.0.1:11434"}])
        self.assertFalse(out["ok"])
        self.assertEqual(out["checks"][1]["fix"], "start local model")
        self.assertFalse(out["keys_required"])

    def test_bench_percentiles_named_scope(self):
        out = bench_report([10, 12, 11, 100], hardware="laptop",
                           condition="1080p capture")
        self.assertEqual(out["n"], 4)
        self.assertEqual(out["p95_ms"], 100.0)
        self.assertIn("this machine", out["claim_scope"])


class McpTest(unittest.TestCase):
    def test_confirm_absent_and_resume_owner_only(self):
        s = fresh()
        out = mcp_dispatch(s, "confirm")
        self.assertFalse(out["confirm_available_via_mcp"])
        s.physical_input(key=True)
        self.assertFalse(mcp_dispatch(s, "resume")["ok"])
        self.assertTrue(mcp_dispatch(s, "status")["ok"])
        self.assertTrue(mcp_dispatch(s, "stop")["ok"])

    def test_annotate_validation_and_clear(self):
        s = fresh()
        self.assertFalse(s.annotate([{"shape": "scribble"}])["ok"])
        out = s.annotate([{"shape": "circle", "label": "here"}])
        self.assertEqual(out["annotations"], 1)
        self.assertEqual(s.annotate([])["annotations"], 0)


class BypassTest(unittest.TestCase):
    def test_takeover_during_reviewing_keeps_confirm(self):
        s = fresh()
        s.act({"kind": "click"}, envelope=s.envelope(), destructive=True)
        out = s.physical_input(key=True)
        self.assertEqual(s.state, "reviewing")
        self.assertTrue(out["confirm_still_pending"])
        self.assertFalse(s.resume(actor="owner")["ok"])

    def test_private_provider_allowlist_not_denylist(self):
        self.assertFalse(route_plan(provider="deepseek")["ok"])
        self.assertFalse(route_plan(provider="google-gemini")["ok"])
        self.assertTrue(route_plan(provider="groq")["ok"])
        self.assertTrue(route_plan(provider="deepseek", private=False)["ok"])

    def test_doctor_and_annotation_redact_secrets(self):
        out = doctor_report([{"name": "x", "ok": False,
                              "detail": "api_key=supersecretvalue"}])
        self.assertNotIn("supersecretvalue", str(out))
        s = fresh()
        s.annotate([{"shape": "label", "label": "token=supersecretvalue"}])
        self.assertNotIn("supersecretvalue", str(s.annotations))


class Bypass2Test(unittest.TestCase):
    def test_destructive_label_cannot_be_flagged_away(self):
        s = fresh()
        out = s.act({"kind": "click", "label": "Delete all"},
                    envelope=s.envelope(), destructive=False)
        self.assertEqual(out["reason"], "confirm-required")

    def test_annotate_after_stop_refused_and_observe_reviewing(self):
        s = fresh()
        s.act({"kind": "click", "label": "Reset"},
              envelope=s.envelope(), destructive=True)
        self.assertFalse(s.observe((0, 0, 5, 5))["ok"])
        s.stop()
        self.assertFalse(s.annotate([{"shape": "box"}])["ok"])

    def test_repeat_guard_ignores_coordinate_jitter(self):
        s = fresh(repeat_limit=2)
        for x in (5, 6):
            self.assertTrue(s.act({"kind": "click", "x": x, "label": "Next"},
                                  envelope=s.envelope())["ok"])
        out = s.act({"kind": "click", "x": 7, "label": "Next"},
                    envelope=s.envelope())
        self.assertEqual(out["reason"], "repeat-loop-guard")


class Bypass3Test(unittest.TestCase):
    def test_no_observe_no_mutating(self):
        s = ControlSession(now=Clock())
        out = s.act({"kind": "click"}, envelope=s.envelope())
        self.assertEqual(out["reason"], "no-observation-yet")

    def test_stringly_false_capabilities_and_hud(self):
        s = fresh(capabilities={"takeover": "false"})
        self.assertFalse(s.mutating_allowed)
        s2 = ControlSession(now=Clock())
        self.assertFalse(s2.observe((0, 0, 10, 10), hud_excluded="false")["ok"])
        self.assertFalse(mcp_dispatch(s2, "observe",
                                      {"geometry": [0, 0, 10, 10]})["ok"])

    def test_redaction_bearer_json_probe_bench(self):
        out = doctor_report([{"name": "x", "ok": False,
                              "detail": "Authorization: Bearer abcdefghij",
                              "network_probe": "https://u:p@host/x"}])
        self.assertNotIn("abcdefghij", str(out))
        self.assertNotIn("u:p@", str(out))
        out2 = doctor_report([{"name": "x", "ok": False,
                               "detail": '"api_key": "supersecretvalue"'}])
        self.assertNotIn("supersecretvalue", str(out2))
        self.assertNotIn("supersecretvalue",
                         str(bench_report([1], hardware="token=supersecretvalue")))
        self.assertFalse(doctor_report([])["ok"])

    def test_cumulative_deadband_and_nan(self):
        s = fresh()
        for _ in range(3):
            out = s.physical_input(dx=10, dy=0)
        self.assertTrue(out["paused"])
        s2 = fresh()
        self.assertTrue(s2.physical_input(dx=float("nan"))["paused"])

    def test_mcp_actor_spoof_and_confirm_defaults(self):
        s = fresh()
        s.physical_input(key=True)
        self.assertFalse(mcp_dispatch(s, "resume", actor="owner")["ok"])
        s2 = fresh()
        s2.act({"kind": "click", "label": "Reset"},
               envelope=s2.envelope(), destructive=True)
        self.assertFalse(s2.confirm()["ok"])
        out = s2.confirm(actor="owner", via="local")
        self.assertEqual(out["released_action"]["label"], "Reset")
        self.assertFalse(s2.confirm(actor="owner", via="local")["ok"])

    def test_out_of_bounds_click_refused(self):
        s = fresh()
        out = s.act({"kind": "click", "x": 99999, "y": 1},
                    envelope=s.envelope())
        self.assertEqual(out["reason"], "out-of-bounds")


if __name__ == "__main__":
    unittest.main()
