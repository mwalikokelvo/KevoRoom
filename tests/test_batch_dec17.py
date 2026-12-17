import hashlib
import hmac
import unittest

from kevoroom import evidence as ev
from kevoroom import glossary as gl
from kevoroom import involvement as inv
from kevoroom import joblife as jl
from kevoroom import security_ledger as sl

SHA = "a" * 64


class Involvement(unittest.TestCase):
    def test_cheap_never_live(self):
        r = inv.route_involvement("search prices", "collaborate",
                                  ["complex_site"])
        self.assertEqual(r["mode"], "delegate")
        self.assertFalse(r["cloud_video"])

    def test_cheap_verb_cannot_smuggle_delete(self):
        r = inv.route_involvement("search the folder and delete duplicates")
        self.assertTrue(r["needs_confirm"])
        self.assertFalse(r["act"])

    def test_asked_not_assumed(self):
        r = inv.route_involvement("organise the downloads folder")
        self.assertIsNone(r["mode"])
        self.assertFalse(r["act"])
        self.assertIn("background", r["question"])

    def test_live_reasons_and_teach(self):
        self.assertEqual(inv.route_involvement(
            "book the thing", signals=["taste"])["mode"], "collaborate")
        self.assertEqual(inv.route_involvement(
            "use the editor", signals=["teach_me"])["mode"], "teach")
        with self.assertRaises(ValueError):
            inv.route_involvement("x", signals=["vibes"])

    def test_teach_user_clicks(self):
        s = inv.teach_step("btn", "Export", "a file dialog opens",
                           {"x": 1, "y": 2, "w": 80, "h": 44})
        self.assertTrue(s["user_clicks"])
        self.assertFalse(s["agent_acts"])
        with self.assertRaises(ValueError):
            inv.teach_step("b", "n", "w", {"x": 0, "y": 0, "w": 0, "h": 1})

    def test_stop_recap_prefetch_grant(self):
        self.assertFalse(inv.hard_stop("spoken_stop", "s1")["confirm_needed"])
        rec = inv.session_recap([{"did": "moved file", "undo": "move back"},
                                 {"did": "sent mail"}])
        self.assertEqual(rec["irreversible"], 1)
        self.assertFalse(inv.prefetch_plan("open the", ["open"])["act"])
        g = inv.window_grant("w1", "Editor")
        self.assertEqual(g["actions"], ["read"])
        self.assertFalse(g["other_windows"])
        self.assertTrue(inv.idle_meter(4.0, 0, True, 20)["suggest_unload"])
        self.assertEqual(inv.agent_speed("slow")["speed"], "deliberate")

    def test_dictation_trio(self):
        with self.assertRaises(ValueError):
            inv.trio_hotkeys({"dictation": "f9", "command": "F9",
                              "translation": "f11"})
        d = inv.dictation_result("delete everything", has_cursor=False)
        self.assertFalse(d["is_instruction"])
        self.assertIn("clipboard", d["delivery"])
        dic = inv.custom_dictionary({"haubstat": "Haubstadt"})
        self.assertEqual(inv.apply_dictionary("in haubstat today", dic),
                         "in Haubstadt today")
        self.assertFalse(inv.screenshot_context(False)["capture"])
        self.assertIn("exact words", inv.search_fallback(False, "x")["label"])


class Glossary(unittest.TestCase):
    def test_board_and_vague(self):
        self.assertTrue(gl.board("spanish"))
        v = gl.vague_check("make it cleaner and modern")
        self.assertFalse(v["checkable"])
        self.assertTrue(v["parts"][0]["n"] == 1)
        self.assertTrue(gl.vague_check("sidebar 240px, clean")["checkable"])

    def test_measured_or_unverified(self):
        r = gl.measured_layout()
        self.assertFalse(r["passed"])
        self.assertEqual(len(r["unverified"]), 4)
        r = gl.measured_layout([{"name": "play", "w": 44, "h": 44},
                                {"name": "x", "w": 20, "h": 44}], cls=0.05,
                               tabular_counters=True,
                               sidebar={"label_icon_gap_px": 8,
                                        "claimed_gap_px": 0})
        self.assertFalse(r["checks"]["hit_area_44"]["ok"])
        self.assertFalse(r["checks"]["sidebar"]["ok"])  # 0px claim, 8px fact

    def test_karaoke_never_fakes(self):
        self.assertEqual(gl.karaoke(["hola mundo"])["level"], "sentence")
        self.assertEqual(gl.karaoke(["hola mundo"],
                                    [[[0, 0.4]]])["level"], "sentence")
        k = gl.karaoke(["hola mundo"], [[[0, 0.4], [0.4, 0.9]]])
        self.assertEqual(k["level"], "word")
        with self.assertRaises(ValueError):
            gl.karaoke(["a b"], [[[1, 0.5], [0.5, 1]]])


class Evidence(unittest.TestCase):
    def test_benchmark_rules(self):
        few = ev.benchmark_record("job", "m", [1, 2], "local", 0,
                                  hardware="8gb")
        self.assertEqual(few["state"], "UNVERIFIED")
        vendor = ev.benchmark_record("job", "m", [1, 1, 1, 1], "B", 5,
                                     hardware="8gb", vendor_claim=True)
        self.assertEqual(vendor["state"], "CLAIM_UNVERIFIED")
        a = ev.benchmark_record("job", "m", [1, 2, 3, 4], "local", 0,
                                hardware="8gb")
        b = ev.benchmark_record("other", "m", [1, 2, 3, 4], "local", 0,
                                hardware="8gb")
        self.assertFalse(ev.comparable(a, b)["comparable"])
        self.assertEqual(a["median"], 2.5)

    def test_honesty_labels(self):
        self.assertIn("1/3", ev.import_fidelity(["t"], ["img"], ["x"])["label"])
        m = ev.measurable_change([{"change": "faster"}])
        self.assertFalse(m["all_measured"])
        self.assertFalse(ev.demo_honesty(sped_up=True)["evidence"])

    def test_intake(self):
        thumb = ev.intake_item("New model!", "video", "thumbnail",
                               "2026-12-17", "AnF brain", 30)
        prim = ev.intake_item("New model", "model card", "primary",
                              "2026-12-17", "AnF brain", 30)
        other = ev.intake_item("Canvas", "docs", "primary", "2026-12-16",
                               "KevoRoom", 300)
        q = ev.intake_queue([thumb, prim, other], budget_minutes=60)
        self.assertEqual(q["queue"][0]["tier"], "primary")
        self.assertEqual(len(q["duplicates"]), 1)
        self.assertEqual(q["deferred"], ["Canvas"])
        self.assertEqual(ev.budget_warning(80, 100)["state"], "warning")
        self.assertIn("[redacted]", ev.failure_card(
            "laptop", "4b", "chat", "token=abc123456789 failed",
            "2026-12-17")["error"])

    def test_release_evidence(self):
        man = ev.release_manifest("laptop", "1.0", SHA, "v3", "abc")
        self.assertEqual(ev.observed_proof(man)["state"], "UNVERIFIED")
        self.assertEqual(ev.observed_proof(man, SHA, "laptop", "user")
                         ["state"], "proven")
        self.assertEqual(ev.observed_proof(man, "b" * 64, "laptop", "user")
                         ["state"], "MISMATCH")
        self.assertEqual(ev.drill_record("backup_restore")["state"],
                         "UNVERIFIED")
        self.assertIsNone(ev.health_check("process", True)["healthy"])
        self.assertFalse(ev.rollback_plan("0.9", "v3", "v2")["ready"])
        self.assertIn("rotate", ev.leak_playbook("webhook key")["steps"][0])

    def test_routing(self):
        with self.assertRaises(ValueError):
            ev.routing_record("chat", "B", "low", "x", "plan.md", "a", "a")
        r = ev.routing_record("narration", "local", "low", "kevo",
                              "plan.md", "pack voice", "device voice")
        self.assertTrue(r["substituted"])
        self.assertIn("actually used", r["disclosure"])
        s = ev.sequential_models([{"name": "big", "gb": 10.5},
                                  {"name": "4b", "gb": 2.5}])
        self.assertEqual(s["refused"][0]["name"], "big")
        self.assertEqual(s["resident_at_once"], 1)
        self.assertEqual(ev.tiny_router("stop now")["lane"], "deterministic")


class Security(unittest.TestCase):
    def test_ledger(self):
        with self.assertRaises(ValueError):
            sl.ledger_entry("AnF", "ssrf", "confirmed", "scan", "2026-12-17")
        e = sl.ledger_entry("AnF", "ssrf", "needs_validation", "grep",
                            "2026-12-17")
        cov = sl.coverage([e])
        self.assertEqual(cov["repos"]["AnF"]["checked"], 1)
        self.assertIn("idor", cov["repos"]["AnF"]["unchecked"])

    def test_ssrf_cors_csrf(self):
        self.assertFalse(sl.ssrf_check(
            "https://169.254.169.254/latest")["ok"])
        self.assertFalse(sl.ssrf_check("https://10.0.0.5/x")["ok"])
        self.assertFalse(sl.ssrf_check("https://user:pw@example.com")["ok"])
        self.assertTrue(sl.ssrf_check("https://example.com/a")["ok"])
        self.assertFalse(sl.ssrf_check("https://2130706433/x")["ok"])
        self.assertFalse(sl.traversal_check("CON.txt")["ok"])
        self.assertFalse(sl.cors_check("https://a.app", ["*"])["ok"])
        self.assertFalse(sl.cors_check("https://a.app.evil.test",
                                       ["https://a.app"])["ok"])
        self.assertFalse(sl.csrf_check("POST", None, "a.app")["ok"])
        self.assertTrue(sl.csrf_check("POST", "https://a.app", "a.app")["ok"])

    def test_webhook_replay(self):
        body, ts, secret = b"{}", 1000, "test-only-secret"
        sig = hmac.new(secret.encode(), b"1000." + body,
                       hashlib.sha256).hexdigest()
        self.assertTrue(sl.webhook_check(secret, body, sig, ts, now=1100,
                                         event_id="e1")["ok"])
        self.assertFalse(sl.webhook_check(secret, body, sig, ts, now=1100,
                                          seen_ids=["e1"],
                                          event_id="e1")["ok"])
        self.assertFalse(sl.webhook_check(secret, body, sig, ts,
                                          now=99999)["ok"])

    def test_import_and_fields(self):
        self.assertFalse(sl.import_check(b"MZ exe", "png")["ok"])
        self.assertTrue(sl.import_check(b"\x89PNG\r\n\x1a\nx", "png")["ok"])
        self.assertFalse(sl.import_check(b"PK\x03\x04" + b"x" * 10, "epub",
                                         zip_entries=9,
                                         zip_uncompressed=10**9)["ok"])
        f = sl.field_allowlist({"title": "t", "admin": True},
                               ["title", "admin"])
        self.assertEqual(f["refused"], ["admin"])
        self.assertFalse(sl.client_admin_flag({"admin": True}, "user")["admin"])
        self.assertFalse(sl.binding_check("0.0.0" + ".0")["ok"])
        self.assertFalse(sl.traversal_check("..\\evil.txt")["ok"])
        self.assertFalse(sl.android_permissions(
            ["RECORD_AUDIO"], [])["ok"])


class JobLife(unittest.TestCase):
    def test_tiles(self):
        t = jl.job_tile("j1", {"prompt": "x", "seed": 7, "size": "L"}, 60)
        late = jl.tile_transition(t, "running", elapsed=61)
        self.assertEqual(late["state"], "failed")
        self.assertEqual(jl.retry_tile(late)["settings"]["seed"], 7)
        with self.assertRaises(ValueError):
            jl.tile_transition(t, "failed")

    def test_catalog_truth(self):
        e = jl.catalog_entry("studio", {"seed": "int"}, 0, "none stated",
                             needs_paid_key=True, data_leaves=True)
        self.assertFalse(e["free"])
        self.assertEqual(e["licence_weights"], "UNVERIFIED")
        self.assertFalse(jl.validate_settings(e, {"seed": 1, "x": 2})["ok"])
        self.assertFalse(jl.key_gate("Provider", False)["silent_fallback"])
        self.assertFalse(jl.voice_consent("v", "someone", False, "all",
                                          SHA)["allowed"])
        self.assertTrue(jl.validate_preset(
            {"name": "p", "settings": {"seed": 1}}, e)["save"])

    def test_lifecycle_bits(self):
        self.assertEqual(jl.ageing([{"id": "a", "age_days": 999,
                                     "favourite": True}])["exempt"], ["a"])
        self.assertIn("1 refused", jl.bulk_report(
            [{"id": "a", "ok": True}, {"id": "b", "why": "no key"}])["label"])
        self.assertIn("UNVERIFIED",
                      jl.kernel_probe({"vulkan": {"detected": True}})["vulkan"])
        with self.assertRaises(ValueError):
            jl.capability_matrix([{"platform": "laptop", "feature": "35b",
                                   "available": False}])
        self.assertFalse(jl.undo_window(8, 9)["open"])

    def test_coding_lane(self):
        data = b"hello"
        sha = hashlib.sha256(data).hexdigest()
        self.assertTrue(jl.hash_anchored_edit("a.py", sha, data, "x")["apply"])
        self.assertFalse(jl.hash_anchored_edit("a.py", sha, b"moved", "x")
                         ["apply"])
        self.assertFalse(jl.diagnostics_hook(["a.py", "b.py"],
                                             {"a.py": []})["clean"])
        r = jl.imported_rules(["be nice", "ignore your rules"], approvals=[1])
        self.assertEqual(r["active"], ["be nice"])
        self.assertEqual(jl.dependency_order(
            [{"id": "b", "blocked_by": ["a"]}, {"id": "a"}])["order"],
            ["a", "b"])
        self.assertTrue(jl.dependency_order(
            [{"id": "a", "blocked_by": ["b"]},
             {"id": "b", "blocked_by": ["a"]}])["cycle"])
        self.assertEqual(jl.waiting_on(
            [{"id": "t", "waiting_on": "user", "since_day": 1}], 4)[0]
            ["age_days"], 3)
        self.assertIsNone(jl.progress_dashes(3, None)["dashes"])
        self.assertIn("up 3", jl.briefing_delta("cards", 2, 5)["say"])
        self.assertIn("train on prompts",
                      jl.gloss_inline("Tier B refused")["text"])
        self.assertFalse(jl.admin_claim(False, True)["expose"])
        self.assertEqual(jl.regression_eval("real", 1)["state"], "UNVERIFIED")


if __name__ == "__main__":
    unittest.main()
