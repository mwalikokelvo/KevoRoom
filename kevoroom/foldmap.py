"""Original foldable codebase map + dry-run automation simulation.

Lesson mined (no code copied): an assistant should see a system's outer
shape in few tokens, unfold one module on demand, and rehearse a graph
on made-up data before anything real is wired.  Always&Forever version,
deliberately smaller than a new language:

* ``fold_map`` parses Python *text supplied by the caller* with ``ast``
  (nothing is imported or executed), drops bodies and defaults, and
  redacts secret-like text in every rendered field -- secret-like text
  redacted, not a guarantee: pattern matching cannot prove a map holds
  no secret, so do not feed it credentials.  It folds harder until an
  estimated token budget is met (the budget binds that conservative
  estimate only, not a real tokenizer).  Compression loses detail, so
  every result names its level and its losses -- a map is never passed
  off as the source.
* ``unfold`` returns one module's interface (still no bodies), bounded
  by the same kind of estimated budget, truncation named.
* ``simulate`` walks a node graph over caller test data only.  It has
  no network, file, credential or runner access: transforms are a tiny
  allowlist, credential-shaped input is refused, a primitive's approval
  class is a floor the caller may raise but never lower, and any node
  whose approval class is not ``none`` -- or whose action is not on a
  small safe allowlist -- *parks*; downstream nodes are skipped, never
  run.  A green simulation proves wiring, not that a real service agrees.

Everything caller-supplied is bounded (files, bytes, paths, symbols,
nodes, edges, data size/depth, template output) and malformed types
raise ``ValueError``, never crash.
"""
import ast
import re

MAX_FILES, MAX_FILE_CHARS, MAX_TOTAL_CHARS = 2000, 1_000_000, 8_000_000
MAX_PATH, MAX_SYMBOLS, MAX_EDGES, MAX_ID = 512, 2000, 4096, 128
MAX_DATA_CHARS, MAX_DATA_ITEMS, MAX_DEPTH = 65536, 5000, 12
MAX_TEMPLATE, MAX_OUTPUT = 2000, 20000

_ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff\u00ad"
_ZW_TABLE = str.maketrans("", "", _ZERO_WIDTH)
_SECRET = re.compile(
    r"(\b(?:api[ _-]?key|access[ _-]?key|access[ _-]?token|refresh[ _-]?token|"
    r"id[ _-]?token|auth(?:orization)?|credentials?|password|passwd|pwd|"
    r"secret|token|session(?:[ _-]?id)?|cookie|private[ _-]?key|"
    r"client[ _-]?secret|dsn|connection[ _-]?string|bearer)\b[\"']?\s*[:=]\s*\S"
    r"|\bkey\s*[:=]\s*[\"']?[A-Za-z0-9_-]{8,}"
    r"|\b(?:password|secret|token)\s+is\s+\S+"
    r"|\bbearer\s+[A-Za-z0-9._~+/-]{8,}"
    r"|sk-[A-Za-z0-9]|(?:sk|rk|pk)_(?:live|test)_|whsec_|gh[pousr]_|"
    r"github_pat_|glpat-|hf_[A-Za-z0-9]{10,}|npm_[A-Za-z0-9]{8,}|dop_v1_|"
    r"xox[baprs]-|AIza[0-9A-Za-z_-]{10,}|(?:AKIA|ASIA)[0-9A-Z]{16}|-----BEGIN"
    r"|[a-z][a-z0-9+.-]*://[^\s/@:]+:[^\s/@]+@"          # URL credentials
    r"|[?&](?:access_token|api[ _-]?key|auth|credential|key|password|secret|"
    r"session|sig|signature|token)=[^&\s#]+"              # query secrets
    r"|\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|rediss?|amqp|mssql)://\S+"
    r"|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b"  # JWT
    r"|\b(?=[A-Za-z0-9+]*\d)(?=[A-Za-z0-9+]*[A-Za-z])[A-Za-z0-9+]{32,}={0,2}\b"
    r"|\b[0-9a-fA-F]{32,}\b|\b[A-Za-z0-9]{40,}\b)", re.I)  # long token-like
_CRED_WORDS = {"token", "secret", "password", "passwd", "pwd", "credential",
               "credentials", "auth", "authorization", "cookie", "cookies",
               "session", "dsn", "key", "bearer"}
_CRED_JOINED = ("apikey", "privatekey", "accesstoken", "clientsecret",
                "connectionstring")

# Rich primitives as a catalogue to shop from -- metadata only.  Listing
# a node grants nothing: simulate() still parks every approval class.
PRIMITIVES = {
    "trigger": {"approval": "none", "does": "starts a graph from an event"},
    "transform": {"approval": "none", "does": "pure reshaping of data"},
    "model": {"approval": "spend", "does": "one scoped model call"},
    "human": {"approval": "human", "does": "parks until the user answers"},
    "database": {"approval": "write", "does": "reads/writes stored state"},
    "service": {"approval": "external", "does": "calls an outside service"},
    "queue_task": {"approval": "write", "does": "queues gated room work"},
    "digest": {"approval": "none", "does": "summarises room state"},
}
# A primitive's class is a floor: a caller may raise it, never lower it
# (in particular never to "none").  Every non-none class parks alike.
_RANK = {"none": 0, "human": 1, "write": 2, "external": 3, "send": 4,
         "spend": 5, "merge": 6, "release": 7}
APPROVAL_CLASSES = set(_RANK)
# Inverted allowlist: any non-empty action not named here parks, so a
# new consequential verb is safe by default, not by enumeration.
SAFE_ACTIONS = {"", "read", "preview", "digest", "summarize", "summarise",
                "transform", "pick", "count", "upper", "template",
                "constant", "check", "simulate"}
_TRANSFORMS = {"pick", "count", "upper", "template", "constant"}
_ALWAYS_LOST = ["bodies", "defaults", "annotations", "decorators",
                "comments", "module constants/assignments",
                "nested functions", "docstrings beyond the first line",
                "secret-like text (redacted, not a guarantee)"]
_LEVEL_LOST = {0: [],
               1: ["imports", "symbol docs", "methods", "private symbols"],
               2: ["imports", "symbol docs", "methods", "private symbols",
                   "signatures/arguments"],
               3: ["imports", "symbol docs", "methods", "private symbols",
                   "signatures/arguments", "symbol names",
                   "module summaries"]}


def estimate_tokens(text):
    """Conservative estimate (~3 chars/token); not a tokenizer.  Budgets
    bind this estimate only -- a real tokenizer may count differently."""
    return (len(text) + 2) // 3


def _is_secret(text):
    return bool(_SECRET.search(text.translate(_ZW_TABLE)))


def _redact(text):
    """Every rendered field passes through here."""
    text = str(text).translate(_ZW_TABLE)
    return "[redacted]" if _SECRET.search(text) else text


def _clean(text, limit=140):
    text = " ".join(str(text or "").translate(_ZW_TABLE).split())
    return "[redacted]" if _SECRET.search(text) else text[:limit]


def _check_path(path):
    if not isinstance(path, str) or not path or len(path) > MAX_PATH \
            or path != path.strip() or "\\" in path or ":" in path \
            or path.startswith(("/", "~")) \
            or any(ord(c) < 32 or ord(c) == 127 or c in _ZERO_WIDTH
                   for c in path) \
            or any(s in ("", "..") for s in path.split("/")):
        raise ValueError("unsafe path refused (relative POSIX path only: "
                         "no backslash, drive letter, control character, "
                         "leading / or ~, empty or .. segment)")


def _check_budget(token_budget):
    if not isinstance(token_budget, int) or isinstance(token_budget, bool) \
            or not 50 <= token_budget <= 100000:
        raise ValueError("token_budget must be 50..100000")


def _validate_files(files):
    if not isinstance(files, dict) or not files or len(files) > MAX_FILES:
        raise ValueError(f"files must be a {{path: text}} dict of "
                         f"1..{MAX_FILES} entries")
    total = 0
    for path, text in files.items():
        _check_path(path)
        if not isinstance(text, str) or len(text) > MAX_FILE_CHARS:
            raise ValueError(f"each file must be text of at most "
                             f"{MAX_FILE_CHARS} characters")
        total += len(text)
    if total > MAX_TOTAL_CHARS:
        raise ValueError(f"files total over {MAX_TOTAL_CHARS} characters")


def _signature(node):
    a = node.args
    names = [x.arg for x in a.posonlyargs + a.args]
    if a.vararg:
        names.append("*" + a.vararg.arg)
    names += [x.arg for x in a.kwonlyargs]
    if a.kwarg:
        names.append("**" + a.kwarg.arg)
    return _redact(f"{node.name}({', '.join(names)})")  # defaults never shown


def _module(path, text):
    _check_path(path)
    shown = _redact(path)
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError) as e:
        line = getattr(e, "lineno", None)
        return {"path": shown,
                "error": f"syntax error line {line}" if line else "unparseable",
                "summary": "", "imports": [], "symbols": []}
    imports, symbols, items = [], [], 0
    for n in tree.body:
        if isinstance(n, ast.Import):
            imports += [_redact(x.name.split(".")[0]) for x in n.names]
            items += len(n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            imports.append(_redact(("." * n.level) + n.module))
            items += 1
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append({"name": _redact(n.name), "sig": _signature(n),
                            "doc": _clean((ast.get_docstring(n) or "").split("\n")[0])})
            items += 1
        elif isinstance(n, ast.ClassDef):
            methods = [_signature(m) for m in n.body
                       if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
            symbols.append({"name": _redact(n.name),
                            "sig": _redact(f"class {n.name}"),
                            "doc": _clean((ast.get_docstring(n) or "").split("\n")[0]),
                            "methods": methods})
            items += 1 + len(methods)
        if items > MAX_SYMBOLS:
            raise ValueError(f"{shown}: over {MAX_SYMBOLS} interface items; "
                             "split the module or map a subtree")
    return {"path": shown,
            "summary": _clean((ast.get_docstring(tree) or "").split("\n")[0]),
            "imports": sorted(set(imports)), "symbols": symbols}


def _render(modules, level):
    lines = []
    for m in modules:
        head = m["path"] + (f" — {m['summary']}" if m["summary"] and level < 3 else "")
        if m.get("error"):
            head += f" [{_redact(m['error'])}]"
        lines.append(head)
        if level >= 3:
            continue
        if level == 0 and m["imports"]:
            lines.append("  uses: " + ", ".join(m["imports"]))
        syms = m["symbols"] if level == 0 else \
            [s for s in m["symbols"] if not s["name"].startswith("_")]
        for s in syms:
            if level == 2:
                continue
            line = "  " + s["sig"]
            if level == 0 and s.get("methods"):
                line += ": " + ", ".join(s["methods"])
            if level == 0 and s["doc"]:
                line += f" — {s['doc']}"
            lines.append(line)
        if level == 2 and syms:
            lines.append("  " + ", ".join(s["name"] for s in syms))
    return "\n".join(lines)


_NOTE = ("budget binds a conservative estimate (~3 chars/token) only, "
         "not a real tokenizer; secret-like text redacted, not a "
         "guarantee; interface map only, source is the truth")


def fold_map(files, token_budget=2000):
    """files: {path: python_text}. Folds 0=interface+docs, 1=public
    signatures, 2=public names, 3=modules only; if even that busts the
    budget, truncates whole modules and counts the omitted ones.
    ``losses`` names what each level threw away."""
    _validate_files(files)
    _check_budget(token_budget)
    modules = [_module(p, files[p]) for p in sorted(files)]
    for level in range(4):
        text = _render(modules, level)
        if estimate_tokens(text) <= token_budget:
            return {"map": text, "level": level, "omitted_modules": 0,
                    "estimated_tokens": estimate_tokens(text),
                    "modules": len(modules),
                    "losses": _ALWAYS_LOST + _LEVEL_LOST[level],
                    "note": _NOTE + "; unfold(path) for detail"}
    kept = []
    for m in modules:
        trial = _render(kept + [m], 3)
        if estimate_tokens(trial + "\n[+9999 modules omitted]") > token_budget:
            break
        kept.append(m)
    omitted = len(modules) - len(kept)
    text = (_render(kept, 3) + "\n" if kept else "") \
        + f"[+{omitted} modules omitted]"
    return {"map": text, "level": 3, "omitted_modules": omitted,
            "estimated_tokens": estimate_tokens(text),
            "modules": len(modules),
            "losses": _ALWAYS_LOST + _LEVEL_LOST[3]
            + [f"{omitted} whole modules"],
            "note": _NOTE + "; budget too small for every module, "
                            "raise it or map a subtree"}


def unfold(files, path, token_budget=2000):
    """One module's interface, level 0, inside an estimated budget:
    whole lines are dropped and the truncation is named, never silent.
    Unknown path is an error, never an empty guess."""
    _validate_files(files)
    _check_budget(token_budget)
    if not isinstance(path, str) or path not in files:
        raise ValueError(f"unknown module: {_redact(path)[:120]}")
    text = _render([_module(path, files[path])], 0)
    if estimate_tokens(text) <= token_budget:
        return text
    lines = text.split("\n")
    marker = lambda n: (f"[unfold truncated: {n} lines omitted, interface "
                        "detail lost; raise token_budget]")  # noqa: E731
    kept = []
    for line in lines:
        trial = "\n".join(kept + [line, marker(len(lines))])
        if estimate_tokens(trial) > token_budget:
            break
        kept.append(line)
    if not kept:  # even the head line busts it: cut it, say so
        tail = "\n" + marker(len(lines))
        return lines[0][:max(0, 3 * token_budget - len(tail))] + tail
    return "\n".join(kept + [marker(len(lines) - len(kept))])


def _cred_key(key):
    key = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_",
                 key.translate(_ZW_TABLE)).lower()
    words = [w for w in re.split(r"[^a-z0-9]+", key) if w]
    return bool(set(words) & _CRED_WORDS
                or any(x in "".join(words) for x in _CRED_JOINED))


def _refuse_credentials(value, where="test_data", config=False):
    """Refuse credential-shaped or unbounded input, recursively: dicts
    (keys too), lists, tuples, sets, bytes, zero-width normalised.
    ``config`` allows exactly one structural exception -- a transform's
    top-level ``key`` naming a plain field (``{"key": "title"}``); the
    same key in test data, or naming a credential field, is refused."""
    items = chars = 0

    def walk(v, depth, top=False):
        nonlocal items, chars
        items += 1
        if depth > MAX_DEPTH or items > MAX_DATA_ITEMS:
            raise ValueError(f"{where}: over depth {MAX_DEPTH} or "
                             f"{MAX_DATA_ITEMS} items")
        if isinstance(v, dict):
            for k, val in v.items():
                if isinstance(k, (str, bytes)):
                    ks = k.decode("utf-8", "replace") if isinstance(k, bytes) else k
                    chars += len(ks)
                    if _is_secret(ks):
                        raise ValueError(f"{where}: secret-like key refused")
                    if top and ks == "key":
                        if not isinstance(val, str) or not val \
                                or _cred_key(val) or _is_secret(val):
                            raise ValueError(f"{where}: pick key must name a "
                                             "plain, non-credential field")
                    elif _cred_key(ks):
                        raise ValueError(f"{where}: credential-shaped key "
                                         "refused; simulation runs with no "
                                         "credentials at all")
                elif k is None or isinstance(k, (bool, int, float, tuple)):
                    walk(k, depth + 1)
                else:
                    raise ValueError(f"{where}: unsupported key type")
                walk(val, depth + 1)
        elif isinstance(v, (list, tuple, set, frozenset)):
            for x in v:
                walk(x, depth + 1)
        elif isinstance(v, (str, bytes)):
            chars += len(v)
            if chars > MAX_DATA_CHARS:
                raise ValueError(f"{where}: over {MAX_DATA_CHARS} characters")
            if _is_secret(v.decode("utf-8", "replace")
                          if isinstance(v, bytes) else v):
                raise ValueError(f"{where}: secret-like value refused")
        elif v is None or isinstance(v, (bool, float)):
            pass
        elif isinstance(v, int):
            if v.bit_length() > 4096:
                raise ValueError(f"{where}: integer too large")
        else:
            raise ValueError(f"{where}: unsupported type {type(v).__name__}")
        if chars > MAX_DATA_CHARS:
            raise ValueError(f"{where}: over {MAX_DATA_CHARS} characters")

    walk(value, 0, top=config)


def runner_config(max_nodes=64, max_steps=256):
    """The only runner this module will describe: dry-run, bounded,
    no credentials, no network. Real runners are a separate decision."""
    for name, v, hi in (("max_nodes", max_nodes, 512), ("max_steps", max_steps, 4096)):
        if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= hi:
            raise ValueError(f"{name} must be 1..{hi}")
    return {"mode": "dry_run", "credentials": "none", "network": "none",
            "max_nodes": max_nodes, "max_steps": max_steps,
            "approval": "non-none classes and unlisted actions park; "
                        "nothing is executed for real"}


def _revalidate_config(config):
    """A caller config is never trusted as-is: known fields only, dry-run
    or refused, and the bounds always re-run through runner_config()."""
    if config is None:
        return runner_config()
    if not isinstance(config, dict) \
            or set(config) - set(runner_config()) \
            or config.get("mode", "dry_run") != "dry_run" \
            or config.get("credentials", "none") != "none" \
            or config.get("network", "none") != "none":
        raise ValueError("simulate() only accepts a dry_run, "
                         "no-credentials, no-network runner_config()")
    return runner_config(config.get("max_nodes", 64),
                         config.get("max_steps", 256))


def _transform(node, data):
    op, cfg = node.get("op", "pick"), node.get("config") or {}
    if not isinstance(op, str) or op not in _TRANSFORMS:
        raise ValueError(f"node {node['id']}: op must be one of {sorted(_TRANSFORMS)}")
    if op == "constant":
        return cfg.get("value")
    if op == "count":
        return len(data) if hasattr(data, "__len__") else 0
    if op == "upper":
        if len(str(data)) > MAX_OUTPUT:
            raise ValueError(f"node {node['id']}: output over {MAX_OUTPUT}")
        return str(data).upper()
    if op == "pick":
        key = cfg.get("key")
        if not isinstance(key, str) or not isinstance(data, dict) \
                or key not in data:
            raise ValueError(f"node {node['id']}: test data has no such key")
        return data[key]
    template = cfg.get("template", "{value}")
    if not isinstance(template, str) or len(template) > MAX_TEMPLATE:
        raise ValueError(f"node {node['id']}: template must be text of at "
                         f"most {MAX_TEMPLATE} characters")
    if set(re.findall(r"\{[^{}]*\}", template)) - {"{value}"}:
        raise ValueError(f"node {node['id']}: template may use {{value}} only")
    value = str(data)
    if len(template) + template.count("{value}") * len(value) > MAX_OUTPUT:
        raise ValueError(f"node {node['id']}: template output over "
                         f"{MAX_OUTPUT} characters")
    return template.replace("{value}", value)


def simulate(nodes, edges, test_data=None, config=None):
    """Rehearse wiring on test data. Returns a per-node journal:
    done / parked (approval needed) / skipped (upstream parked) /
    error.  Cycles, unknown or multiple inputs, and credentials are
    refused before anything 'runs' -- the compiler-check lesson,
    without a compiler.  One input per node: merging several inputs
    is a real decision, so it is refused rather than guessed."""
    cfg = _revalidate_config(config)
    data_in = {} if test_data is None else test_data
    _refuse_credentials(data_in)
    if not isinstance(nodes, (list, tuple)) \
            or not 1 <= len(nodes) <= cfg["max_nodes"]:
        raise ValueError(f"1..{cfg['max_nodes']} nodes required")
    if edges is None:
        edges = []
    if not isinstance(edges, (list, tuple)) or len(edges) > MAX_EDGES:
        raise ValueError(f"edges must be a list of at most {MAX_EDGES}")
    by_id = {}
    for n in nodes:
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) \
                or not n["id"].strip() or len(n["id"]) > MAX_ID \
                or any(ord(c) < 32 or ord(c) == 127 for c in n["id"]) \
                or n["id"] in by_id:
            raise ValueError("nodes need unique plain-text ids")
        shown = _redact(n["id"])  # never echo an unscanned id
        if n.get("config") is not None and not isinstance(n["config"], dict):
            raise ValueError(f"node {shown}: config must be a dict")
        if n.get("action") is not None and (not isinstance(n["action"], str)
                                            or len(n["action"]) > MAX_ID):
            raise ValueError(f"node {shown}: action must be short text")
        # ids, actions and every other field are scanned, not just config
        _refuse_credentials({k: v for k, v in n.items() if k != "config"},
                            f"node {shown}")
        _refuse_credentials(n.get("config") or {}, f"node {shown} config",
                            config=True)
        if not isinstance(n.get("kind"), str) or n["kind"] not in PRIMITIVES:
            raise ValueError(f"node {n['id']}: kind must be one of {sorted(PRIMITIVES)}")
        floor = PRIMITIVES[n["kind"]]["approval"]
        claimed = n.get("approval", floor)
        if not isinstance(claimed, str) or claimed not in APPROVAL_CLASSES:
            raise ValueError(f"node {n['id']}: unknown approval class")
        by_id[n["id"]] = dict(n, approval=max(floor, claimed, key=_RANK.get))
    incoming = {i: [] for i in by_id}
    for frm, to in dict.fromkeys(_edge(e) for e in edges):
        if frm not in by_id or to not in by_id:
            raise ValueError("wire to unknown node")
        incoming[to].append(frm)
    for i, ups in incoming.items():
        if len(ups) > 1:
            raise ValueError(f"node {i}: {len(ups)} inputs; multiple inputs "
                             "need an explicit merge, refused for now")
    order, done_ids, pending = [], set(), list(by_id)
    while pending:
        ready = [i for i in pending
                 if all(u in done_ids for u in incoming[i])]
        if not ready:
            raise ValueError("cycle involving: " + ", ".join(sorted(pending)))
        order += ready
        done_ids |= set(ready)
        pending = [i for i in pending if i not in done_ids]
    journal, outputs = [], {}
    for step, i in enumerate(order):
        if step >= cfg["max_steps"]:
            journal.append({"node": i, "status": "skipped", "why": "step limit"})
            continue
        n, ups = by_id[i], incoming[i]
        if any(u not in outputs for u in ups):
            journal.append({"node": i, "status": "skipped",
                            "why": "upstream parked or failed"})
            continue
        action = (n.get("action") or "").translate(_ZW_TABLE).strip().lower()
        if n["approval"] != "none" or action not in SAFE_ACTIONS:
            journal.append({"node": i, "status": "parked",
                            "approval": n["approval"] if n["approval"] != "none" else action,
                            "why": "needs the user; simulation never approves, "
                                   "merges, releases, sends or spends, and "
                                   "unlisted actions park by default"})
            continue
        data = outputs[ups[0]] if ups else data_in
        try:
            outputs[i] = _transform(n, data) if n["kind"] == "transform" else data
            journal.append({"node": i, "status": "done", "output": outputs[i]})
        except ValueError as e:
            journal.append({"node": i, "status": "error", "why": str(e)})
    return {"mode": "dry_run", "executed_for_real": False, "journal": journal,
            "parked": [j["node"] for j in journal if j["status"] == "parked"],
            "note": "wiring proof on test data only; real services UNVERIFIED"}


def _edge(e):
    if not isinstance(e, dict) or not isinstance(e.get("from"), str) \
            or not isinstance(e.get("to"), str):
        raise ValueError("edges need text 'from' and 'to'")
    _refuse_credentials(e, "edge")
    return e["from"], e["to"]


# -- typed ports: a wire is checked before anything rehearses ---------------
PORT_TYPES = {"text", "number", "bool", "record", "list", "any"}


def _ports(node, side):
    ports = (node.get("ports") or {}).get(side) or {}
    if not isinstance(ports, dict):
        raise ValueError(f"node {node.get('id')}: ports.{side} must be an object")
    for name, kind in ports.items():
        if kind == "secret":
            raise ValueError("secret ports do not exist: credentials are "
                             "never graph data")
        if kind not in PORT_TYPES:
            raise ValueError(f"unknown port type {kind!r}")
    return ports


def check_typed_ports(nodes, edges):
    """Every wire must land on a declared port of a matching type.

    Undeclared ports, unknown types and 'any' flowing into a typed
    input are refused, not guessed -- the compiler-check lesson one
    level down from simulate(). A node with exactly one port on a side
    may omit the name; several ports must be named."""
    by_id = {}
    for n in nodes or []:
        if not isinstance(n, dict) or not isinstance(n.get("id"), str):
            raise ValueError("nodes need text ids")
        by_id[n["id"]] = n
    checked = []
    for e in edges or []:
        frm, to = _edge(e)
        if frm not in by_id or to not in by_id:
            raise ValueError("wire to unknown node")
        outs, ins = _ports(by_id[frm], "out"), _ports(by_id[to], "in")
        def pick(ports, name, side, node):
            if name is not None:
                if name not in ports:
                    raise ValueError(f"node {node}: no {side} port {name!r}")
                return name
            if len(ports) != 1:
                raise ValueError(f"node {node}: name the {side} port "
                                 f"({len(ports)} declared)")
            return next(iter(ports))
        op = pick(outs, e.get("from_port"), "out", frm)
        ip = pick(ins, e.get("to_port"), "in", to)
        src, dst = outs[op], ins[ip]
        if dst != "any" and src != dst:
            raise ValueError(f"type mismatch: {frm}.{op} is {src}, "
                             f"{to}.{ip} wants {dst}")
        checked.append({"from": frm, "from_port": op, "to": to,
                        "to_port": ip, "type": src})
    return {"ok": True, "wires": checked,
            "note": "types checked statically; real data still UNVERIFIED"}
