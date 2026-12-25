"""HTTP + MCP-friendly JSON-RPC surface over the thin core. Stdlib only."""
import gzip, hashlib, json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .core import Room
from .hardening import RateLimiter, WebPolicy, verify_github_signature
from .imports import loads_bounded
from .update_check import UpdateChecker

STATIC = Path(__file__).parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/motion.js": ("motion.js", "text/javascript; charset=utf-8"),
    "/motion.css": ("motion.css", "text/css; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

_STATIC_CACHE = {}
_TEXT = (".html", ".js", ".css", ".svg", ".webmanifest")

def _static(name):
    """(raw, gzipped-or-None, etag), cached until the file changes.
    Shell files are public and identical for everyone, so they are
    the only responses ever compressed or revalidated: API JSON
    stays no-store and uncompressed (tokens never ride a cache or a
    compression oracle)."""
    path = STATIC / name
    st = path.stat()
    hit = _STATIC_CACHE.get(name)
    if hit and hit[0] == (st.st_mtime_ns, st.st_size):
        return hit[1]
    raw = path.read_bytes()
    gz = gzip.compress(raw, 6) if name.endswith(_TEXT) else None
    out = (raw, gz, '"' + hashlib.sha256(raw).hexdigest()[:16] + '"')
    _STATIC_CACHE[name] = ((st.st_mtime_ns, st.st_size), out)
    return out

TOOLS = ["whoami", "inbox", "post", "claim_task", "heartbeat_claim", "release_claim",
         "complete_task", "verify_task", "request_decision", "decide", "presence",
         "adapter_templates", "register_adapter", "checkin", "stale_agents", "digest", "dashboard",
         "ask", "list_views", "save_view", "delete_view", "set_view_flags",
         "create_conversation", "list_conversations", "get_conversation",
         "post_conversation", "mark_conversation_read", "archive_conversation",
         "start_run", "update_run", "create_routine", "list_routines",
         "set_routine_enabled", "delete_routine", "run_routine",
         "routines_tick",
         "tracker_snapshot", "brief_add", "brief_ack", "brief_resend",
         "brief_delete", "ack_routine_add", "ack_routine_set_enabled",
         "ack_routine_delete", "lesson_check_add", "lesson_check_delete",
         "completion_check_add", "completion_check_delete",
         "scholar_check_add", "scholar_check_delete",
         "intake_check_add", "intake_check_delete",
         "builder_check_add", "builder_check_delete",
         "hr_check_add", "hr_check_delete",
         "room_service_check_add", "room_service_check_delete",
         "prefect_check_add", "prefect_check_delete",
         "tracker_seed_synthetic",
         "tracker_clear_synthetic", "tracker_receipt",
         "list_notifications", "mark_notification_read",
         "ask_command", "git_register_repo", "git_list_repos", "git_overview",
         "git_commit", "git_diff_between", "git_file_history", "git_blame",
         "git_pr_issue_lanes", "board", "board_mark", "seats",
         "integrations_status", "gate_create_proposal", "gate_record_evidence",
         "gate_approve", "gate_list", "gate_queue", "gate_claim_next",
         "gate_finish", "assist_create", "assist_list", "assist_answer",
         "assist_decide",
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
         "runner_finish_run", "registry_add", "registry_list", "registry_update",
         "harvest_check", "registry_audit", "add_rule", "list_rules",
         "optimizer_run", "optimizer_proposals", "optimizer_decide",
         "optimizer_audit",
         "pill_snapshot", "pill_listen", "pill_stop_listening", "pill_submit",
         "pill_safety_check", "pill_confirm", "pill_finish_lane",
         "pill_stop_lane", "pill_kill", "pill_set_action_mode",
         "pill_tick", "pill_user_takeover", "pill_start_step", "pill_finish_step",
         "pill_register_numbered", "pill_select_numbered", "pill_hide_numbered",
         "pill_set_approval_mode", "pill_set_share_names",
         "pill_provider_changed",
         "desk_snapshot", "desk_what_leaves", "desk_local_command",
         "desk_esc", "desk_summon", "desk_first_run", "desk_dedup",
         "desk_strip_env_preview", "desk_workflow_dry_run",
         "desk_update_offer", "desk_update_approve_download",
         "desk_update_downloaded", "desk_deeper_snapshot",
         "desk_resolve_target", "desk_workflow_import_preview",
         "desk_capture_decision", "desk_workflow_export",
         "desk_display_point", "desk_workflow_approve_pending",
         "desk_audit_append", "desk_audit_verify",
         "desk_recovery_checkpoint", "desk_recovery_resume",
         "desk_update_approve_restart",
         "attach_prompt_gate", "validate_prompt_gate", "compile_prompt",
         "teachback_start", "teachback_check",
         "offline_enqueue", "offline_queue", "offline_flush",
         "offline_ack", "offline_receipts",
         "key_backup_create", "key_backup_list", "key_backup_update",
         "token_issue", "token_rotate", "token_revoke",
         "token_revoke_all", "token_list",
         "factory_start", "factory_submit", "factory_verdict",
         "factory_escalate", "factory_decide", "factory_job",
         "factory_board", "factory_export", "factory_failure",
         "factory_ci_record", "factory_lesson_promote",
         "factory_metrics",
         "council_opinion", "council_challenge", "council_rebut",
         "council_adjudicate", "council_packet", "council_plan",
         "council_escape", "council_escape_close",
         "bots_templates", "bots_list", "bots_create", "bots_update",
         "bots_test", "bots_enable", "bots_disable", "bots_kill",
         "bots_heartbeat", "bots_tick", "bots_run", "bots_log",
         "bots_rollback", "bots_diff", "bots_export", "bots_import",
         "bots_memory_propose", "bots_memory_promote", "bots_memory",
         "bots_trust_check", "bots_trust_confirm", "bots_missed_call", "bots_optout",
         "bots_preapprove"]

E2EE_READ_METHODS = {"messages", "inbox", "list_devices", "room_key_wraps",
                     "e2ee_status", "export", "presence"}

def dispatch(room, token, method, args, limiter=None, client_key="local"):
    if args is not None and not isinstance(args, dict):
        raise ValueError("args must be an object")
    if limiter is not None:
        category = method if method in ("register_agent", "github_event") else "default"
        # Bucket by client only: keying on the unauthenticated token would
        # let token rotation mint a fresh bucket per request.
        limiter.check(str(client_key), category)
    # Dispatch-level locking for E2EE read paths (and bootstrap registration)
    # so a concurrent revoke/rotation/pause cannot interleave with a read.
    try:
        if method in E2EE_READ_METHODS or method == "register_agent":
            with room.lock:
                return _dispatch(room, token, method, args)
        return _dispatch(room, token, method, args)
    except PermissionError as e:
        if limiter is not None and str(e) == "bad or revoked token":
            # Count failures per client (never per presented token):
            # guessing and leaked-token probing hit 429 quickly, a
            # partner with a working token never sees this bucket.
            limiter.check(str(client_key), "auth_failure")
        raise

def _dispatch(room, token, method, args):
    args = args or {}
    if method == "register_agent":
        if room.db.execute("SELECT 1 FROM agents WHERE role='owner'").fetchone():
            actor = room.auth(token)  # after bootstrap, owner invites agents
            if actor["role"] != "owner": raise PermissionError("owner only invites agents")
            room._require_active(actor)
            if args.get("role", "agent") == "owner": raise PermissionError("cannot invite another owner")
            return room.register_agent(args["name"], args.get("role", "agent"),
                                       args.get("capabilities"), args.get("kind"), args.get("email"))
        return room.register_agent(args["name"], "owner", args.get("capabilities"), "human", args.get("email"))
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
        "create_task": lambda: room.create_task(actor, args["room"], args["title"], args.get("repo", ""), args.get("status", "Queued"), args.get("gate")),
        "attach_prompt_gate": lambda: room.attach_prompt_gate(actor, args["task_id"], args.get("gate")),
        "validate_prompt_gate": lambda: room.validate_prompt_gate(actor, args.get("gate")),
        "compile_prompt": lambda: __import__("kevoroom.prompting", fromlist=["compile_prompt"]).compile_prompt(args.get("rough", ""), args.get("platform", "other"), args.get("mode", "auto"), args.get("outcome"), args.get("check"), args.get("research"), args.get("examples")),
        "teachback_start": lambda: __import__("kevoroom.teachback", fromlist=["start"]).start(args.get("source", ""), args.get("mode", "anf")),
        "teachback_check": lambda: __import__("kevoroom.teachback", fromlist=["check"]).check(args.get("source", ""), args.get("explanation", ""), args.get("mode", "anf")),
        "offline_enqueue": lambda: __import__("kevoroom.store_forward", fromlist=["enqueue"]).enqueue(room, actor, args["recipient"], args.get("body", ""), args.get("client_id", ""), args.get("priority", "normal"), args.get("ttl_hours", 72), args.get("hop_limit", 3)),
        "offline_queue": lambda: __import__("kevoroom.store_forward", fromlist=["queue"]).queue(room, actor, limit=args.get("limit", 100), offset=args.get("offset", 0)),
        "offline_flush": lambda: __import__("kevoroom.store_forward", fromlist=["flush"]).flush(room, actor),
        "offline_ack": lambda: __import__("kevoroom.store_forward", fromlist=["ack"]).ack(room, actor, args["entry_id"]),
        "offline_receipts": lambda: __import__("kevoroom.store_forward", fromlist=["receipts"]).receipts(room, actor, args["entry_id"]),
        "key_backup_create": lambda: __import__("kevoroom.store_forward", fromlist=["backup_create"]).backup_create(room, actor, args.get("label", ""), args.get("fingerprint", "")),
        "key_backup_list": lambda: __import__("kevoroom.store_forward", fromlist=["backup_list"]).backup_list(room, actor),
        "key_backup_update": lambda: __import__("kevoroom.store_forward", fromlist=["backup_update"]).backup_update(room, actor, args["card_id"], args["step"], args.get("done", True), args.get("check_groups")),
        "tasks": lambda: room.list_tasks(actor, args.get("room"), args.get("limit"), args.get("offset", 0)),
        "claim_task": lambda: room.claim_task(actor, args["task_id"], args.get("lease_minutes", 60)),
        "heartbeat_claim": lambda: room.heartbeat_claim(actor, args["task_id"], args.get("lease_minutes", 60)),
        "release_claim": lambda: room.release_claim(actor, args["task_id"]),
        "complete_task": lambda: room.complete_task(actor, args["task_id"], args.get("evidence", ""), args.get("unverified", False)),
        "verify_task": lambda: room.verify_task(actor, args["task_id"], args.get("approve", True)),
        "request_decision": lambda: room.request_decision(actor, args["room"], args["question"], args.get("recommendation", ""), args.get("options"), args.get("approver_id")),
        "decide": lambda: room.decide(actor, args["decision_id"], args["outcome"]),
        "factory_start": lambda: room.factory_start(actor, args["task_id"], args.get("surfaces"), args.get("assumptions"), args.get("acceptance_criteria"), args.get("risk", "normal"), args.get("harness"), args.get("identity"), args.get("sensitivity", "private")),
        "factory_submit": lambda: room.factory_submit(actor, args["task_id"], args.get("head_sha"), args.get("checks"), args.get("pr_ref"), args.get("not_tested")),
        "factory_verdict": lambda: room.factory_verdict(actor, args["task_id"], args.get("lens"), args.get("verdict"), args.get("head_sha"), args.get("findings"), args.get("criteria_met"), args.get("criteria_unmet"), args.get("evidence", ""), args.get("identity")),
        "council_opinion": lambda: room.council_opinion(actor, args["task_id"], args.get("lens"), args.get("stance"), args.get("head_sha"), findings=args.get("findings"), evidence=args.get("evidence", ""), identity=args.get("identity"), usage=args.get("usage"), blind=bool(args.get("blind"))),
        "council_challenge": lambda: room.council_challenge(actor, args["task_id"], args.get("head_sha"), args.get("findings"), evidence=args.get("evidence", ""), lens=args.get("lens", "general"), identity=args.get("identity"), usage=args.get("usage")),
        "council_rebut": lambda: room.council_rebut(actor, args["task_id"], args.get("parent_id"), evidence=args.get("evidence", ""), findings=args.get("findings"), stance=args.get("stance", "disputes"), identity=args.get("identity"), usage=args.get("usage")),
        "council_adjudicate": lambda: room.council_adjudicate(actor, args["task_id"], args.get("parent_id"), args.get("outcome"), evidence=args.get("evidence", ""), identity=args.get("identity")),
        "council_packet": lambda: room.council_packet(actor, args["task_id"], mode=args.get("mode", "second_opinion"), recipient_identity=args.get("recipient_identity"), parent_id=args.get("parent_id")),
        "council_plan": lambda: room.council_plan(actor, args.get("available_identities"), args.get("risk", "normal"), args.get("sensitivity", "private")),
        "council_escape": lambda: room.council_escape(actor, args["task_id"], args.get("head_sha"), args.get("what"), args.get("evidence", "")),
        "council_escape_close": lambda: room.council_escape_close(actor, args.get("escape_id"), args.get("regression_ref"), args.get("fix_sha")),
        "factory_escalate": lambda: room.factory_escalate(actor, args["task_id"], args.get("questions")),
        "factory_decide": lambda: room.factory_decide(actor, args["task_id"], args.get("action"), args.get("note", "")),
        "factory_job": lambda: room.factory_job(actor, args["task_id"]),
        "factory_board": lambda: room.factory_board(actor),
        "factory_export": lambda: room.factory_export(actor, args["task_id"]),
        "factory_failure": lambda: room.factory_failure(actor, args["task_id"], args.get("what_failed"), args.get("evidence", "")),
        "factory_ci_record": lambda: room.factory_ci_record(actor, args["task_id"], args.get("head_sha"), args.get("result"), args.get("minutes")),
        "factory_lesson_promote": lambda: room.factory_lesson_promote(actor, args.get("lesson_text")),
        "factory_metrics": lambda: room.factory_metrics(actor),
        "set_pause": lambda: room.set_pause(actor, args["scope"], args.get("target_id"), args.get("paused", True)),
        "revoke_agent": lambda: room.revoke_agent(actor, args["agent_id"]),
        "token_issue": lambda: room.token_issue(
            actor, args["agent_id"], args.get("kind", "partner"),
            args.get("label", ""), args.get("expires_days")),
        "token_rotate": lambda: room.token_rotate(
            actor, args["agent_id"], args.get("token_id"),
            args.get("grace_seconds", 0), args.get("kind"),
            args.get("label"), args.get("expires_days")),
        "token_revoke": lambda: room.token_revoke(actor, args["token_id"]),
        "token_revoke_all": lambda: room.token_revoke_all(actor, args["agent_id"]),
        "token_list": lambda: room.token_list(actor, args.get("agent_id")),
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
        "ask": lambda: room.ask(actor, args.get("query", "")),
        "list_views": lambda: room.list_views(actor),
        "save_view": lambda: room.save_view(actor, args["name"], args.get("query", "")),
        "delete_view": lambda: room.delete_view(actor, args["view_id"]),
        "set_view_flags": lambda: room.set_view_flags(
            actor, args["view_id"], args.get("pinned"), args.get("is_default")),
        "create_conversation": lambda: room.create_conversation(
            actor, args["room"], args["title"], args.get("task_id"),
            args.get("decision_id"), args.get("repo", ""), args.get("pr_ref", ""),
            args.get("participant_ids")),
        "list_conversations": lambda: room.list_conversations(
            actor, args.get("include_archived", False)),
        "get_conversation": lambda: room.get_conversation(actor, args["conversation_id"]),
        "post_conversation": lambda: room.post_conversation(
            actor, args["conversation_id"], args.get("body", ""), args.get("envelope")),
        "mark_conversation_read": lambda: room.mark_conversation_read(
            actor, args["conversation_id"]),
        "archive_conversation": lambda: room.archive_conversation(
            actor, args["conversation_id"], args.get("archived", True)),
        "start_run": lambda: room.start_run(
            actor, args["conversation_id"], args.get("current_step", "")),
        "update_run": lambda: room.update_run(
            actor, args["run_id"], args.get("status"), args.get("current_step")),
        "create_routine": lambda: room.create_routine(
            actor, args["name"], args["room"], args["partner"], args["title"],
            args.get("interval_minutes", 1440), args.get("ask_before_run", False)),
        "list_routines": lambda: room.list_routines(actor),
        "set_routine_enabled": lambda: room.set_routine_enabled(
            actor, args["routine_id"], args.get("enabled", True)),
        "delete_routine": lambda: room.delete_routine(actor, args["routine_id"]),
        "run_routine": lambda: room.run_routine(actor, args["routine_id"]),
        "routines_tick": lambda: room.routines_tick(actor),
        "tracker_snapshot": lambda: room.tracker_snapshot(actor),
        "brief_add": lambda: room.brief_add(
            actor, args["bot"], args["title"], args.get("version", "v1"),
            args.get("stale_after_hours", 48)),
        "brief_ack": lambda: room.brief_ack(
            actor, args["brief_id"], args.get("note", "")),
        "brief_resend": lambda: room.brief_resend(actor, args["brief_id"]),
        "brief_delete": lambda: room.brief_delete(actor, args["brief_id"]),
        "ack_routine_add": lambda: room.ack_routine_add(
            actor, args["name"], args["cron"],
            args.get("tz", "America/Chicago"), args.get("model", "")),
        "ack_routine_set_enabled": lambda: room.ack_routine_set_enabled(
            actor, args["routine_id"], args.get("enabled", True)),
        "ack_routine_delete": lambda: room.ack_routine_delete(
            actor, args["routine_id"]),
        "lesson_check_add": lambda: room.lesson_check_add(
            actor, args["bot"], args["lesson"], args.get("source", "none"),
            args.get("retrieval_drill", False),
            args.get("yesterday_recall", False), args.get("note", "")),
        "lesson_check_delete": lambda: room.lesson_check_delete(
            actor, args["check_id"]),
        "completion_check_add": lambda: room.completion_check_add(
            actor, args["bot"], args["task"], args.get("claim", ""),
            args.get("evidence", ""), args.get("tool_calls", 0),
            args.get("max_tool_calls", 25), args.get("unchecked", "")),
        "completion_check_delete": lambda: room.completion_check_delete(
            actor, args["check_id"]),
        "scholar_check_add": lambda: room.scholar_check_add(
            actor, args["bot"], args.get("day", ""),
            args.get("activity", ""), args.get("lesson", ""),
            args.get("source", "none"), args.get("what_changed", ""),
            args.get("tokens_used", 0), args.get("token_budget", 0),
            args.get("brief_acked", False)),
        "scholar_check_delete": lambda: room.scholar_check_delete(
            actor, args["check_id"]),
        "intake_check_add": lambda: room.intake_check_add(
            actor, args["bot"], args.get("run_label", ""),
            args.get("attempts", 0), args.get("auth_failures", 0),
            args.get("provider_path", ""), args.get("roundup_items", 0),
            args.get("log_path", ""), args.get("inbox_sources", ""),
            args.get("synthetic_routed", False), args.get("model", "")),
        "intake_check_delete": lambda: room.intake_check_delete(
            actor, args["check_id"]),
        "builder_check_add": lambda: room.builder_check_add(
            actor, args["bot"], args.get("brief_ref", ""),
            args.get("brief_corrected_in", "none"),
            args.get("worktrees", ""),
            args.get("synthetic_pr_proof", ""),
            args.get("command_receipt", ""), args.get("wandered", False),
            args.get("commands_executing", False),
            args.get("mcp_filesystem_empty", False)),
        "builder_check_delete": lambda: room.builder_check_delete(
            actor, args["check_id"]),
        "hr_check_add": lambda: room.hr_check_add(
            actor, args["bot"], args.get("auth_finished", False),
            args.get("wandered", False), args.get("notes_receipt", ""),
            args.get("model", ""), args.get("gh_batch_max", 0)),
        "hr_check_delete": lambda: room.hr_check_delete(
            actor, args["check_id"]),
        "room_service_check_add": lambda: room.room_service_check_add(
            actor, args["bot"], args.get("attempts", 0),
            args.get("auth_failures", 0), args.get("audit_done", False),
            args.get("audit_readonly", False), args.get("deletions", 0),
            args.get("evidence", ""), args.get("model", "")),
        "room_service_check_delete":
            lambda: room.room_service_check_delete(
                actor, args["check_id"]),
        "prefect_check_add": lambda: room.prefect_check_add(
            actor, args["bot"], args.get("claims_monitoring", False),
            args.get("bots_expected", 13), args.get("bots_acked", 0),
            args.get("bots_model_verified", 0),
            args.get("last_receipt", ""), args.get("tokens_used", 0),
            args.get("token_budget", 0)),
        "prefect_check_delete": lambda: room.prefect_check_delete(
            actor, args["check_id"]),
        "tracker_seed_synthetic": lambda: room.tracker_seed_synthetic(actor),
        "tracker_clear_synthetic": lambda: room.tracker_clear_synthetic(actor),
        "tracker_receipt": lambda: room.tracker_receipt(actor),
        "list_notifications": lambda: room.list_notifications(
            actor, args.get("unread_only", False)),
        "mark_notification_read": lambda: room.mark_notification_read(
            actor, args.get("notification_id")),
        "ask_command": lambda: room.ask_command(
            actor, args["command"], args.get("confirm", False), args.get("gate")),
        "git_register_repo": lambda: room.git_register_repo(
            actor, args["name"], args["path"], args.get("github", ""),
            args.get("never_merge")),
        "git_list_repos": lambda: room.git_list_repos(actor),
        "git_overview": lambda: room.git_overview(
            actor, args["name"], args.get("limit", 60)),
        "git_commit": lambda: room.git_commit(actor, args["name"], args["sha"]),
        "git_diff_between": lambda: room.git_diff_between(
            actor, args["name"], args["base"], args["head"]),
        "git_file_history": lambda: room.git_file_history(
            actor, args["name"], args["path"]),
        "git_blame": lambda: room.git_blame(
            actor, args["name"], args["path"], args.get("limit", 300)),
        "git_pr_issue_lanes": lambda: room.git_pr_issue_lanes(actor),
        "board": lambda: room.board(actor, args.get("include_snoozed", False)),
        "board_mark": lambda: room.board_mark(
            actor, args["item_key"], args.get("pinned"),
            args.get("snooze_minutes")),
        "seats": lambda: room.seats(actor),
        "integrations_status": lambda: room.integrations_status(actor),
        "gate_create_proposal": lambda: room.gate_create_proposal(
            actor, args["kind"], args["repo"], args["branch"],
            args.get("target_branch", "main"), args.get("pr_ref", ""),
            args.get("payload"), args.get("author", "")),
        "gate_record_evidence": lambda: room.gate_record_evidence(
            actor, args["proposal_id"], args.get("checks_state"),
            args.get("review_state"), args.get("reviewer"),
            args.get("evidence_url")),
        "gate_approve": lambda: room.gate_approve(
            actor, args["proposal_id"], args.get("approve", True)),
        "gate_list": lambda: room.gate_list(actor, args.get("status")),
        "gate_queue": lambda: room.gate_queue(actor),
        "gate_claim_next": lambda: room.gate_claim_next(actor),
        "gate_finish": lambda: room.gate_finish(
            actor, args["proposal_id"], args.get("ok", True),
            args.get("result", "")),
        "assist_create": lambda: room.assist_create(
            actor, args["kind"], args["context"], args.get("repo", "")),
        "assist_list": lambda: room.assist_list(actor),
        "assist_answer": lambda: room.assist_answer(
            actor, args["assist_id"], args["response"]),
        "assist_decide": lambda: room.assist_decide(
            actor, args["assist_id"], args.get("accept", True)),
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
        "registry_add": lambda: room.registry_add(
            actor, args["capability"], args.get("source", ""),
            args.get("status", "learned"), args.get("evidence", ""),
            args.get("allocation"), args.get("reuse_candidates"),
            args.get("next_action", ""), args.get("owner", ""), args.get("gate")),
        "registry_list": lambda: room.registry_list(
            actor, args.get("status"), args.get("app"), args.get("query", "")),
        "registry_update": lambda: room.registry_update(
            actor, args["capability"], args.get("status"), args.get("evidence"),
            args.get("allocation"), args.get("next_action"), args.get("owner"),
            args.get("gate")),
        "harvest_check": lambda: room.harvest_check(
            actor, args.get("source", ""), args.get("candidates", [])),
        "registry_audit": lambda: room.registry_audit(
            actor, args.get("stale_days", 7)),
        "add_rule": lambda: room.add_rule(
            actor, args["rule"], args.get("source", "")),
        "list_rules": lambda: room.list_rules(actor),
        "optimizer_run": lambda: room.optimizer_run(
            actor, args.get("sources"), args.get("canonical"),
            args.get("safe_keys"), args.get("today", ""),
            args.get("corrections")),
        "optimizer_proposals": lambda: room.optimizer_proposals(
            actor, args.get("status")),
        "optimizer_decide": lambda: room.optimizer_decide(
            actor, args["proposal_id"], args.get("approve", True)),
        "optimizer_audit": lambda: room.optimizer_audit(
            actor, args.get("limit", 100)),
        "pill_snapshot": lambda: room.pill_snapshot(actor),
        "pill_listen": lambda: room.pill_listen(
            actor, args.get("mode", "push_to_talk"), args.get("consent", False)),
        "pill_stop_listening": lambda: room.pill_stop_listening(actor),
        "pill_submit": lambda: room.pill_submit(actor, args.get("title", ""), steps=args.get("steps")),
        "pill_safety_check": lambda: room.pill_safety_check(actor),
        "pill_confirm": lambda: room.pill_confirm(actor, args.get("approve")),
        "pill_finish_lane": lambda: room.pill_finish_lane(
            actor, args["lane_id"], args.get("ok")),
        "pill_stop_lane": lambda: room.pill_stop_lane(actor, args["lane_id"]),
        "pill_kill": lambda: room.pill_kill(actor),
        "pill_set_action_mode": lambda: room.pill_set_action_mode(
            actor, args.get("mode"), args.get("allow_drive", False)),
        "pill_tick": lambda: room.pill_tick(actor),
        "pill_user_takeover": lambda: room.pill_user_takeover(actor),
        "pill_start_step": lambda: room.pill_start_step(actor, args.get("index")),
        "pill_finish_step": lambda: room.pill_finish_step(
            actor, args.get("index"), args.get("ok")),
        "pill_register_numbered": lambda: room.pill_register_numbered(
            actor, args.get("window_id"), args.get("controls")),
        "pill_select_numbered": lambda: room.pill_select_numbered(
            actor, args.get("number")),
        "pill_hide_numbered": lambda: room.pill_hide_numbered(actor),
        "pill_set_approval_mode": lambda: room.pill_set_approval_mode(
            actor, args.get("mode")),
        "pill_set_share_names": lambda: room.pill_set_share_names(
            actor, args.get("share")),
        "pill_provider_changed": lambda: room.pill_provider_changed(
            actor, args.get("provider")),
        "desk_snapshot": lambda: room.desk_snapshot(actor),
        "desk_what_leaves": lambda: room.desk_what_leaves(
            actor, args.get("provider")),
        "desk_local_command": lambda: room.desk_local_command(
            actor, args.get("text", ""), args.get("last_action"),
            args.get("seconds_since", 999)),
        "desk_esc": lambda: room.desk_esc(actor),
        "desk_summon": lambda: room.desk_summon(actor),
        "desk_first_run": lambda: room.desk_first_run(
            actor, args.get("controls")),
        "desk_dedup": lambda: room.desk_dedup(
            actor, args.get("frame", ""), args.get("window_id"),
            args.get("force", False)),
        "desk_strip_env_preview": lambda: room.desk_strip_env_preview(
            actor, args.get("names")),
        "desk_workflow_dry_run": lambda: room.desk_workflow_dry_run(
            actor, args.get("workflow"), args.get("variables")),
        "desk_update_offer": lambda: room.desk_update_offer(
            actor, args.get("version"), args.get("sha256")),
        "desk_update_approve_download": lambda:
            room.desk_update_approve_download(
                actor, args.get("approve"), args.get("version"),
                args.get("sha256")),
        "desk_deeper_snapshot": lambda: room.desk_deeper_snapshot(actor),
        "desk_resolve_target": lambda: room.desk_resolve_target(
            actor, args.get("controls"), args.get("query")),
        "desk_workflow_import_preview": lambda:
            room.desk_workflow_import_preview(actor, args.get("payload")),
        "desk_capture_decision": lambda: room.desk_capture_decision(
            actor, args.get("mode"), args.get("changed"),
            args.get("dedup_send", True), args.get("listening", False)),
        "desk_workflow_export": lambda: room.desk_workflow_export(
            actor, args.get("workflow")),
        "desk_display_point": lambda: room.desk_display_point(
            actor, args.get("point"), args.get("display")),
        "desk_workflow_approve_pending": lambda:
            room.desk_workflow_approve_pending(actor, args.get("approve")),
        "desk_audit_append": lambda: room.desk_audit_append(
            actor, args.get("action", ""), args.get("detail", "")),
        "desk_audit_verify": lambda: room.desk_audit_verify(
            actor, args.get("expected_entries"),
            args.get("expected_head")),
        "desk_recovery_checkpoint": lambda: room.desk_recovery_checkpoint(
            actor, args.get("index"), args.get("status")),
        "desk_recovery_resume": lambda: room.desk_recovery_resume(
            actor, args.get("total_steps")),
        "desk_update_downloaded": lambda: room.desk_update_downloaded(
            actor, args.get("sha256")),
        "desk_update_approve_restart": lambda:
            room.desk_update_approve_restart(
                actor, args.get("approve"), args.get("version"),
                args.get("sha256")),
        "bots_templates": lambda: room.bots_templates(actor),
        "bots_list": lambda: room.bots_list(actor),
        "bots_create": lambda: room.bots_create(actor, args.get("definition")),
        "bots_update": lambda: room.bots_update(actor, args["bot_id"], args.get("definition")),
        "bots_test": lambda: room.bots_test(actor, args["bot_id"], args.get("candidate_calls"), args.get("untrusted_text", "")),
        "bots_enable": lambda: room.bots_enable(actor, args["bot_id"], args.get("version_hash", "")),
        "bots_disable": lambda: room.bots_disable(actor, args["bot_id"]),
        "bots_kill": lambda: room.bots_kill(actor, args.get("on", True)),
        "bots_heartbeat": lambda: room.bots_heartbeat(actor),
        "bots_tick": lambda: room.bots_tick(actor),
        "bots_run": lambda: room.bots_run(actor, args["bot_id"], args.get("planned_calls"), args.get("input_text", ""), args.get("source", "manual"), args.get("tokens", 0), args.get("elapsed_seconds", 0)),
        "bots_log": lambda: room.bots_log(actor, args["bot_id"]),
        "bots_rollback": lambda: room.bots_rollback(actor, args["bot_id"], args.get("version", 1)),
        "bots_diff": lambda: room.bots_diff(args.get("old"), args.get("new")),
        "bots_export": lambda: room.bots_export(actor, args["bot_id"]),
        "bots_import": lambda: room.bots_import(actor, args.get("payload")),
        "bots_memory_propose": lambda: room.bots_memory_propose(actor, args["bot_id"], args.get("room", ""), args.get("text", ""), args.get("source", "")),
        "bots_memory_promote": lambda: room.bots_memory_promote(actor, args["item_id"]),
        "bots_memory": lambda: room.bots_memory(actor, args["bot_id"], args.get("room", "")),
        "bots_trust_check": lambda: room.bots_trust_check(actor, args["bot_id"]),
        "bots_trust_confirm": lambda: room.bots_trust_confirm(actor, args["bot_id"], args.get("version_hash", ""), args.get("preview_hash", "")),
        "bots_missed_call": lambda: room.bots_missed_call(actor, args["bot_id"], args.get("number", "")),
        "bots_optout": lambda: room.bots_optout(actor, args.get("number", ""), args.get("text", "STOP")),
        "bots_preapprove": lambda: room.bots_preapprove(actor, args["bot_id"], args.get("version_hash", ""), args.get("numbers")),
    }
    if method not in fn: raise ValueError(f"unknown method {method}")
    return fn[method]()

def handle_github_webhook(room, raw_body, headers, environ=None):
    """Signed GitHub webhook entry point.

    Configuration is environment-only (secret never stored): 
    KEVOROOM_GITHUB_WEBHOOK_SECRET, KEVOROOM_GITHUB_WEBHOOK_ROOM,
    KEVOROOM_GITHUB_WEBHOOK_AGENT_ID (a room member sync agent).
    Optional KEVOROOM_GITHUB_WEBHOOK_REPO binds deliveries to one repo.
    Signature is verified over the raw body before JSON parsing.
    """
    env = os.environ if environ is None else environ
    secret = env.get("KEVOROOM_GITHUB_WEBHOOK_SECRET", "")
    room_id = env.get("KEVOROOM_GITHUB_WEBHOOK_ROOM", "")
    agent_id = env.get("KEVOROOM_GITHUB_WEBHOOK_AGENT_ID", "")
    expected_repo = env.get("KEVOROOM_GITHUB_WEBHOOK_REPO", "").strip().lower() or None
    if not secret or not room_id or not agent_id:
        raise PermissionError("github webhook not configured")
    get = headers.get if hasattr(headers, "get") else lambda k, d=None: d
    signature = get("X-Hub-Signature-256", "")
    if not verify_github_signature(secret, raw_body, signature):
        # Rotation overlap, only when the owner explicitly configures
        # it: the previous secret is honoured until an epoch deadline
        # at most 24h out. No deadline, a past one, or a far-future
        # one (a forgotten "temporary" secret) all fail closed. The
        # default exposed-key flow sets no previous secret at all, so
        # the old secret dies at restart.
        import time as _time
        previous = env.get("KEVOROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS", "")
        try:
            until = int(env.get(
                "KEVOROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS_UNTIL", "0"))
        except ValueError:
            until = 0
        now = int(_time.time())
        if not (previous and now < until <= now + 24 * 3600
                and verify_github_signature(previous, raw_body, signature)):
            raise PermissionError("bad webhook signature")
    event_type = get("X-GitHub-Event", "")
    delivery_id = get("X-GitHub-Delivery", "")
    if not event_type or not delivery_id:
        raise ValueError("webhook event/delivery headers required")
    # Signed, so the sender is trusted, but the payload still gets
    # the same depth/node/NaN caps as every other outside body.
    payload = loads_bounded(raw_body)
    if not isinstance(payload, dict):
        raise ValueError("webhook payload must be an object")
    with room.lock:
        actor = room._agent(agent_id)
        if actor["revoked"]:
            raise PermissionError("webhook sync agent revoked")
        return room.github_event(actor, room_id, event_type, payload, delivery_id,
                                 expected_repo=expected_repo)

def _scheduler_cycle(room):
    """One scheduler pass, each subsystem isolated: a poison
    automation can no longer silently block routines every cycle.
    Failures are audited named, never swallowed; the server lives."""
    try:
        row = room.db.execute(
            "SELECT id FROM agents WHERE role='owner' AND revoked=0 "
            "ORDER BY created LIMIT 1").fetchone()
    except Exception:
        return {"ran": [], "errors": ["owner lookup failed"]}
    if not row:
        return {"ran": [], "errors": []}
    owner = room._agent(row[0])
    ran, errors = [], []
    for name, fn in (("automation", lambda: room.automation_tick(owner)),
                     ("routines", lambda: room.routines_tick(owner)),
                     ("optimizer", lambda: _optimizer_overnight(room, owner))):
        try:
            fn(); ran.append(name)
        except Exception as e:
            errors.append(name)
            try:
                room.db.rollback()
                room._audit(owner["id"], "scheduler_error",
                            f"{name}: {type(e).__name__}: {e}"[:400])
            except Exception:
                pass  # DB itself broken; /health says so, loop survives
    return {"ran": ran, "errors": errors}


def health(room):
    """Honest health: the database must actually answer. A locked,
    full, or corrupt DB is 503, never a cheerful 200."""
    try:
        room.db.execute("SELECT 1 FROM agents LIMIT 1").fetchone()
    except Exception:
        return 503, {"ok": False, "service": "kevo-room",
                     "error": "database unavailable"}
    return 200, {"ok": True, "service": "kevo-room"}


def start_scheduler(room, interval_seconds, stop_event=None):
    """Interval automation_tick wiring. Owner actor; emergency stop inside
    automation_tick still wins. Returns (thread, stop_event)."""
    interval = max(1, int(interval_seconds))
    stop_event = stop_event or threading.Event()
    def loop():
        while not stop_event.wait(interval):
            _scheduler_cycle(room)
    thread = threading.Thread(target=loop, daemon=True, name="kevoroom-scheduler")
    thread.start()
    return thread, stop_event

def _optimizer_overnight(room, owner, environ=None):
    """Overnight optimizer: read-only bot instruction files from
    KEVOROOM_OPTIMIZER_SOURCES (a directory of .md/.txt), proposals
    only. Unset = disabled. Never writes the sources."""
    env = os.environ if environ is None else environ
    src_dir = env.get("KEVOROOM_OPTIMIZER_SOURCES", "")
    if not src_dir:
        return {"ran": False, "reason": "not configured"}
    from .optimizer import _ensure, optimizer_tick, should_run
    _ensure(room)
    row = room.db.execute("SELECT MAX(started) FROM optimizer_runs").fetchone()
    if not should_run(row[0] if row else None):
        return {"ran": False, "reason": "not due"}
    base = Path(src_dir).resolve()
    sources = []
    for path in sorted(base.glob("*"))[:100]:
        if path.is_symlink() or not path.is_file():
            continue
        if path.suffix.lower() not in (".md", ".txt"):
            continue
        if base not in path.resolve().parents:
            continue
        with path.open("rb") as fh:
            raw = fh.read(500_001)
        if len(raw) > 500_000:
            continue
        sources.append({"name": path.name,
                        "text": raw.decode("utf-8", "replace")})
    if not sources:
        return {"ran": False, "reason": "no sources"}
    safe = [k.strip() for k in
            env.get("KEVOROOM_OPTIMIZER_SAFE_KEYS", "").split(",") if k.strip()]
    with room.lock:
        return optimizer_tick(room, owner, sources, safe_keys=safe)

def make_handler(room, limiter=None, policy=None, update_checker=None):
    update_checker = update_checker or UpdateChecker()
    limiter = limiter or RateLimiter()
    policy = policy or WebPolicy()  # bad allowlist config fails at startup
    class H(BaseHTTPRequestHandler):
        # HTTP/1.1 keep-alive (every response carries Content-Length):
        # the default HTTP/1.0 paid a fresh connection per asset and
        # per 15s poll. timeout drops idle/stalled sockets.
        protocol_version = "HTTP/1.1"
        timeout = 30
        # Overall body deadline, not just the per-recv socket timeout:
        # a slow drip (a byte every 29s) would otherwise hold a thread
        # for hours inside a 1 MB Content-Length.
        body_deadline = 30
        _cors_origin = None
        def log_message(self, *a): pass
        def send_error(self, code, message=None, explain=None):
            # Stdlib errors (501 unimplemented method, bad request
            # line) send "Connection: close" but never set this flag:
            # under keep-alive an unread body would be parsed as the
            # next request on the same socket.
            self.close_connection = True
            super().send_error(code, message, explain)
        def _headers(self, code, ctype, length, cache="no-store", extra=()):
            self.send_response(code); self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            if self._cors_origin:
                # Exact configured origin only; never "*", never
                # credentials (auth is a Bearer header, not cookies).
                self.send_header("Access-Control-Allow-Origin", self._cors_origin)
                self.send_header("Vary", "Origin")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", cache)
            # extra is always (name, value) pairs -- one type, passed by
            # keyword, so ETag/304 and 429 Retry-After cannot collide
            # with the cache argument again.
            for k, v in extra:
                self.send_header(k, str(v))
            if self.close_connection:
                self.send_header("Connection", "close")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.end_headers()
        def _send(self, code, obj, extra=()):
            b = json.dumps(obj).encode()
            self._headers(code, "application/json", len(b), extra=extra)
            self.wfile.write(b)
        def _check(self, method, path):
            # Per-request state: a keep-alive connection must not let
            # a refused request inherit the last one's CORS origin.
            self._cors_origin = None
            bearer = self.headers.get("Authorization", "").startswith("Bearer ") \
                and bool(self.headers.get("Authorization", "")[7:].strip())
            bootstrap = path == "/api/register_agent" and not room.db.execute(
                "SELECT 1 FROM agents WHERE role='owner'").fetchone()
            self._cors_origin = policy.check(
                method, path, self.headers, has_bearer=bearer,
                bootstrap_open=bootstrap)
        def _close_if_unread_body(self):
            # GET/OPTIONS never read a body; if one arrived, keep-alive
            # would parse it as the next request.
            if self.headers.get("Transfer-Encoding") or \
                    (self.headers.get("Content-Length") or "0").strip() != "0":
                self.close_connection = True
        def do_OPTIONS(self):
            self._close_if_unread_body()
            try:
                self._check("OPTIONS", self.path.split("?", 1)[0])
                if not self._cors_origin:
                    raise PermissionError("origin not allowed")
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", self._cors_origin)
                self.send_header("Access-Control-Allow-Methods", "GET, POST")
                self.send_header("Access-Control-Allow-Headers",
                                 "Authorization, Content-Type")
                self.send_header("Access-Control-Max-Age", "600")
                self.send_header("Vary", "Origin")
                self.send_header("Content-Length", "0")
                if self.close_connection:
                    self.send_header("Connection", "close")
                self.end_headers()
            except PermissionError as e:
                self._send(403, {"error": str(e)})
        def do_GET(self):
            self._close_if_unread_body()
            path = self.path.split("?", 1)[0]
            try:
                self._check("GET", path)
            except PermissionError as e:
                self._send(403, {"error": str(e)}); return
            if path == "/health": self._send(*health(room))
            elif path == "/update-check":
                # The notice belongs to the owner-only room dashboard,
                # not to public room visitors or unauthenticated clients.
                headers = self.headers.get_all("Authorization") or []
                token = headers[0][7:].strip() if len(headers) == 1 and \
                    headers[0].startswith("Bearer ") else ""
                try:
                    if not token:
                        raise PermissionError("owner only")
                    with room.lock:
                        room._require_owner(room.auth(token))
                except PermissionError:
                    self._send(403, {"error": "not authorized"}); return
                # Release metadata is cached for 6h, but access is checked
                # on every request before reaching the checker.
                self._send(200, update_checker.check())
            elif path in STATIC_FILES:
                name, ctype = STATIC_FILES[path]
                raw, gz, etag = _static(name)
                # no-cache = revalidate every load (shell security
                # fixes still land immediately), 304 when unchanged
                # instead of re-sending the whole shell each time.
                if self.headers.get("If-None-Match") == etag:
                    self._headers(304, ctype, 0, cache="no-cache",
                                  extra=(("ETag", etag),)); return
                extra = [("ETag", etag), ("Vary", "Accept-Encoding")]
                b = raw
                if gz and "gzip" in self.headers.get("Accept-Encoding", ""):
                    b = gz; extra.append(("Content-Encoding", "gzip"))
                self._headers(200, ctype, len(b), cache="no-cache",
                              extra=extra)
                self.wfile.write(b)
            else: self._send(404, {"error": "not found"})
        def _reject_method(self):
            # Body (if any) is never read: under HTTP/1.1 keep-alive it
            # would be parsed as the next request, so close.
            self.close_connection = True
            self._send(405, {"error": "method not allowed"})
        do_PUT = do_PATCH = do_DELETE = _reject_method
        def _read_body(self, n):
            end = time.monotonic() + self.body_deadline
            chunks, got = [], 0
            while got < n:
                left = end - time.monotonic()
                if left <= 0:
                    raise TimeoutError("request body too slow")
                self.connection.settimeout(left)
                chunk = self.rfile.read1(min(65536, n - got))
                if not chunk:
                    break
                chunks.append(chunk); got += len(chunk)
            self.connection.settimeout(self.timeout)
            raw = b"".join(chunks)
            if len(raw) != n:
                raise ValueError("request body shorter than Content-Length")
            return raw
        def do_POST(self):
            body_read = False
            try:
                self._check("POST", self.path.split("?", 1)[0])
                if self.headers.get("Transfer-Encoding"):
                    raise ValueError("chunked requests not supported")
                if len(self.headers.get_all("Content-Length") or []) > 1:
                    # Two lengths is a smuggling shape behind a tunnel
                    # proxy, even when both agree.
                    raise ValueError("duplicate Content-Length")
                encoding = (self.headers.get("Content-Encoding") or "").strip().lower()
                if encoding and encoding != "identity":
                    raise ValueError("encoded request bodies not supported")
                try:
                    n = int(self.headers.get("Content-Length", 0))
                except ValueError:
                    raise ValueError("bad Content-Length")
                if n < 0 or n > 1_000_000: raise ValueError("request too large")
                if n and self.path != "/webhooks/github":
                    # JSON only, no uploads: a declared non-JSON type
                    # (multipart, form, octet-stream) is refused. An
                    # absent type stays allowed for plain partners;
                    # the signed webhook keeps GitHub's own setting.
                    ctype = (self.headers.get("Content-Type") or "")
                    ctype = ctype.split(";", 1)[0].strip().lower()
                    if ctype and ctype != "application/json":
                        raise ValueError("request body must be application/json")
                raw = self._read_body(n); body_read = True
                client = self.client_address[0] if self.client_address else "local"
                if self.path == "/webhooks/github":
                    limiter.check(client, "webhook")
                    self._send(200, handle_github_webhook(room, raw, self.headers))
                    return
                if self.path != "/mcp" and not self.path.startswith("/api/"):
                    self._send(404, {"error": "not found"}); return
                # Throttle and (when a Bearer is presented) authenticate
                # BEFORE parsing: an unauthenticated 1 MB body used to
                # reach the JSON parser unthrottled. A legacy body token
                # cannot be checked pre-parse, so it relies on this
                # bucket plus the bounded parser. Bootstrap registration
                # has no owner to authenticate against yet.
                limiter.check(client, "body")
                bearer = self.headers.get("Authorization", "")\
                    .removeprefix("Bearer ").strip()
                bootstrap = self.path == "/api/register_agent" and not \
                    room.db.execute(
                        "SELECT 1 FROM agents WHERE role='owner'").fetchone()
                if bearer and not bootstrap:
                    try:
                        room.auth(bearer)
                    except PermissionError as e:
                        if str(e) == "bad or revoked token":
                            limiter.check(client, "auth_failure")
                        raise
                body = loads_bounded(raw or b"{}")
                if not isinstance(body, dict): raise ValueError("body must be an object")
                token = bearer or body.get("token")
                if self.path == "/mcp":
                    m, p = body.get("method"), body.get("params") or {}
                    if not isinstance(p, dict): raise ValueError("params must be an object")
                    if m == "tools/list":
                        room.auth(token)  # a Bearer shape is not auth
                        result = {"tools": [{"name": t} for t in TOOLS]}
                    elif m == "tools/call":
                        result = dispatch(room, token, p["name"], p.get("arguments"),
                                          limiter=limiter, client_key=client)
                    else: raise ValueError(f"unknown mcp method {m}")
                    self._send(200, {"jsonrpc": "2.0", "id": body.get("id"), "result": result})
                elif self.path.startswith("/api/"):
                    self._send(200, dispatch(room, token, self.path[5:],
                                             body.get("args", body),
                                             limiter=limiter, client_key=client))
            except (TimeoutError, ConnectionError):
                # Slow drip past the deadline, or the peer vanished
                # mid-body: close; a reply would race a dead socket.
                self.close_connection = True
            except PermissionError as e:
                if not body_read:  # e.g. _check 403: unread body, close
                    self.close_connection = True
                code = 429 if "rate limit" in str(e) else 403
                extra = (("Retry-After", e.retry_after),) \
                    if code == 429 and getattr(e, "retry_after", None) else ()
                self._send(code, {"error": str(e)}, extra=extra)
            except (ValueError, KeyError, TypeError) as e:
                # Chunked / bad or oversized Content-Length land here
                # with the body unread: close, never keep-alive.
                if not body_read:
                    self.close_connection = True
                self._send(400, {"error": str(e) or "bad request"})
            except Exception:
                if not body_read:
                    self.close_connection = True
                self._send(500, {"error": "internal error"})
    return H

class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with a hard connection cap. Keep-alive
    connections idle at most the handler timeout, so 64 is generous
    for a private room and a connection flood cannot mint threads
    without bound; over the cap the socket is closed, not queued."""
    daemon_threads = True
    max_connections = 64

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


LOOPBACK_HOSTS = {"127.0.0.1", "localhost"}

def check_bind_host(host):
    """Loopback only. Remote access goes through an HTTPS tunnel/proxy
    forwarding to localhost (README/HARDENING); a wildcard or LAN bind
    would expose the plain-HTTP API and webhook to the network."""
    if host not in LOOPBACK_HOSTS:
        raise ValueError(
            f"non-loopback bind refused: {host!r}; serve on 127.0.0.1 "
            "or localhost only (HTTPS tunnel/proxy for remote access)")
    return host

def serve(db_path=None, host="127.0.0.1", port=None):
    check_bind_host(host)
    room = Room(db_path or os.environ.get("KEVOROOM_DB", "kevoroom.db"))
    port = port or int(os.environ.get("PORT", "8765"))
    tick = os.environ.get("KEVOROOM_AUTOMATION_TICK_SECONDS", "")
    if tick:
        interval = int(tick)
        if interval < 60:
            raise ValueError("KEVOROOM_AUTOMATION_TICK_SECONDS must be >= 60")
        start_scheduler(room, interval)
        print(f"Automation scheduler tick every {interval}s")
    print(f"Kevo Room on http://{host}:{port} (health: /health, api: /api/<method>, mcp: /mcp)")
    BoundedThreadingHTTPServer((host, port), make_handler(room)).serve_forever()
