"""Errand bots that ACT: link inbox/watches, refunds, timed stop/cancel.

User rule Dec 20: automation can act, preapprove once per errand type,
no approval drip. Kept hard: truthful facts only, stop/cancel/pause
only (never buy/upgrade), caps, unknown outcome never blindly retried,
done only when the service itself proves it. External sends/clicks are
adapters the runner supplies (browser/email/cron) -- this core decides,
records, and executes through them instead of only queueing digests.
"""
import copy, hashlib, json, re, threading, time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse

TRACKING = {"igsh","igshid","utm_source","utm_medium","utm_campaign",
            "si","feature","cnvx","bqrl"}
LANES = ("link", "refund", "timed")

def clean_url(u):
    p = urlparse(u.strip())
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ValueError("need http(s) link")
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if k.lower() not in TRACKING]
    host = p.hostname or ""
    if ":" in host: host = f"[{host}]"  # userinfo never stored
    netloc = host + (f":{p.port}" if p.port else "")
    path = p.path or "/"
    if any(k in host for k in ("instagram", "tiktok", "youtube", "youtu.be", "github")):
        path = path.rstrip("/") or "/"  # these treat /x and /x/ as one
    return urlunparse((p.scheme, netloc, path, p.params, urlencode(q), p.fragment))

def source_kind(u):
    h = urlparse(u).netloc.lower()
    for k, v in [("instagram","instagram"),("tiktok","tiktok"),
                 ("youtube","youtube"),("youtu.be","youtube"),
                 ("github","github")]:
        if k in h: return v
    return "web"

class Store:
    def __init__(self, path):
        self.p = Path(path)
        raw = self.p.read_bytes() if self.p.exists() else None
        self.d = json.loads(raw) if raw else {}
        self.d.setdefault("cards", []); self.d.setdefault("preapprovals", {})
        self._seen = hashlib.sha256(raw).hexdigest() if raw else None
        self._depth = 0; self._rlock = threading.RLock()
    def _disk(self):
        return hashlib.sha256(self.p.read_bytes()).hexdigest() if self.p.exists() else None
    def refresh(self):  # another runner wrote since we loaded: take its truth
        if self._disk() != self._seen and self.p.exists():
            self.d = json.loads(self.p.read_text()); self._seen = self._disk()
    @contextmanager
    def locked(self, blocking=True):
        """Interprocess lock + fresh read; reentrant per thread.

        Every mutation and the runner go through here, so a stale
        instance can neither delete another writer's cards nor send
        a card another runner already claimed. The OS lock dies with
        its process: a crash leaves no stale lock.
        """
        if not self._rlock.acquire(blocking=blocking):  # another thread owns it
            yield False; return
        if self._depth:  # same thread, nested
            self._depth += 1
            try: yield True
            finally: self._depth -= 1; self._rlock.release()
            return
        self.p.parent.mkdir(parents=True, exist_ok=True)
        f = open(self.p.with_suffix(self.p.suffix + ".lock"), "a+b")
        try:
            try:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            except ImportError:
                import msvcrt; f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
        except OSError:
            f.close(); self._rlock.release(); yield False; return
        self._depth = 1; self.refresh()
        try: yield True
        finally: self._depth = 0; f.close(); self._rlock.release()
    def save(self):
        self.p.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.p.with_suffix(self.p.suffix + ".tmp")
        tmp.write_text(json.dumps(self.d, indent=2)); tmp.replace(self.p)
        self._seen = self._disk()
    def add(self, card):
        for c in self.d["cards"]:
            if c["key"] == card["key"] and c["status"] not in ("done","cancelled"):
                return c, False
        base, n = card["id"], 2
        while any(c["id"] == card["id"] for c in self.d["cards"]):
            card["id"] = f"{base}-{n}"; n += 1
        self.d["cards"].append(card); self.save(); return card, True
    def get(self, i): return next(c for c in self.d["cards"] if c["id"] == i)

def _serialized(fn):
    @wraps(fn)
    def w(store, *a, **k):
        with store.locked() as held:
            if not held: raise RuntimeError("errand store locked; retry")
            card = a[0] if a else k.get("c")
            if isinstance(card, dict) and "id" in card:
                try:
                    fresh = store.get(card["id"])  # fresh card, not stale
                    if a: a = (fresh,) + a[1:]
                    else: k["c"] = fresh
                except StopIteration: pass
            return fn(store, *a, **k)
    return w

@_serialized
def preapprove(store, lane, by="user"):
    """One yes per errand type; that lane then runs alone. Revocable."""
    if lane not in LANES: raise ValueError(f"lane must be one of {LANES}")
    store.d["preapprovals"][lane] = {"by": by, "at": int(time.time())}
    for c in store.d["cards"]:  # the lane yes covers cards already waiting
        if c["lane"] == lane and c["status"] in (
                "awaiting_approval", "awaiting_preapproval") and not (
                lane == "refund" and c.get("sends", 0) >= c.get("max_sends", 3)):
            c["status"] = "approved"; c["approved_by"] = "preapproval:" + lane
            if lane == "refund" and not c.get("next_check"):
                c["next_check"] = int(time.time())
    store.save(); return store.d["preapprovals"][lane]

@_serialized
def revoke_preapproval(store, lane):
    store.d["preapprovals"].pop(lane, None); store.save()

def _card(store, lane, key, title, **kw):
    c = {"id": hashlib.sha256(key.encode()).hexdigest()[:12], "key": key,
         "lane": lane, "title": title, "status": "new",
         "created": int(time.time()), "history": [], "facts": {}, **kw}
    if lane in store.d["preapprovals"]:
        c["status"] = "approved"; c["approved_by"] = "preapproval:" + lane
    return c

@_serialized
def link_card(store, url=None, file=None, why="", watch=None, interval_h=24):
    if not url and not file: raise ValueError("link or file")
    file = str(file) if file else None
    u = clean_url(url) if url else None
    key = "link:" + (u or hashlib.sha256(Path(file).read_bytes()).hexdigest())
    c = _card(store, "link", key, why or (u or Path(file).name), url=u,
        file=file, why=why, source=source_kind(u) if u else "file",
        route="dissect_file" if file else
              ("public_fetch_then_ask_file_if_walled"
               if source_kind(u) in ("instagram","tiktok") else "fetch"),
        watch=watch, interval_h=interval_h,
        next_check=int(time.time()),  # run once now; watches then recur
        last_value=None)
    c, new = store.add(c)
    if watch and not new:  # one watch per link; latest request wins, never dropped
        c["watch"] = watch; c["interval_h"] = interval_h
        c["next_check"] = c.get("next_check") or int(time.time()); store.save()
    return c, new

def due(store, now=None):
    now = now or int(time.time())
    return [c for c in store.d["cards"]
            if c.get("next_check") and c["next_check"] <= now
            and c["status"] not in ("done","cancelled","unknown","in_flight",
                                    "awaiting_approval","awaiting_preapproval")]

@_serialized
def record_check(store, c, value, now=None):
    now = now or int(time.time()); value = copy.deepcopy(value)
    changed = c.get("last_value") not in (None, value)
    c["history"].append({"at": now, "value": value, "changed": changed})
    c["last_value"] = value
    if c.get("watch"):
        c["next_check"] = now + c.get("interval_h", 24)*3600
        c["status"] = "watching"
    else:
        c["next_check"] = None; c["status"] = "done"
    store.save(); return changed

@_serialized
def refund_card(store, merchant, what_happened, evidence,
                ask="refund or replacement", order_ref=""):
    if not all([merchant, what_happened, evidence]):
        raise ValueError("merchant, true facts, evidence required - nothing invented")
    c = _card(store, "refund", f"refund:{merchant}:{order_ref or what_happened}",
        f"{merchant} refund",
        facts={"merchant": merchant, "what_happened": what_happened,
               "evidence": evidence, "ask": ask, "order_ref": order_ref},
        sends=0, max_sends=3, next_check=None)
    c["draft"] = refund_draft(c)
    if c["status"] == "approved":
        c["next_check"] = int(time.time())  # preapproved: acts now
    else:
        c["status"] = "awaiting_approval"
    return store.add(c)

def refund_draft(c):
    f = c["facts"]
    return (f"Subject: Help with my order{f' {f['order_ref']}' if f['order_ref'] else ''}"
            f" - {f['merchant']}\n\nHello, {f['what_happened']} "
            f"Evidence attached: {f['evidence']}. Could you please make "
            f"this right with a {f['ask']}? Thank you.")

@_serialized
def approve(store, c, by="user"):
    if c["lane"] == "refund" and c.get("sends", 0) >= c.get("max_sends", 3):
        raise PermissionError("follow-up cap reached; human decides")
    c["status"] = "approved"; c["approved_by"] = by
    if c["lane"] == "refund" and not c.get("next_check"):
        c["next_check"] = int(time.time())
    store.save(); return c

@_serialized
def mark_sent(store, c, receipt, now=None):
    if c["status"] not in ("approved", "waiting_reply", "in_flight"):
        raise PermissionError("no send without approval or preapproval")
    if c["sends"] >= c["max_sends"]:
        raise PermissionError("follow-up cap reached; human decides")
    now = now or int(time.time()); c["sends"] += 1
    c["status"] = "waiting_reply"
    c["history"].append({"at": now, "sent": receipt})
    c["next_check"] = now + 3*86400 if c["sends"] < c["max_sends"] else None
    store.save(); return c

@_serialized
def timed_card(store, service, action, at, verify_text, account_hint=""):
    if action not in ("stop", "cancel", "pause"):
        raise ValueError("stop/cancel/pause only; never buy/upgrade")
    if not (verify_text or "").strip():
        raise ValueError("verify_text required: the service's own proof")
    c = _card(store, "timed", f"timed:{service}:{account_hint}:{action}:{at}",
        f"{action} {service}",
        facts={"service": service, "action": action,
               "verify_text": verify_text, "account_hint": account_hint},
        next_check=int(at), interval_h=0)
    if c["status"] != "approved": c["status"] = "awaiting_preapproval"
    return store.add(c)

@_serialized
def finish(store, c, observed, now=None):
    """Done only on the service's own unnegated, account-scoped proof.

    Blank expected/observed text, a negated match ("not cancelled"),
    or an observation not naming account_hint (when set) is unknown,
    never done. Adapters must return text that names the account.
    """
    v = c["facts"].get("verify_text", "").strip().lower()
    o = (observed or "").strip().lower()
    hint = c["facts"].get("account_hint", "").strip().lower()
    def unnegated(t):
        i = t.find(v)
        return i >= 0 and not re.search(
            r"(\bnot\b|\bno\b|\bnever\b|\bunable\b|\bfailed\b|\bcannot\b|n't)[^.\n]*$",
            t[max(0, i - 40):i])
    # with an account, proof must sit in that account's own segment,
    # so "a@x: Active. b@x: Cancelled" never completes a@x
    ok = bool(v and o and (any(hint in seg and unnegated(seg)
                               for seg in re.split(r"\n|;\s*|\.\s+", o))
                           if hint else unnegated(o)))
    observed = observed or ""
    c["status"] = "done" if ok else "unknown"; c["next_check"] = None
    c["history"].append({"at": now or int(time.time()),
                         "observed": observed[:300], "verified": ok})
    store.save(); return ok

def run_due(store, adapters, now=None):
    """One runner at a time, across processes; a second gets []."""
    with store.locked(blocking=False) as held:
        return _run_due(store, adapters, now) if held else []

def _run_due(store, adapters, now=None):
    """ACT on every due approved errand through runner adapters.

    adapters: {"link": fn(card)->value, "refund": fn(card)->receipt,
               "timed": fn(card)->observed_text}
    An adapter raising or returning nothing = unknown, never retried
    blind; a missing adapter leaves the card due and named.
    """
    now = now or int(time.time()); results = []
    for c in list(due(store, now)):
        fn = adapters.get(c["lane"])
        if fn is None:
            results.append((c["id"], "no_adapter")); continue
        by = c.get("approved_by", "")
        if by.startswith("preapproval:") and \
                by.split(":", 1)[1] not in store.d["preapprovals"]:
            c["status"] = "awaiting_approval"; store.save()
            results.append((c["id"], "revoked")); continue
        if c["lane"] == "refund" and c.get("sends", 0) >= c.get("max_sends", 3):
            c["next_check"] = None; store.save()
            results.append((c["id"], "capped")); continue
        if c["lane"] in ("refund", "timed"):  # side effects: persist first
            c["status"] = "in_flight"; c["next_check"] = None
            c["history"].append({"at": now, "in_flight": True}); store.save()
        try:
            out = fn(c)
        except Exception as e:  # outcome unknown: stop, do not resend
            c["history"].append({"at": now, "error": str(e)[:300]})
            if c["lane"] == "link" and c.get("watch"):  # read-only: blip, retry
                c["status"] = "watching"
                c["next_check"] = now + c.get("interval_h", 24)*3600
                store.save(); results.append((c["id"], "check_failed")); continue
            c["status"] = "unknown"; c["next_check"] = None
            store.save(); results.append((c["id"], "unknown")); continue
        if c["lane"] == "link":
            if out is None or out == "":  # fetched nothing is not a check
                if c.get("watch"):
                    c["status"] = "watching"
                    c["next_check"] = now + c.get("interval_h", 24)*3600
                    store.save(); results.append((c["id"], "check_failed"))
                else:
                    c["status"] = "unknown"; c["next_check"] = None; store.save()
                    results.append((c["id"], "unknown"))
            else:
                results.append((c["id"], "changed" if record_check(store, c, out, now) else "checked"))
        elif c["lane"] == "refund":
            if not out:
                c["status"] = "unknown"; c["next_check"] = None; store.save()
                results.append((c["id"], "unknown"))
            else:
                mark_sent(store, c, out, now); results.append((c["id"], "sent"))
        else:
            results.append((c["id"], "done" if finish(store, c, out or "", now) else "unknown"))
    return results
