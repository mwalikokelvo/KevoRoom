"""Provider-agnostic agent session receipt: append-only session tree.

Original slice adopting patterns studied from agent toolkits on
Dec 23, 2026 (unified provider API with a faux provider for tests,
agent-loop events, session-tree branching/compaction, and a
steer-vs-follow-up input queue). No third-party code is copied; the
shapes here are KevoRoom's own.

Why: partner lanes run on different providers, and a run must be
auditable after the fact without trusting the provider that produced
it. So a session is an append-only tree of nodes owned by the room:

- ``append`` adds a child to any existing node. Appending to a node
  that already has a child is a branch/fork; the original branch is
  never rewritten, and every leaf is a head.
- ``compact`` never deletes. It adds a compaction node summarising a
  prefix of a path, then replays the kept tail as new nodes on that
  branch. ``context_for`` on the compacted head starts at the summary;
  the uncompacted branch still reads in full.
- ``InputQueue`` separates steering (drained before the next provider
  call, jumping ahead of queued follow-ups) from follow-ups (one is
  taken only when the agent would otherwise stop).
- ``FauxProvider`` is a deterministic scripted provider: same script,
  same replies, every call recorded. Exhaustion raises instead of
  silently substituting another provider or inventing a reply.
- ``receipt`` binds a head to a SHA-256 over the canonical JSON of its
  path, so a later reader can prove which exact history a claim rests
  on, whichever provider produced the replies.

Stdlib only, no network, no account. Persistence is export/import of
plain JSON (``to_dict`` / ``from_dict``) with strict validation:
duplicate ids, orphan parents, cycles, and unknown kinds are rejected
whole, never half-read.
"""
import copy
import hashlib
import json

SCHEMA = "kevoroom.session_tree/1"
KINDS = ("message", "tool", "compaction")
ROLES = ("user", "assistant", "tool", "system")
MAX_TEXT = 100_000
MAX_NODES = 10_000


def _check_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text must be a non-empty string")
    if len(text) > MAX_TEXT:
        raise ValueError("text exceeds %d characters" % MAX_TEXT)
    return text


def _check_meta(meta):
    if meta is None:
        return {}
    if not isinstance(meta, dict):
        raise ValueError("meta must be a dict")
    try:
        json.dumps(meta)
    except (TypeError, ValueError):
        raise ValueError("meta must be JSON-native")
    return copy.deepcopy(meta)


class Node:
    """One immutable entry in a session tree."""

    __slots__ = ("id", "parent_id", "kind", "role", "text", "provider",
                 "meta")

    def __init__(self, node_id, parent_id, kind, role, text, provider,
                 meta):
        self.id = node_id
        self.parent_id = parent_id
        self.kind = kind
        self.role = role
        self.text = text
        self.provider = provider
        self.meta = meta

    def to_dict(self):
        return {"id": self.id, "parent_id": self.parent_id,
                "kind": self.kind, "role": self.role, "text": self.text,
                "provider": self.provider, "meta": copy.deepcopy(self.meta)}


class SessionTree:
    """Append-only tree of session nodes with branch + compaction."""

    def __init__(self):
        self._nodes = {}
        self._order = []
        self._counter = 0

    def __len__(self):
        return len(self._nodes)

    def _next_id(self):
        while True:
            self._counter += 1
            candidate = "n%d" % self._counter
            if candidate not in self._nodes:
                return candidate

    def get(self, node_id):
        try:
            return self._nodes[node_id]
        except KeyError:
            raise ValueError("unknown node: %r" % (node_id,))

    def append(self, parent_id, kind, text, role="user", provider=None,
               meta=None):
        """Append a node under ``parent_id`` (None for a root).

        Appending under a node that already has a child branches the
        session; the existing branch is untouched.
        """
        if len(self._nodes) >= MAX_NODES:
            raise ValueError("session tree is full (%d nodes)" % MAX_NODES)
        if parent_id is not None:
            self.get(parent_id)
        if kind not in KINDS:
            raise ValueError("unknown kind: %r" % (kind,))
        if role not in ROLES:
            raise ValueError("unknown role: %r" % (role,))
        if provider is not None and not isinstance(provider, str):
            raise ValueError("provider must be a string or None")
        node = Node(self._next_id(), parent_id, kind, role,
                    _check_text(text), provider, _check_meta(meta))
        self._nodes[node.id] = node
        self._order.append(node.id)
        return node

    def heads(self):
        """Leaf node ids, in append order: every live branch tip."""
        parents = {n.parent_id for n in self._nodes.values()}
        return [nid for nid in self._order if nid not in parents]

    def path_to(self, node_id):
        """Nodes from the root down to ``node_id``, inclusive."""
        path = []
        seen = set()
        node = self.get(node_id)
        while node is not None:
            if node.id in seen:
                raise ValueError("cycle in session tree at %r" % node.id)
            seen.add(node.id)
            path.append(node)
            node = self._nodes.get(node.parent_id) \
                if node.parent_id is not None else None
        path.reverse()
        return path

    def compact(self, head_id, summary, keep_last=0):
        """Branch a compacted continuation of ``head_id``; return its head.

        The first ``len(path) - keep_last`` nodes are summarised by a new
        compaction node (its ``meta["covers"]`` lists them); the kept
        tail is replayed as new nodes (``meta["replay_of"]``) so the
        original branch stays byte-for-byte intact.
        """
        path = self.path_to(head_id)
        if not isinstance(keep_last, int) or isinstance(keep_last, bool) \
                or keep_last < 0 or keep_last >= len(path):
            raise ValueError(
                "keep_last must leave at least one node to summarise")
        cut = len(path) - keep_last
        covered, kept = path[:cut], path[cut:]
        head = self.append(
            covered[-1].id, "compaction", summary, role="system",
            meta={"covers": [n.id for n in covered]})
        for old in kept:
            meta = dict(old.meta)
            meta["replay_of"] = old.id
            head = self.append(head.id, old.kind, old.text, role=old.role,
                               provider=old.provider, meta=meta)
        return head

    def context_for(self, head_id):
        """Provider-ready context for a head, honouring compaction.

        Starts at the latest compaction node on the path when one
        exists; earlier nodes remain in the tree for audit but are not
        sent to a provider again.
        """
        path = self.path_to(head_id)
        start = 0
        for index, node in enumerate(path):
            if node.kind == "compaction":
                start = index
        return [{"role": n.role, "kind": n.kind, "text": n.text}
                for n in path[start:]]

    def receipt(self, head_id):
        """Tamper-evident, provider-agnostic receipt for one head."""
        path = self.path_to(head_id)
        canonical = json.dumps([n.to_dict() for n in path],
                               sort_keys=True, separators=(",", ":"))
        kinds = {}
        for node in path:
            kinds[node.kind] = kinds.get(node.kind, 0) + 1
        return {
            "schema": SCHEMA,
            "head": head_id,
            "path": [n.id for n in path],
            "kinds": kinds,
            "heads": self.heads(),
            "providers": sorted({n.provider for n in path if n.provider}),
            "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        }

    def to_dict(self):
        return {"schema": SCHEMA,
                "nodes": [self._nodes[nid].to_dict()
                          for nid in self._order]}

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise ValueError("expected schema %r" % SCHEMA)
        raw = data.get("nodes")
        if not isinstance(raw, list) or len(raw) > MAX_NODES:
            raise ValueError("nodes must be a list of at most %d" % MAX_NODES)
        tree = cls()
        for entry in raw:
            if not isinstance(entry, dict):
                raise ValueError("each node must be a dict")
            unknown = set(entry) - {"id", "parent_id", "kind", "role",
                                    "text", "provider", "meta"}
            if unknown:
                raise ValueError("unknown node fields: %r"
                                 % sorted(unknown))
            node_id = entry.get("id")
            if not isinstance(node_id, str) or not node_id:
                raise ValueError("node id must be a non-empty string")
            if node_id in tree._nodes:
                raise ValueError("duplicate node id: %r" % node_id)
            parent_id = entry.get("parent_id")
            if parent_id is not None and not isinstance(parent_id, str):
                raise ValueError("parent_id must be a string or None")
            if entry.get("kind") not in KINDS:
                raise ValueError("unknown kind: %r" % (entry.get("kind"),))
            if entry.get("role") not in ROLES:
                raise ValueError("unknown role: %r" % (entry.get("role"),))
            provider = entry.get("provider")
            if provider is not None and not isinstance(provider, str):
                raise ValueError("provider must be a string or None")
            node = Node(node_id, parent_id, entry["kind"], entry["role"],
                        _check_text(entry.get("text")), provider,
                        _check_meta(entry.get("meta")))
            tree._nodes[node_id] = node
            tree._order.append(node_id)
        for node in tree._nodes.values():
            if node.parent_id is not None \
                    and node.parent_id not in tree._nodes:
                raise ValueError("orphan parent: %r" % node.parent_id)
            tree.path_to(node.id)  # rejects cycles
        return tree


class InputQueue:
    """Steer vs follow-up inputs for a running agent session.

    A steer corrects the current course: all pending steers drain, in
    order, before the next provider call, ahead of any follow-up queued
    earlier. A follow-up is next work: exactly one is taken, only at
    the point the agent would otherwise stop.
    """

    def __init__(self):
        self._steers = []
        self._follow_ups = []

    def steer(self, text):
        self._steers.append(_check_text(text))

    def follow_up(self, text):
        self._follow_ups.append(_check_text(text))

    def take_steers(self):
        taken, self._steers = self._steers, []
        return taken

    def take_follow_up(self):
        return self._follow_ups.pop(0) if self._follow_ups else None

    def pending(self):
        return {"steers": list(self._steers),
                "follow_ups": list(self._follow_ups)}


class FauxProvider:
    """Deterministic scripted provider for tests and dry runs.

    Same script, same replies; every context it was called with is
    recorded in ``calls``. Running out of script raises: a test that
    needs one more reply must say so, never get an invented one.
    """

    name = "faux"

    def __init__(self, replies):
        self._replies = [_check_text(r) for r in replies]
        self.calls = []

    def complete(self, context):
        self.calls.append(copy.deepcopy(context))
        if not self._replies:
            raise RuntimeError("faux provider script exhausted")
        return self._replies.pop(0)


def run_session(tree, head_id, provider, queue=None, max_turns=8):
    """Run provider turns from ``head_id`` until idle; return a receipt.

    Any provider with ``complete(context) -> str`` works; the tree and
    receipt do not care which one produced a reply, only that the node
    records its name. Events are returned in order so a caller can
    stream or store the loop's own account of itself.
    """
    if not isinstance(max_turns, int) or max_turns < 1:
        raise ValueError("max_turns must be a positive int")
    queue = queue if queue is not None else InputQueue()
    events = []
    head = tree.get(head_id).id
    for turn in range(max_turns):
        for text in queue.take_steers():
            head = tree.append(head, "message", text, role="user",
                               meta={"input": "steer"}).id
            events.append({"type": "steer_applied", "node": head})
        events.append({"type": "turn_start", "turn": turn, "head": head})
        reply = provider.complete(tree.context_for(head))
        head = tree.append(head, "message", _check_text(reply),
                           role="assistant",
                           provider=getattr(provider, "name", None)).id
        events.append({"type": "message_appended", "node": head,
                       "provider": getattr(provider, "name", None)})
        follow = queue.take_follow_up()
        if follow is None:
            return {"head": head, "events": events,
                    "receipt": tree.receipt(head)}
        head = tree.append(head, "message", follow, role="user",
                           meta={"input": "follow_up"}).id
        events.append({"type": "follow_up_applied", "node": head})
    raise RuntimeError(
        "max_turns=%d reached with follow-ups still queued" % max_turns)
