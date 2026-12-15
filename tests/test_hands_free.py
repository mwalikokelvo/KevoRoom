import unittest

from kevoroom.hands_free import parse_spoken_command, spoken_summary


class ParseSpokenCommand(unittest.TestCase):
    def test_vision_sentence_splits_task_and_wake(self):
        got = parse_spoken_command(
            "Kevo, tell Muse to build the next Spanish slice and wake me at 7")
        self.assertEqual(got["kind"], "queue_task")
        self.assertEqual(got["target"], "muse")
        self.assertEqual(got["title"], "build the next Spanish slice")
        # A spoken sentence is intake only until the gate is attached.
        self.assertEqual(got["gate_status"], "proposed")
        self.assertTrue(got["needs_gate"])
        self.assertFalse(got["claimable"])
        self.assertFalse(got["applied"])
        self.assertEqual(got["local_actions"],
                         [{"action": "set_wake", "hour": 7, "minute": 0,
                           "owner": "anf_local"}])

    def test_wake_only_stays_local(self):
        got = parse_spoken_command("wake me at 6:30 am")
        self.assertEqual(got["kind"], "local_action")
        self.assertIsNone(got["room"])
        self.assertEqual(got["local_actions"][0]["hour"], 6)
        self.assertEqual(got["local_actions"][0]["minute"], 30)

    def test_voice_approval_never_applies_itself(self):
        got = parse_spoken_command("approve the Spanish release")
        self.assertEqual(got["kind"], "decision_intent")
        self.assertEqual(got["decision"], "approve")
        self.assertTrue(got["requires_owner_confirmation"])
        self.assertFalse(got["applied"])

    def test_status_is_read_only(self):
        got = parse_spoken_command("what's happening")
        self.assertEqual(got["kind"], "status_query")
        self.assertTrue(got["read_only"])

    def test_secret_like_text_is_refused(self):
        got = parse_spoken_command("tell Muse the api key is abc123")
        self.assertEqual(got["kind"], "refused")
        self.assertTrue(got["do_not_post"])

    def test_room_scanner_shapes_are_refused(self):
        for text in ("tell Muse github_pat_abc123def456",
                     "my token is abc12345",
                     "tell Muse AKIA1234567890ABCDEF",  # guard:allow G01 fake fixture
                     "tell Muse eyJaaaaaaaaaa.bbbbbbbbbb.cccccccccc"):
            got = parse_spoken_command(text)
            self.assertEqual(got["kind"], "refused", text)
            self.assertTrue(got["do_not_post"], text)

    def test_invalid_wake_time_asks_clarification(self):
        got = parse_spoken_command("wake me at 25:99")
        self.assertEqual(got["kind"], "refused")
        self.assertEqual(got["reason"], "invalid_wake_time")

    def test_malformed_wake_never_sets_wrong_alarm(self):
        for text in ("wake me at 7:5", "wake me at 100", "wake me at 7.5",
                     "wake me at 7 30", "wake me at 7amx",
                     "wake me at 7 and wake me at 25",
                     "wake me at 7 and wake me at 8"):
            got = parse_spoken_command(text)
            self.assertEqual(got["kind"], "refused", text)
            self.assertNotIn("local_actions", got, text)

    def test_midnight_and_noon(self):
        self.assertEqual(parse_spoken_command(
            "wake me at 12 am")["local_actions"][0]["hour"], 0)
        self.assertEqual(parse_spoken_command(
            "wake me at 12 pm")["local_actions"][0]["hour"], 12)

    def test_bare_approve_is_decision_intent_needing_binding(self):
        got = parse_spoken_command("approve")
        self.assertEqual(got["kind"], "decision_intent")
        self.assertIsNone(got["subject"])
        self.assertTrue(got["needs_decision_binding"])
        self.assertFalse(got["applied"])

    def test_unknown_lands_as_unclaimable_intake(self):
        got = parse_spoken_command("the stories feel too easy at B1")
        self.assertEqual(got["kind"], "intake_note")
        self.assertFalse(got["claimable"])


class SpokenSummary(unittest.TestCase):
    def test_blocked_asks_for_one_word_decision(self):
        line = spoken_summary({"title": "Spanish release",
                               "status": "blocked",
                               "reason": "waiting on your release tap"})
        self.assertIn("approve or reject", line)

    def test_done_names_evidence(self):
        line = spoken_summary({"title": "Home loop", "status": "merged",
                               "evidence": "PR 70, checks green"})
        self.assertEqual(line, "Home loop: done, PR 70, checks green.")


if __name__ == "__main__":
    unittest.main()
