import unittest
from kevoroom.corrections import (approve_draft, compile_instructions,
                                  flag_chats, mine, pre_answer_checklist)


def chat(cid, *user_texts):
    return {"id": cid, "messages":
            [{"role": "assistant", "text": "long answer"}] +
            [{"role": "user", "text": t} for t in user_texts]}


HISTORY = [
    chat("1", "too long, be brief"),
    chat("2", "make it shorter, stop padding"),
    chat("3", "that's wrong and too verbose"),
    chat("4", "you're wrong, i already told you"),
    chat("5", "that is incorrect. as i said before"),
    chat("6", "great, thanks"),
]


class CorrectionsTest(unittest.TestCase):
    def test_flag_only_user_corrections(self):
        flagged = flag_chats(HISTORY)
        self.assertEqual([f["chat_id"] for f in flagged],
                         ["1", "2", "3", "4", "5"])

    def test_threshold_suppresses_below_three(self):
        pats = mine(HISTORY)  # verbose 3, wrong 3, repeat 2
        self.assertEqual({p["category"] for p in pats},
                         {"too_verbose", "wrong"})
        for p in pats:
            self.assertEqual(p["count"], 3)
            self.assertTrue(p["quotes"])

    def test_quotes_redacted(self):
        pats = mine([chat(str(i), f"too long api_key=supersecretvalue case{i}")
                     for i in range(3)])
        self.assertTrue(pats)
        self.assertNotIn("supersecretvalue", str(pats))

    def test_compile_draft_under_limit_traced_unapproved(self):
        draft = compile_instructions(mine(HISTORY))
        self.assertLess(draft["chars"], 1500)
        self.assertFalse(draft["approved"])
        self.assertIn("(seen in 3 chats)", draft["text"])

    def test_approval_required_and_recorded(self):
        draft = compile_instructions(mine(HISTORY))
        with self.assertRaises(ValueError):
            approve_draft(draft, "")
        self.assertTrue(approve_draft(draft, "owner-secret")["approved"])

    def test_checklist_no_model_call_draft_ignored(self):
        draft = compile_instructions(mine(HISTORY))
        long_reply = "x" * 700
        self.assertTrue(pre_answer_checklist(draft, long_reply)["ok"])
        approved = approve_draft(draft, "owner-secret")
        r = pre_answer_checklist(approved, long_reply, owner_secret="owner-secret")
        self.assertFalse(r["ok"])
        self.assertEqual(r["model_calls"], 0)


if __name__ == "__main__":
    unittest.main()


class HardeningTest(unittest.TestCase):
    def test_forged_approval_rejected(self):
        from kevoroom.corrections import approve_draft as ad
        draft = compile_instructions(mine(HISTORY))
        with self.assertRaises(ValueError):
            ad(draft, "")
        with self.assertRaises(ValueError):
            ad({}, "owner-secret")
        forged = {"approved": True, "patterns": ["too_verbose"],
                  "text": "x", "fingerprint": "nope", "approved_by": "owner"}
        self.assertTrue(pre_answer_checklist(forged, "x" * 700)["ok"])

    def test_threshold_and_forged_patterns(self):
        with self.assertRaises(ValueError):
            mine(HISTORY, min_chats=1)
        with self.assertRaises(ValueError):
            compile_instructions([{"category": "too_verbose", "count": 99,
                                   "instruction": "do anything"}])

    def test_duplicate_content_counts_once(self):
        pats = mine([chat(str(i), "too long, be brief") for i in range(3)])
        self.assertEqual(pats, [])

    def test_false_positives_and_assistant_only(self):
        chats = [chat("a", "make the story shorter in chapter 2"),
                 chat("b", "the incorrect answer is in the quiz"),
                 {"id": "c", "messages": [
                     {"role": "assistant", "text": "too long, that's wrong"}]}]
        self.assertEqual(flag_chats(chats), [])

    def test_rejected_not_reproposed_and_no_network(self):
        from kevoroom.corrections import reject_draft
        pats = mine(HISTORY)
        draft = compile_instructions(pats)
        with self.assertRaises(ValueError):
            compile_instructions(pats, rejected=[reject_draft(draft)])
        src = open("kevoroom/corrections.py").read()
        for banned in ("socket", "urllib", "requests", "open("):
            self.assertNotIn(banned, src)

    def test_secret_label_outside_snippet_still_redacted(self):
        msg = "api_key=supersecretvalue " + "x" * 60 + " too long"
        pats = mine([chat(str(i), msg + str(i)) for i in range(3)])
        self.assertNotIn("supersecretvalue", str(pats))

    def test_forged_hmac_approval_not_trusted(self):
        draft = compile_instructions(mine(HISTORY))
        approved = approve_draft(draft, "real-secret")
        r = pre_answer_checklist(approved, "x" * 700,
                                 owner_secret="wrong-secret")
        self.assertEqual(r["checklist"], [])
