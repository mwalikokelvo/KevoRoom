"""HTTP + MCP-friendly JSON-RPC surface over the thin core. Stdlib only."""
import json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .core import Room

STATIC = Path(__file__).parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

TOOLS = ["whoami", "inbox", "post", "claim_task", "heartbeat_claim", "release_claim",
         "complete_task", "verify_task", "request_decision", "decide", "presence",
         "adapter_templates", "register_adapter", "checkin", "stale_agents", "digest", "dashboard",
         "github_import_coordination", "github_event", "propose_writeback",
         "list_writebacks", "decide_writeback", "github_conflicts",
         "register_device", "list_devices", "revoke_device", "setup_room_keys",
         "room_key_wraps", "e2ee_status",
         "automation_create", "automation_update", "automation_rollback",
         "automation_set_enabled", "automation_list", "automation_dry_run",
         "automation_tick",
         "marketplace_publish", "marketplace_search", "marketplace_preview",
         "marketplace_install", "marketplace_rollback",
         "marketplace_uninstall", "marketplace_installed",
         "public_list", "public_info", "public_configure",
         "public_set_visibility", "public_set_paused", "public_join_request",
         "public_review_join", "moderation_queue", "moderation_message",
         "moderation_report", "moderation_resolve_report", "moderation_member",
         "moderation_my_actions", "moderation_appeal", "moderation_review_appeal",
         "runner_register", "runner_heartbeat", "runner_list", "runner_set_paused",
         "runner_revoke", "runner_attest_transport", "runner_claim", "runner_acquire_locks",
         "runner_release_locks", "runner_start_run", "runner_run_heartbeat",
         "runner_finish_run"]

def dispatch(room, token, method, args):
    args = args or {}
    if method == "register_agent":
        if room.db.execute("SELECT 1 FROM agents WHERE role='owner'").fetchone():
            actor = room.auth(token)  # after bootstrap, owner invites agents
            if actor["role"] != "owner": raise PermissionError("owner only invites agents")
            room._require_active(actor)
            if args.get("role", "agent") == "owner": raise PermissionError("cannot invite another owner")
            return room.register_agent(args["name"], args.get("role", "agent"),
                                       args.get("capabilities"), args.get("kind"))
        return room.register_agent(args["name"], "owner", args.get("capabilities"), "human")
    actor = room.auth(token)
    fn = {
        "whoami": lambda: {"agent_id": actor["id"], "name": actor["name"],
                           "role": actor["role"], "kind": actor.get("kind")},
        "heartbeat": lambda: room.heartbeat(actor),
        "presence": lambda: room.presence(actor),
        "create_room": lambda: room.create_room(actor, args["name"], args.get("visibility", "private"), args.get("e2ee", False)),
        "add_member": lambda: room.add_member(actor, args["room"], args["agent_id"]),
        "post": lambda: room.post_message(actor, args["room"], args.get("body", ""), args.get("kind", "note"), args.get("envelope")),
        "messages": lambda: room.list_messages(actor, args["room"], args.get("limit", 50)),
        "inbox": lambda: room.inbox(actor),
        "create_task": lambda: room.create_task(actor, args["room"], args["title"], args.get("repo", ""), args.get("status", "Queued")),
        "tasks": lambda: room.list_tasks(actor, args.get("room")),
        "claim_task": lambda: room.claim_task(actor, args["task_id"], args.get("lease_minutes", 60)),
        "heartbeat_claim": lambda: room.heartbeat_claim(actor, args["task_id"], args.get("lease_minutes", 60)),
        "release_claim": lambda: room.release_claim(actor, args["task_id"]),
        "complete_task": lambda: room.complete_task(actor, args["task_id"], args.get("evidence", ""), args.get("unverified", False)),
        "verify_task": lambda: room.verify_task(actor, args["task_id"], args.get("approve", True)),
        "request_decision": lambda: room.request_decision(actor, args["room"], args["question"], args.get("recommendation", ""), args.get("options"), args.get("approver_id")),
        "decide": lambda: room.decide(actor, args["decision_id"], args["outcome"]),
        "set_pause": lambda: room.set_pause(actor, args["scope"], args.get("target_id"), args.get("paused", True)),
        "revoke_agent": lambda: room.revoke_agent(actor, args["agent_id"]),
        "export": lambda: room.export(actor),
        "audit": lambda: room.audit_log(actor),
        "allowance": lambda: room.allowance(actor),
        "validate_marketplace_manifest": lambda: Room.validate_marketplace_manifest(args),
        "validate_automation_recipe": lambda: Room.validate_automation_recipe(args),
        "adapter_templates": lambda: __import__("kevoroom.adapters", fromlist=["all_templates"]).all_templates(),
        "register_adapter": lambda: room.register_adapter(actor, args["partner"], args.get("adapter_version", "1.0.0"),
                                    args.get("room_api_versions"), args.get("capabilities"), args.get("schedule_minutes", 60)),
        "checkin": lambda: room.checkin(actor),
        "stale_agents": lambda: room.stale_agents(actor),
        "digest": lambda: room.digest(actor),
        "dashboard": lambda: room.dashboard(actor, args.get("day_start")),
        "github_import_coordination": lambda: room.github_import_coordination(actor, args["room"], args["repo"], args["markdown"], args.get("ref", "main")),
        "github_event": lambda: room.github_event(actor, args["room"], args["event_type"], args["payload"], args["delivery_id"]),
        "propose_writeback": lambda: room.propose_writeback(actor, args["room"], args["repo"], args["title"], args["patch"], args.get("kind", "coordination")),
        "list_writebacks": lambda: room.list_writebacks(actor, args["room"]),
        "decide_writeback": lambda: room.decide_writeback(actor, args["proposal_id"], args.get("approve", True)),
        "github_conflicts": lambda: room.github_conflicts(actor, args["room"]),
        "register_device": lambda: room.register_device(actor, args["name"], args["public_key"]),
        "list_devices": lambda: room.list_devices(actor, args.get("agent_id"), args.get("room")),
        "revoke_device": lambda: room.revoke_device(actor, args["device_id"]),
        "setup_room_keys": lambda: room.setup_room_keys(actor, args["room"], args["key_version"], args["wraps"]),
        "room_key_wraps": lambda: room.room_key_wraps(actor, args["room"]),
        "e2ee_status": lambda: room.e2ee_status(actor, args["room"]),
        "automation_create": lambda: room.automation_create(actor, args["recipe"]),
        "automation_update": lambda: room.automation_update(actor, args["recipe_id"], args["recipe"]),
        "automation_rollback": lambda: room.automation_rollback(actor, args["recipe_id"], args["version"]),
        "automation_set_enabled": lambda: room.automation_set_enabled(actor, args["recipe_id"], args.get("enabled", True)),
        "automation_list": lambda: room.automation_list(actor),
        "automation_dry_run": lambda: room.automation_dry_run(actor, args["recipe_id"]),
        "automation_tick": lambda: room.automation_tick(actor),
        "marketplace_publish": lambda: room.marketplace_publish(actor, args["manifest"]),
        "marketplace_search": lambda: room.marketplace_search(actor, args.get("query", ""), args.get("kind")),
        "marketplace_preview": lambda: room.marketplace_preview(actor, args["slug"], args.get("version")),
        "marketplace_install": lambda: room.marketplace_install(actor, args["slug"], args.get("version"), args.get("approve", False)),
        "marketplace_rollback": lambda: room.marketplace_rollback(actor, args["slug"], args.get("version"), args.get("approve", False)),
        "marketplace_uninstall": lambda: room.marketplace_uninstall(actor, args["slug"], args.get("approve", False)),
        "marketplace_installed": lambda: room.marketplace_installed(actor),
        "public_list": lambda: room.public_list(actor),
        "public_info": lambda: room.public_info(actor, args["room"]),
        "public_configure": lambda: room.public_configure(
            actor, args["room"], args.get("rules"), args.get("post_policy"),
            args.get("rate_limit_per_hour"), args.get("slowmode_seconds"),
            args.get("links_allowed")),
        "public_set_visibility": lambda: room.public_set_visibility(
            actor, args["room"], args["visibility"]),
        "public_set_paused": lambda: room.public_set_paused(actor, args.get("paused", True)),
        "public_join_request": lambda: room.public_join_request(
            actor, args["room"], args.get("reason", "")),
        "public_review_join": lambda: room.public_review_join(
            actor, args["request_id"], args.get("approve", True), args.get("note", "")),
        "moderation_queue": lambda: room.moderation_queue(actor, args.get("room")),
        "moderation_message": lambda: room.moderation_message(
            actor, args["message_id"], args["action"], args.get("reason", "")),
        "moderation_report": lambda: room.moderation_report(
            actor, args["message_id"], args.get("category", "other"),
            args.get("details", "")),
        "moderation_resolve_report": lambda: room.moderation_resolve_report(
            actor, args["report_id"], args.get("action", "dismiss"),
            args.get("note", "")),
        "moderation_member": lambda: room.moderation_member(
            actor, args["room"], args["agent_id"], args["action"],
            args.get("minutes", 60), args.get("reason", "")),
        "moderation_my_actions": lambda: room.moderation_my_actions(actor),
        "moderation_appeal": lambda: room.moderation_appeal(
            actor, args["action_id"], args["reason"]),
        "moderation_review_appeal": lambda: room.moderation_review_appeal(
            actor, args["appeal_id"], args.get("uphold", True), args.get("note", "")),
        "runner_register": lambda: room.runner_register(
            actor, args["agent_id"], args["name"], args.get("transport", "pinggy-fallback"),
            args.get("repos"), args.get("command_profiles"),
            args.get("host_fingerprint", ""), args.get("max_runtime_seconds", 1800)),
        "runner_heartbeat": lambda: room.runner_heartbeat(
            actor, args.get("transport_status", "online"), args.get("detail", "")),
        "runner_list": lambda: room.runner_list(actor),
        "runner_set_paused": lambda: room.runner_set_paused(
            actor, args["agent_id"], args.get("paused", True)),
        "runner_revoke": lambda: room.runner_revoke(actor, args["agent_id"]),
        "runner_attest_transport": lambda: room.runner_attest_transport(
            actor, args["agent_id"], args["fingerprint"], args.get("minutes", 55)),
        "runner_claim": lambda: room.runner_claim(
            actor, args["task_id"], args.get("lease_minutes", 60)),
        "runner_acquire_locks": lambda: room.runner_acquire_locks(
            actor, args["task_id"], args.get("paths"), args.get("lease_minutes", 60)),
        "runner_release_locks": lambda: room.runner_release_locks(actor, args.get("task_id")),
        "runner_start_run": lambda: room.runner_start_run(actor, args["task_id"], args["profile"]),
        "runner_run_heartbeat": lambda: room.runner_run_heartbeat(
            actor, args["run_id"], args.get("lease_minutes", 60)),
        "runner_finish_run": lambda: room.runner_finish_run(
            actor, args["run_id"], args.get("status", "completed"),
            args.get("exit_code", 0), args.get("summary", ""), args.get("output_bytes", 0)),
    }
    if method not in fn: raise ValueError(f"unknown method {method}")
    return fn[method]()

def make_handler(room):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def _headers(self, code, ctype, length):
            self.send_response(code); self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
        def _send(self, code, obj):
            b = json.dumps(obj).encode()
            self._headers(code, "application/json", len(b)); self.wfile.write(b)
        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/health": self._send(200, {"ok": True, "service": "kevo-room"})
            elif path in STATIC_FILES:
                name, ctype = STATIC_FILES[path]
                b = (STATIC / name).read_bytes()
                self._headers(200, ctype, len(b)); self.wfile.write(b)
            else: self._send(404, {"error": "not found"})
        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", 0))
                if n < 0 or n > 1_000_000: raise ValueError("request too large")
                body = json.loads(self.rfile.read(n) or b"{}")
                token = (self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
                         or body.get("token"))
                if self.path == "/mcp":  # MCP-friendly JSON-RPC stub
                    m, p = body.get("method"), body.get("params") or {}
                    if m == "tools/list":
                        result = {"tools": [{"name": t} for t in TOOLS]}
                    elif m == "tools/call":
                        result = dispatch(room, token, p["name"], p.get("arguments"))
                    else: raise ValueError(f"unknown mcp method {m}")
                    self._send(200, {"jsonrpc": "2.0", "id": body.get("id"), "result": result})
                elif self.path.startswith("/api/"):
                    self._send(200, dispatch(room, token, self.path[5:], body.get("args", body)))
                else: self._send(404, {"error": "not found"})
            except PermissionError as e: self._send(403, {"error": str(e)})
            except Exception as e: self._send(400, {"error": str(e)})
    return H

def serve(db_path=None, host="127.0.0.1", port=None):
    room = Room(db_path or os.environ.get("KEVOROOM_DB", "kevoroom.db"))
    port = port or int(os.environ.get("PORT", "8765"))
    print(f"Kevo Room on http://{host}:{port} (health: /health, api: /api/<method>, mcp: /mcp)")
    ThreadingHTTPServer((host, port), make_handler(room)).serve_forever()
