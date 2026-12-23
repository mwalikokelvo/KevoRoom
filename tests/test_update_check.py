import json, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import Mock

from kevoroom import __version__
from kevoroom.core import Room
from kevoroom.server import STATIC, make_handler
from kevoroom.update_check import (CACHE_SECONDS, UpdateChecker,
                                   is_newer, parse_semver, release_info,
                                   should_prompt)


def payload(tag="v0.2.0", **over):
    base = {"tag_name": tag, "name": "Room 0.2.0", "draft": False,
            "published_at": "2026-12-22T00:00:00Z",
            "body": "Notes <script>alert(1)</script> " + "x" * 900,
            "html_url": "https://github.com/mwalikokelvo/KevoRoom"
                        "/releases/tag/v0.2.0",
            "assets": [
                {"name": "checksums.sha256", "size": 90,
                 "browser_download_url": "https://github.com/"
                 "mwalikokelvo/KevoRoom/releases/download/v0.2.0/"
                 "checksums.sha256"},
                {"name": "kevoroom.zip", "size": 123456,
                 "browser_download_url": "https://github.com/"
                 "mwalikokelvo/KevoRoom/releases/download/v0.2.0/"
                 "kevoroom.zip"}]}
    base.update(over)
    return base


class SemverTest(unittest.TestCase):
    def test_newer_equal_older(self):
        self.assertTrue(is_newer("v0.2.0", "0.1.0"))
        self.assertTrue(is_newer("1.0.0", "0.9.9"))
        self.assertFalse(is_newer("0.1.0", "0.1.0"))
        self.assertFalse(is_newer("v0.1.0", "0.1.0"))
        self.assertFalse(is_newer("0.0.9", "0.1.0"))

    def test_prerelease_ordering(self):
        self.assertTrue(is_newer("0.2.0", "0.2.0-rc.1"))
        self.assertFalse(is_newer("0.2.0-rc.1", "0.2.0"))
        self.assertTrue(is_newer("0.2.0-rc.2", "0.2.0-rc.1"))
        self.assertTrue(is_newer("0.2.0-rc.10", "0.2.0-rc.2"))
        self.assertTrue(is_newer("0.2.0-beta", "0.2.0-alpha.1"))
        self.assertTrue(is_newer("0.2.0+build9", "0.1.0"))
        self.assertFalse(is_newer("0.1.0+build9", "0.1.0"))

    def test_malformed_versions(self):
        for bad in ("", "v1", "1.2", "a.b.c", "1.2.3-", None, 123, {}):
            self.assertIsNone(parse_semver(bad), bad)
            self.assertFalse(is_newer(bad, "0.1.0"), bad)


class ReleaseInfoTest(unittest.TestCase):
    def test_newer_release_sanitised(self):
        info = release_info(payload(), "0.1.0")
        self.assertTrue(info["available"])
        self.assertEqual(info["latest"], "0.2.0")
        self.assertEqual(info["current"], "0.1.0")
        self.assertLessEqual(len(info["notes"]), 603)
        self.assertTrue(info["notes"].endswith("..."))
        # Checksum asset skipped; the real asset is offered with size.
        self.assertEqual(info["asset"]["name"], "kevoroom.zip")
        self.assertEqual(info["asset"]["size"], 123456)

    def test_equal_older_draft_and_malformed_are_silent(self):
        for bad in (payload("v0.1.0"), payload("v0.0.1"),
                    payload(draft=True), payload(tag_name="junk"),
                    None, [], "x", {}):
            self.assertFalse(release_info(bad, "0.1.0")["available"])

    def test_hostile_urls_and_assets_dropped(self):
        info = release_info(payload(
            html_url="https://evil.example/releases/tag/v0.2.0",
            assets=[{"name": "x.zip", "size": -1,
                     "browser_download_url": "https://evil.example/x"}]),
            "0.1.0")
        self.assertTrue(info["available"])  # popup still shows
        self.assertNotIn("evil.example", info["release_url"])
        self.assertIsNone(info["asset"])  # falls back to release page


class CheckerTest(unittest.TestCase):
    def checker(self, fetcher, env=None):
        return UpdateChecker(fetcher=fetcher, environ=env or {},
                             current="0.1.0")

    def test_offline_404_ratelimit_malformed_silent(self):
        def boom(url, headers):
            raise OSError("offline")
        cases = [boom,
                 lambda u, h: (404, b'{"message":"Not Found"}'),
                 lambda u, h: (403, b"rate limit"),
                 lambda u, h: (429, b"rate limit"),
                 lambda u, h: (200, b"not json"),
                 lambda u, h: (200, b"x" * 300000)]
        for fetcher in cases:
            out = self.checker(fetcher).check(now=1000)
            self.assertFalse(out["available"])
            self.assertEqual(out["current"], "0.1.0")

    def test_cached_six_hours_and_token_server_side_only(self):
        calls = []

        def fetch(url, headers):
            calls.append((url, headers))
            return 200, json.dumps(payload()).encode()

        checker = self.checker(fetch, {"KEVOROOM_GITHUB_TOKEN": "sekrit"})
        first = checker.check(now=1000)
        again = checker.check(now=1000 + CACHE_SECONDS - 1)
        self.assertEqual(len(calls), 1)  # clients cannot hammer GitHub
        self.assertEqual(first, again)
        checker.check(now=1000 + CACHE_SECONDS)
        self.assertEqual(len(calls), 2)
        self.assertIn("/repos/mwalikokelvo/KevoRoom/releases/latest",
                      calls[0][0])
        self.assertNotIn("sekrit", json.dumps(first))

    def test_disabled_never_fetches(self):
        def fetch(url, headers):
            raise AssertionError("must not fetch")
        out = self.checker(fetch, {"KEVOROOM_UPDATE_CHECK": "off"})
        self.assertFalse(out.check(now=1)["available"])


class PromptRuleTest(unittest.TestCase):
    def test_skip_and_snooze(self):
        self.assertTrue(should_prompt("0.2.0", now=100))
        self.assertFalse(should_prompt("0.2.0", skipped="0.2.0", now=100))
        # A newer version than the skipped one pops again.
        self.assertTrue(should_prompt("0.3.0", skipped="0.2.0", now=100))
        self.assertFalse(should_prompt("0.2.0", snooze_until=200, now=100))
        self.assertTrue(should_prompt("0.2.0", snooze_until=200, now=200))
        self.assertFalse(should_prompt(None, now=100))


class HttpAndUiTest(unittest.TestCase):
    def test_update_check_route_and_popup_wiring(self):
        room = Room(":memory:")
        owner = room.register_agent("fixture owner", role="owner")
        partner = room.register_agent("fixture partner")
        revoked = room.token_issue(room.auth(owner["token"]), owner["agent_id"])
        room.token_revoke(room.auth(owner["token"]), revoked["token_id"])
        upstream_calls = []
        def fake_fetch(url, headers):
            upstream_calls.append(url)
            return 200, json.dumps(payload(name="Synthetic private update\x01")).encode()
        checker = UpdateChecker(fetcher=fake_fetch, environ={}, current="0.1.0")
        checker.check = Mock(wraps=checker.check)
        srv = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(room, update_checker=checker))
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            def request(token=None, **headers):
                if token is not None:
                    headers["Authorization"] = "Bearer " + token
                return urllib.request.urlopen(
                    urllib.request.Request(base + "/update-check", headers=headers),
                    timeout=5)
            def deny(token=None, **headers):
                with self.assertRaises(urllib.error.HTTPError) as ex:
                    request(token, **headers)
                with ex.exception as response:
                    self.assertEqual(response.code, 403)
                    self.assertEqual(response.headers.get("Cache-Control"), "no-store")
                    self.assertEqual(set(json.load(response)), {"error"})
            for token in (None, "invalid fixture", partner["token"], revoked["token"]):
                with self.subTest(denied=token is None):
                    deny(token)
            deny(owner["token"], Origin="https://untrusted.example")
            self.assertEqual(upstream_calls, [])
            checker.check.assert_not_called()
            with request(owner["token"], Origin=base) as response:
                self.assertEqual(response.headers.get("Cache-Control"), "no-store")
                data = json.load(response)
            self.assertTrue(data["available"])
            self.assertEqual(data["latest"], "0.2.0")
            self.assertEqual(data["name"], "Synthetic private update")
            self.assertNotIn("\x01", data["name"])
            self.assertEqual(len(upstream_calls), 1)
            # No private details can be read back from the populated cache.
            deny()
            self.assertEqual(len(upstream_calls), 1)
            checker.check.assert_called_once_with()
        finally:
            srv.shutdown()
            srv.server_close()
            worker.join()
            room.db.close()
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        for text in ("/update-check", "kevoroom-update-skip",
                     "kevoroom-update-snooze", "21600000",
                     "Update now", "Skip this version", "update-dialog"):
            self.assertIn(text, app)
        self.assertIn('mode: "same-origin"', app)
        self.assertIn('if (!token || !lastDashboard) return;', app)
        self.assertIn('headers: {"Authorization": "Bearer " + token}', app)
        self.assertNotIn("innerHTML", app)
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".update-dialog", css)
        self.assertIn("backdrop-filter", css)
        self.assertIn("prefers-reduced-transparency", css)
        self.assertTrue(parse_semver(__version__))
