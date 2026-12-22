"""Auto-update check: notify only, never install or restart.

The room server asks GitHub for the latest release at most once per
six hours (cached, success or failure) and the PWA asks this server,
so clients never hammer GitHub and no token ever reaches a browser.
The repo is private, so an unauthenticated check answers 404 and
stays silent; set KEVOROOM_GITHUB_TOKEN on the server (read-only,
fine-grained) to enable it. KEVOROOM_UPDATE_CHECK=off disables the
check entirely. Offline, 404, rate-limit and malformed answers are
all silent: available=False, room unaffected. No telemetry: the
only outbound request is the release lookup itself.

Self-update is deliberately not implemented: replacing and
restarting a running Python server from inside itself is unsafe
(half-written code, lost room state, no rollback). The popup opens
the release asset/page on the user's tap; updating the server and
reloading the PWA stay manual, explicit steps.
"""
import json, os, re, threading, time, urllib.request

from . import __version__ as CURRENT_VERSION

RELEASES_API = ("https://api.github.com/repos/mwalikokelvo/KevoRoom"
                "/releases/latest")
RELEASE_PAGE = "https://github.com/mwalikokelvo/KevoRoom/releases"
CACHE_SECONDS = 6 * 60 * 60
NOTES_MAX = 600
_SEMVER = re.compile(
    r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


def parse_semver(text):
    """Comparable semver key, or None. Prerelease < its release;
    numeric identifiers compare numerically and below alphanumeric."""
    if not isinstance(text, str):
        return None
    m = _SEMVER.match(text.strip())
    if not m:
        return None
    major, minor, patch, pre = m.groups()
    if pre is None:
        return (int(major), int(minor), int(patch), 1, ())
    idents = []
    for part in pre.split("."):
        if not part:
            return None
        idents.append((0, int(part), "") if part.isdigit()
                      else (1, 0, part))
    return (int(major), int(minor), int(patch), 0, tuple(idents))


def is_newer(latest, current=CURRENT_VERSION):
    a, b = parse_semver(latest), parse_semver(current)
    return a is not None and b is not None and a > b


def should_prompt(latest, skipped="", snooze_until=0, now=None):
    """Mirror of the PWA rule: skip hides exactly that version (a
    newer one pops again); Later snoozes for 24h from the tap."""
    if not latest or latest == skipped:
        return False
    return (time.time() if now is None else now) >= (snooze_until or 0)


def _clean_text(value, limit):
    if not isinstance(value, str):
        return ""
    text = "".join(c for c in value if c in "\n\t" or ord(c) >= 32)
    text = text.strip()
    return text[:limit] + ("..." if len(text) > limit else "")


def _safe_url(value, prefix):
    return value if isinstance(value, str) and \
        value.startswith(prefix) and len(value) <= 500 else ""


def _pick_asset(assets):
    """First downloadable asset (checksum files are not the update);
    name/size/url only, URL pinned to this repo's release downloads."""
    if not isinstance(assets, list):
        return None
    for asset in assets[:50]:
        if not isinstance(asset, dict):
            continue
        name = _clean_text(asset.get("name"), 120)
        url = _safe_url(asset.get("browser_download_url"),
                        "https://github.com/mwalikokelvo/KevoRoom/"
                        "releases/download/")
        size = asset.get("size")
        if not name or not url or name.lower().endswith(
                (".sha256", ".sha512", ".sig", ".asc")) or \
                "checksum" in name.lower():
            continue
        return {"name": name, "url": url,
                "size": size if isinstance(size, int) and size >= 0
                else None}
    return None


def release_info(payload, current=CURRENT_VERSION):
    """Sanitised popup payload from a GitHub release object, or the
    silent shape for anything malformed / not newer."""
    silent = {"current": current, "available": False, "latest": None}
    if not isinstance(payload, dict) or payload.get("draft"):
        return silent
    tag = payload.get("tag_name")
    if not is_newer(tag, current):
        return silent
    latest = tag.strip().lstrip("v")
    return {
        "current": current, "available": True, "latest": latest,
        "name": _clean_text(payload.get("name"), 120),
        "published_at": _clean_text(payload.get("published_at"), 40),
        "notes": _clean_text(payload.get("body"), NOTES_MAX),
        "release_url": _safe_url(
            payload.get("html_url"),
            "https://github.com/mwalikokelvo/KevoRoom/releases/")
            or RELEASE_PAGE,
        "asset": _pick_asset(payload.get("assets")),
    }


def _fetch(url, headers):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, resp.read(262_145)


class UpdateChecker:
    """Six-hour cached check. fetcher(url, headers) -> (status,
    bytes) is injectable so tests never touch the network."""

    def __init__(self, fetcher=None, environ=None, current=None):
        self.fetcher = fetcher or _fetch
        self.environ = os.environ if environ is None else environ
        self.current = current or CURRENT_VERSION
        self._lock = threading.Lock()
        self._cached_at = None
        self._cached = None

    def check(self, now=None):
        now = time.time() if now is None else now
        with self._lock:
            if self._cached is not None and \
                    now - self._cached_at < CACHE_SECONDS:
                return dict(self._cached)
            result = self._check_once()
            self._cached, self._cached_at = result, now
            return dict(result)

    def _check_once(self):
        silent = {"current": self.current, "available": False,
                  "latest": None}
        if self.environ.get("KEVOROOM_UPDATE_CHECK", "").strip() \
                .lower() in ("off", "0", "false"):
            return silent
        headers = {"Accept": "application/vnd.github+json",
                   "User-Agent": "KevoRoom/" + self.current}
        token = self.environ.get("KEVOROOM_GITHUB_TOKEN", "").strip()
        if token:  # server-side only; never returned or logged
            headers["Authorization"] = "Bearer " + token
        try:
            status, raw = self.fetcher(RELEASES_API, headers)
            if status != 200 or len(raw) > 262_144:
                return silent
            return release_info(json.loads(raw.decode("utf-8")),
                                self.current)
        except Exception:
            return silent  # offline / 404 / rate-limit / malformed
