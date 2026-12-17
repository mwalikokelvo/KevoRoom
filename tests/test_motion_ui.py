import pathlib
import re
import unittest

from kevoroom.design_gate import MOTION_BUDGETS, check_motion_proof, contrast, scan_css
from kevoroom.motion_ui import (REJECTED, TOKENS, AsyncButton, ExitTransition,
                                ListModel, Spring, carry_plan,
                                destructive_confirm, motion_mode, relative_time,
                                resolve, rolling_number, sequence_plan,
                                stagger_plan, state_tokens, swipe_plan,
                                toggle_plan)

STATIC = pathlib.Path(__file__).resolve().parents[1] / "kevoroom" / "static"


def rows(n=6):
    return [{"id": f"t{i}", "label": f"Task {i}", "tag": "Work"} for i in range(n)]


def model(n=6, **kw):
    return ListModel(rows(n), "Nothing waiting.", "Add a task", **kw)


class Tokens(unittest.TestCase):
    def test_ladder(self):
        self.assertEqual((TOKENS["exit_ms"], TOKENS["enter_ms"],
                          TOKENS["crossfade_ms"], TOKENS["roll_ms"],
                          TOKENS["stagger_ms"], TOKENS["hero_ms"],
                          TOKENS["hero_back_ms"], TOKENS["beat_ms"],
                          TOKENS["fade_ms"]),
                         (150, 220, 180, 350, 40, 400, 300, 400, 160))
        self.assertLess(TOKENS["exit_ms"], TOKENS["enter_ms"])
        self.assertLess(TOKENS["hero_back_ms"], TOKENS["hero_ms"])
        self.assertEqual(TOKENS["spring_zeta"], 0.7)
        self.assertEqual(TOKENS["spring_zeta_serious"], 1.0)

    def test_demo_green_fails_ours_passes(self):
        self.assertLess(contrast("#ffffff", "#10a149"), 4.5)  # measured demo
        for t in state_tokens().values():
            self.assertGreaterEqual(t["contrast"], 4.5)

    def test_gate_budgets_do_not_drift(self):
        self.assertEqual(MOTION_BUDGETS["stagger_total_ms"], TOKENS["stagger_total_ms"])
        self.assertEqual(MOTION_BUDGETS["readable_within_ms"], TOKENS["readable_within_ms"])
        self.assertEqual(MOTION_BUDGETS["min_hit_px"], TOKENS["min_hit_px"])
        self.assertEqual(MOTION_BUDGETS["check_hold_ms"], TOKENS["check_hold_ms"])

    def test_rejected_named(self):
        for k in ("timer_checkmark", "blur_to_sharp", "swipe_only_action",
                  "casino_numbers", "tilt_3d_transitions", "motion_library"):
            self.assertIn(k, REJECTED)


class Reduced(unittest.TestCase):
    def test_os_first_override_cannot_cancel(self):
        self.assertEqual(motion_mode(True, override=False)["mode"], "reduced")
        self.assertEqual(motion_mode(False, low_power=True)["reason"], "low_power")
        self.assertEqual(motion_mode(False)["mode"], "full")
        self.assertIn("UNVERIFIED", motion_mode(None)["note"])

    def test_replacement_finishes_sooner(self):
        for name in ("roll", "stagger", "spring", "enter", "hero", "reflow", "beat"):
            r, f = resolve(name, "reduced"), resolve(name, "full")
            self.assertLessEqual(r["duration_ms"], f["duration_ms"], name)
            self.assertFalse(r["blocks_input"])
        self.assertEqual(resolve("hero", "reduced")["treatment"][:9], "crossfade")
        self.assertEqual(resolve("ambient", "reduced")["duration_ms"], 0)
        with self.assertRaises(ValueError):
            resolve("wobble")


class Sequence(unittest.TestCase):
    def test_data_never_waits(self):
        ok = sequence_plan([{"name": "check", "data_ready_ms": 0, "show_ms": 0,
                             "duration_ms": 300},
                            {"name": "count", "data_ready_ms": 300, "show_ms": 300,
                             "duration_ms": 350}])
        self.assertEqual(len(ok["steps"]), 2)
        with self.assertRaises(ValueError):  # the opener's fake sequencing
            sequence_plan([{"name": "row", "data_ready_ms": 0, "show_ms": 1400,
                            "duration_ms": 300}])
        with self.assertRaises(ValueError):  # two heroes
            sequence_plan([{"name": "a", "data_ready_ms": 0, "show_ms": 0,
                            "duration_ms": 300},
                           {"name": "b", "data_ready_ms": 0, "show_ms": 0,
                            "duration_ms": 300}])


class Button(unittest.TestCase):
    def test_label_and_size_floors(self):
        with self.assertRaises(ValueError):
            AsyncButton("Send")
        with self.assertRaises(ValueError):
            AsyncButton("Send report", height_px=36)

    def test_full_verified_flow(self):
        b = AsyncButton("Merge pull request", variant="morph", cancellable=True)
        self.assertTrue(b.press(0))
        self.assertEqual(b.view(0)["press_scale"], 0.97)
        self.assertTrue(b.start(80))
        v = b.view(300)
        self.assertTrue(v["aria_busy"] and v["label_visible"])
        self.assertFalse(v["morphed"])          # fast ops never morph
        self.assertFalse(v["cancel_offered"])
        self.assertFalse(b.press(300))          # duplicate blocked in code
        self.assertFalse(b.start(300))
        v = b.view(900)
        self.assertTrue(v["morphed"])           # proven long (>600ms)
        self.assertGreaterEqual(v["hit_px"], 44)
        self.assertTrue(v["label_visible"])     # words never eaten
        self.assertTrue(b.view(4000)["cancel_offered"])
        with self.assertRaises(ValueError):     # unverified check refused
            b.succeed(4100, verified=False, outcome="Merged")
        v = b.succeed(4100, verified=True, outcome="Pull request merged",
                      detail="checks green")
        self.assertTrue(v["check"])
        self.assertLessEqual(v["check_hold_ms"], 300)
        self.assertEqual(v["time_to_readable_outcome_ms"], 0)
        self.assertTrue(v["result_slot_reserved"])
        self.assertEqual(v["announce_once"], "Pull request merged")
        self.assertIsNone(b.view(4200)["announce_once"])  # once only
        self.assertEqual(v["duplicate_submits_blocked"], 2)

    def test_error_timeout_cancel_disabled(self):
        b = AsyncButton("Import book", cancellable=True)
        b.start(0)
        v = b.fail(500, "File could not be read")
        self.assertEqual(v["state"], "error")
        self.assertTrue(v["retry_offered"])
        self.assertFalse(v["check"])
        b.start(600)
        self.assertEqual(b.fail(900, "No answer", timeout=True)["state"], "timeout")
        b.start(1000)
        with self.assertRaises(ValueError):
            b.cancel(1500)                      # too early to offer
        self.assertEqual(b.cancel(5000)["state"], "cancelled")
        with self.assertRaises(ValueError):
            AsyncButton("Delete room", disabled_reason="owner only").start(0)
        with self.assertRaises(ValueError):
            AsyncButton("Import book").succeed(0, True, "Done")  # no op, no check


class Roll(unittest.TestCase):
    def test_changed_digits_only(self):
        r = rolling_number(4280, 4400, prefix="$")
        changed = [d for d in r["digits"] if d["changed"]]
        self.assertEqual([d["wheel"] for d in changed], [[2, 3, 4], [8, 9, 0]])
        self.assertTrue(any(d.get("pinned") for d in r["digits"]))
        self.assertEqual(r["committed_value"], 4400)   # instant commit
        self.assertEqual(r["announce_once"], "$4,400")
        self.assertTrue(r["tabular"] and r["intermediates_aria_hidden"])
        self.assertTrue(250 <= r["duration_ms"] <= 500)

    def test_direction_width_and_clamp(self):
        self.assertEqual(rolling_number(4400, 4160)["direction"], "down")
        r = rolling_number(999, 1000)
        self.assertEqual(r["reserved_width_chars"], 5)
        self.assertTrue(any(d.get("new_slot") for d in r["digits"]))
        big = rolling_number(0, 999999)
        self.assertLessEqual(big["duration_ms"], 500)  # huge jump, capped theatre

    def test_refusals_and_soft_paths(self):
        for kind in ("clock", "playback", "streaming", "token_counter", "alarm"):
            with self.assertRaises(ValueError):
                rolling_number(1, 2, kind=kind)
        self.assertEqual(rolling_number(1, 2, reduced=True)["treatment"], "instant")
        self.assertEqual(rolling_number(1, 2, updates_per_sec=4)["treatment"], "instant")
        self.assertIn("no dramatic", rolling_number(
            30, 0, loss_sensitive=True)["treatment"])
        self.assertEqual(rolling_number(4400, 4280, reset=True)["treatment"], "fade")


class Lists(unittest.TestCase):
    def test_stagger_caps(self):
        p = stagger_plan(20)
        self.assertEqual(p["animated_items"], 8)
        self.assertLessEqual(p["total_ms"], 600)       # demo measured ~700
        self.assertEqual(p["delays_ms"][:3], [0, 40, 80])
        self.assertFalse(p["blur"])
        self.assertTrue(p["interactive_immediately"])
        for reason in ("back", "filter", "sort", "refresh"):
            self.assertEqual(stagger_plan(9, reason=reason)["total_ms"], 0)
        self.assertEqual(stagger_plan(9, reduced=True)["treatment"], "instant")

    def test_count_correct_in_beat_and_undo(self):
        m = model()
        r = m.remove("t1", now_ms=0)
        self.assertEqual(r["count"], 5)                # not the stale "6 tasks"
        self.assertEqual(r["beat_ms"], 400)
        self.assertTrue(r["beat_is_undo_window"])
        self.assertEqual(m.undo()["count"], 6)         # beat cancels
        m.remove("t1", now_ms=0)
        m.tick(1000)
        self.assertEqual(m.count, 5)
        self.assertEqual(m.undo()["when"], "after exit, original place")
        self.assertEqual([i["id"] for i in m.items][1], "t1")

    def test_verified_gate_empty_focus_bulk(self):
        m = model(2)
        with self.assertRaises(ValueError):
            m.remove("t0", kind="ci", verified=False)
        with self.assertRaises(ValueError):
            m.remove("t0", kind="agent")               # unknown is not verified
        r = m.remove("t0", kind="ci", verified=True, bulk=True)
        self.assertEqual(r["beat_ms"], 0)              # bulk is not treacle
        self.assertEqual(r["focus_to"], "t1")
        r = m.remove("t1")
        self.assertEqual(r["empty"], {"words": "Nothing waiting.",
                                      "action": "Add a task"})
        self.assertEqual(r["focus_to"], "heading")

    def test_remote_and_scrolled_insert_behind_pill(self):
        m = model(3)
        r = m.insert({"id": "x", "label": "New"}, remote=True)
        self.assertFalse(r["applied"])
        self.assertEqual(r["pill"], "1 new")
        r = m.insert({"id": "y", "label": "Mine"}, scroll_at_top=False)
        self.assertEqual(r["pill"], "2 new")
        self.assertEqual(m.count, 3)                   # nothing yanked
        self.assertEqual(m.apply_pending()["count"], 5)
        with self.assertRaises(ValueError):
            ListModel(rows(2) + rows(1), "e", "a")     # duplicate keys
        with self.assertRaises(ValueError):
            m.insert({"id": "z", "label": "Z", "tag_colour": "red"})
        with self.assertRaises(ValueError):   # self-review: duplicate insert
            m.insert({"id": "x", "label": "Again"}, remote=True)
        with self.assertRaises(ValueError):
            sequence_plan([])


class Exit(unittest.TestCase):
    def test_exit_and_interrupt(self):
        e = ExitTransition("delete dialog", "row-menu-button")
        v = e.close(0)
        self.assertEqual(v["duration_ms"], 150)
        self.assertEqual(v["pointer_events"], "none")
        self.assertFalse(v["in_tab_order"])
        self.assertEqual(v["focus_to"], "row-menu-button")
        self.assertTrue(v["scrim_synced"] and v["committed_immediately"])
        self.assertAlmostEqual(e.opacity(75), 0.5, places=2)
        self.assertEqual(e.reopen(75)["from_opacity"], 0.5)
        self.assertEqual(ExitTransition("x", "y").close(0, "error")["duration_ms"], 0)
        self.assertEqual(ExitTransition("x", "y", reduced=True).close(0)["scale_to"], 1.0)

    def test_destructive_confirm(self):
        c = destructive_confirm("Delete", "the reading room",
                                "Removes the room and its 24 files for everyone.")
        self.assertIn("reading room", c["title"])
        self.assertTrue(c["safe"]["same_size"])
        for verb in ("OK", "Yes", "Confirm"):
            with self.assertRaises(ValueError):
                destructive_confirm(verb, "room", "all of it")


class Springs(unittest.TestCase):
    def test_zeta_and_settle(self):
        s = Spring(0, 100)
        self.assertEqual(s.c, 28.0)                    # 400/28 => zeta 0.7
        self.assertLessEqual(s.settle_ms(), 600)
        peak, t = 0, Spring(0, 100)
        for _ in range(80):
            peak = max(peak, t.step(10))
        self.assertTrue(100 < peak < 110)              # one small overshoot
        self.assertTrue(t.settled)

    def test_serious_and_interruptible(self):
        self.assertEqual(Spring(0, 10, kind="alarm").zeta, 1.0)
        with self.assertRaises(ValueError):
            Spring(0, 10, kind="release", zeta=0.7)
        with self.assertRaises(ValueError):
            Spring(0, 10, kind="text")
        with self.assertRaises(ValueError):
            Spring(0, 10, zeta=0.3)
        s = Spring(0, 100)
        for _ in range(10):
            s.step(10)
        x, v = s.x, s.v
        s.retarget(0)                                  # re-grab mid-flight
        self.assertEqual((s.x, s.v), (x, v))           # no restart, no jump

    def test_swipe_and_toggle(self):
        with self.assertRaises(ValueError):
            swipe_plan("Archive", "")
        p = swipe_plan("Archive", "row menu", offset_px=20)
        self.assertFalse(p["commits"])
        self.assertEqual(p["colour"], "neutral")       # archive is not delete
        self.assertFalse(swipe_plan("Archive", "menu", offset_px=200,
                                    from_edge=True)["commits"])
        t = toggle_plan("Focus", True, persisted=False)
        self.assertTrue(t["springs_back"])
        self.assertFalse(t["on"])                      # never lies


class Carry(unittest.TestCase):
    def test_contract_and_fallbacks(self):
        p = carry_plan("book_cover")
        self.assertEqual(p["heroes"], 1)
        self.assertLess(p["back_ms"], p["forward_ms"])
        self.assertIn("exact cell", p["return_to"])
        self.assertIn("placeholder", carry_plan("book_cover", has_image=False)["hero"])
        for kw in ({"deep_link": True}, {"source_rect": False},
                   {"item_exists": False}, {"reduced": True}):
            f = carry_plan("book_cover", **kw)
            self.assertEqual(f["treatment"], "crossfade", kw)
            self.assertTrue(f["scroll_restored"])
        with self.assertRaises(ValueError):
            carry_plan("queue_row")
        with self.assertRaises(ValueError):
            carry_plan("photo", decoded=False)

    def test_relative_time(self):
        self.assertEqual(relative_time(30), "now")
        self.assertEqual(relative_time(600), "10m")
        self.assertEqual(relative_time(7200, clock="9:41"), "9:41")
        self.assertEqual(relative_time(3 * 86400, weekday="Tue"), "Tue")


def good_proof():
    return {"motions": [{"name": "make_room", "question": "where did it go",
                         "entry": "fade in as siblings part", "exit": "150ms fade",
                         "duration_ms": 240, "properties": ["transform", "opacity"],
                         "reduced": "crossfade in place", "blocks_input": False,
                         "interruptible": True}],
            "reduced_motion_proof": True, "ab_same_fixture": True,
            "action_runs": 2, "cancel_path_shown": True, "cursor_shown": True,
            "muted_legible": True, "one_hero_at_a_time": True,
            "hit_area_during_px": 44, "stagger_total_ms": 500,
            "time_to_readable_outcome_ms": 0, "check_hold_ms": 300,
            "state_colours": [["#ffffff", "#166534"]],
            "post_state": {"expected": {"count": 4}, "observed": {"count": 4}}}


class Gate(unittest.TestCase):
    def test_good_passes_omission_fails(self):
        self.assertEqual(check_motion_proof(good_proof()), [])
        self.assertTrue(check_motion_proof({}))
        self.assertTrue(check_motion_proof(None))

    def test_the_demos_would_fail(self):
        p = good_proof()
        p["hit_area_during_px"] = 35                   # measured morph circle
        p["stagger_total_ms"] = 700                    # measured cascade
        p["time_to_readable_outcome_ms"] = 1100        # measured morph latency
        p["state_colours"] = [["#ffffff", "#10a149"]]
        p["post_state"] = {"expected": {"count": 4}, "observed": {"count": 6}}
        p["check_hold_ms"] = 550
        problems = " ".join(check_motion_proof(p))
        for word in ("44px", "600ms", "latency", "AA", "data was not", "theatre"):
            self.assertIn(word, problems)

    def test_entry_without_exit_blur_blocking(self):
        p = good_proof()
        p["motions"][0].update(exit="", properties=["filter"], blocks_input=True,
                               interruptible=False, question="")
        problems = " ".join(check_motion_proof(p))
        for word in ("glitch", "blur never", "never block", "interruptible", "cut it"):
            self.assertIn(word, problems)
        p = good_proof()
        p["motions"][0]["properties"] = ["height"]
        self.assertTrue(check_motion_proof(p))
        p["height_animation_perf_proof"] = True
        self.assertEqual(check_motion_proof(p), [])


class Assets(unittest.TestCase):
    def test_js_css_mirror_tokens_and_rules(self):
        js = (STATIC / "motion.js").read_text(encoding="utf-8")
        css = (STATIC / "motion.css").read_text(encoding="utf-8")
        for key, value in TOKENS.items():
            self.assertRegex(js, rf"{key}: {re.escape(str(value))}\b", key)
        for needle in ("aria-busy", "prefers-reduced-motion", "duplicate-blocked",
                       "verified !== true", "serious controls get zeta",
                       "first_paint", "pointerEvents"):
            self.assertIn(needle, js)
        self.assertNotIn("blur", js.split("*/", 1)[1])
        self.assertNotIn("blur(", css)
        self.assertIn("tabular-nums", css)
        self.assertIn("min-height:44px", css)
        audit = scan_css(css)
        self.assertTrue(audit["reduced_motion"] and audit["focus_visible"])
        self.assertFalse(audit["fonts_over_ceiling"])

    def test_wired_into_room_honestly(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        server = (STATIC.parent / "server.py").read_text(encoding="utf-8")
        for s in (html, sw, server):
            self.assertIn("motion.js", s)
            self.assertIn("motion.css", s)
        self.assertIn("markBusy", app)
        self.assertIn("no success claim", app)


if __name__ == "__main__":
    unittest.main()
