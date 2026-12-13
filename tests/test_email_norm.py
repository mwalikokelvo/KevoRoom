import tempfile, unittest
from kevoroom.core import Room
from kevoroom.email_norm import normalize_email

class EmailNorm(unittest.TestCase):
    def test_gmail_aliases_collapse(self):
        for e in ("John.Doe+promo@Gmail.com","johndoe@googlemail.com","j.o.h.n.d.o.e+x@gmail.com"):
            self.assertEqual(normalize_email(e), "johndoe@gmail.com")
    def test_non_gmail_keeps_dots_strips_tag(self):
        self.assertEqual(normalize_email("A.B+tag@Example.com"), "a.b@example.com")
    def test_invalid(self):
        for e in ("", "nope", "a@b", "+tag@gmail.com", None):
            with self.assertRaises(ValueError): normalize_email(e)
    def test_duplicate_alias_rejected(self):
        r = Room(tempfile.mktemp(suffix=".db"))
        r.register_agent("one", "owner", email="John.Doe@gmail.com")
        with self.assertRaises(ValueError):
            r.register_agent("two", "human", email="johndoe+bonus@googlemail.com")
        r.register_agent("three", "human", email="other@example.com")  # distinct ok
        r.register_agent("four", "agent")  # no email still ok (owner-invited)
if __name__ == "__main__": unittest.main()
