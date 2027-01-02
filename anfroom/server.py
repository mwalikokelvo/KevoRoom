"""HTTP + MCP-friendly JSON-RPC surface over the thin core. Stdlib only."""
import gzip, hashlib, hmac, json, os, secrets, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .account_sync import default_store, is_account_path
from .core import Room
from .hardening import RateLimiter, WebPolicy, verify_github_signature
from .imports import loads_bounded
from .mass_assignment import strip_privileged
from .downloads import DownloadManager
from . import __version__
from .update_check import UpdateChecker

STATIC = Path(__file__).parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/account-sync.js": ("account-sync.js", "text/javascript; charset=utf-8"),
    "/listing-pack.js": ("listing-pack.js", "text/javascript; charset=utf-8"),
    "/portable.js": ("portable.js", "text/javascript; charset=utf-8"),
    "/partner-runs.js": ("partner-runs.js", "text/javascript; charset=utf-8"),
    "/folderlib.js": ("folderlib.js", "text/javascript; charset=utf-8"),
    "/moderation.js": ("moderation.js", "text/javascript; charset=utf-8"),
    "/bootstrap.js": ("bootstrap.js", "text/javascript; charset=utf-8"),
    "/control-room.js": ("control-room.js", "text/javascript; charset=utf-8"),
    "/live-board.js": ("live-board.js", "text/javascript; charset=utf-8"),
    "/live-board.css": ("live-board.css", "text/css; charset=utf-8"),
    "/retention.js": ("retention.js", "text/javascript; charset=utf-8"),
    "/twins.js": ("twins.js", "text/javascript; charset=utf-8"),
    "/mobile-nav.js": ("mobile-nav.js", "text/javascript; charset=utf-8"),
    "/analytics.js": ("analytics.js", "text/javascript; charset=utf-8"),
    "/tips.js": ("tips.js", "text/javascript; charset=utf-8"),
    "/toolbox.js": ("toolbox.js", "text/javascript; charset=utf-8"),
    "/security-desk.js": ("security-desk.js", "text/javascript; charset=utf-8"),
    "/more.js": ("more.js", "text/javascript; charset=utf-8"),
    "/bridge.js": ("bridge.js", "text/javascript; charset=utf-8"),
    "/fleet-board.js": ("fleet-board.js", "text/javascript; charset=utf-8"),
    "/code.js": ("code.js", "text/javascript; charset=utf-8"),
    "/seven-layers.js": ("seven-layers.js", "text/javascript; charset=utf-8"),
    "/stack-desk.js": ("stack-desk.js", "text/javascript; charset=utf-8"),
    "/agent-guard.js": ("agent-guard.js", "text/javascript; charset=utf-8"),
    "/key-shield.js": ("key-shield.js", "text/javascript; charset=utf-8"),
    "/self-improve.js": ("self-improve.js", "text/javascript; charset=utf-8"),
    "/drift-gates.js": ("drift-gates.js", "text/javascript; charset=utf-8"),
    "/paved-paths.js": ("paved-paths.js", "text/javascript; charset=utf-8"),
    "/factory-dispatch.js": ("factory-dispatch.js", "text/javascript; charset=utf-8"),
    "/fresh-probe.js": ("fresh-probe.js", "text/javascript; charset=utf-8"),
    "/picture-review.js": ("picture-review.js", "text/javascript; charset=utf-8"),
    "/app-shelf.js": ("app-shelf.js", "text/javascript; charset=utf-8"),
    "/free-shelf.js": ("free-shelf.js", "text/javascript; charset=utf-8"),
    "/update.js": ("update.js", "text/javascript; charset=utf-8"),
    "/update.css": ("update.css", "text/css; charset=utf-8"),
    "/fonts/AlwaysForeverSans-Regular.woff2": ("fonts/AlwaysForeverSans-Regular.woff2", "font/woff2"),
    "/fonts/AlwaysForeverSans-Bold.woff2": ("fonts/AlwaysForeverSans-Bold.woff2", "font/woff2"),
    "/fonts/AlwaysForeverSans-Display.woff2": ("fonts/AlwaysForeverSans-Display.woff2", "font/woff2"),
    "/fonts/AlwaysForeverMono-Regular.woff2": ("fonts/AlwaysForeverMono-Regular.woff2", "font/woff2"),
    "/fonts/AlwaysForeverMono-Bold.woff2": ("fonts/AlwaysForeverMono-Bold.woff2", "font/woff2"),
    "/signal.js": ("signal.js", "text/javascript; charset=utf-8"),
    "/decisions.js": ("decisions.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/motion.js": ("motion.js", "text/javascript; charset=utf-8"),
    "/workflow-files.js": ("workflow-files.js", "text/javascript; charset=utf-8"),
    "/intake.js": ("intake.js", "text/javascript; charset=utf-8"),
    "/motion.css": ("motion.css", "text/css; charset=utf-8"),
    "/nav.css": ("nav.css", "text/css; charset=utf-8"),
    "/nav.js": ("nav.js", "text/javascript; charset=utf-8"),
    "/ack-forms.js": ("ack-forms.js", "text/javascript; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; "
       "img-src 'self' blob:; media-src 'self' blob:; "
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

TOOLS = ["whoami", "inbox", "needs_you", "request_review", "request_handoff", "ack_review",
         "close_review", "list_reviews", "send_steer", "list_steer", "ack_steer", "post", "claim_task", "heartbeat_claim", "release_claim",
         "complete_task", "verify_task", "request_decision", "decide", "presence",
         "adapter_templates", "register_adapter", "checkin", "stale_agents", "digest", "dashboard",
         "ask", "list_views", "save_view", "delete_view", "set_view_flags",
         "create_conversation", "list_conversations", "get_conversation",
         "post_conversation", "mark_conversation_read", "archive_conversation",
         "start_run", "update_run", "create_routine", "list_routines",
         "set_routine_enabled", "delete_routine", "run_routine",
         "routines_tick",
         "twin_snapshot", "twin_counts", "twin_receipt", "twin_contact_add", "twin_deal_add",
         "twin_deal_move", "twin_account_add", "twin_entry_post",
         "twin_issue_add", "twin_issue_move", "twin_flow_add", "twin_flow_run",
         "twin_dictation_insert", "twin_block_add", "twin_block_toggle",
         "twin_database_view",
         "la_consent_state", "la_consent_set", "la_capture",
         "la_error_capture", "la_survey_respond", "la_funnel",
         "la_flag_set", "la_flag_evaluate", "la_flag_list",
         "la_flag_delete", "la_snapshot", "la_export", "la_delete",
         "tip_snapshot", "tip_add", "tip_import_csv", "tip_thanks",
         "tip_features", "tip_entitlement_create", "tip_check_access",
         "tip_export_csv", "tip_receipt",
         "tracker_snapshot", "summary_put", "summary_resume",
         "chain_brief", "chain_report", "chain_list", "link_check",
         "five_hole_audit", "audit_receipts", "log_review",
         "brief_add", "brief_ack", "brief_resend",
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
         "folder_agent_template", "folder_agent_write", "folder_agent_lint",
         "folder_agent_inject", "tool_allowlist_set", "tool_allowlist_clear",
         "tool_allowlist_list", "tool_call_check", "tool_call_audit",
         "prompt_library_create", "prompt_library_update",
         "prompt_library_delete", "prompt_library_list", "prompt_library_get",
         "prompt_library_fill", "prompt_library_export",
         "prompt_library_import", "prompt_library_seed",
         "public_list", "public_info", "public_configure",
         "public_set_visibility", "public_set_paused", "public_join_request",
         "public_review_join", "moderation_queue", "moderation_message",
         "moderation_report", "moderation_resolve_report", "moderation_member",
         "moderation_my_actions", "moderation_appeal", "moderation_review_appeal",
         "runner_register", "runner_heartbeat", "runner_list", "runner_set_paused",
         "runner_revoke", "runner_attest_transport", "runner_claim", "runner_acquire_locks",
         "runner_release_locks", "runner_start_run", "runner_run_heartbeat",
         "runner_finish_run", "registry_add", "registry_list", "registry_update",
         "harvest_check", "registry_audit", "room_doctor", "add_rule", "list_rules",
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
         "teachback_start", "teachback_check", "listing_draft",
         "listing_repo_metrics", "shorts_check", "shorts_verdict",
         "harness_compare",
         "harness_one_line", "harness_selection", "harness_dispatch",
         "harness_context", "harness_tool_calls", "harness_usage",
         "harness_review", "harness_board", "harness_dispatch_tasks",
         "offline_enqueue", "offline_queue", "offline_flush",
         "offline_ack", "offline_receipts",
         "key_backup_create", "key_backup_list", "key_backup_update",
         "token_issue", "token_rotate", "token_revoke",
         "token_revoke_all", "token_list",
         "factory_start", "factory_submit", "factory_verdict",
         "factory_fix", "factory_escalate", "factory_decide", "factory_job",
         "factory_board", "factory_export", "factory_failure",
         "factory_ci_record", "factory_lesson_promote",
         "factory_metrics", "factory_video_agent",
         "factory_video_proof",
         "self_improve_status", "self_improve_set_enabled",
         "self_improve_request_disable",
         "self_improve_decide_disable",
         "self_improve_register_target", "self_improve_observe",
         "self_improve_propose", "self_improve_review",
         "self_improve_fix", "self_improve_prove",
         "self_improve_apply", "self_improve_rollback",
         "self_improve_attempt", "self_improve_ledger",
         "self_improve_export", "self_improve_synthetic_proof",
         "drift_status", "drift_set_preset", "drift_declare",
         "drift_check", "drift_advance", "drift_needs_you",
         "drift_inject_opinion", "drift_summary",
         "drift_synthetic_proof",
         "council_opinion", "council_challenge", "council_rebut",
         "council_adjudicate", "council_packet", "council_plan",
         "council_escape", "council_escape_close",
         "bots_templates", "bots_list", "bots_create", "bots_update",
         "bots_test", "bots_enable", "bots_disable", "bots_kill",
         "bots_heartbeat", "bots_tick", "bots_run", "bots_log",
         "bots_rollback", "bots_diff", "bots_export", "bots_import",
         "bots_memory_propose", "bots_memory_promote", "bots_memory",
         "bots_trust_check", "bots_trust_confirm", "bots_missed_call", "bots_optout",
         "bots_preapprove", "retention_preview",
         "replay_start", "replay_record", "replay_seal", "replay_list",
         "replay_view", "replay_note", "replay_blueprint",
         "replay_apply_blueprint", "replay_incident", "replay_capture",
         "mission_create", "mission_list", "mission_get", "mission_event",
         "edit_gate_request", "edit_gate_list", "edit_gate_decide",
         "edit_gate_consume", "session_create", "session_list",
         "session_get", "session_append", "session_compact",
         "session_queue", "session_run_faux", "session_receipt",
         "portable_put", "portable_import", "portable_export",
         "portable_list", "decision_board", "launchpad_create",
         "launchpad_list", "launchpad_pickup", "launchpad_release",
         "launchpad_proof", "decision_ask", "decision_answer",
         "decision_withdraw", "decision_asks", "review_record",
         "review_status", "review_resolve_escalation",
         "fleet_route", "fleet_board",
         "control_board", "control_session_create",
         "control_session_transition", "control_session_pin",
         "control_session_delete", "control_diff_attach",
         "control_diff_get", "control_diff_included",
         "control_agent_add", "control_agent_list",
         "control_agent_remove", "control_agent_test",
         "control_receipt",
         "workflow_reframe", "workflow_start", "workflow_list",
         "workflow_get", "workflow_fill", "workflow_advance",
         "file_intake_begin", "file_intake_chunk", "file_intake_preview",
         "file_intake_commit", "file_intake_cancel", "file_intake_list",
         "file_intake_get", "file_intake_delete",
         "file_intake_download", "file_intake_page",
         "toolbox_catalog", "toolbox_run",
         "security_scan", "security_panel",
         "guard_state", "guard_risk_map", "guard_scopes",
         "guard_grant", "guard_revoke", "guard_tool_call",
         "guard_approval_request", "guard_approval_list",
         "guard_approval_decide", "guard_receipts", "guard_verify",
         "guard_alerts", "guard_monitor_disable",
         "guard_receipts_clear", "guard_trifecta_check",
         "shelf_catalog", "shelf_qr", "free_shelf_catalog",
         "key_shield_register", "key_shield_list", "key_shield_send",
         "key_shield_forget", "key_shield_audit",
         "seven_layers_plan", "seven_layers_cost_model",
         "dataset_clean_local", "finetune_dataset_build",
         "injection_guard_test",
         "stack_catalog", "stack_pick", "stack_cost", "stack_plan",
         "factory_skill_plan", "factory_story_shorts",
         "factory_claim_check",
         "probe_plan", "probe_report",
         "picture_snapshot", "picture_version_add", "picture_note_add",
         "picture_note_answer", "picture_gate", "picture_export"]

E2EE_READ_METHODS = {"messages", "inbox", "needs_you", "list_reviews",
                     "list_steer", "list_devices", "room_key_wraps",
                     "e2ee_status", "export", "presence"}
PORTABLE_METHODS = {"portable_put", "portable_import",
                    "portable_export", "portable_list"}


BOOTSTRAP_CODE_KEY = "bootstrap_code_hash"

# Code issued by serve() in this process, for the Android host UI
# (a phone has no console). Never exposed over HTTP. Cleared the
# moment the code burns or an owner is found to exist, so a stale
# code can never be re-shown in the same process.
_current_bootstrap_code = None

def _clear_current_bootstrap_code():
    global _current_bootstrap_code
    _current_bootstrap_code = None

def current_bootstrap_code():
    return _current_bootstrap_code

def _has_owner(room):
    return bool(room.db.execute(
        "SELECT 1 FROM agents WHERE role='owner'").fetchone())

def ensure_bootstrap_code(room):
    """Issue the one-time first-owner code, or None once an owner exists.

    Only the SHA-256 hash is stored; the code itself is returned to
    the local server console (on Android, shown in the app) and
    nowhere else. Every start while the room is still
    unbootstrapped mints a fresh code, so a code from an earlier
    console scrollback is already dead. There is no time-based
    expiry: a long-running server's code stays valid until first
    successful use or restart, and restart is the recovery path
    for a lost code (it invalidates the lost one). Direct
    database access remains total control (see tokens.py), so
    this guards the network surface: an exposed tunnel before
    bootstrap no longer lets the first caller become owner.
    """
    with room.lock:
        if _has_owner(room):
            room.db.execute("DELETE FROM settings WHERE key=?",
                            (BOOTSTRAP_CODE_KEY,))
            room.db.commit()
            _clear_current_bootstrap_code()
            return None
        code = secrets.token_urlsafe(24)
        room.db.execute(
            "INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
            (BOOTSTRAP_CODE_KEY,
             hashlib.sha256(code.encode()).hexdigest()))
        room.db.commit()
        room._audit("", "bootstrap_issued", "console")
        return code

def _check_bootstrap_code(room, presented):
    """Constant-time check; failures audited, code never recorded."""
    row = room.db.execute("SELECT value FROM settings WHERE key=?",
                          (BOOTSTRAP_CODE_KEY,)).fetchone()
    if not row or not row[0]:
        room._audit("", "bootstrap_failed", "not_issued")
        raise PermissionError(
            "bootstrap code not issued; restart the server and use "
            "the code printed in its console")
    if not isinstance(presented, str) or not presented.strip():
        room._audit("", "bootstrap_failed", "missing")
        raise PermissionError(
            "bootstrap code required: use the one-time code printed "
            "in the server console")
    digest = hashlib.sha256(presented.strip().encode()).hexdigest()
    if not hmac.compare_digest(digest, row[0]):
        room._audit("", "bootstrap_failed", "mismatch")
        raise PermissionError("bootstrap code invalid")

def dispatch(room, token, method, args, limiter=None, client_key="local"):
    if args is not None and not isinstance(args, dict):
        raise ValueError("args must be an object")
    # Mass-assignment guard: privileged record fields a client
    # supplies (isAdmin, role, owner_id, id, ...) are dropped here,
    # before any handler runs; role/owner are set server-side.
    # Legitimate validated parameters keep their name (see
    # mass_assignment.METHOD_EXCEPTIONS).
    if isinstance(args, dict):
        args, _dropped = strip_privileged(method, args)
    if limiter is not None:
        category = method if method in ("register_agent", "github_event") \
            else "intake" if isinstance(method, str) \
            and method.startswith("file_intake_") else "default"
        # Bucket by client only: keying on the unauthenticated token would
        # let token rotation mint a fresh bucket per request.
        limiter.check(str(client_key), category)
    # Dispatch-level locking for E2EE reads, portable operations and bootstrap
    # registration, so revoke/rotation/pause cannot interleave with auth and use.
    try:
        if (method in E2EE_READ_METHODS or method in PORTABLE_METHODS
                or method in ("register_agent", "signal_receipt")):
            with room.lock:
                return _dispatch(room, token, method, args)
        return _dispatch(room, token, method, args)
    except PermissionError as e:
        if limiter is not None and (str(e) == "bad or revoked token"
                or str(e).startswith("bootstrap code")):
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
        # dispatch() holds room.lock across this whole branch, so
        # check + register + burn is atomic: a concurrent replay
        # of the same code cannot also become owner.
        _check_bootstrap_code(room, args.get("bootstrap_code"))
        owner = room.register_agent(args["name"], "owner", args.get("capabilities"), "human", args.get("email"))
        # Burn only after owner exists: rejected name/email keeps code.
        room.db.execute("DELETE FROM settings WHERE key=?", (BOOTSTRAP_CODE_KEY,))
        room.db.commit()
        _clear_current_bootstrap_code()
        room._audit(owner["agent_id"], "bootstrap_used", "console code")
        return owner
    actor = room.auth(token)
    # Agent-threat guards run before any handler: fence + trifecta on
    # external-capable methods, Factory decisions owner-only, both
    # receipted in the independent monitor (agent_guard.py).
    __import__("anfroom.agent_guard", fromlist=["enforce_dispatch"]).enforce_dispatch(room, actor, method, args)
    # Seven-layers injection guard: after (never instead of) the
    # agent guard; blocks exfiltration/override content from
    # non-owner actors on content-bearing methods.
    __import__("anfroom.seven_layers", fromlist=["enforce_injection_guard"]).enforce_injection_guard(actor, method, args)
    if method == "signal_receipt":
        from .signal_export import receipt
        # Dispatch holds the room lock across auth, owner recheck and probe.
        room._require_owner(actor)
        if args:
            raise ValueError("signal_receipt takes no arguments")
        code, _ = health(room)
        return receipt(code == 200)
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
        "needs_you": lambda: __import__("anfroom.attention", fromlist=["needs_you"]).needs_you(room, actor),
        "request_review": lambda: __import__("anfroom.review_steer", fromlist=["request_review"]).request_review(room, actor, args["room"], args["reviewer"], args["subject_ref"], args.get("title", ""), args.get("ack_timeout_seconds", 3600)),
        "request_handoff": lambda: __import__("anfroom.review_steer", fromlist=["request_handoff"]).request_handoff(room, actor, args["room"], args["receiver"], args["subject_ref"], args["lineage"], args.get("ack_timeout_seconds", 14400)),
        "ack_review": lambda: __import__("anfroom.review_steer", fromlist=["ack_review"]).ack_review(room, actor, args["review_id"]),
        "close_review": lambda: __import__("anfroom.review_steer", fromlist=["close_review"]).close_review(room, actor, args["review_id"], args["outcome"], args.get("note", "")),
        "list_reviews": lambda: __import__("anfroom.review_steer", fromlist=["list_reviews"]).list_reviews(room, actor, args.get("pending_only", True)),
        "send_steer": lambda: __import__("anfroom.review_steer", fromlist=["send_steer"]).send_steer(room, actor, args["room"], args["target"], args["session_ref"], args["mode"], args.get("body", "")),
        "list_steer": lambda: __import__("anfroom.review_steer", fromlist=["list_steer"]).list_steer(room, actor, args.get("pending_only", True)),
        "ack_steer": lambda: __import__("anfroom.review_steer", fromlist=["ack_steer"]).ack_steer(room, actor, args["steer_id"]),
        "create_task": lambda: room.create_task(actor, args["room"], args["title"], args.get("repo", ""), args.get("status", "Queued"), args.get("gate")),
        "attach_prompt_gate": lambda: room.attach_prompt_gate(actor, args["task_id"], args.get("gate")),
        "validate_prompt_gate": lambda: room.validate_prompt_gate(actor, args.get("gate")),
        "compile_prompt": lambda: __import__("anfroom.prompting", fromlist=["compile_prompt"]).compile_prompt(args.get("rough", ""), args.get("platform", "other"), args.get("mode", "auto"), args.get("outcome"), args.get("check"), args.get("research"), args.get("examples")),
        "teachback_start": lambda: __import__("anfroom.teachback", fromlist=["start"]).start(args.get("source", ""), args.get("mode", "anf")),
        "teachback_check": lambda: __import__("anfroom.teachback", fromlist=["check"]).check(args.get("source", ""), args.get("explanation", ""), args.get("mode", "anf")),
        "listing_draft": lambda: __import__("anfroom.listing_draft", fromlist=["build_draft"]).build_draft(args.get("spec") or {}),
        "listing_repo_metrics": lambda: __import__("anfroom.listing_draft", fromlist=["repo_metrics"]).repo_metrics(args.get("path", "."), args.get("as_of", "")),
        "shorts_check": lambda: __import__("anfroom.shorts_desk", fromlist=["check_script"]).check_script(args.get("spec") or {}),
        "shorts_verdict": lambda: __import__("anfroom.shorts_desk", fromlist=["metrics_verdict"]).metrics_verdict(args.get("rows") or []),
        "harness_compare": lambda: __import__("anfroom.harness_runs", fromlist=["compare"]).compare(args.get("runs") or [], args.get("need", "decide-and-prove")),
        "harness_one_line": lambda: __import__("anfroom.harness_runs", fromlist=["one_line_change"]).one_line_change(args.get("before") or {}, args.get("after") or {}),
        "harness_selection": lambda: __import__("anfroom.harness_runs", fromlist=["selection_gate"]).selection_gate(args.get("parent") or {}, args.get("candidate") or {}),
        "harness_dispatch": lambda: __import__("anfroom.harness_workbench", fromlist=["plan_dispatch"]).plan_dispatch(args.get("task", ""), args.get("start_commit", ""), args.get("profiles"), args.get("parallel_limit", 3), args.get("token_budget", 200000), args.get("cost_budget"), args.get("risk", "normal")),
        "harness_dispatch_tasks": lambda: __import__("anfroom.harness_workbench", fromlist=["dispatch_tasks"]).dispatch_tasks(room, actor, args["room"], args.get("task", ""), args.get("start_commit", ""), profiles=args.get("profiles"), parallel_limit=args.get("parallel_limit", 3), token_budget=args.get("token_budget", 200000), cost_budget=args.get("cost_budget"), risk=args.get("risk", "normal")),
        "harness_context": lambda: __import__("anfroom.harness_workbench", fromlist=["context_pack"]).context_pack(args.get("items") or [], args.get("token_budget", 20000)),
        "harness_tool_calls": lambda: __import__("anfroom.harness_workbench", fromlist=["record_tool_calls"]).record_tool_calls(args.get("lane_plan") or {}, args.get("calls") or []),
        "harness_usage": lambda: __import__("anfroom.harness_workbench", fromlist=["usage_summary"]).usage_summary(args.get("runs") or []),
        "harness_review": lambda: __import__("anfroom.harness_workbench", fromlist=["review_loop"]).review_loop(args.get("author", ""), args.get("reviewer", ""), args.get("rounds") or [], args.get("max_rounds", 3)),
        "harness_board": lambda: __import__("anfroom.harness_workbench", fromlist=["run_board"]).run_board(args.get("lanes") or []),
        "offline_enqueue": lambda: __import__("anfroom.store_forward", fromlist=["enqueue"]).enqueue(room, actor, args["recipient"], args.get("body", ""), args.get("client_id", ""), args.get("priority", "normal"), args.get("ttl_hours", 72), args.get("hop_limit", 3)),
        "offline_queue": lambda: __import__("anfroom.store_forward", fromlist=["queue"]).queue(room, actor, limit=args.get("limit", 100), offset=args.get("offset", 0)),
        "offline_flush": lambda: __import__("anfroom.store_forward", fromlist=["flush"]).flush(room, actor),
        "offline_ack": lambda: __import__("anfroom.store_forward", fromlist=["ack"]).ack(room, actor, args["entry_id"]),
        "offline_receipts": lambda: __import__("anfroom.store_forward", fromlist=["receipts"]).receipts(room, actor, args["entry_id"]),
        "key_backup_create": lambda: __import__("anfroom.store_forward", fromlist=["backup_create"]).backup_create(room, actor, args.get("label", ""), args.get("fingerprint", "")),
        "key_backup_list": lambda: __import__("anfroom.store_forward", fromlist=["backup_list"]).backup_list(room, actor),
        "key_backup_update": lambda: __import__("anfroom.store_forward", fromlist=["backup_update"]).backup_update(room, actor, args["card_id"], args["step"], args.get("done", True), args.get("check_groups")),
        "tasks": lambda: room.list_tasks(actor, args.get("room"), args.get("limit"), args.get("offset", 0)),
        "claim_task": lambda: room.claim_task(actor, args["task_id"], args.get("lease_minutes", 60)),
        "heartbeat_claim": lambda: room.heartbeat_claim(actor, args["task_id"], args.get("lease_minutes", 60)),
        "release_claim": lambda: room.release_claim(actor, args["task_id"]),
        "complete_task": lambda: room.complete_task(actor, args["task_id"], args.get("evidence", ""), args.get("unverified", False)),
        "verify_task": lambda: room.verify_task(actor, args["task_id"], args.get("approve", True)),
        "request_decision": lambda: room.request_decision(actor, args["room"], args["question"], args.get("recommendation", ""), args.get("options"), args.get("approver_id")),
        "decide": lambda: room.decide(actor, args["decision_id"], args["outcome"]),
        "portable_put": lambda: __import__("anfroom.portable_store", fromlist=["put"]).put(room, actor, args["room"], args["kind"], args.get("body") or {}, args.get("visibility", "private"), args.get("principal_id")),
        "portable_import": lambda: __import__("anfroom.portable_store", fromlist=["import_bundle"]).import_bundle(room, actor, args["room"], args.get("bundle", "")),
        "portable_export": lambda: __import__("anfroom.portable_store", fromlist=["export_bundle"]).export_bundle(room, actor, args["room"]),
        "portable_list": lambda: __import__("anfroom.portable_store", fromlist=["list_records"]).list_records(room, actor, args["room"]),
        "decision_board": lambda: __import__("anfroom.human_gate", fromlist=["board"]).board(room, actor, args["room"]),
        "launchpad_create": lambda: __import__("anfroom.launchpad", fromlist=["create"]).create(room, actor, args["room"], args["title"], args["check_kind"], args["check_expect"], args.get("gate")),
        "launchpad_list": lambda: __import__("anfroom.launchpad", fromlist=["list_cards"]).list_cards(room, actor, args["room"], args.get("state")),
        "launchpad_pickup": lambda: __import__("anfroom.launchpad", fromlist=["pickup"]).pickup(room, actor, args["card_id"]),
        "launchpad_release": lambda: __import__("anfroom.launchpad", fromlist=["release"]).release(room, actor, args["card_id"]),
        "launchpad_proof": lambda: __import__("anfroom.launchpad", fromlist=["submit_proof"]).submit_proof(room, actor, args["card_id"], args["proof"]),
        "decision_ask": lambda: __import__("anfroom.human_gate", fromlist=["ask"]).ask(room, actor, args["room"], args["workstream"], args["question"], args.get("recommendation", ""), args.get("options")),
        "decision_answer": lambda: __import__("anfroom.human_gate", fromlist=["answer"]).answer(room, actor, args["ask_id"], args["answer"]),
        "decision_withdraw": lambda: __import__("anfroom.human_gate", fromlist=["withdraw"]).withdraw(room, actor, args["ask_id"]),
        "decision_asks": lambda: __import__("anfroom.human_gate", fromlist=["list_asks"]).list_asks(room, actor, args["room"], args.get("state")),
        "review_record": lambda: __import__("anfroom.human_gate", fromlist=["record_review"]).record_review(room, actor, args["room"], args["workstream"], args["head_sha"], args["verdict"]),
        "review_status": lambda: __import__("anfroom.human_gate", fromlist=["review_status"]).review_status(room, actor, args["room"], args["workstream"], args["current_head_sha"]),
        "review_resolve_escalation": lambda: __import__("anfroom.human_gate", fromlist=["resolve_escalation"]).resolve_escalation(room, actor, args["room"], args["workstream"], args.get("note", "")),
        "fleet_route": lambda: __import__("anfroom.fleet", fromlist=["api_route"]).api_route(actor, args),
        "control_board": lambda: __import__("anfroom.control_room", fromlist=["board"]).board(room, actor),
        "control_session_create": lambda: __import__("anfroom.control_room", fromlist=["create_session"]).create_session(room, actor, args),
        "control_session_transition": lambda: __import__("anfroom.control_room", fromlist=["transition"]).transition(room, actor, args),
        "control_session_pin": lambda: __import__("anfroom.control_room", fromlist=["set_pinned"]).set_pinned(room, actor, args),
        "control_session_delete": lambda: __import__("anfroom.control_room", fromlist=["delete_session"]).delete_session(room, actor, args),
        "control_diff_attach": lambda: __import__("anfroom.control_room", fromlist=["attach_diff"]).attach_diff(room, actor, args),
        "control_diff_get": lambda: __import__("anfroom.control_room", fromlist=["session_diff"]).session_diff(room, actor, args),
        "control_diff_included": lambda: __import__("anfroom.control_room", fromlist=["set_included"]).set_included(room, actor, args),
        "control_agent_add": lambda: __import__("anfroom.control_room", fromlist=["add_agent"]).add_agent(room, actor, args),
        "control_agent_list": lambda: __import__("anfroom.control_room", fromlist=["list_agents"]).list_agents(room, actor),
        "control_agent_remove": lambda: __import__("anfroom.control_room", fromlist=["remove_agent"]).remove_agent(room, actor, args),
        "control_agent_test": lambda: __import__("anfroom.control_room", fromlist=["test_agent"]).test_agent(room, actor, args),
        "control_receipt": lambda: __import__("anfroom.control_room", fromlist=["receipt"]).receipt(room, actor, args),
        "fleet_board": lambda: __import__("anfroom.fleet", fromlist=["api_board"]).api_board(actor, args),
        "workflow_reframe": lambda: __import__("anfroom.workflow_files", fromlist=["reframe"]).reframe(args.get("title", ""), args.get("outcome", "")),
        "workflow_start": lambda: __import__("anfroom.workflow_files", fromlist=["start"]).start(room, actor, args["room"], args.get("title", ""), args.get("outcome", ""), args.get("required"), args.get("provided"), args.get("stages")),
        "workflow_list": lambda: __import__("anfroom.workflow_files", fromlist=["list_jobs"]).list_jobs(room, actor, args.get("room")),
        "workflow_get": lambda: __import__("anfroom.workflow_files", fromlist=["get"]).get(room, actor, args["workflow_id"]),
        "workflow_fill": lambda: __import__("anfroom.workflow_files", fromlist=["fill"]).fill(room, actor, args["workflow_id"], args.get("provided") or {}),
        "workflow_advance": lambda: __import__("anfroom.workflow_files", fromlist=["advance_job"]).advance_job(room, actor, args["workflow_id"], args["stage"], args.get("output", ""), bool(args.get("approved"))),
        "file_intake_begin": lambda: __import__("anfroom.intake", fromlist=["begin"]).begin(room, actor, args["target_kind"], args["target_id"], args["filename"], args["size"]),
        "file_intake_chunk": lambda: __import__("anfroom.intake", fromlist=["chunk"]).chunk(room, actor, args["session_id"], args["idx"], args["data"]),
        "file_intake_preview": lambda: __import__("anfroom.intake", fromlist=["preview"]).preview(room, actor, args["session_id"]),
        "file_intake_commit": lambda: __import__("anfroom.intake", fromlist=["commit"]).commit(room, actor, args["session_id"], args.get("sha256", "")),
        "file_intake_cancel": lambda: __import__("anfroom.intake", fromlist=["cancel"]).cancel(room, actor, args["session_id"]),
        "file_intake_list": lambda: __import__("anfroom.intake", fromlist=["list_files"]).list_files(room, actor, args["target_kind"], args["target_id"], args.get("limit", 100), args.get("offset", 0)),
        "file_intake_get": lambda: __import__("anfroom.intake", fromlist=["get_file"]).get_file(room, actor, args["file_id"], args.get("offset", 0), args.get("limit", 20000)),
        "file_intake_delete": lambda: __import__("anfroom.intake", fromlist=["delete_file"]).delete_file(room, actor, args["file_id"]),
        "file_intake_download": lambda: __import__("anfroom.intake", fromlist=["download_original"]).download_original(room, actor, args["file_id"], args.get("offset", 0), args.get("limit", 262144)),
        "file_intake_page": lambda: __import__("anfroom.intake", fromlist=["cbz_page"]).cbz_page(room, actor, args["file_id"], args.get("page", 0), args.get("offset", 0), args.get("limit", 262144)),
        "toolbox_catalog": lambda: __import__("anfroom.toolbox", fromlist=["catalog"]).catalog(),
        "toolbox_run": lambda: __import__("anfroom.toolbox", fromlist=["run"]).run(args.get("tool", ""), args.get("args") or {}),
        "security_scan": lambda: __import__("anfroom.security_desk", fromlist=["scan_for_actor"]).scan_for_actor(actor, args.get("path", "")),
        "security_panel": lambda: __import__("anfroom.security_desk", fromlist=["panel_snapshot"]).panel_snapshot(),
        "seven_layers_plan": lambda: __import__("anfroom.seven_layers", fromlist=["seven_layers_plan"]).seven_layers_plan(args.get("spec") or {}),
        "seven_layers_cost_model": lambda: __import__("anfroom.seven_layers", fromlist=["cost_model"]).cost_model(args.get("spec") or {}),
        "dataset_clean_local": lambda: __import__("anfroom.seven_layers", fromlist=["dataset_clean_local"]).dataset_clean_local(actor, args.get("chats")),
        "finetune_dataset_build": lambda: __import__("anfroom.seven_layers", fromlist=["finetune_dataset_build"]).finetune_dataset_build(actor, args.get("pairs"), args.get("spec") or {}),
        "injection_guard_test": lambda: __import__("anfroom.seven_layers", fromlist=["injection_guard_test"]).injection_guard_test(args.get("extra")),
        "stack_catalog": lambda: __import__("anfroom.stack_desk", fromlist=["catalog"]).owner_call(actor, "catalog", args.get("spec") or {}),
        "stack_pick": lambda: __import__("anfroom.stack_desk", fromlist=["pick"]).owner_call(actor, "pick", args.get("spec") or {}),
        "stack_cost": lambda: __import__("anfroom.stack_desk", fromlist=["cost"]).owner_call(actor, "cost", args.get("spec") or {}),
        "stack_plan": lambda: __import__("anfroom.stack_desk", fromlist=["plan"]).owner_call(actor, "plan", args.get("spec") or {}),
        "factory_skill_plan": lambda: __import__("anfroom.factory_dispatch", fromlist=["skill_mastery_plan"]).skill_mastery_plan(args.get("spec") or {}),
        "factory_story_shorts": lambda: __import__("anfroom.factory_dispatch", fromlist=["story_shorts_pack"]).story_shorts_pack(args.get("spec") or {}),
        "factory_claim_check": lambda: __import__("anfroom.factory_dispatch", fromlist=["claim_check"]).claim_check(),
        "probe_plan": lambda: __import__("anfroom.fresh_probe", fromlist=["plan"]).plan(args.get("spec") or {}),
        "probe_report": lambda: __import__("anfroom.fresh_probe", fromlist=["report"]).report(args.get("spec") or {}),
        "picture_snapshot": lambda: __import__("anfroom.picture_review", fromlist=["snapshot"]).snapshot(room, actor),
        "picture_version_add": lambda: __import__("anfroom.picture_review", fromlist=["add_version"]).add_version(room, actor, args.get("title", ""), args.get("factors") or {}),
        "picture_note_add": lambda: __import__("anfroom.picture_review", fromlist=["add_note"]).add_note(room, actor, args.get("version_ids") or [], args.get("body", "")),
        "picture_note_answer": lambda: __import__("anfroom.picture_review", fromlist=["answer_note"]).answer_note(room, actor, args["note_id"], args.get("before", ""), args.get("after", "")),
        "picture_gate": lambda: __import__("anfroom.picture_review", fromlist=["gate_action"]).gate_action(room, actor, args.get("verb", ""), args["version_id"]),
        "picture_export": lambda: __import__("anfroom.picture_review", fromlist=["export_json"]).export_json(room, actor),
        "guard_state": lambda: __import__("anfroom.agent_guard", fromlist=["state"]).state(room, actor),
        "guard_risk_map": lambda: __import__("anfroom.agent_guard", fromlist=["risk_map"]).risk_map(room, actor),
        "guard_scopes": lambda: {"scopes": __import__("anfroom.agent_guard", fromlist=["scopes"]).scopes(room, actor)},
        "guard_grant": lambda: __import__("anfroom.agent_guard", fromlist=["grant"]).grant(room, actor, args["agent_id"], args.get("tool", ""), args.get("action", "")),
        "guard_revoke": lambda: __import__("anfroom.agent_guard", fromlist=["revoke"]).revoke(room, actor, args["agent_id"], args.get("tool", ""), args.get("action", "")),
        "guard_tool_call": lambda: __import__("anfroom.agent_guard", fromlist=["tool_call"]).tool_call(room, actor, args.get("tool", ""), args.get("action", ""), args.get("payload"), args.get("destination"), args.get("context"), args.get("approval_id")),
        "guard_approval_request": lambda: __import__("anfroom.agent_guard", fromlist=["approval_request"]).approval_request(room, actor, args.get("tool", ""), args.get("action", ""), args.get("payload"), args.get("summary", ""), args.get("destination"), args.get("context")),
        "guard_approval_list": lambda: __import__("anfroom.agent_guard", fromlist=["approval_list"]).approval_list(room, actor, args.get("status")),
        "guard_approval_decide": lambda: __import__("anfroom.agent_guard", fromlist=["approval_decide"]).approval_decide(room, actor, args["approval_id"], bool(args.get("approve"))),
        "guard_receipts": lambda: {"receipts": __import__("anfroom.agent_guard", fromlist=["receipts"]).receipts(room, actor, args.get("limit", 100))},
        "guard_verify": lambda: __import__("anfroom.agent_guard", fromlist=["verify_receipts"]).verify_receipts(room),
        "guard_alerts": lambda: {"alerts": __import__("anfroom.agent_guard", fromlist=["alerts"]).alerts(room, actor)},
        "guard_monitor_disable": lambda: __import__("anfroom.agent_guard", fromlist=["monitor_disable"]).monitor_disable(room, actor, "disable"),
        "guard_receipts_clear": lambda: __import__("anfroom.agent_guard", fromlist=["monitor_disable"]).monitor_disable(room, actor, "clear_receipts"),
        "guard_trifecta_check": lambda: __import__("anfroom.agent_guard", fromlist=["trifecta_check"]).trifecta_check(__import__("anfroom.agent_guard", fromlist=["trifecta_legs"]).trifecta_legs(__import__("anfroom.agent_guard", fromlist=["classify_payload"]).classify_payload(args.get("payload")), args.get("action", "read"), args.get("destination"), args.get("context"))),
        "key_shield_register": lambda: room.key_shield_register(actor, args["name"], args["host"], args["header"], args["secret"], args.get("ttl_seconds", 900), args.get("agents"), args.get("max_uses"), args.get("scheme", "https")),
        "key_shield_list": lambda: room.key_shield_list(actor),
        "key_shield_send": lambda: room.key_shield_send(actor, args["name"], args["method"], args["url"], args.get("headers"), args.get("body")),
        "key_shield_forget": lambda: room.key_shield_forget(actor, args["name"]),
        "key_shield_audit": lambda: room.key_shield_audit(actor),
        "shelf_catalog": lambda: __import__("anfroom.app_shelf", fromlist=["catalog"]).catalog(installed=args.get("installed") or {}),
        "shelf_qr": lambda: __import__("anfroom.app_shelf", fromlist=["qr_for"]).qr_for(args.get("app", ""), args.get("asset", ""), args.get("base", "")),
        "free_shelf_catalog": lambda: __import__("anfroom.free_shelf", fromlist=["catalog"]).catalog(args.get("query", ""), args.get("category", "")),
        "factory_start": lambda: room.factory_start(actor, args["task_id"], args.get("surfaces"), args.get("assumptions"), args.get("acceptance_criteria"), args.get("risk", "normal"), args.get("harness"), args.get("identity"), args.get("sensitivity", "private"), args.get("budget")),
        "factory_submit": lambda: room.factory_submit(actor, args["task_id"], args.get("head_sha"), args.get("checks"), args.get("pr_ref"), args.get("not_tested"), args.get("corrections"), args.get("proof_pack")),
        "factory_verdict": lambda: room.factory_verdict(actor, args["task_id"], args.get("lens"), args.get("verdict"), args.get("head_sha"), args.get("findings"), args.get("criteria_met"), args.get("criteria_unmet"), args.get("evidence", ""), args.get("identity"), args.get("corrections"), args.get("proof_pack")),
        "council_opinion": lambda: room.council_opinion(actor, args["task_id"], args.get("lens"), args.get("stance"), args.get("head_sha"), findings=args.get("findings"), evidence=args.get("evidence", ""), identity=args.get("identity"), usage=args.get("usage"), blind=bool(args.get("blind"))),
        "council_challenge": lambda: room.council_challenge(actor, args["task_id"], args.get("head_sha"), args.get("findings"), evidence=args.get("evidence", ""), lens=args.get("lens", "general"), identity=args.get("identity"), usage=args.get("usage")),
        "council_rebut": lambda: room.council_rebut(actor, args["task_id"], args.get("parent_id"), evidence=args.get("evidence", ""), findings=args.get("findings"), stance=args.get("stance", "disputes"), identity=args.get("identity"), usage=args.get("usage")),
        "council_adjudicate": lambda: room.council_adjudicate(actor, args["task_id"], args.get("parent_id"), args.get("outcome"), evidence=args.get("evidence", ""), identity=args.get("identity")),
        "council_packet": lambda: room.council_packet(actor, args["task_id"], mode=args.get("mode", "second_opinion"), recipient_identity=args.get("recipient_identity"), parent_id=args.get("parent_id")),
        "council_plan": lambda: room.council_plan(actor, args.get("available_identities"), args.get("risk", "normal"), args.get("sensitivity", "private")),
        "council_escape": lambda: room.council_escape(actor, args["task_id"], args.get("head_sha"), args.get("what"), args.get("evidence", "")),
        "council_escape_close": lambda: room.council_escape_close(actor, args.get("escape_id"), args.get("regression_ref"), args.get("fix_sha")),
        "factory_fix": lambda: room.factory_fix(actor, args["task_id"], args.get("finding_id"), args.get("summary"), args.get("proof"), args.get("head_sha")),
        "factory_escalate": lambda: room.factory_escalate(actor, args["task_id"], args.get("questions")),
        "factory_decide": lambda: room.factory_decide(actor, args["task_id"], args.get("action"), args.get("note", ""), args.get("proof_pack")),
        "factory_job": lambda: room.factory_job(actor, args["task_id"]),
        "factory_board": lambda: room.factory_board(actor),
        "factory_export": lambda: room.factory_export(actor, args["task_id"]),
        "factory_failure": lambda: room.factory_failure(actor, args["task_id"], args.get("what_failed"), args.get("evidence", "")),
        "factory_ci_record": lambda: room.factory_ci_record(actor, args["task_id"], args.get("head_sha"), args.get("result"), args.get("minutes")),
        "factory_lesson_promote": lambda: room.factory_lesson_promote(actor, args.get("lesson_text")),
        "factory_metrics": lambda: room.factory_metrics(actor),
        "factory_video_agent": lambda: room.factory_video_agent(actor, args["task_id"], args.get("beats"), args.get("skill_md"), args.get("top3"), args.get("source_url", ""), args.get("provider", "local"), args.get("source_visibility")),
        "factory_video_proof": lambda: room.factory_video_proof(actor, args["task_id"], args.get("command"), args.get("result"), args.get("receipt", ""), args.get("head_sha")),
        "self_improve_status": lambda: room.self_improve_status(actor),
        "self_improve_set_enabled": lambda: room.self_improve_set_enabled(actor, args.get("enabled")),
        "self_improve_request_disable": lambda: room.self_improve_request_disable(actor, args.get("reason", "")),
        "self_improve_decide_disable": lambda: room.self_improve_decide_disable(actor, args["request_id"], args.get("approve")),
        "self_improve_register_target": lambda: room.self_improve_register_target(actor, args.get("name"), args.get("value"), args.get("rule")),
        "self_improve_observe": lambda: room.self_improve_observe(actor),
        "self_improve_propose": lambda: room.self_improve_propose(actor, args["cycle_id"], args.get("value"), args.get("rationale"), args.get("action", "fix_local"), args.get("flags"), bool(args.get("owner_approved"))),
        "self_improve_review": lambda: room.self_improve_review(actor, args["cycle_id"], args.get("verdict"), args.get("weakest", ""), args.get("evidence", "")),
        "self_improve_fix": lambda: room.self_improve_fix(actor, args["cycle_id"], args.get("value"), args.get("summary")),
        "self_improve_prove": lambda: room.self_improve_prove(actor, args["cycle_id"]),
        "self_improve_apply": lambda: room.self_improve_apply(actor, args["cycle_id"]),
        "self_improve_rollback": lambda: room.self_improve_rollback(actor, args["cycle_id"]),
        "self_improve_attempt": lambda: room.self_improve_attempt(actor, args.get("action"), args.get("flags"), bool(args.get("owner_approved"))),
        "self_improve_ledger": lambda: room.self_improve_ledger(actor, args.get("limit", 200)),
        "self_improve_export": lambda: room.self_improve_export(actor),
        "self_improve_synthetic_proof": lambda: room.self_improve_synthetic_proof(actor),
        "drift_status": lambda: room.drift_status(actor),
        "drift_set_preset": lambda: room.drift_set_preset(actor, args.get("preset"), args.get("threshold")),
        "drift_declare": lambda: room.drift_declare(actor, args["task_id"], args.get("intent")),
        "drift_check": lambda: room.drift_check(actor, args["task_id"], args.get("stage"), args.get("actual"), args.get("findings"), args.get("danger_flags")),
        "drift_advance": lambda: room.drift_advance(actor, args["task_id"], args.get("stage")),
        "drift_needs_you": lambda: room.drift_needs_you(actor),
        "drift_inject_opinion": lambda: room.drift_inject_opinion(actor, args["check_id"], args.get("action"), args.get("opinion", ""), args.get("new_intent")),
        "drift_summary": lambda: room.drift_summary(actor, args["task_id"]),
        "drift_synthetic_proof": lambda: room.drift_synthetic_proof(actor),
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
        "adapter_templates": lambda: __import__("anfroom.adapters", fromlist=["all_templates"]).all_templates(),
        "register_adapter": lambda: room.register_adapter(actor, args["partner"], args.get("adapter_version", "1.0.0"),
                                    args.get("room_api_versions"), args.get("capabilities"), args.get("schedule_minutes", 60)),
        "checkin": lambda: room.checkin(actor),
        "stale_agents": lambda: room.stale_agents(actor),
        "digest": lambda: room.digest(actor),
        "bridge_preview": lambda: room.bridge_preview(actor, args.get("schema_text", "")),
        "bridge_checklist": lambda: room.bridge_checklist(actor, args.get("schema_text", ""), args.get("table", ""), args.get("op", "insert"), args.get("checked")),
        "bridge_export": lambda: room.bridge_export(actor, args.get("schema_text", ""), args.get("table", ""), args.get("op", "insert"), args.get("checked")),
        "dashboard": lambda: room.dashboard(actor, args.get("day_start")),
        "retention_preview": lambda: __import__("anfroom.retention_preview", fromlist=["preview"]).preview(room, actor, args.get("keep_days", 90), args.get("notice_days", 7), args.get("starts_at"), args.get("batch", 100)),
        "ask": lambda: room.ask(actor, args.get("query", "")),
        "replay_start": lambda: __import__("anfroom.replay", fromlist=["x"]).start_recording(room, actor, args["title"]),
        "replay_record": lambda: __import__("anfroom.replay", fromlist=["x"]).record_event(room, actor, args["recording_id"], args["entity_path"], args["state"], args.get("label", ""), args.get("detail", ""), args.get("wall_ms")),
        "replay_seal": lambda: __import__("anfroom.replay", fromlist=["x"]).seal_recording(room, actor, args["recording_id"]),
        "replay_list": lambda: __import__("anfroom.replay", fromlist=["x"]).list_recordings(room, actor),
        "replay_view": lambda: __import__("anfroom.replay", fromlist=["x"]).view(room, actor, args["recording_id"], args.get("timeline", "seq"), args.get("start"), args.get("end"), args.get("at"), args.get("prefix"), args.get("kinds")),
        "replay_note": lambda: __import__("anfroom.replay", fromlist=["x"]).add_note(room, actor, args["recording_id"], args["seq"], args["verdict"], args["text"]),
        "replay_blueprint": lambda: __import__("anfroom.replay", fromlist=["x"]).blueprint(room, actor, args.get("recording_id"), args.get("timeline", "seq"), args.get("preset")),
        "replay_apply_blueprint": lambda: __import__("anfroom.replay", fromlist=["x"]).apply_blueprint(room, actor, args["recording_id"], args["blueprint"]),
        "replay_incident": lambda: __import__("anfroom.replay", fromlist=["x"]).incident_view(room, actor, args["recording_id"]),
        "replay_capture": lambda: __import__("anfroom.replay", fromlist=["x"]).capture(room, actor, args.get("title", "Room snapshot")),
        "mission_create": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).mission_create(room, actor, args["room"], args.get("job", ""), args.get("asking_thread", ""), args.get("team"), args.get("learned_rules"), args.get("routine"), args.get("gate")),
        "mission_list": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).mission_list(room, actor, args["room"]),
        "mission_get": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).mission_get(room, actor, args["mission_id"]),
        "mission_event": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).mission_event(room, actor, args["mission_id"], args.get("event_type", ""), args.get("task_id"), args.get("role")),
        "edit_gate_request": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).edit_gate_request(room, actor, args["room"], args.get("tool", ""), args.get("summary", "")),
        "edit_gate_list": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).edit_gate_list(room, actor, args["room"]),
        "edit_gate_decide": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).edit_gate_decide(room, actor, args["request_id"], args.get("approve", False)),
        "edit_gate_consume": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).edit_gate_consume(room, actor, args["request_id"], args.get("tool", ""), args.get("summary", "")),
        "session_create": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).session_create(room, actor, args["room"], args.get("title", ""), args.get("first_message", "")),
        "session_list": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).session_list(room, actor, args["room"]),
        "session_get": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).session_get(room, actor, args["session_id"]),
        "session_append": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).session_append(room, actor, args["session_id"], args.get("parent_id"), args.get("text", ""), args.get("role", "user"), args.get("provider"), args.get("kind", "message")),
        "session_compact": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).session_compact(room, actor, args["session_id"], args.get("summary", ""), args.get("keep_last", 0), args.get("head_id")),
        "session_queue": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).session_queue(room, actor, args["session_id"], args.get("mode", ""), args.get("text", "")),
        "session_run_faux": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).session_run_faux(room, actor, args["session_id"], args.get("replies"), args.get("head_id"), args.get("max_turns", 8)),
        "session_receipt": lambda: __import__("anfroom.partner_runs", fromlist=["x"]).session_receipt(room, actor, args["session_id"], args.get("head_id")),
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
        "twin_snapshot": lambda: room.twin_snapshot(actor),
        "twin_counts": lambda: room.twin_counts(actor),
        "twin_receipt": lambda: room.twin_receipt(actor),
        "twin_contact_add": lambda: room.twin_contact_add(actor, args["name"], args.get("email",""), args.get("company","")),
        "twin_deal_add": lambda: room.twin_deal_add(actor, args["contact_id"], args["title"], args.get("amount_cents",0), args.get("probability",0)),
        "twin_deal_move": lambda: room.twin_deal_move(actor, args["deal_id"], args["stage"]),
        "twin_account_add": lambda: room.twin_account_add(actor, args["name"], args.get("kind","asset")),
        "twin_entry_post": lambda: room.twin_entry_post(actor, args["memo"], args["lines"]),
        "twin_issue_add": lambda: room.twin_issue_add(actor, args["title"], args.get("cycle",""), args.get("priority",0)),
        "twin_issue_move": lambda: room.twin_issue_move(actor, args["issue_id"], args["state"]),
        "twin_flow_add": lambda: room.twin_flow_add(actor, args["name"], args["trigger"], args["steps"]),
        "twin_flow_run": lambda: room.twin_flow_run(actor, args["flow_id"]),
        "twin_dictation_insert": lambda: room.twin_dictation_insert(actor, args["target"], args["raw"], args.get("source","device")),
        "twin_block_add": lambda: room.twin_block_add(actor, args["page"], args["type"], args["text"], args.get("props")),
        "twin_block_toggle": lambda: room.twin_block_toggle(actor, args["block_id"]),
        "twin_database_view": lambda: room.twin_database_view(actor, args["page"], args.get("filter_prop",""), args.get("filter_value",""), args.get("sort_prop",""), args.get("group_prop","")),
        "la_consent_state": lambda: room.la_consent_state(actor),
        "la_consent_set": lambda: room.la_consent_set(actor, args.get("granted")),
        "la_capture": lambda: room.la_capture(actor, args.get("name",""), args.get("props")),
        "la_error_capture": lambda: room.la_error_capture(actor, args.get("kind",""), args.get("message","")),
        "la_survey_respond": lambda: room.la_survey_respond(actor, args.get("question",""), args.get("answer","")),
        "la_funnel": lambda: room.la_funnel(actor, args.get("steps")),
        "la_flag_set": lambda: room.la_flag_set(actor, args.get("key",""), args.get("rollout",0), args.get("enabled",True), args.get("variants")),
        "la_flag_evaluate": lambda: room.la_flag_evaluate(actor, args.get("key","")),
        "la_flag_list": lambda: room.la_flag_list(actor),
        "la_flag_delete": lambda: room.la_flag_delete(actor, args.get("key","")),
        "la_snapshot": lambda: room.la_snapshot(actor),
        "la_export": lambda: room.la_export(actor),
        "la_delete": lambda: room.la_delete(actor),
        "tip_snapshot": lambda: room.tip_snapshot(actor),
        "tip_add": lambda: room.tip_add(actor, args["amount_cents"], args.get("supporter",""), args.get("currency","USD"), args.get("source","manual"), args.get("external_ref",""), args.get("note",""), args.get("thanks_opt_in",False), args.get("occurred","")),
        "tip_import_csv": lambda: room.tip_import_csv(actor, args["csv"]),
        "tip_thanks": lambda: room.tip_thanks(actor),
        "tip_features": lambda: room.tip_features(actor),
        "tip_entitlement_create": lambda: room.tip_entitlement_create(actor, args["name"], args.get("label",""), args.get("access","free"), args.get("requires_tip",False), args.get("price_cents",0)),
        "tip_check_access": lambda: room.tip_check_access(actor, args["feature"], args.get("has_tipped",False)),
        "tip_export_csv": lambda: room.tip_export_csv(actor),
        "tip_receipt": lambda: room.tip_receipt(actor),
        "tracker_snapshot": lambda: room.tracker_snapshot(actor),
        "summary_put": lambda: __import__("anfroom.continuity", fromlist=["x"]).summary_put(room, actor, args["room"], args["summary"], args.get("progress"), args.get("task_id", ""), done=args.get("done"), half_done=args.get("half_done"), failed_why=args.get("failed_why"), next_steps=args.get("next_steps"), files_first=args.get("files_first"), open_questions=args.get("open_questions")),
        "summary_resume": lambda: __import__("anfroom.continuity", fromlist=["x"]).summary_resume(room, actor, args["room"], args.get("task_id", "")),
        "chain_brief": lambda: __import__("anfroom.continuity", fromlist=["x"]).chain_brief(room, actor, args["room"], args["worker_id"], args["brief"], args.get("report_due_seconds", 3600), args.get("prev_id", "")),
        "chain_report": lambda: __import__("anfroom.continuity", fromlist=["x"]).chain_report(room, actor, args["chain_id"], args["report"]),
        "chain_list": lambda: __import__("anfroom.continuity", fromlist=["x"]).chain_list(room, actor, args["room"]),
        "link_check": lambda: __import__("anfroom.continuity", fromlist=["x"]).link_check(args["url"]),
        "five_hole_audit": lambda: __import__("anfroom.continuity", fromlist=["x"]).five_hole_audit(room, actor),
        "audit_receipts": lambda: __import__("anfroom.continuity", fromlist=["x"]).audit_receipts(room, actor, args.get("limit", 10)),
        "log_review": lambda: __import__("anfroom.continuity", fromlist=["x"]).log_review(room, actor),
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
        "folder_agent_template": lambda: room.folder_agent_template(actor, args["name"], args.get("purpose", ""), args.get("shelves")),
        "folder_agent_write": lambda: room.folder_agent_write(actor, args["root"], args["name"], args.get("purpose", ""), args.get("shelves")),
        "folder_agent_lint": lambda: room.folder_agent_lint(actor, args["root"]),
        "folder_agent_inject": lambda: room.folder_agent_inject(actor, args.get("existing_text", ""), args["name"], args.get("purpose", ""), args.get("shelves")),
        "tool_allowlist_set": lambda: room.tool_allowlist_set(actor, args["agent_id"], args.get("tools") or []),
        "tool_allowlist_clear": lambda: room.tool_allowlist_clear(actor, args["agent_id"]),
        "tool_allowlist_list": lambda: room.tool_allowlist_list(actor),
        "tool_call_check": lambda: room.tool_call_check(actor, args["tool"]),
        "tool_call_audit": lambda: room.tool_call_audit(actor, args.get("agent_id"), args.get("limit", 100)),
        "prompt_library_create": lambda: room.prompt_library_create(actor, args["slug"], args["title"], args["body"], args.get("tags")),
        "prompt_library_update": lambda: room.prompt_library_update(actor, args["slug"], args.get("title"), args.get("body"), args.get("tags")),
        "prompt_library_delete": lambda: room.prompt_library_delete(actor, args["slug"]),
        "prompt_library_list": lambda: room.prompt_library_list(actor, args.get("query", "")),
        "prompt_library_get": lambda: room.prompt_library_get(actor, args["slug"]),
        "prompt_library_fill": lambda: room.prompt_library_fill(actor, args["slug"], args.get("values")),
        "prompt_library_export": lambda: room.prompt_library_export(actor, args.get("slug"), args.get("format", "json")),
        "prompt_library_import": lambda: room.prompt_library_import(actor, args["text"]),
        "prompt_library_seed": lambda: room.prompt_library_seed(actor),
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
        "room_doctor": lambda: room.room_doctor(
            actor, args.get("skills"), args.get("tools_available"),
            args.get("tools_used"), args.get("memory_items", 0),
            args.get("chat_items", 0), args.get("last_export_days"),
            args.get("roles")),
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
    # Per-member tool allowlist (tool_allowlist.py): a pinned member's
    # non-allowlisted call is denied here, before it runs, and audited.
    # Unpinned members and the owner pass through (owner bypass is audited
    # only on explicit tool_call_check, to keep the trail readable).
    if actor["role"] != "owner":
        from .tool_allowlist import check_tool_call
        with room.lock:
            check_tool_call(room, actor, method)
    return fn[method]()

def handle_github_webhook(room, raw_body, headers, environ=None):
    """Signed GitHub webhook entry point.

    Configuration is environment-only (secret never stored): 
    ANFROOM_GITHUB_WEBHOOK_SECRET, ANFROOM_GITHUB_WEBHOOK_ROOM,
    ANFROOM_GITHUB_WEBHOOK_AGENT_ID (a room member sync agent).
    Optional ANFROOM_GITHUB_WEBHOOK_REPO binds deliveries to one repo.
    Signature is verified over the raw body before JSON parsing.
    """
    env = os.environ if environ is None else environ
    secret = env.get("ANFROOM_GITHUB_WEBHOOK_SECRET", "")
    room_id = env.get("ANFROOM_GITHUB_WEBHOOK_ROOM", "")
    agent_id = env.get("ANFROOM_GITHUB_WEBHOOK_AGENT_ID", "")
    expected_repo = env.get("ANFROOM_GITHUB_WEBHOOK_REPO", "").strip().lower() or None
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
        previous = env.get("ANFROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS", "")
        try:
            until = int(env.get(
                "ANFROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS_UNTIL", "0"))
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
        return 503, {"ok": False, "service": "anfroom",
                     "version": __version__,
                     "error": "database unavailable"}
    return 200, {"ok": True, "service": "anfroom",
                 "version": __version__,
                 "bootstrap_required": not _has_owner(room)}


def start_scheduler(room, interval_seconds, stop_event=None):
    """Interval automation_tick wiring. Owner actor; emergency stop inside
    automation_tick still wins. Returns (thread, stop_event)."""
    interval = max(1, int(interval_seconds))
    stop_event = stop_event or threading.Event()
    def loop():
        while not stop_event.wait(interval):
            _scheduler_cycle(room)
    thread = threading.Thread(target=loop, daemon=True, name="anfroom-scheduler")
    thread.start()
    return thread, stop_event

def _optimizer_overnight(room, owner, environ=None):
    """Overnight optimizer: read-only bot instruction files from
    ANFROOM_OPTIMIZER_SOURCES (a directory of .md/.txt), proposals
    only. Unset = disabled. Never writes the sources."""
    env = os.environ if environ is None else environ
    src_dir = env.get("ANFROOM_OPTIMIZER_SOURCES", "")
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
            env.get("ANFROOM_OPTIMIZER_SAFE_KEYS", "").split(",") if k.strip()]
    with room.lock:
        return optimizer_tick(room, owner, sources, safe_keys=safe)

def make_handler(room, limiter=None, policy=None, update_checker=None,
                 account_store=None, download_manager=None):
    update_checker = update_checker or UpdateChecker()
    if download_manager is None:
        # In-app update downloads land beside the database (on the
        # phone that is the app's private files folder), never in a
        # browser download folder the user must go hunting through.
        base = os.path.dirname(os.path.abspath(
            getattr(room, "db_path", "anfroom.db")))
        download_manager = DownloadManager(os.path.join(base, "downloads"))
    limiter = limiter or RateLimiter()
    policy = policy or WebPolicy()  # bad allowlist config fails at startup
    accounts = account_store or default_store()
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
            bootstrap = bootstrap or is_account_path(path)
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
                self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE")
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
        def _owner_ok(self):
            headers = self.headers.get_all("Authorization") or []
            token = headers[0][7:].strip() if len(headers) == 1 and \
                headers[0].startswith("Bearer ") else ""
            if not token:
                return False
            try:
                with room.lock:
                    room._require_owner(room.auth(token))
                return True
            except PermissionError:
                return False
        def do_GET(self):
            self._close_if_unread_body()
            path = self.path.split("?", 1)[0]
            try:
                self._check("GET", path)
            except PermissionError as e:
                self._send(403, {"error": str(e)}); return
            if is_account_path(path):
                status, obj = accounts.handle("GET", path, self.headers)
                self._send(status, obj)
            elif path == "/health": self._send(*health(room))
            elif path in ("/update-download-status",
                          "/update-download-file"):
                if not self._owner_ok():
                    self._send(403, {"error": "not authorized"}); return
                if path == "/update-download-status":
                    self._send(200, download_manager.status()); return
                final = download_manager.final_path()
                if not final:
                    self._send(404, {"error": "no finished download"})
                    return
                size = os.path.getsize(final)
                self._headers(200, "application/octet-stream", size,
                              extra=(("Content-Disposition",
                                      'attachment; filename="'
                                      + os.path.basename(final) + '"'),))
                with open(final, "rb") as f:
                    while True:
                        chunk = f.read(262_144)
                        if not chunk: break
                        self.wfile.write(chunk)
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
                self._send(200, update_checker.check(
                    force="force=1" in self.path))
            elif path == "/shelf/download":
                # One click, download starts here: stream our own
                # release asset through the shelf. Only assets in the
                # allowlisted repos' latest releases resolve (see
                # app_shelf.resolve_asset) — no open proxy, and the
                # user is never rerouted to another site.
                from urllib.parse import parse_qs, urlparse
                import urllib.request as _ur
                try:
                    limiter.check(self.client_address[0], "shelf_download")
                except PermissionError as e:
                    self._send(429, {"error": str(e)}); return
                q = parse_qs(urlparse(self.path).query)
                try:
                    from .app_shelf import resolve_asset
                    asset, upstream = resolve_asset(
                        (q.get("app") or [""])[0],
                        (q.get("asset") or [""])[0])
                except Exception as e:
                    self._send(404, {"error": str(e)}); return
                try:
                    req = _ur.Request(upstream, headers={
                        "User-Agent": "AlwaysForever-AppShelf"})
                    with _ur.urlopen(req, timeout=30) as resp:
                        length = resp.headers.get("Content-Length")
                        self.send_response(200)
                        self.send_header(
                            "Content-Type", "application/octet-stream")
                        safe_name = "".join(
                            c for c in asset["name"]
                            if c.isalnum() or c in "._-") or "download"
                        self.send_header(
                            "Content-Disposition",
                            'attachment; filename="' + safe_name + '"')
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("X-Content-Type-Options",
                                         "nosniff")
                        if length:
                            self.send_header("Content-Length", length)
                        if asset.get("sha256"):
                            self.send_header("X-Shelf-SHA256",
                                             asset["sha256"])
                        self.end_headers()
                        import hashlib as _hl
                        hasher, sent = _hl.sha256(), 0
                        while True:
                            chunk = resp.read(262144)
                            if not chunk:
                                break
                            hasher.update(chunk); sent += len(chunk)
                            self.wfile.write(chunk)
                        # Receipt in server log only; a mismatch or
                        # short stream is named, never hidden. The
                        # panel shows the expected SHA for checking.
                        if asset.get("sha256") and \
                                hasher.hexdigest() != asset["sha256"]:
                            print("shelf download SHA MISMATCH",
                                  asset["name"], sent, flush=True)
                        elif asset.get("size") and sent != asset["size"]:
                            print("shelf download size mismatch",
                                  asset["name"], sent,
                                  asset["size"], flush=True)
                except Exception:
                    self.close_connection = True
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
        do_PATCH = _reject_method
        def _write_account(self, method):
            # PUT /api/sync/<ns> and DELETE /api/account only; every
            # other PUT/DELETE stays refused. Same body guards as POST.
            path = self.path.split("?", 1)[0]
            if not is_account_path(path):
                self._reject_method(); return
            body_read = False
            try:
                self._check(method, path)
                if self.headers.get("Transfer-Encoding"):
                    raise ValueError("chunked requests not supported")
                if len(self.headers.get_all("Content-Length") or []) > 1:
                    raise ValueError("duplicate Content-Length")
                try:
                    n = int(self.headers.get("Content-Length", 0))
                except ValueError:
                    raise ValueError("bad Content-Length")
                if n < 0 or n > 16_000_000: raise ValueError("request too large")
                raw = self._read_body(n); body_read = True
                client = self.client_address[0] if self.client_address else "local"
                limiter.check(client, "body")
                ctype = (self.headers.get("Content-Type") or "")
                ctype = ctype.split(";", 1)[0].strip().lower()
                if ctype and ctype != "application/json":
                    raise ValueError("request body must be application/json")
                body = loads_bounded(raw or b"{}")
                if not isinstance(body, dict): raise ValueError("body must be an object")
                status, obj = accounts.handle(method, path, self.headers,
                                              strip_privileged('account', body)[0])
                if status == 401:
                    limiter.check(client, "auth_failure")
                self._send(status, obj)
            except PermissionError as e:
                if not body_read:
                    self.close_connection = True
                code = 429 if "rate limit" in str(e) else 403
                self._send(code, {"error": str(e)})
            except (ValueError, KeyError, TypeError) as e:
                if not body_read:
                    self.close_connection = True
                self._send(400, {"error": str(e) or "bad request"})
        def do_PUT(self): self._write_account("PUT")
        def do_DELETE(self): self._write_account("DELETE")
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
                cap = 16_000_000 if is_account_path(self.path) else 1_000_000
                if n < 0 or n > cap: raise ValueError("request too large")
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
                if self.path not in ("/mcp", "/update-download") and \
                        not self.path.startswith(
                            ("/api/", "/update-download/")):
                    self._send(404, {"error": "not found"}); return
                # Throttle and (when a Bearer is presented) authenticate
                # BEFORE parsing: an unauthenticated 1 MB body used to
                # reach the JSON parser unthrottled. A legacy body token
                # cannot be checked pre-parse, so it relies on this
                # bucket plus the bounded parser. Bootstrap registration
                # has no owner to authenticate against yet.
                bearer = self.headers.get("Authorization", "")\
                    .removeprefix("Bearer ").strip()
                bootstrap = self.path == "/api/register_agent" and not \
                    room.db.execute(
                        "SELECT 1 FROM agents WHERE role='owner'").fetchone()
                intake_path = self.path.startswith("/api/file_intake_")
                if intake_path and bearer and not bootstrap:
                    # Authenticate before the larger intake bucket so
                    # unauthenticated bodies stay on the tight bucket.
                    try:
                        room.auth(bearer)
                    except PermissionError as e:
                        if str(e) == "bad or revoked token":
                            limiter.check(client, "auth_failure")
                        raise
                    limiter.check(client, "intake_body")
                else:
                    limiter.check(client, "body")
                    if bearer and not bootstrap and not is_account_path(self.path):
                        try:
                            room.auth(bearer)
                        except PermissionError as e:
                            if str(e) == "bad or revoked token":
                                limiter.check(client, "auth_failure")
                            raise
                body = loads_bounded(raw or b"{}")
                if not isinstance(body, dict): raise ValueError("body must be an object")
                token = bearer or body.get("token")
                account_path = self.path.split("?", 1)[0]
                if is_account_path(account_path):
                    status, obj = accounts.handle(
                        "POST", account_path, self.headers,
                        strip_privileged("account", body)[0])
                    if status == 401:
                        limiter.check(client, "auth_failure")
                    self._send(status, obj); return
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
                elif self.path.startswith("/api/update_download") or \
                        self.path == "/update-download" or \
                        self.path.startswith("/update-download/"):
                    # One-tap in-app update download (POST
                    # /update-download; /api/update_download* kept as
                    # the older alias). The client names an asset
                    # from the server's own release metadata; it
                    # never supplies a URL (no SSRF, no reroute).
                    with room.lock:
                        room._require_owner(room.auth(token))
                    seg = self.path.rsplit("/", 1)[-1]
                    action = "" if seg in ("update_download",
                                           "update-download") \
                        else "_" + seg.rsplit("_", 1)[-1]
                    args = body.get("args", body)
                    if action == "":
                        info = update_checker.check()
                        asset = next((a for a in info.get("assets", [])
                                      if a.get("name")
                                      == args.get("name")), None)
                        if not info.get("available") or asset is None:
                            raise ValueError(
                                "that update file is not on offer; "
                                "check for updates again")
                        self._send(200, download_manager.start(
                            asset, info.get("checksums_url")))
                    elif action == "_pause":
                        self._send(200, download_manager.pause())
                    elif action in ("_resume", "_retry"):
                        self._send(200, download_manager.resume())
                    elif action == "_cancel":
                        self._send(200, download_manager.cancel())
                    else:
                        self._send(404, {"error": "not found"})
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

def serve(db_path=None, host="127.0.0.1", port=None, on_bound=None):
    check_bind_host(host)
    room = Room(db_path or os.environ.get("ANFROOM_DB", "anfroom.db"))
    global _current_bootstrap_code
    _current_bootstrap_code = ensure_bootstrap_code(room)
    port = int(os.environ.get("PORT", "8765")) if port is None else port
    tick = os.environ.get("ANFROOM_AUTOMATION_TICK_SECONDS", "")
    if tick:
        interval = int(tick)
        if interval < 60:
            raise ValueError("ANFROOM_AUTOMATION_TICK_SECONDS must be >= 60")
    with BoundedThreadingHTTPServer((host, port), make_handler(room)) as server:
        address = server.server_address
        if on_bound is not None:
            on_bound(address)
        if tick:
            start_scheduler(room, interval)
            print(f"Automation scheduler tick every {interval}s")
        print(f"AnFRoom on http://{address[0]}:{address[1]} (health: /health, api: /api/<method>, mcp: /mcp)")
        if _current_bootstrap_code:
            print("First run: no owner yet. One-time bootstrap code "
                  "(this console only, burned on first use, replaced "
                  f"on restart): {_current_bootstrap_code}")
        server.serve_forever()


def start_bound_host(db_path, port, timeout=30):
    """Start exactly one loopback server; wait for its own successful bind.

    Never probe a possibly unrelated HTTP service. If startup times out,
    the delayed callback refuses to serve and the server context closes.
    """
    event = threading.Event()
    guard = threading.Lock()
    state = {"address": None, "error": None, "abandoned": False}

    def bound(address):
        with guard:
            if state["abandoned"]:
                raise RuntimeError("room startup was abandoned")
            host, bound_port = address
            if host != "127.0.0.1" or not 1 <= bound_port <= 65535:
                raise RuntimeError("unexpected bound room address")
            state["address"] = address
            event.set()

    def run():
        try:
            serve(db_path=db_path, port=port, on_bound=bound)
        except Exception as exc:
            with guard:
                state["error"] = exc
        finally:
            with guard:
                if state["error"] is None:
                    state["error"] = RuntimeError("room stopped")
                event.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    event.wait(timeout)
    with guard:
        # The lock decides whether publication or abandonment wins. A
        # wait timeout alone is not authoritative: bind may have published
        # in the interval before this lock was acquired.
        if state["error"] is not None:
            raise RuntimeError("room failed to bind") from state["error"]
        if state["address"] is None:
            state["abandoned"] = True
            raise RuntimeError("room startup timed out")
        host, bound_port = state["address"]
        if host != "127.0.0.1" or not 1 <= bound_port <= 65535:
            state["abandoned"] = True
            raise RuntimeError("unexpected bound room address")
        if not thread.is_alive():
            raise RuntimeError("room stopped during startup")
        return thread, f"http://{host}:{bound_port}/"
