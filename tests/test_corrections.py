import unittest
from kevoroom.corrections import (approve_draft, compile_instructions,
                                  flag_chats, mine, pre_answer_checklist)


def chat(cid, *user_texts):
    return {"id": cid, "messages":
            [{"role": "assistant", "text": "long answer"}] +
            [{"role": "user", "text": t} for t in user_texts]}


HISTORY = [
    chat("1", "too long, be brief"),
    chat("2", "shorter please, stop padding"),
    chat("3", "that's wrong and too verbose"),
    chat("4", "you're wrong, i already told you"),
    chat("5", "incorrect. as i said before"),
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
        pats = mine([chat(str(i), "too long api_key=supersecretvalue")
                     for i in range(3)])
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
        self.assertTrue(approve_draft(draft, "owner")["approved"])

    def test_checklist_no_model_call_draft_ignored(self):
        draft = compile_instructions(mine(HISTORY))
        long_reply = "x" * 700
        self.assertTrue(pre_answer_checklist(draft, long_reply)["ok"])
        approved = approve_draft(draft, "owner")
        r = pre_answer_checklist(approved, long_reply)
        self.assertFalse(r["ok"])
        self.assertEqual(r["model_calls"], 0)


if __name__ == "__main__":
    unittest.main()
