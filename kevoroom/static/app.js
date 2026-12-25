"use strict";
const $ = (id) => document.getElementById(id);
const tokenKey = "kevoroom-owner-token";
let paused = null;
let publicPaused = null;
let generation = 0;
let lastDashboard = null;
let checkedUpdateGeneration = -1;
let activeView = "all";
let askQuery = "";
let loading = false;
let activeAsk = "";
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
function scrollToId(id) {
  if (window.showGroupFor) window.showGroupFor(id);
  document.getElementById(id).scrollIntoView({behavior: reducedMotion.matches ? "auto" : "smooth"});
}

function setStatus(text) { $("status").textContent = text; }
function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
async function api(method, args = {}) {
  const token = localStorage.getItem(tokenKey) || "";
  if (!token) throw new Error("Enter your owner token first.");
  const r = await fetch("/api/" + method, {
    method: "POST",
    headers: {"Content-Type": "application/json", "Authorization": "Bearer " + token},
    body: JSON.stringify({args})
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || ("Request failed: " + r.status));
  return data;
}
function taskCard(t) {
  const c = el("article", "", "card");
  c.dataset.room = t.room || "";
  c.dataset.search = [t.title,t.status,t.room,t.repo,t.owner_name].filter(Boolean).join(" ").toLowerCase();
  c.append(el("h3", t.title));
  const bits = [t.status, t.room, t.repo, t.owner_name ? "Owner: " + t.owner_name : ""].filter(Boolean);
  c.append(el("p", bits.join(" \u00b7 "), "meta"));
  if (t.evidence) c.append(el("p", "Evidence: " + t.evidence));
  if (t.factory) c.append(factoryChips(t.factory));
  return c;
}
function factoryChips(f) {
  // Text, never colour-only: each lens names its state, n/a included.
  const box = el("div", "", "factory");
  const row = el("div", "", "row");
  Object.entries(f.lenses).forEach(([lens, state]) => {
    const chip = el("span", lens + ": " + state, "count-chip");
    row.append(chip);
  });
  box.append(row);
  box.append(el("p", "Factory " + f.state + " \u00b7 round " + f.round +
    " \u00b7 rework " + f.reworks + " of " + f.max_reworks +
    " \u00b7 criteria " + f.criteria_met.length + "/" + f.criteria.length +
    (f.pending.length ? " \u00b7 waiting on " + f.pending.join(", ") : ""), "meta"));
  return box;
}
async function factoryDecide(taskId, action) {
  let note = "";
  if (action === "rework") {
    note = prompt("Send it back with a note -- what must change?") || "";
    if (!note.trim()) { setStatus("Rework needs a written note."); return; }
  } else if (!confirm("Approve this factory job? The merge Gate, green CI and your tap still stand.")) return;
  try {
    await api("factory_decide", {task_id: taskId, action, note});
    setStatus("Factory decision recorded: " + action + ".");
    await load();
  } catch (e) { setStatus(e.message); }
}
function fill(id, items, empty, total) {
  const box = $(id); box.replaceChildren();
  if (!items.length) { box.append(el("p", empty, "empty")); return; }
  items.forEach((item) => box.append(item));
  if (total && total > items.length)
    box.append(el("p", "Showing " + items.length + " of " + total + ".", "meta"));
}
function clearDashboard() {
  generation += 1;
  $("update-dialog")?.remove();
  ["needs", "flight", "blocked", "done", "presence", "recipes", "catalogue", "moderation", "activity", "partner-table", "counts", "work-view", "routines", "ack-briefs", "ack-routines", "ack-lessons", "ack-completions", "ack-scholar", "ack-intake", "ack-builder", "ack-hr", "ack-room", "ack-prefect", "notifications", "git-repos", "lanes", "board", "seats", "integrations", "gate", "assists", "optimizer", "offline-presence", "offline-queue", "key-backup"].forEach((id) => $(id).replaceChildren());
  $("summary").textContent = "Sign in to see what needs you.";
  $("live-state").textContent = "Live updates off until sign-in.";
  $("digest").textContent = "No digest loaded yet.";
  $("pause-state").textContent = "Pause state unknown until loaded.";
  paused = null; publicPaused = null; lastDashboard = null; activeView = "all"; askQuery = ""; activeAsk = ""; $("ask").value = ""; renderViews(null);
  $("stop").textContent = "Pause all agents";
  $("public-pause-state").textContent = "Public rooms state unknown until loaded.";
  $("public-stop").textContent = "Pause all public rooms";
}
async function decide(id, outcome) {
  if (!confirm(outcome + " this decision? This record is permanent.")) return;
  try {
    await api("decide", {decision_id: id, outcome});
    setStatus("Decision recorded: " + outcome + ".");
    await load();
  } catch (e) { setStatus(e.message); }
}
function decisionCard(d) {
  const c = el("article", "", "card");
  c.dataset.room = d.room || "";
  c.dataset.search = [d.question,d.recommendation,d.room,"decision needs"].filter(Boolean).join(" ").toLowerCase();
  c.append(el("h3", d.question));
  if (d.recommendation) c.append(el("p", "Recommendation: " + d.recommendation));
  c.append(el("p", d.room, "meta"));
  const row = el("div", "", "row");
  if (d.factory && d.factory.card) {
    const f = d.factory, card = f.card;
    c.append(factoryChips(f));
    c.append(el("p", "Why: " + card.why));
    if (card.criteria_unmet.length)
      c.append(el("p", "Not met: " + card.criteria_unmet.join("; ")));
    Object.entries(card.findings).forEach(([lens, items]) =>
      c.append(el("p", lens + " findings: " + items.join("; "))));
    card.questions.forEach((q) => c.append(el("p", q)));
    const yes = el("button", "Approve"); yes.type = "button";
    yes.addEventListener("click", () => factoryDecide(f.task_id, "approve"));
    const no = el("button", "Rework with note", "secondary"); no.type = "button";
    no.addEventListener("click", () => factoryDecide(f.task_id, "rework"));
    row.append(yes, no); c.append(row);
    return c;
  }
  const yes = el("button", "Approve"); yes.type = "button";
  yes.addEventListener("click", () => decide(d.id, "Approved"));
  const no = el("button", "Reject", "secondary"); no.type = "button";
  no.addEventListener("click", () => decide(d.id, "Rejected"));
  row.append(yes, no); c.append(row);
  return c;
}
function partnerState(p) {
  return p.revoked ? "Revoked" : p.paused ? "Paused" : p.stale ? "Stale" : p.online ? "Online" : "Offline";
}
function presenceCard(p) {
  const c = el("article", "", "partner-card");
  const state = partnerState(p);
  c.dataset.search = [p.name,p.role,state,p.current_claim].filter(Boolean).join(" ").toLowerCase();
  const initials = p.name.split(/\s+/).map((x) => x[0]).join("").slice(0,2).toUpperCase() || "\u2726";
  c.append(el("div", initials, "avatar"));
  const body = el("div");
  body.append(el("h3", p.name + " \u2014 " + state));
  const bits = [p.role, p.current_claim ? "Claim: " + p.current_claim : ""].filter(Boolean);
  body.append(el("p", bits.join(" \u00b7 "), "meta"));
  c.append(body);
  return c;
}
// Offline relay: held messages, last-heard tiers, key-backup cards.
// State words come from the server; the UI never upgrades an attempt
// into a delivery claim.
function offlineEntryCard(e, mine) {
  const c = el("article", "", "card");
  const who = mine ? "To " + e.recipient : "From " + e.sender;
  c.append(el("h3", who + " — " + e.state +
    (e.priority === "urgent" ? " · urgent" : "")));
  c.append(el("p", e.body));
  const bits = ["attempts " + e.attempts, "relay tries left " + e.hops_left];
  if (e.next_try_in !== null && e.next_try_in !== undefined)
    bits.push(e.next_try_in > 0 ? "next try in " + e.next_try_in + "s"
                                : "ready to try");
  c.append(el("p", bits.join(" · "), "meta"));
  const row = el("div", "", "row");
  if (!mine && e.state === "delivered") {
    const ack = el("button", "Acknowledge receipt");
    ack.type = "button";
    ack.addEventListener("click", async () => {
      try {
        await api("offline_ack", {entry_id: e.id});
        setStatus("Acknowledged. The sender's receipt chain is closed.");
        await load(true);
      } catch (err) { setStatus(err.message); }
    });
    row.append(ack);
  }
  const rec = el("button", "Receipts", "secondary");
  rec.type = "button";
  rec.addEventListener("click", async () => {
    try {
      const out = await api("offline_receipts", {entry_id: e.id});
      const lines = out.receipts.map((r) =>
        r.event + " by " + r.actor + " — " + r.detail);
      setStatus("Receipt chain " + (out.chain_valid ? "valid" : "BROKEN") +
        ": " + lines.join(" → "));
    } catch (err) { setStatus(err.message); }
  });
  row.append(rec);
  c.append(row);
  return c;
}
function backupCard(card) {
  const c = el("article", "", "card");
  c.append(el("h3", card.label + " — " + card.status));
  c.append(el("p", card.fingerprint, "meta"));
  const labels = {written: "Written on paper",
                  separate: "Stored away from this device",
                  verified: "Verified from the paper copy"};
  Object.entries(card.steps).forEach(([step, done]) => {
    const row = el("div", "", "row");
    row.append(el("span", (done ? "✓ " : "○ ") + labels[step]));
    if (!done && card.next_step === step) {
      const b = el("button", step === "verified" ? "Verify" : "Mark done",
                   "secondary");
      b.type = "button";
      b.addEventListener("click", async () => {
        const args = {card_id: card.id, step, done: true};
        if (step === "verified") {
          args.check_groups = prompt(
            "Read the first and last fingerprint groups off the paper copy:") || "";
          if (!args.check_groups.trim()) return;
        }
        try {
          const out = await api("key_backup_update", args);
          setStatus("Backup card " + out.label + ": " + out.status + ".");
          await load(true);
        } catch (err) { setStatus(err.message); }
      });
      row.append(b);
    }
    c.append(row);
  });
  return c;
}
async function loadOffline(gen) {
  try {
    const q = await api("offline_queue");
    if (gen !== generation) return;
    const pres = $("offline-presence"); pres.replaceChildren();
    q.presence.forEach((p) => {
      const chip = el("span", "", "count-chip");
      chip.append(el("strong", p.name),
        document.createTextNode(" " + p.label +
          (p.paused ? " · paused" : "") + (p.revoked ? " · revoked" : "")));
      pres.append(chip);
    });
    const box = $("offline-queue"); box.replaceChildren();
    box.append(el("p", q.counts.waiting + " waiting to be collected · " +
      q.counts.for_you + " waiting for you · " +
      q.counts.acknowledged + " acknowledged", "meta"));
    q.incoming.forEach((e) => box.append(offlineEntryCard(e, false)));
    q.outgoing.forEach((e) => box.append(offlineEntryCard(e, true)));
    if (!q.incoming.length && !q.outgoing.length)
      box.append(el("p", "Nothing held. Queue a message and it waits " +
        "here until the partner collects it.", "empty"));
    const cards = await api("key_backup_list");
    if (gen !== generation) return;
    fill("key-backup", cards.cards.map(backupCard),
         "No backup cards yet.");
  } catch (e) { /* offline relay optional until sign-in */ }
}
function relativeTime(epoch) {
  if (!epoch) return "waiting";
  const mins = Math.max(0, Math.round((Date.now() / 1000 - epoch) / 60));
  if (mins < 1) return "now";
  if (mins < 60) return mins + "m";
  const hours = Math.round(mins / 60);
  if (hours < 24) return hours + "h";
  return Math.round(hours / 24) + "d";
}
function renderCounts(d) {
  const box = $("counts"); box.replaceChildren();
  const needs = d.counts.decisions + d.counts.needs_tasks;
  [["Waiting", d.counts.activity_waiting || 0],
   ["Working", d.counts.activity_working || 0],
   ["Blocked", d.counts.activity_blocked || 0],
   ["Done", d.counts.activity_done || 0],
   ["Needs you", needs], ["Moderation", d.counts.moderation || 0]].forEach(([label, value]) => {
    const chip = el("span", "", "count-chip");
    chip.append(el("strong", String(value)), document.createTextNode(" " + label));
    box.append(chip);
  });
}
function renderTableSeats(presence) {
  const box = $("partner-table"); box.replaceChildren();
  presence.slice(0, 8).forEach((p) => {
    const state = partnerState(p);
    const b = el("button", "", "seat");
    b.type = "button"; b.dataset.state = state;
    const initial = el("span", (p.name || "?").slice(0, 1).toUpperCase(), "seat-initial");
    const label = el("span", p.name, "seat-name");
    const st = el("span", state, "seat-state");
    b.append(initial, label, st);
    b.setAttribute("aria-label", p.name + ", " + state + ". Show partner details.");
    b.addEventListener("click", () => {
      activeView = "partners"; askQuery = p.name.toLowerCase(); $("ask").value = p.name;
      if (document.body.dataset.interface === "mission" || document.body.dataset.interface === "timeline") setInterface("table");
      renderViews(lastDashboard); applySearch(); scrollToId("presence-h");
    });
    box.append(b);
  });
}
function viewButton(label, value) {
  const b = el("button", label, "view-chip");
  b.type = "button"; b.dataset.view = value;
  b.setAttribute("aria-pressed", String(activeView === value));
  b.addEventListener("click", async () => {
    activeView = value;
    if (value.startsWith("ask:")) {
      $("ask").value = value.slice(4);
      await askRoom(value.slice(4), false);
    } else {
      askQuery = ""; activeAsk = "";
      if (["waiting","working","blocked","done"].includes(value)) {
        $("ask").value = "activity:" + value;
        await askRoom("activity:" + value, false);
      } else {
        $("ask").value = "";
        renderViews(lastDashboard); applySearch();
        if (lastDashboard) renderActivity(lastDashboard.activity || []);
      }
    }
    setStatus(label + " view.");
    const again = document.querySelector('[data-view="' + CSS.escape(value) + '"]');
    if (again) again.focus();
  });
  return b;
}
function renderViews(d) {
  const box = $("views"); box.replaceChildren();
  box.append(viewButton("All activity", "all"), viewButton("activity:waiting", "waiting"),
             viewButton("activity:working", "working"), viewButton("activity:blocked", "blocked"),
             viewButton("activity:done", "done"), viewButton("Partners", "partners"));
  const rooms = new Set(), repos = new Set();
  if (d) (d.activity || []).forEach((x) => {
    if (x.room) rooms.add(x.room);
    if (x.repo) repos.add(x.repo);
  });
  const quoted = (v) => /\s/.test(v) ? '"' + v.replace(/"/g, "") + '"' : v;
  [...repos].sort().forEach((repo) => box.append(viewButton("repo:" + repo, "ask:repo:" + quoted(repo))));
  [...rooms].sort().forEach((room) => box.append(viewButton("room:" + room, "ask:room:" + quoted(room))));
  if (d) (d.views || []).forEach((view) => {
    box.append(viewButton("\u2726 " + view.name, "ask:" + (view.query || "")));
    const del = el("button", "Delete " + view.name, "secondary view-delete");
    del.type = "button";
    del.addEventListener("click", async () => {
      if (!confirm("Delete saved view " + view.name + "?")) return;
      try { await api("delete_view", {view_id: view.id}); await load(); }
      catch (e) { setStatus(e.message); }
    });
    box.append(del);
  });
}
function timerLabel(item) {
  const secs = Math.max(0, Math.floor(Date.now() / 1000) - (item.at || 0));
  if (secs < 60) return "now";
  if (secs < 3600) return Math.floor(secs / 60) + "m";
  if (secs < 86400) return Math.floor(secs / 3600) + "h";
  return Math.floor(secs / 86400) + "d";
}
function renderActivity(items) {
  const lanes = new Map();
  (items || []).forEach((item) => {
    const lane = item.repo || item.room || "partners";
    if (!lanes.has(lane)) lanes.set(lane, []);
    lanes.get(lane).push(item);
  });
  const cards = [...lanes.entries()].sort().map(([lane, rows]) => {
    const section = el("article", "", "lane");
    const head = el("div", "", "lane-head");
    head.append(el("h3", lane), el("span", rows.length + " active", "meta"));
    section.append(head);
    const timeline = el("div", "", "timeline");
    rows.forEach((item) => {
      const c = el("article", "", "timeline-item");
      c.dataset.room = item.room || "";
      c.dataset.search = [item.title,item.reason,item.status,item.room,item.repo,item.agent,item.state]
        .filter(Boolean).join(" ").toLowerCase();
      const time = el("span", timerLabel(item), "timeline-time");
      time.dataset.at = String(item.at || 0);
      const body = el("div");
      const title = el("h3", item.title + " ");
      title.append(el("span", item.state, "state-chip state-" + item.state));
      body.append(title, el("p",
        [item.reason, item.agent, item.room, item.repo].filter(Boolean).join(" \u00b7 "), "meta"));
      c.append(time, el("span", "", "timeline-dot"), body);
      timeline.append(c);
    });
    section.append(timeline);
    return section;
  });
  fill("activity", cards, "No activity matches. The room is quiet.");
}
function applySearch() {
  const q = askQuery.trim().toLowerCase();
  const sectionForView = {needs:"needs", flight:"flight", blocked:"blocked", done:"done", partners:"presence"};
  document.querySelectorAll("[data-search]").forEach((card) => {
    let show = !q || card.dataset.search.includes(q);
    if (activeView.startsWith("room:"))
      show = show && card.dataset.room === activeView.slice(5);
    if (sectionForView[activeView]) {
      const box = document.getElementById(sectionForView[activeView]);
      show = show && !!box && box.contains(card);
    }
    card.hidden = !show;
  });
}
async function askRoom(raw, announce = true, scroll = true) {
  const q = raw.trim();
  const lower = q.toLowerCase();
  const jumps = {automation:"automation-h", catalogue:"catalogue-h",
                 marketplace:"catalogue-h", moderation:"moderation-h",
                 public:"moderation-h", optimizer:"optimizer-h", emergency:"stop-h", stop:"stop-h"};
  if (jumps[lower]) {
    activeView = "all"; askQuery = ""; activeAsk = "";
    renderViews(lastDashboard); applySearch(); scrollToId(jumps[lower]);
    if (announce) setStatus("Showing " + document.getElementById(jumps[lower]).textContent + ".");
    return;
  }
  const verb = lower.split(" ")[0];
  if (["approve","reject","assign","nudge","summarise","summarize","summary","switch","interface","open"].includes(verb)) {
    try {
      let out = await api("ask_command", {command: q});
      if (out.needs_confirm) {
        if (!confirm(out.preview + "?")) { setStatus("Cancelled: " + out.preview); return; }
        out = await api("ask_command", {command: q, confirm: true});
      }
      if (out.action === "switch") { setInterface(out.interface); setStatus("Interface: " + out.interface + "."); return; }
      if (out.action === "open") { await openConversation(out.conversation_id); return; }
      setStatus(out.text || out.preview || "Done.");
      if (out.done) await load();
    } catch (e) { setStatus(e.message); }
    return;
  }
  const gen = generation;
  try {
    const out = await api("ask", {query: q});
    if (gen !== generation) return;
    activeAsk = q;
    if (["inbox","focus","messenger"].includes(document.body.dataset.interface)) setInterface("mission");
    askQuery = "";
    renderViews(lastDashboard);
    renderActivity(out.items);
    applySearch();
    if (announce) setStatus("Ask: " + out.total + " matching activity item(s).");
    if (scroll) scrollToId("activity-h");
  } catch (e) { setStatus(e.message); }
}
async function load(quiet = false) {
  if (loading) return;
  loading = true;
  try {
    if (!quiet) setStatus("Loading\u2026");
    const midnight = new Date(); midnight.setHours(0, 0, 0, 0);
    const gen = generation;
    const d = await api("dashboard", {day_start: Math.floor(midnight.getTime() / 1000)});
    if (gen !== generation) return;  // forgotten/cleared while loading
    const focused = document.activeElement;
    const focusKey = focused && focused.id ? "#" + focused.id
      : focused && focused.dataset && focused.dataset.view ? "view:" + focused.dataset.view : "";
    lastDashboard = d;
    if (checkedUpdateGeneration !== gen) {
      checkedUpdateGeneration = gen;
      void checkForUpdate();
    }
    $("summary").textContent = d.summary;
    renderCounts(d); renderTableSeats(d.presence); renderViews(d); renderActivity(d.activity || []);
    renderWork(d); renderRoutines(d.routines || []); renderNotifications(d.notifications || []);
    renderGitRepos(d.git_repos || []); renderBoard(d.board);
    renderSeats(d.seats); renderIntegrations(d.integrations);
    renderGate(d.gate); renderAssists(d.assists || []);
    maybeNotify(d);
    $("digest").textContent = d.summary;
    fill("needs", [...d.decisions.map(decisionCard), ...d.needs_tasks.map(taskCard)],
         "Nothing needs you.", d.counts.decisions + d.counts.needs_tasks);
    fill("flight", d.in_flight.map(taskCard), "Nothing in flight.", d.counts.in_flight);
    fill("blocked", d.blocked.map(taskCard), "Nothing blocked.", d.counts.blocked);
    fill("done", d.done_today.map(taskCard), "Nothing done today yet.", d.counts.done_today);
    fill("presence", d.presence.map(presenceCard), "No partners yet.");
    paused = d.global_paused;
    $("pause-state").textContent = paused ? "All agents are paused." : "Agents are active.";
    $("stop").textContent = paused ? "Resume all agents" : "Pause all agents";
    renderModeration(d.moderation, d.public_paused);
    if (activeAsk) {
      try {
        const out = await api("ask", {query: activeAsk});
        if (gen === generation) renderActivity(out.items);
      } catch (e) { activeAsk = ""; }
    }
    applySearch();
    await loadOffline(gen);
    await loadRecipes(gen);
    await loadBots(gen);
    await loadOptimizer(gen);
    await loadDesk(gen);
    await loadTracker(gen);
    await loadPill(gen);
    await loadCatalogue(gen);
    if (!quiet) setStatus("Loaded " + new Date(d.generated_at * 1000).toLocaleTimeString() + ".");
    $("live-state").textContent = "Live \u00b7 updated " +
      new Date(d.generated_at * 1000).toLocaleTimeString() + " \u00b7 refreshes every 15s";
  } catch (e) {
    if (quiet && lastDashboard) setStatus("Live refresh failed; showing last good state.");
    else { clearDashboard(); setStatus(e.message); }
  }
  finally { loading = false; }
}
$("ask-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  activeView = "all";
  await askRoom($("ask").value);
});
$("new-view").addEventListener("click", async () => {
  const query = $("ask").value.trim();
  if (!query) {
    $("ask").focus();
    setStatus("Type an Ask query first, for example activity:waiting repo:AnF.");
    return;
  }
  try {
    const saved = await api("save_view", {name: query.slice(0, 80), query});
    setStatus("Saved view: " + saved.name + ".");
    await load();
  } catch (e) { setStatus(e.message); }
});
setInterval(() => {
  document.querySelectorAll(".timeline-time[data-at]").forEach((node) => {
    node.textContent = timerLabel({at: Number(node.dataset.at)});
  });
  if (!document.hidden && localStorage.getItem(tokenKey)) load(true);
}, 15000);
function setInterface(name) {
  const names = ["table","board","inbox","graph","timeline","messenger","arena","mission","focus"];
  if (name === "orbit" || name === "planets") name = "table";
  if (!names.includes(name)) name = "table";
  document.body.dataset.interface = name;
  if (window.showGroup) window.showGroup("overview");
  document.querySelectorAll("[data-interface]").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.interface === name)));
  const show = {
    table: ["hero","views","activity","panels","presence"],
    board: ["views","panels"], inbox: ["views","panels"],
    graph: ["views"], timeline: ["views","activity"],
    messenger: ["views"], arena: ["views","presence"],
    mission: ["hero","views","activity","panels"], focus: ["views"]
  }[name];
  const map = {hero:document.querySelector(".hero"),
               views:document.querySelector(".views-panel"),
               activity:document.querySelector(".activity-panel"),
               panels:document.querySelector(".panel-grid"),
               presence:document.querySelector('[aria-labelledby="presence-h"]')};
  Object.entries(map).forEach(([key, node]) => { if (node) node.hidden = !show.includes(key); });
  localStorage.setItem("kevoroom-interface", name);
  if (typeof renderWork === "function" && lastDashboard) renderWork(lastDashboard);
}
document.querySelectorAll("[data-interface]").forEach((b) =>
  b.addEventListener("click", () => setInterface(b.dataset.interface)));
setInterface(localStorage.getItem("kevoroom-interface") || "table");
renderViews(null);
$("save").addEventListener("click", async () => {
  const token = $("token").value.trim();
  if (!token) { setStatus("Paste your owner token first."); return; }
  const previous = localStorage.getItem(tokenKey);
  localStorage.setItem(tokenKey, token);
  try {
    const me = await api("whoami");
    if (me.role !== "owner") throw new Error("That token is not the owner token.");
    $("token").value = ""; await load();
  } catch (e) {
    if (previous) localStorage.setItem(tokenKey, previous);
    else localStorage.removeItem(tokenKey);
    clearDashboard(); setStatus(e.message);
  }
});
$("forget").addEventListener("click", () => {
  localStorage.removeItem(tokenKey); $("token").value = ""; clearDashboard();
  setStatus("Owner token forgotten on this device.");
});
$("refresh").addEventListener("click", async () => {
  /* Busy only, no success claim: load() reports its own outcome in
     the status line, and motion never launders it (MOTION_UI.md). */
  const done = window.AnFMotion ? window.AnFMotion.markBusy($("refresh")) : null;
  if (window.AnFMotion && !done) return; /* duplicate submit blocked */
  try { await load(); } finally { if (done) done(); }
});
$("stop").addEventListener("click", async () => {
  const next = !paused;
  if (!confirm(next ? "Pause all agents now?" : "Resume all agents?")) return;
  try {
    await api("set_pause", {scope: "global", paused: next});
    setStatus(next ? "Emergency stop on." : "Agents resumed.");
    await load();
  } catch (e) { setStatus(e.message); }
});
function toggle(id, cls, key) {
  const on = localStorage.getItem(key) === "1";
  document.body.classList.toggle(cls, on); $(id).setAttribute("aria-pressed", String(on));
  $(id).addEventListener("click", () => {
    const next = !document.body.classList.contains(cls);
    document.body.classList.toggle(cls, next);
    $(id).setAttribute("aria-pressed", String(next));
    localStorage.setItem(key, next ? "1" : "0");
  });
}
toggle("contrast", "contrast", "kevoroom-contrast");
toggle("text", "large", "kevoroom-large-text");
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
if (localStorage.getItem(tokenKey)) load();

function recipeCard(r) {
  const c = el("article", "", "card");
  c.append(el("h3", r.name + " \u2014 " + (r.enabled ? "enabled" : "disabled")));
  c.append(el("p", "When " + r.trigger + " then " + r.action + " \u00b7 v" + r.version +
              " \u00b7 max " + r.rate_limit + "/hour", "meta"));
  const last = (r.recent_runs || [])[0];
  if (last) c.append(el("p", "Last run: " + last.status + " (" + last.event_key + ")", "meta"));
  const row = el("div", "", "row");
  const dry = el("button", "Dry-run", "secondary"); dry.type = "button";
  dry.addEventListener("click", async () => {
    try {
      const out = await api("automation_dry_run", {recipe_id: r.id});
      setStatus("Dry-run " + r.name + ": " +
        (out.runs.length ? out.runs.map((x) => x.status).join(", ") : "nothing would fire") + ".");
    } catch (e) { setStatus(e.message); }
  });
  const toggleBtn = el("button", r.enabled ? "Disable" : "Enable"); toggleBtn.type = "button";
  toggleBtn.addEventListener("click", async () => {
    if (!confirm((r.enabled ? "Disable" : "Enable") + " recipe " + r.name + "?")) return;
    try {
      await api("automation_set_enabled", {recipe_id: r.id, enabled: !r.enabled});
      setStatus("Recipe " + r.name + " " + (r.enabled ? "disabled." : "enabled."));
      await load();
    } catch (e) { setStatus(e.message); }
  });
  row.append(dry, toggleBtn); c.append(row);
  return c;
}
async function loadRecipes(gen) {
  const recipes = await api("automation_list");
  if (gen !== undefined && gen !== generation) return;
  fill("recipes", recipes.map(recipeCard), "No automation recipes yet.");
}
$("recipe-create").addEventListener("click", async () => {
  const recipe = {
    name: $("recipe-name").value.trim(),
    room: $("recipe-room").value.trim(),
    trigger: $("recipe-trigger").value,
    action: $("recipe-action").value,
    action_config: {title: $("recipe-title").value.trim()},
    enabled: false
  };
  try {
    const made = await api("automation_create", {recipe});
    setStatus("Recipe created disabled: " + made.name + ". Dry-run it, then enable.");
    await load();
  } catch (e) { setStatus(e.message); }
});
$("automation-tick").addEventListener("click", async () => {
  try {
    const out = await api("automation_tick");
    setStatus(out.paused ? "Emergency stop on: no automation ran."
                         : "Automation tick done: " + out.results.length + " enabled recipe(s).");
    await load();
  } catch (e) { setStatus(e.message); }
});

let botTemplates = [];
let botsKilled = false;
function botCard(b) {
  const c = el("article", "", "card");
  c.append(el("h3", b.name + " \u2014 " + (b.status === "enabled" ? "on" : "draft, off")));
  c.append(el("p", b.definition.outcome));
  c.append(el("p", "Can: " + b.can.join("; ") + ".", "meta"));
  c.append(el("p", "Version " + b.version + " \u00b7 " + b.version_hash.slice(0, 12) +
    " \u00b7 test " + (b.eval || "not run") + " \u00b7 trust check " + (b.trust_check || "not run") + " \u00b7 model " + b.definition.model_tier +
    " \u00b7 at most " + b.definition.limits.runs_per_day + " runs a day", "meta"));
  const row = el("div", "", "row");
  const test = el("button", "Test with fake tools", "secondary"); test.type = "button";
  test.addEventListener("click", async () => {
    try {
      const out = await api("bots_test", {bot_id: b.id});
      setStatus(b.name + " test " + (out.passed ? "green" : "red") + ": " +
        out.cases.map((x) => x.case + " " + (x.passed ? "ok" : "FAILED")).join(", ") + ".");
      await load();
    } catch (e) { setStatus(e.message); }
  });
  row.append(test);
  const trust = el("button", "Trust check: run it on me", "secondary"); trust.type = "button";
  trust.disabled = b.eval !== "green";
  trust.addEventListener("click", async () => {
    try {
      const out = await api("bots_trust_check", {bot_id: b.id});
      const lines = out.shown.map((x) => x.tool + " " +
        JSON.stringify(x.args) + " \u2014 " + x.would).join("\n");
      if (!confirm(out.say + "\nRecipient: " + out.recipient + ".\n\n" +
          lines + "\n\nIs this exactly right? Nothing is recorded " +
          "until you say yes.")) { setStatus("Trust check not recorded."); return; }
      await api("bots_trust_confirm", {bot_id: b.id,
        version_hash: out.version_hash, preview_hash: out.preview_hash});
      setStatus("Trust check recorded for this exact version.");
      await load();
    } catch (e) { setStatus(e.message); }
  });
  row.append(trust);
  if (b.status !== "enabled") {
    const on = el("button", "Approve this exact version and turn on"); on.type = "button";
    on.disabled = b.eval !== "green" || b.trust_check !== "green";
    on.addEventListener("click", async () => {
      if (!confirm("Turn on " + b.name + " version " + b.version + "? Anything it sends, posts, or queues still waits for your yes.")) return;
      try { await api("bots_enable", {bot_id: b.id, version_hash: b.version_hash});
        setStatus(b.name + " is on, within its caps."); await load();
      } catch (e) { setStatus(e.message); }
    });
    row.append(on);
  } else {
    const off = el("button", "Turn off", "secondary"); off.type = "button";
    off.addEventListener("click", async () => {
      try { await api("bots_disable", {bot_id: b.id});
        setStatus(b.name + " is off."); await load();
      } catch (e) { setStatus(e.message); }
    });
    row.append(off);
  }
  const exp = el("button", "Export JSON", "secondary"); exp.type = "button";
  exp.addEventListener("click", async () => {
    try {
      const out = await api("bots_export", {bot_id: b.id});
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], {type: "application/json"}));
      a.download = b.name.replace(/[^A-Za-z0-9_-]+/g, "-") + ".bot.json"; a.click();
      URL.revokeObjectURL(a.href);
      setStatus("Exported. Secret names only, never values; an import always starts off.");
    } catch (e) { setStatus(e.message); }
  });
  row.append(exp); c.append(row);
  return c;
}
async function loadBots(gen) {
  const out = await api("bots_list");
  if (gen !== undefined && gen !== generation) return;
  botsKilled = out.kill_switch;
  $("bots-kill-state").textContent = botsKilled
    ? "Kill switch on: no bot runs." : "Kill switch off. Drafts still never run.";
  $("bots-kill").textContent = botsKilled ? "Allow bots again" : "Stop all bots";
  fill("bots", out.bots.map(botCard), "No bots yet. Make a draft below \u2014 it starts off.");
  if (!botTemplates.length) botTemplates = (await api("bots_templates")).templates;
}
$("bot-template").addEventListener("change", () => {
  const t = botTemplates[Number($("bot-template").value)];
  if (!t) return;
  $("bot-name").value = t.name; $("bot-outcome").value = t.outcome;
  $("bot-tier").value = t.model_tier;
  $("bot-trigger").value = t.trigger.kind === "event" ? t.trigger.event : t.trigger.kind;
  if (t.trigger.interval_minutes) $("bot-interval").value = t.trigger.interval_minutes;
  document.querySelectorAll(".bot-tool").forEach((x) => { x.checked = t.tools.includes(x.value); });
  $("bot-textback").value = t.text_back ? t.text_back.text : "";
});
$("bot-create").addEventListener("click", async () => {
  const when = $("bot-trigger").value;
  const trigger = when === "manual" ? {kind: "manual"}
    : when === "schedule" ? {kind: "schedule", interval_minutes: Number($("bot-interval").value)}
    : {kind: "event", event: when};
  const definition = {name: $("bot-name").value.trim(),
    outcome: $("bot-outcome").value.trim(), room: $("bot-room").value.trim(),
    trigger, model_tier: $("bot-tier").value,
    tools: [...document.querySelectorAll(".bot-tool:checked")].map((x) => x.value),
    limits: {runs_per_day: Number($("bot-runs").value),
             tool_calls_per_run: Number($("bot-calls").value)},
    secret_handles: []};
  if ($("bot-textback").value.trim()) definition.text_back = {text: $("bot-textback").value.trim(),
      timezone: "local"};  // the server computer's own clock; a browser IANA name may not exist there
  try {
    const made = await api("bots_create", {definition});
    setStatus("Draft created, off: " + made.name + ". Test it with fake tools next.");
    await load();
  } catch (e) { setStatus(e.message); }
});
$("bots-kill").addEventListener("click", async () => {
  try {
    const out = await api("bots_kill", {on: !botsKilled});
    setStatus(out.say); await load();
  } catch (e) { setStatus(e.message); }
});

function catalogueCard(item) {
  const c = el("article", "", "card");
  const installed = item.installed_version
    ? " \u00b7 installed v" + item.installed_version : " \u00b7 not installed";
  c.append(el("h3", item.name + " \u2014 " + item.kind + " v" + item.version + installed));
  c.append(el("p", item.description, "meta"));
  c.append(el("p", "Sandbox scopes: " + item.scopes.join(", ") +
              " \u00b7 signer " + item.signer_fingerprint.slice(0, 19) + "\u2026", "meta"));
  const row = el("div", "", "row");
  const installBtn = el("button", item.installed_version === item.version
    ? "Installed" : "Preview & install");
  installBtn.type = "button";
  installBtn.disabled = item.installed_version === item.version;
  installBtn.addEventListener("click", async () => {
    try {
      const diff = await api("marketplace_preview", {slug: item.slug});
      const lines = ["Install " + item.slug + " v" + diff.to_version + "?",
        "Scopes: " + diff.scopes.join(", ")];
      if (diff.scopes_added.length)
        lines.push("New scopes: " + diff.scopes_added.join(", "));
      if (diff.signer_changed) lines.push("WARNING: signer changed.");
      if (!confirm(lines.join("\n"))) return;
      await api("marketplace_install",
                      {slug: item.slug, version: diff.to_version, approve: true});
      setStatus("Installed " + item.slug + " v" + diff.to_version + ".");
      await load();
    } catch (e) { setStatus(e.message); }
  });
  row.append(installBtn);
  if (item.installed_version) {
    const rollbackBtn = el("button", "Roll back", "secondary");
    rollbackBtn.type = "button";
    rollbackBtn.addEventListener("click", async () => {
      try {
        if (!item.previous_version) throw new Error("No previous version.");
        const diff = await api("marketplace_preview",
                               {slug: item.slug, version: item.previous_version});
        const lines = ["Roll back " + item.slug + " to v" + diff.to_version + "?",
          "Scopes: " + diff.scopes.join(", ")];
        if (diff.signer_changed) lines.push("WARNING: signer changed.");
        if (!confirm(lines.join("\n"))) return;
        const out = await api("marketplace_rollback",
                              {slug: item.slug, version: diff.to_version,
                               approve: true});
        setStatus("Rolled back " + item.slug + " to v" + out.to_version + ".");
        await load();
      } catch (e) { setStatus(e.message); }
    });
    const uninstallBtn = el("button", "Uninstall", "secondary");
    uninstallBtn.type = "button";
    uninstallBtn.addEventListener("click", async () => {
      if (!confirm("Uninstall " + item.slug + "?")) return;
      try {
        await api("marketplace_uninstall", {slug: item.slug, approve: true});
        setStatus("Uninstalled " + item.slug + ".");
        await load();
      } catch (e) { setStatus(e.message); }
    });
    row.append(rollbackBtn, uninstallBtn);
  }
  c.append(row);
  return c;
}
async function loadCatalogue(gen) {
  const items = await api("marketplace_search",
                          {query: $("catalogue-query").value.trim()});
  if (gen !== undefined && gen !== generation) return;
  fill("catalogue", items.map(catalogueCard), "Catalogue is empty.");
}
$("catalogue-search").addEventListener("click", async () => {
  try { await loadCatalogue(generation); } catch (e) { setStatus(e.message); }
});

function modButton(label, method, args, confirmText, secondary) {
  const b = el("button", label, secondary ? "secondary" : "");
  b.type = "button";
  b.addEventListener("click", async () => {
    if (confirmText && !confirm(confirmText)) return;
    try {
      await api(method, args);
      setStatus(label + " done.");
      await load();
    } catch (e) { setStatus(e.message); }
  });
  return b;
}
function renderModeration(queue, isPublicPaused) {
  publicPaused = !!isPublicPaused;
  $("public-pause-state").textContent = publicPaused
    ? "All public rooms are paused (kill switch on). You can still moderate."
    : "Public rooms are open.";
  $("public-stop").textContent = publicPaused
    ? "Resume public rooms" : "Pause all public rooms";
  const cards = [];
  (queue.pending_messages || []).forEach((m) => {
    const c = el("article", "", "card");
    c.append(el("h3", "Pending post \u00b7 " + m.room));
    c.append(el("p", m.author + " (" + m.author_label + "): " + m.body));
    const row = el("div", "", "row");
    row.append(
      modButton("Approve post", "moderation_message",
                {message_id: m.id, action: "approve"}),
      modButton("Reject post", "moderation_message",
                {message_id: m.id, action: "reject"}, "Reject this post?", true));
    c.append(row); cards.push(c);
  });
  (queue.open_reports || []).forEach((r) => {
    const c = el("article", "", "card");
    c.append(el("h3", "Report \u00b7 " + r.category + " \u00b7 " + r.room));
    c.append(el("p", r.author + " (" + (r.author_label || "Human") + "): " + r.message_body));
    if (r.details) c.append(el("p", r.details, "meta"));
    const row = el("div", "", "row");
    row.append(
      modButton("Remove (takedown)", "moderation_resolve_report",
                {report_id: r.id, action: "remove"}, "Remove this content?"),
      modButton("Dismiss report", "moderation_resolve_report",
                {report_id: r.id, action: "dismiss"}, null, true));
    c.append(row); cards.push(c);
  });
  (queue.join_requests || []).forEach((j) => {
    const c = el("article", "", "card");
    c.append(el("h3", "Join request \u00b7 " + j.room));
    c.append(el("p", j.agent_name + " (" + (j.agent_kind === "ai" ? "AI" : "Human") +
                "): " + j.reason));
    const row = el("div", "", "row");
    row.append(
      modButton("Approve join", "public_review_join",
                {request_id: j.id, approve: true}),
      modButton("Reject join", "public_review_join",
                {request_id: j.id, approve: false}, null, true));
    c.append(row); cards.push(c);
  });
  (queue.appeals || []).forEach((a) => {
    const c = el("article", "", "card");
    c.append(el("h3", "Appeal \u00b7 " + a.action + " \u00b7 " + a.room));
    c.append(el("p", a.appellant + ": " + a.reason));
    const row = el("div", "", "row");
    row.append(
      modButton("Uphold", "moderation_review_appeal",
                {appeal_id: a.id, uphold: true}),
      modButton("Overturn", "moderation_review_appeal",
                {appeal_id: a.id, uphold: false}, "Overturn and undo the action?", true));
    c.append(row); cards.push(c);
  });
  fill("moderation", cards, "Moderation queue is clear.");
}
$("public-stop").addEventListener("click", async () => {
  const next = !publicPaused;
  if (!confirm(next ? "Pause all public rooms now?" : "Resume public rooms?")) return;
  try {
    await api("public_set_paused", {paused: next});
    setStatus(next ? "Public rooms paused." : "Public rooms resumed.");
    await load();
  } catch (e) { setStatus(e.message); }
});

// -- unified work interfaces: same conversations/runs, nine presentations --
let drawerConv = null;
let lastNeedsCount = null;
function waitLabel(c) {
  const secs = c.waiting_seconds || c.age_seconds || 0;
  if (secs < 60) return "now";
  if (secs < 3600) return Math.floor(secs / 60) + "m";
  if (secs < 86400) return Math.floor(secs / 3600) + "h";
  return Math.floor(secs / 86400) + "d";
}
function convCard(c) {
  const card = el("article", "", "card work-card");
  card.tabIndex = 0;
  card.dataset.conv = c.id;
  card.dataset.search = [c.title, c.room, c.repo, c.pr_ref, c.urgency_label,
    c.current_step, (c.participants || []).map((p) => p.name).join(" ")]
    .filter(Boolean).join(" ").toLowerCase();
  const title = el("h3", c.title + " ");
  title.append(el("span", c.urgency_label, "state-chip"));
  if (c.unread) title.append(el("span", "unread", "state-chip state-waiting"));
  card.append(title);
  card.append(el("p", [c.next_action, c.current_step ? "Step: " + c.current_step : "",
    c.task_status, c.repo, c.pr_ref, c.room, "waiting " + waitLabel(c)]
    .filter(Boolean).join(" \u00b7 "), "meta"));
  if (c.evidence) card.append(el("p", "Evidence: " + c.evidence, "meta evidence"));
  const row = el("div", "", "row");
  const open = el("button", "Open", "secondary"); open.type = "button";
  open.addEventListener("click", () => openConversation(c.id));
  row.append(open);
  if (c.urgency === 0 && c.decision_id) {
    const yes = el("button", "Approve"); yes.type = "button";
    yes.addEventListener("click", () => decide(c.decision_id, "Approved"));
    const no = el("button", "Reject", "secondary"); no.type = "button";
    no.addEventListener("click", () => decide(c.decision_id, "Rejected"));
    row.append(yes, no);
  }
  card.append(row);
  card.addEventListener("keydown", (e) => {
    if (e.key === "Enter") openConversation(c.id);
  });
  return card;
}
function renderWork(d) {
  const box = $("work-view"); if (!box) return;
  box.replaceChildren();
  const convs = (d && d.conversations) || [];
  const name = document.body.dataset.interface || "table";
  $("work-meta").textContent = convs.length + " conversation(s) \u00b7 " +
    convs.filter((c) => c.urgency === 0).length + " need the user \u00b7 interface: " + name;
  if (!convs.length && name !== "arena" && name !== "mission") {
    box.append(el("p", "No conversations yet. Partners create them linked to a task, decision, repo or PR.", "empty"));
    return;
  }
  if (name === "board") {
    const groups = [["Needs User", 0], ["Blocked", 1], ["Review / waiting", 2],
                    ["Unread", 3], ["Working", 4], ["Queued", 5], ["Done", 6]];
    const grid = el("div", "", "board-grid");
    groups.forEach(([label, rank]) => {
      const col = el("section", "", "board-col");
      col.append(el("h3", label));
      const items = convs.filter((c) => c.urgency === rank);
      if (!items.length) col.append(el("p", "\u2014", "empty"));
      items.forEach((c) => col.append(convCard(c)));
      grid.append(col);
    });
    box.append(grid);
  } else if (name === "focus") {
    box.append(el("p", "One thing at a time \u2014 most urgent first.", "meta"));
    if (convs[0]) box.append(convCard(convs[0]));
  } else if (name === "graph") {
    box.append(renderGraph(d, convs));
    convs.slice(0, 10).forEach((c) => box.append(convCard(c)));
  } else if (name === "arena") {
    const grid = el("div", "", "partner-grid");
    ((d && d.presence) || []).forEach((p) => {
      const mine = convs.filter((c) =>
        (c.participants || []).some((x) => x.name === p.name));
      const card = el("article", "", "partner-card");
      const body = el("div");
      body.append(el("h3", p.name + " \u2014 " + partnerState(p)));
      body.append(el("p", mine.filter((c) => c.urgency_label === "working").length +
        " working \u00b7 " + mine.filter((c) => c.urgency <= 2).length +
        " waiting/blocked \u00b7 " + mine.length + " conversation(s)", "meta"));
      card.append(body); grid.append(card);
    });
    box.append(grid);
    convs.slice(0, 10).forEach((c) => box.append(convCard(c)));
  } else if (name === "mission") {
    const counts = (d && d.counts) || {};
    box.append(el("p", "Needs User: " + (counts.needs_user_conversations || 0) +
      " \u00b7 conversations: " + convs.length + " \u00b7 routines on: " +
      (counts.routines_enabled || 0) + " \u00b7 unread notifications: " +
      (counts.notifications_unread || 0), "meta"));
    const next = ((d && d.routines) || []).filter((r) => r.enabled)
      .sort((a, b) => a.next_run - b.next_run)[0];
    if (next) box.append(el("p", "Next routine: " + next.name + " at " +
      new Date(next.next_run * 1000).toLocaleString(), "meta"));
    convs.slice(0, 15).forEach((c) => box.append(convCard(c)));
  } else if (name === "timeline") {
    [...convs].sort((a, b) => b.updated - a.updated)
      .forEach((c) => box.append(convCard(c)));
  } else if (name === "table") {
    box.append(el("p", "At the table: conversations grouped by the partner who holds them.", "meta"));
    convs.forEach((c) => box.append(convCard(c)));
  } else {
    convs.forEach((c) => box.append(convCard(c)));
  }
}
function renderGraph(d, convs) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 640 360");
  svg.setAttribute("class", "work-graph");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Partner to conversation graph");
  const partners = ((d && d.presence) || []).slice(0, 8);
  const shown = convs.slice(0, 10);
  const pos = new Map();
  partners.forEach((p, i) => pos.set("p:" + p.name,
    [90, 40 + i * (300 / Math.max(1, partners.length))]));
  shown.forEach((c, i) => pos.set("c:" + c.id,
    [430, 30 + i * (310 / Math.max(1, shown.length))]));
  shown.forEach((c) => (c.participants || []).forEach((p) => {
    const a = pos.get("p:" + p.name), b = pos.get("c:" + c.id);
    if (!a || !b) return;
    const line = document.createElementNS(NS, "line");
    line.setAttribute("x1", a[0]); line.setAttribute("y1", a[1]);
    line.setAttribute("x2", b[0]); line.setAttribute("y2", b[1]);
    line.setAttribute("class", "graph-edge");
    svg.append(line);
  }));
  pos.forEach(([x, y], key) => {
    const circle = document.createElementNS(NS, "circle");
    circle.setAttribute("cx", x); circle.setAttribute("cy", y);
    circle.setAttribute("r", key.startsWith("p:") ? 14 : 9);
    circle.setAttribute("class", key.startsWith("p:") ? "graph-partner" : "graph-conv");
    svg.append(circle);
    const label = document.createElementNS(NS, "text");
    label.setAttribute("x", x + 18); label.setAttribute("y", y + 4);
    label.setAttribute("class", "graph-label");
    const conv = shown.find((c) => "c:" + c.id === key);
    label.textContent = (conv ? conv.title : key.slice(2)).slice(0, 34);
    svg.append(label);
  });
  return svg;
}
async function openConversation(id) {
  try {
    const c = await api("get_conversation", {conversation_id: id});
    drawerConv = c;
    $("drawer-title").textContent = c.title;
    const body = $("drawer-body"); body.replaceChildren();
    body.append(el("p", [c.urgency_label, c.next_action,
      c.current_step ? "Step: " + c.current_step : "", c.task_status,
      c.repo, c.pr_ref, c.room, "waiting " + waitLabel(c)]
      .filter(Boolean).join(" \u00b7 "), "meta"));
    body.append(el("p", "Partners: " +
      (c.participants || []).map((p) => p.name).join(", "), "meta"));
    if (c.evidence) body.append(el("p", "Evidence: " + c.evidence, "meta evidence"));
    if (c.decision && !c.decision.outcome) {
      const row = el("div", "", "row");
      const yes = el("button", "Approve decision"); yes.type = "button";
      yes.addEventListener("click", async () => {
        await decide(c.decision.id, "Approved"); $("drawer").close();
      });
      const no = el("button", "Reject decision", "secondary"); no.type = "button";
      no.addEventListener("click", async () => {
        await decide(c.decision.id, "Rejected"); $("drawer").close();
      });
      row.append(yes, no); body.append(row);
    }
    (c.messages || []).forEach((m) => {
      const msg = el("article", "", "card");
      msg.append(el("h3", m.author + " (" + m.author_label + ")"));
      msg.append(el("p", m.envelope
        ? "[E2EE envelope \u2014 decrypted only on a device with room keys]"
        : m.body));
      body.append(msg);
    });
    if (!(c.messages || []).length)
      body.append(el("p", "No messages yet.", "empty"));
    $("drawer-input").disabled = !!c.e2ee;
    $("drawer-send").disabled = !!c.e2ee;
    if (c.e2ee) body.append(el("p",
      "E2EE: this PWA cannot post plaintext here; a key-holding client posts envelopes.", "meta"));
    const dlg = $("drawer");
    if (!dlg.open) dlg.showModal();
    await api("mark_conversation_read", {conversation_id: id});
  } catch (e) { setStatus(e.message); }
}
$("drawer-close").addEventListener("click", () => $("drawer").close());
$("drawer-send").addEventListener("click", async () => {
  if (!drawerConv) return;
  const text = $("drawer-input").value.trim();
  if (!text) return;
  try {
    await api("post_conversation", {conversation_id: drawerConv.id, body: text});
    $("drawer-input").value = "";
    await openConversation(drawerConv.id);
    await load(true);
  } catch (e) { setStatus(e.message); }
});
function renderRoutines(routines) {
  const cards = routines.map((r) => {
    const c = el("article", "", "card");
    c.append(el("h3", r.name + " \u2014 " + (r.enabled ? "on" : "off")));
    c.append(el("p", [r.title, r.partner, r.room, "every " + r.interval_minutes + "m",
      r.ask_before_run ? "asks first" : "runs directly",
      r.enabled ? "next " + new Date(r.next_run * 1000).toLocaleString() : ""]
      .filter(Boolean).join(" \u00b7 "), "meta"));
    const row = el("div", "", "row");
    const run = el("button", "Run now", "secondary"); run.type = "button";
    run.addEventListener("click", async () => {
      if (!confirm("Run routine " + r.name + " now?")) return;
      try {
        const out = await api("run_routine", {routine_id: r.id});
        setStatus(out.asked ? "Routine asked for a decision." : "Routine queued a task.");
        await load();
      } catch (e) { setStatus(e.message); }
    });
    const tog = el("button", r.enabled ? "Disable" : "Enable", "secondary");
    tog.type = "button";
    tog.addEventListener("click", async () => {
      try {
        await api("set_routine_enabled", {routine_id: r.id, enabled: !r.enabled});
        await load();
      } catch (e) { setStatus(e.message); }
    });
    row.append(run, tog); c.append(row);
    return c;
  });
  fill("routines", cards, "No routines yet.");
}
$("routine-create").addEventListener("click", async () => {
  try {
    await api("create_routine", {
      name: $("routine-name").value.trim(), room: $("routine-room").value.trim(),
      partner: $("routine-partner").value.trim(),
      title: $("routine-title").value.trim(),
      interval_minutes: Number($("routine-interval").value || 1440),
      ask_before_run: $("routine-ask").checked});
    setStatus("Routine created.");
    await load();
  } catch (e) { setStatus(e.message); }
});
function ackTable(headers, rows, empty) {
  if (!rows.length) return el("p", empty, "empty");
  const table = el("table", "", "ack-table");
  const head = el("tr");
  headers.forEach((h) => head.append(el("th", h)));
  table.append(head);
  rows.forEach((cells) => {
    const tr = el("tr");
    cells.forEach((c) => tr.append(c instanceof Node ? c : el("td", String(c))));
    table.append(tr);
  });
  return table;
}
function ackButton(label, fn) {
  const b = el("button", label, "secondary"); b.type = "button";
  b.addEventListener("click", async () => {
    try { await fn(); await load(); } catch (e) { setStatus(e.message); }
  });
  const td = el("td"); td.append(b); return td;
}
function vCell(v, ok, sfx) {
  return el("td", v + (sfx ? " \u2014 " + sfx : ""),
    "ack-state " + (v === ok ? "ack-state-acked" : "ack-state-stale"));
}
function ackAdd(btn, method, build, label) {
  $(btn).addEventListener("click", async () => {
    try {
      const out = await api(method, build());
      setStatus(label(out));
      await load();
    } catch (e) { setStatus(e.message); }
  });
}
const ackVal = (id) => $(id).value.trim();
function renderTracker(d) {
  const c = d.counts;
  $("ack-counts").textContent =
    c.briefs + " briefs: " + c.acked + " acked \u00b7 " + c.pending +
    " pending \u00b7 " + c.stale + " stale \u00b7 " + c.routines +
    " routines (" + c.routines_enabled + " enabled, " +
    c.routines_model_verified + " model-verified, " +
    c.routines_model_flagged + " needs-auto:mausbot) \u00b7 " +
    c.lessons_checked + " lessons checked: " + c.lessons_verified +
    " verified \u00b7 " + c.lessons_needs_source_verification +
    " needs-source-verification \u00b7 " +
    c.completions_checked + " completions: " +
    c.completions_receipted + " receipted \u00b7 " +
    c.completions_failed_receipt + " failed-receipt \u00b7 " +
    c.scholar_checked + " Scholar duty: " + c.scholar_duty_done +
    " duty-done \u00b7 " + c.scholar_not_duty_done + " not-duty-done \u00b7 " +
    c.intake_checked + " Intake: " + c.intake_healthy +
    " healthy \u00b7 " + c.intake_flagged + " flagged \u00b7 " +
    c.builder_checked + " Builder: " + c.builder_healthy +
    " healthy \u00b7 " + c.builder_flagged + " flagged \u00b7 " +
    c.hr_checked + " HR: " + c.hr_healthy + " healthy \u00b7 " +
    c.hr_flagged + " flagged \u00b7 " +
    c.room_service_checked + " Room service: " +
    c.room_service_healthy + " healthy \u00b7 " +
    c.room_service_flagged + " flagged \u00b7 " +
    c.prefect_checked + " Prefect: " + c.prefect_healthy +
    " healthy \u00b7 " + c.prefect_flagged + " flagged";
  const briefRows = d.briefs.map((b) => {
    const state = el("td", b.state, "ack-state ack-state-" + b.state);
    return [b.bot + (b.synthetic ? " (synthetic)" : ""),
      b.title + " " + b.version, state,
      new Date(b.sent_at * 1000).toLocaleString(),
      b.acked_at ? new Date(b.acked_at * 1000).toLocaleString() : "\u2014",
      b.age_hours + "h / " + b.stale_after_hours + "h",
      b.state === "acked"
        ? ackButton("Re-send", () => api("brief_resend", {brief_id: b.id}))
        : ackButton("Mark acked", () => api("brief_ack", {brief_id: b.id}))];
  });
  $("ack-briefs").replaceChildren(ackTable(
    ["Bot", "Brief", "ACK state", "Sent", "Acked", "Age / stale after", ""],
    briefRows, "No briefs tracked yet."));
  const routineRows = d.routines.map((r) => [
    r.name + (r.synthetic ? " (synthetic)" : ""), r.cron, r.tz,
    el("td", (r.model || "(unset)") + " \u2014 " + r.model_verdict,
      "ack-state " + (r.model_verdict === "verified"
        ? "ack-state-acked" : "ack-state-stale")),
    r.enabled ? "on" : "off",
    r.next_run ? r.next_run.local +
      (r.next_run.shifted_gap ? " (DST gap shift)" : "")
      : "no next run: " + (r.next_run_error || "unknown"),
    r.next_run ? r.next_run.utc : "\u2014",
    ackButton(r.enabled ? "Disable" : "Enable",
      () => api("ack_routine_set_enabled",
        {routine_id: r.id, enabled: !r.enabled}))]);
  $("ack-routines").replaceChildren(ackTable(
    ["Routine", "Cron", "Zone", "Model", "Enabled", "Next run (local)", "Next run (UTC)", ""],
    routineRows, "No routines tracked yet."));
  const lessonRows = (d.lesson_checks || []).map((l) => {
    const verdict = vCell(l.verdict, "verified",
      l.missing.length ? "missing: " + l.missing.join(", ") : "");
    return [l.bot + (l.synthetic ? " (synthetic)" : ""), l.lesson,
      l.source, l.retrieval_drill ? "yes" : "no",
      l.yesterday_recall ? "yes" : "no", verdict, l.note || "\u2014"];
  });
  $("ack-lessons").replaceChildren(ackTable(
    ["Bot", "Lesson", "Source", "Drill", "Recall", "Verdict", "Note"],
    lessonRows, "No lessons checked yet."));
  const compRows = (d.completion_checks || []).map((x) => {
    const verdict = vCell(x.verdict, "receipted", x.reasons.join(", "));
    return [x.bot + (x.synthetic ? " (synthetic)" : ""), x.task, x.claim,
      x.evidence || "\u2014",
      x.tool_calls + " / " + x.max_tool_calls,
      x.unchecked || "(not named)", verdict];
  });
  $("ack-completions").replaceChildren(ackTable(
    ["Bot", "Task", "Claim", "Evidence", "Tool calls / max", "Unchecked", "Verdict"],
    compRows, "No completions checked yet."));
  const scholarRows = (d.scholar_checks || []).map((s) => {
    const verdict = vCell(s.verdict, "duty-done", s.reasons.join(", "));
    return [s.bot + (s.synthetic ? " (synthetic)" : ""), s.day,
      s.activity, s.lesson || "\u2014", s.source,
      s.what_changed || "\u2014",
      s.tokens_used + " / " + s.token_budget,
      s.brief_acked ? "yes" : "no", verdict];
  });
  $("ack-scholar").replaceChildren(ackTable(
    ["Bot", "Day", "Activity", "Lesson", "Source", "What changed",
     "Tokens / budget", "Brief ACK", "Verdict"],
    scholarRows, "No Scholar duty checks yet."));
  const intakeRows = (d.intake_checks || []).map((i) => {
    const verdict = vCell(i.verdict, "intake-healthy", i.reasons.join(", "));
    return [i.bot + (i.synthetic ? " (synthetic)" : ""), i.run_label,
      i.auth_failures + " / " + i.attempts, i.provider_path,
      String(i.roundup_items), i.log_path || "\u2014",
      i.inbox_sources || "\u2014", i.synthetic_routed ? "yes" : "no",
      i.model || "(unset)", verdict];
  });
  $("ack-intake").replaceChildren(ackTable(
    ["Bot", "Run", "Auth fails / attempts", "Provider path",
     "Roundup items", "Log path", "Inbox sources", "Synthetic routed",
     "Model", "Verdict"],
    intakeRows, "No Intake checks yet."));
  const builderRows = (d.builder_checks || []).map((b) => {
    const verdict = vCell(b.verdict, "builder-healthy", b.reasons.join(", "));
    return [b.bot + (b.synthetic ? " (synthetic)" : ""), b.brief_ref,
      b.brief_corrected_in, b.worktrees || "\u2014",
      b.synthetic_pr_proof || "\u2014", b.command_receipt || "\u2014",
      b.wandered ? "yes" : "no", b.commands_executing ? "yes" : "no",
      b.mcp_filesystem_empty ? "empty" : "ok", verdict];
  });
  $("ack-builder").replaceChildren(ackTable(
    ["Bot", "Brief", "Corrected in", "Worktrees verified",
     "Synthetic PR proof", "Command receipt", "Wandered",
     "Commands executing", "MCP filesystem", "Verdict"],
    builderRows, "No Builder checks yet."));
  const syn = (x) => x.bot + (x.synthetic ? " (synthetic)" : "");
  const yn = (v) => v ? "yes" : "no";
  $("ack-hr").replaceChildren(ackTable(
    ["Bot", "Auth finished", "Wandered", "Notes receipt", "Model",
     "gh batch max", "Verdict"],
    (d.hr_checks || []).map((h) => [syn(h), yn(h.auth_finished),
      yn(h.wandered), h.notes_receipt || "\u2014", h.model || "(unset)",
      String(h.gh_batch_max),
      vCell(h.verdict, "hr-healthy", h.reasons.join(", "))]),
    "No HR checks yet."));
  $("ack-room").replaceChildren(ackTable(
    ["Bot", "Auth fails / attempts", "Audit", "Read-only", "Deletions",
     "Evidence", "Model", "Verdict"],
    (d.room_service_checks || []).map((r) => [syn(r),
      r.auth_failures + " / " + r.attempts, yn(r.audit_done),
      yn(r.audit_readonly), String(r.deletions),
      r.evidence || "\u2014", r.model || "(unset)",
      vCell(r.verdict, "room-service-healthy", r.reasons.join(", "))]),
    "No Room service checks yet."));
  $("ack-prefect").replaceChildren(ackTable(
    ["Bot", "Monitoring", "Roster ACK", "Roster model", "Last receipt",
     "Tokens / budget", "Verdict"],
    (d.prefect_checks || []).map((p) => [syn(p),
      yn(p.claims_monitoring),
      p.bots_acked + " / " + p.bots_expected,
      p.bots_model_verified + " / " + p.bots_expected,
      p.last_receipt || "\u2014",
      p.tokens_used + " / " + p.token_budget,
      vCell(p.verdict, "prefect-healthy", p.reasons.join(", "))]),
    "No Prefect checks yet."));
}
async function loadTracker(gen) {
  try {
    const out = await api("tracker_snapshot");
    if (gen !== generation) return;
    renderTracker(out);
  } catch (e) {
    if (localStorage.getItem(tokenKey))
      $("ack-counts").textContent = "Tracker failed to load: " + e.message;
  }
}
$("ack-seed").addEventListener("click", async () => {
  try {
    const out = await api("tracker_seed_synthetic");
    setStatus(out.added ? "Synthetic seed loaded." : "Synthetic seed already loaded.");
    await load();
  } catch (e) { setStatus(e.message); }
});
$("ack-clear-seed").addEventListener("click", async () => {
  try {
    await api("tracker_clear_synthetic");
    setStatus("Synthetic seed cleared.");
    await load();
  } catch (e) { setStatus(e.message); }
});
$("ack-receipt").addEventListener("click", async () => {
  try {
    const receipt = await api("tracker_receipt");
    const blob = new Blob([JSON.stringify(receipt, null, 2)],
      {type: "application/json"});
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "kevoroom-ack-routine-proof.json";
    a.click();
    URL.revokeObjectURL(a.href);
    $("ack-receipt-meta").textContent =
      "Receipt digest sha256:" + receipt.digest_sha256.slice(0, 16) +
      "\u2026 \u00b7 " + receipt.counts.acked + "/" + receipt.counts.briefs +
      " briefs acked \u00b7 " + receipt.counts.stale + " stale";
    setStatus("Proof receipt exported.");
  } catch (e) { setStatus(e.message); }
});
// Tracker add-forms generated from specs (shell byte budget).
const ACK_FORMS = [
 ["Track a brief", "ack-brief-add", "Track brief",
  [["ack-bot","Bot"],["ack-title","Brief title"],["ack-version","Version","t","v1"]]],
 ["Track a routine", "ack-routine-add", "Track routine",
  [["ack-routine-name","Name"],["ack-routine-cron","Cron (minute hour day month weekday)","t","6 8 * * *"],
   ["ack-routine-tz","Time zone","t","America/Chicago"],
   ["ack-routine-model","Model (must verify as auto:mausbot)","t","auto:mausbot"]]],
 ["Check a lesson", "ack-lesson-add", "Check lesson",
  [["ack-lesson-bot","Bot"],["ack-lesson-title","Lesson"],
   ["ack-lesson-source","Source check (RAE / Cervantes / none)","t","none"],
   ["ack-lesson-drill","Retrieval drill included","c"],
   ["ack-lesson-recall","Yesterday recall included","c"],
   ["ack-lesson-note","Note"]]],
 ["Check a completion", "ack-comp-add", "Check completion",
  [["ack-comp-bot","Bot"],["ack-comp-task","Task"],["ack-comp-claim","Completion claim"],
   ["ack-comp-evidence","Evidence"],["ack-comp-calls","Tool calls used","n","0"],
   ["ack-comp-max","Max tool calls (speed budget)","n","25"],
   ["ack-comp-unchecked","Unchecked items (name them, or none)"]]],
 ["Check Scholar duty", "ack-scholar-add", "Check Scholar duty",
  [["ack-scholar-bot","Bot"],["ack-scholar-day","Day"],["ack-scholar-activity","Activity"],
   ["ack-scholar-lesson","Daily lesson"],
   ["ack-scholar-source","Source check (RAE / Cervantes / none)","t","none"],
   ["ack-scholar-changed","What changed"],["ack-scholar-tokens","Tokens used","n","0"],
   ["ack-scholar-budget","Token budget","n","0"],
   ["ack-scholar-acked","Brief ACK on record","c"]]],
 ["Check Intake health", "ack-intake-add", "Check Intake health",
  [["ack-intake-bot","Bot"],["ack-intake-label","Run label"],
   ["ack-intake-attempts","Attempts","n","0"],["ack-intake-auth","Auth failures","n","0"],
   ["ack-intake-path","Provider path"],["ack-intake-items","Roundup items","n","0"],
   ["ack-intake-log","Windows private log path"],
   ["ack-intake-sources","Real inbox sources (comma-separated)"],
   ["ack-intake-routed","Synthetic item routed (proof)","c"],
   ["ack-intake-model","Model (must verify as auto:mausbot)","t","auto:mausbot"]]],
 ["Check Builder health", "ack-builder-add", "Check Builder health",
  [["ack-builder-bot","Bot"],["ack-builder-brief","Brief reference"],
   ["ack-builder-corrected","Corrected brief in (soul / memory / soul+memory / none)","t","none"],
   ["ack-builder-trees","Own worktree repos verified"],
   ["ack-builder-pr","Synthetic feature PR proof"],
   ["ack-builder-receipt","Command execution receipt"],
   ["ack-builder-wandered","Wandered","c"],
   ["ack-builder-executing","Commands executing","c"],
   ["ack-builder-mcp","MCP filesystem empty","c"]]],
 ["Check HR health", "ack-hr-add", "Check HR health",
  [["ack-hr-bot","Bot"],["ack-hr-auth","Auth finished","c"],
   ["ack-hr-wandered","Wandered","c"],
   ["ack-hr-notes","Notes receipt or nothing-merged"],
   ["ack-hr-model","Model (must verify as auto:mausbot)","t","auto:mausbot"],
   ["ack-hr-gh","Batched gh max calls per batch","n","4"]]],
 ["Check Room service", "ack-room-add", "Check Room service",
  [["ack-room-bot","Bot"],["ack-room-attempts","Attempts","n","0"],
   ["ack-room-auth","Auth failures","n","0"],
   ["ack-room-audit","Audit done","c"],
   ["ack-room-readonly","Audit read-only","c"],
   ["ack-room-deletions","Deletions","n","0"],
   ["ack-room-evidence","Receipt evidence"],
   ["ack-room-model","Model (must verify as auto:mausbot)","t","auto:mausbot"]]],
 ["Check Prefect roster", "ack-prefect-add", "Check Prefect roster",
  [["ack-prefect-bot","Bot"],["ack-prefect-claims","Claims monitoring","c"],
   ["ack-prefect-expected","Bots expected","n","13"],
   ["ack-prefect-acked","Bots with brief ACK","n","0"],
   ["ack-prefect-model","Bots model-verified","n","0"],
   ["ack-prefect-receipt","Last receipt"],
   ["ack-prefect-tokens","Tokens used","n","0"],
   ["ack-prefect-budget","Token budget","n","0"]]],
];
(function buildAckForms() {
  const host = $("ack-forms");
  if (!host) return;
  ACK_FORMS.forEach(([title, btn, btnLabel, fields]) => {
    host.append(el("h3", title));
    fields.forEach(([id, label, type, value]) => {
      const input = document.createElement("input");
      input.id = id;
      input.type = type === "n" ? "number" : type === "c" ? "checkbox" : "text";
      if (type === "n") input.min = "0";
      if (value !== undefined) input.value = value;
      input.autocomplete = "off";
      const lab = el("label", type === "c" ? " " + label : label);
      if (type === "c") { lab.prepend(input); host.append(lab); }
      else { lab.htmlFor = id; host.append(lab, input); }
    });
    const row = el("div", "", "row");
    const b = el("button", btnLabel); b.type = "button"; b.id = btn;
    row.append(b); host.append(row);
  });
})();
ackAdd("ack-brief-add", "brief_add", () => ({bot: ackVal("ack-bot"),
  title: ackVal("ack-title"), version: ackVal("ack-version") || "v1"}),
  () => "Brief tracked.");
ackAdd("ack-routine-add", "ack_routine_add", () => ({
  name: ackVal("ack-routine-name"), cron: ackVal("ack-routine-cron"),
  tz: ackVal("ack-routine-tz") || "America/Chicago",
  model: ackVal("ack-routine-model")}), () => "Routine tracked.");
const ackVerdict = (name, key) => (out) => name + " verdict: " +
  out.verdict + (out[key].length ? " (" + out[key].join(", ") + ")" : "");
ackAdd("ack-lesson-add", "lesson_check_add", () => ({
  bot: ackVal("ack-lesson-bot"), lesson: ackVal("ack-lesson-title"),
  source: ackVal("ack-lesson-source") || "none",
  retrieval_drill: $("ack-lesson-drill").checked,
  yesterday_recall: $("ack-lesson-recall").checked,
  note: ackVal("ack-lesson-note")}), ackVerdict("Lesson", "missing"));
ackAdd("ack-comp-add", "completion_check_add", () => ({
  bot: ackVal("ack-comp-bot"), task: ackVal("ack-comp-task"),
  claim: ackVal("ack-comp-claim"), evidence: ackVal("ack-comp-evidence"),
  tool_calls: Number($("ack-comp-calls").value || 0),
  max_tool_calls: Number($("ack-comp-max").value || 25),
  unchecked: ackVal("ack-comp-unchecked")}),
  ackVerdict("Completion", "reasons"));
ackAdd("ack-scholar-add", "scholar_check_add", () => ({
  bot: ackVal("ack-scholar-bot"), day: ackVal("ack-scholar-day"),
  activity: ackVal("ack-scholar-activity"),
  lesson: ackVal("ack-scholar-lesson"),
  source: ackVal("ack-scholar-source") || "none",
  what_changed: ackVal("ack-scholar-changed"),
  tokens_used: Number($("ack-scholar-tokens").value || 0),
  token_budget: Number($("ack-scholar-budget").value || 0),
  brief_acked: $("ack-scholar-acked").checked}),
  ackVerdict("Scholar duty", "reasons"));
ackAdd("ack-intake-add", "intake_check_add", () => ({
  bot: ackVal("ack-intake-bot"), run_label: ackVal("ack-intake-label"),
  attempts: Number($("ack-intake-attempts").value || 0),
  auth_failures: Number($("ack-intake-auth").value || 0),
  provider_path: ackVal("ack-intake-path"),
  roundup_items: Number($("ack-intake-items").value || 0),
  log_path: ackVal("ack-intake-log"),
  inbox_sources: ackVal("ack-intake-sources"),
  synthetic_routed: $("ack-intake-routed").checked,
  model: ackVal("ack-intake-model")}), ackVerdict("Intake", "reasons"));
ackAdd("ack-builder-add", "builder_check_add", () => ({
  bot: ackVal("ack-builder-bot"), brief_ref: ackVal("ack-builder-brief"),
  brief_corrected_in: ackVal("ack-builder-corrected") || "none",
  worktrees: ackVal("ack-builder-trees"),
  synthetic_pr_proof: ackVal("ack-builder-pr"),
  command_receipt: ackVal("ack-builder-receipt"),
  wandered: $("ack-builder-wandered").checked,
  commands_executing: $("ack-builder-executing").checked,
  mcp_filesystem_empty: $("ack-builder-mcp").checked}),
  ackVerdict("Builder", "reasons"));
ackAdd("ack-hr-add", "hr_check_add", () => ({
  bot: ackVal("ack-hr-bot"), auth_finished: $("ack-hr-auth").checked,
  wandered: $("ack-hr-wandered").checked,
  notes_receipt: ackVal("ack-hr-notes"), model: ackVal("ack-hr-model"),
  gh_batch_max: Number($("ack-hr-gh").value || 0)}),
  ackVerdict("HR", "reasons"));
ackAdd("ack-room-add", "room_service_check_add", () => ({
  bot: ackVal("ack-room-bot"),
  attempts: Number($("ack-room-attempts").value || 0),
  auth_failures: Number($("ack-room-auth").value || 0),
  audit_done: $("ack-room-audit").checked,
  audit_readonly: $("ack-room-readonly").checked,
  deletions: Number($("ack-room-deletions").value || 0),
  evidence: ackVal("ack-room-evidence"),
  model: ackVal("ack-room-model")}), ackVerdict("Room service", "reasons"));
ackAdd("ack-prefect-add", "prefect_check_add", () => ({
  bot: ackVal("ack-prefect-bot"),
  claims_monitoring: $("ack-prefect-claims").checked,
  bots_expected: Number($("ack-prefect-expected").value || 13),
  bots_acked: Number($("ack-prefect-acked").value || 0),
  bots_model_verified: Number($("ack-prefect-model").value || 0),
  last_receipt: ackVal("ack-prefect-receipt"),
  tokens_used: Number($("ack-prefect-tokens").value || 0),
  token_budget: Number($("ack-prefect-budget").value || 0)}),
  ackVerdict("Prefect", "reasons"));
function renderNotifications(notes) {
  const cards = notes.map((n) => {
    const c = el("article", "", "card");
    c.append(el("h3", n.title));
    if (n.body) c.append(el("p", n.body, "meta"));
    const b = el("button", "Mark read", "secondary"); b.type = "button";
    b.addEventListener("click", async () => {
      try {
        await api("mark_notification_read", {notification_id: n.id});
        await load(true);
      } catch (e) { setStatus(e.message); }
    });
    c.append(b);
    return c;
  });
  fill("notifications", cards, "No unread notifications.");
}
$("notifications-read").addEventListener("click", async () => {
  try { await api("mark_notification_read", {}); await load(true); }
  catch (e) { setStatus(e.message); }
});
function maybeNotify(d) {
  const needs = (d.counts.decisions || 0) + (d.counts.needs_tasks || 0);
  if (lastNeedsCount !== null && needs > lastNeedsCount &&
      "Notification" in window && Notification.permission === "granted") {
    const title = "Kevo Room: " + needs + " item(s) need you";
    if (navigator.serviceWorker && navigator.serviceWorker.ready) {
      navigator.serviceWorker.ready
        .then((reg) => reg.showNotification(title, {body: d.summary}))
        .catch(() => { try { new Notification(title, {body: d.summary}); } catch (e) {} });
    } else {
      try { new Notification(title, {body: d.summary}); } catch (e) {}
    }
  }
  lastNeedsCount = needs;
}
$("notify").addEventListener("click", async () => {
  if (!("Notification" in window)) {
    setStatus("This browser has no local notifications; the room list still works.");
    return;
  }
  const perm = await Notification.requestPermission();
  setStatus(perm === "granted"
    ? "Local notifications on for new Needs-you items (this device only)."
    : "Notifications not granted; nothing was sent anywhere.");
});
toggle("hide-details", "hide-details", "kevoroom-hide-details");
document.addEventListener("keydown", (e) => {
  const tag = (document.activeElement || {}).tagName;
  if (e.key === "/" && tag !== "INPUT" && tag !== "TEXTAREA") {
    e.preventDefault(); $("ask").focus(); return;
  }
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  const names = ["table","board","inbox","graph","timeline","messenger","arena","mission","focus"];
  if (/^[1-9]$/.test(e.key)) { setInterface(names[Number(e.key) - 1]); return; }
  if (e.key === "j" || e.key === "k") {
    const cards = [...document.querySelectorAll(".work-card")];
    if (!cards.length) return;
    const idx = cards.indexOf(document.activeElement);
    const next = e.key === "j" ? Math.min(cards.length - 1, idx + 1)
                               : Math.max(0, idx - 1);
    cards[next].focus();
  }
});

// -- git read-only side: Lanes, Board pin/snooze, Seats, Integrations --
let activeRepo = "";
function renderGitRepos(repos) {
  const box = $("git-repos"); box.replaceChildren();
  (repos || []).forEach((r) => {
    const b = el("button", r.name, "view-chip"); b.type = "button";
    b.setAttribute("aria-pressed", String(activeRepo === r.name));
    b.addEventListener("click", () => loadLanes(r.name));
    box.append(b);
  });
  if (!(repos || []).length)
    box.append(el("p", "No repos registered yet. Register one below (read-only).", "empty"));
  else if (!activeRepo) loadLanes(repos[0].name);
}
async function loadLanes(name) {
  activeRepo = name;
  try {
    const ov = await api("git_overview", {name});
    renderGitRepos(lastDashboard ? lastDashboard.git_repos : []);
    const box = $("lanes"); box.replaceChildren();
    box.append(el("p", ov.repo + " \u00b7 branch " + (ov.branch || "(detached)") +
      " \u00b7 HEAD " + ov.head + " \u00b7 WIP " + ov.wip_count +
      " file(s) \u00b7 checked " + new Date(ov.checked_at * 1000).toLocaleTimeString() +
      " \u00b7 read-only", "meta"));
    if (ov.wip_count) {
      box.append(el("p", "WIP staged: " + (ov.wip.staged.join(", ") || "—") +
        " \u00b7 unstaged: " + (ov.wip.unstaged.join(", ") || "—") +
        " \u00b7 untracked: " + (ov.wip.untracked.join(", ") || "—"), "meta"));
    }
    const graph = el("div", "", "lane-graph");
    ov.commits.forEach((c) => {
      const row = el("button", "", "lane-row"); row.type = "button";
      const dots = el("span", "", "lane-dots");
      for (let i = 0; i < Math.max(1, c.lane_count); i++) {
        dots.append(el("span", i === c.lane ? "\u25cf" : "\u2502",
                       i === c.lane ? "lane-dot-on" : "lane-dot-off"));
      }
      row.append(dots, el("span",
        c.short + " " + c.subject +
        (c.refs.length ? "  [" + c.refs.join(", ") + "]" : "") +
        " \u00b7 " + c.author + " \u00b7 " + relativeTime(c.at) + " ago"));
      row.addEventListener("click", () => loadCommit(ov.repo, c.sha));
      graph.append(row);
    });
    box.append(graph);
    const branches = el("div");
    branches.append(el("h3", "Branches"));
    ov.branches.forEach((b) => {
      branches.append(el("p", (b.current ? "* " : "") + b.name + " " + b.sha +
        (b.upstream ? " \u2192 " + b.upstream + " (+" + b.ahead + "/-" + b.behind + ")" : "") +
        (b.is_main ? " \u00b7 main locked" : "") +
        (b.never_merge ? " \u00b7 NEVER MERGE" : "") +
        " \u00b7 " + b.subject, "meta"));
    });
    box.append(branches);
    box.append(el("h3", "Worktrees / seats on disk"));
    if (!ov.worktrees.length) box.append(el("p", "No worktrees.", "empty"));
    ov.worktrees.forEach((w) => box.append(el("p",
      (w.branch || "(detached)") + " \u00b7 " + (w.head || "") + " \u00b7 " + w.path, "meta")));
    box.append(el("h3", "Stashes"));
    if (!ov.stashes.length) box.append(el("p", "No stashes.", "empty"));
    ov.stashes.forEach((st) => box.append(el("p", st.subject, "meta")));
    if (ov.tags.length)
      box.append(el("p", "Tags: " + ov.tags.join(", "), "meta"));
  } catch (e) { setStatus(e.message); }
}
async function loadCommit(repo, sha) {
  try {
    const c = await api("git_commit", {name: repo, sha});
    const box = $("commit-detail"); box.replaceChildren();
    box.append(el("h3", c.subject));
    box.append(el("p", c.sha + " \u00b7 " + c.author + " \u00b7 " +
      new Date(c.at * 1000).toLocaleString(), "meta"));
    if (c.body) box.append(el("p", c.body, "meta"));
    box.append(el("p", "Files: " +
      c.files.map((f) => f.status + " " + f.path).join(", "), "meta"));
    const pre = el("pre", c.diff.slice(0, 20000), "diff-view");
    box.append(pre);
    if (c.diff_truncated) box.append(el("p", "Diff truncated.", "meta"));
    scrollToId("commit-detail");
  } catch (e) { setStatus(e.message); }
}
$("repo-register").addEventListener("click", async () => {
  try {
    const never = $("repo-never").value.split(",").map((x) => x.trim()).filter(Boolean);
    const out = await api("git_register_repo", {
      name: $("repo-name").value.trim(), path: $("repo-path").value.trim(),
      github: $("repo-github").value.trim(), never_merge: never});
    setStatus("Registered read-only repo: " + out.name + ".");
    activeRepo = out.name;
    await load();
  } catch (e) { setStatus(e.message); }
});
async function fileStory(kind) {
  if (!activeRepo) { setStatus("Register/select a repo first."); return; }
  const path = $("file-path").value.trim();
  if (!path) { setStatus("Enter a repo-relative file path."); return; }
  try {
    const box = $("file-story"); box.replaceChildren();
    if (kind === "history") {
      const out = await api("git_file_history", {name: activeRepo, path});
      box.append(el("h3", "History: " + out.path));
      if (!out.history.length) box.append(el("p", "No history found.", "empty"));
      out.history.forEach((h) => box.append(el("p",
        h.short + " " + h.subject + " \u00b7 " + h.author + " \u00b7 " +
        new Date(h.at * 1000).toLocaleDateString(), "meta")));
    } else {
      const out = await api("git_blame", {name: activeRepo, path});
      box.append(el("h3", "Blame: " + out.path));
      const pre = el("pre", out.lines.map((l) =>
        l.line + " " + l.sha + " " + (l.author || "") + "  " + l.text).join("\n"),
        "diff-view");
      box.append(pre);
      if (out.truncated) box.append(el("p", "Blame truncated.", "meta"));
    }
  } catch (e) { setStatus(e.message); }
}
$("file-history").addEventListener("click", () => fileStory("history"));
$("file-blame").addEventListener("click", () => fileStory("blame"));
function boardCard(item) {
  const c = el("article", "", "card work-card");
  c.append(el("h3", (item.pinned ? "\u2605 " : "") + item.title));
  c.append(el("p", [item.kind, item.repo, item.pr_ref, item.status,
    item.next_action, item.unverified ? "UNVERIFIED" : ""]
    .filter(Boolean).join(" \u00b7 "), "meta"));
  const row = el("div", "", "row");
  if (item.conversation_id) {
    const open = el("button", "Open", "secondary"); open.type = "button";
    open.addEventListener("click", () => openConversation(item.conversation_id));
    row.append(open);
  }
  const pin = el("button", item.pinned ? "Unpin" : "Pin", "secondary");
  pin.type = "button";
  pin.addEventListener("click", async () => {
    try {
      await api("board_mark", {item_key: item.key, pinned: !item.pinned});
      await load(true);
    } catch (e) { setStatus(e.message); }
  });
  const snooze = el("button", "Snooze 4h", "secondary"); snooze.type = "button";
  snooze.addEventListener("click", async () => {
    try {
      await api("board_mark", {item_key: item.key, snooze_minutes: 240});
      setStatus("Snoozed for 4 hours.");
      await load(true);
    } catch (e) { setStatus(e.message); }
  });
  row.append(pin, snooze);
  c.append(row);
  return c;
}
function renderBoard(board) {
  const box = $("board"); box.replaceChildren();
  if (!board) { box.append(el("p", "Board loads after sign-in.", "empty")); return; }
  const labels = {needs_user: "Needs User", blocked: "Blocked",
    needs_review: "Needs review", waiting: "Waiting", working: "Working",
    ready_candidate: "Ready candidate (UNVERIFIED)",
    draft_queued: "Draft / queued", stale: "Stale"};
  const grid = el("div", "", "board-grid");
  Object.entries(labels).forEach(([key, label]) => {
    const items = (board.groups || {})[key] || [];
    const col = el("section", "", "board-col");
    col.append(el("h3", label + " (" + items.length + ")"));
    if (!items.length) col.append(el("p", "\u2014", "empty"));
    items.forEach((item) => col.append(boardCard(item)));
    grid.append(col);
  });
  box.append(grid);
}
function renderSeats(data) {
  const box = $("seats"); box.replaceChildren();
  if (!data) { box.append(el("p", "Seats load after sign-in.", "empty")); return; }
  const grid = el("div", "", "partner-grid");
  (data.seats || []).forEach((s) => {
    const card = el("article", "", "partner-card");
    const body = el("div");
    const state = s.revoked ? "Revoked" : s.paused ? "Paused"
      : s.stale ? "Stale (UNVERIFIED)" : s.online ? "Online" : "Offline";
    body.append(el("h3", s.name + " \u2014 " + state));
    body.append(el("p", [s.role, s.current_claim ? "Claim: " + s.current_claim : "",
      s.adapter ? "check-in every " + s.adapter.schedule_minutes + "m" : "",
      s.runner ? "runner " + s.runner.health : ""]
      .filter(Boolean).join(" \u00b7 "), "meta"));
    card.append(body); grid.append(card);
  });
  box.append(grid);
  (data.worktrees || []).forEach((w) => box.append(el("p",
    "Worktree " + w.repo + ": " + (w.branch || w.error || "(detached)") +
    (w.path ? " \u00b7 " + w.path : ""), "meta")));
}
function renderIntegrations(data) {
  const box = $("integrations"); box.replaceChildren();
  if (!data) { box.append(el("p", "Integrations load after sign-in.", "empty")); return; }
  (data.integrations || []).forEach((i) => {
    const c = el("article", "", "card");
    c.append(el("h3", i.name + " \u2014 " + i.status));
    c.append(el("p", i.note || "", "meta"));
    box.append(c);
  });
}

// -- the Gate: queue, approvals, assists (proposals only) --
function gateCard(p) {
  const c = el("article", "", "card work-card");
  c.append(el("h3", p.kind + " " + p.branch + " \u2192 " + p.target_branch +
    " \u2014 " + p.status));
  c.append(el("p", [p.repo, p.pr_ref, "checks " + p.checks_state,
    "review " + p.review_state,
    p.reviewer ? "reviewer " + p.reviewer : "",
    p.author ? "author " + p.author : "", p.profile,
    p.result ? "result: " + p.result : ""].filter(Boolean).join(" \u00b7 "), "meta"));
  if (p.evidence_url) c.append(el("p", "Evidence: " + p.evidence_url, "meta evidence"));
  if (p.status === "proposed") {
    const row = el("div", "", "row");
    const yes = el("button", p.kind === "merge" ? "Approve into Gate queue" : "Approve");
    yes.type = "button";
    yes.addEventListener("click", async () => {
      if (!confirm("Approve Gate " + p.kind + " " + p.branch + "?")) return;
      try {
        const out = await api("gate_approve", {proposal_id: p.id, approve: true});
        setStatus("Gate: " + out.status + ".");
        await load();
      } catch (e) { setStatus(e.message); }
    });
    const no = el("button", "Reject", "secondary"); no.type = "button";
    no.addEventListener("click", async () => {
      try {
        await api("gate_approve", {proposal_id: p.id, approve: false});
        await load();
      } catch (e) { setStatus(e.message); }
    });
    row.append(yes, no); c.append(row);
  }
  return c;
}
function renderGate(gate) {
  const box = $("gate"); box.replaceChildren();
  if (!gate) { box.append(el("p", "Gate loads after sign-in.", "empty")); return; }
  box.append(el("p", "Queued merges: " + gate.queued.length +
    " \u00b7 executing: " + gate.executing.length +
    " \u00b7 approved actions: " + gate.approved.length +
    " \u00b7 proposed: " + gate.proposed.length +
    " \u00b7 one merge at a time \u00b7 force-push: never", "meta"));
  const all = [...gate.executing, ...gate.queued, ...gate.approved, ...gate.proposed];
  if (!all.length) box.append(el("p", "Gate queue is empty.", "empty"));
  all.forEach((p) => box.append(gateCard(p)));
}
$("gate-create").addEventListener("click", async () => {
  const kind = $("gate-kind").value;
  const raw = $("gate-payload").value.trim();
  const payload = {};
  if (kind === "cherry_pick")
    payload.commits = raw.split(/[,\s]+/).filter(Boolean);
  else if (kind === "partial_stash")
    payload.files = raw.split(/[,\n]+/).map((x) => x.trim()).filter(Boolean);
  else if (kind === "conflict_resolve") payload.patch = raw;
  else if (kind === "stash") payload.message = raw || "kevo-room stash";
  try {
    await api("gate_create_proposal", {
      kind, repo: $("gate-repo").value.trim(),
      branch: $("gate-branch").value.trim(),
      target_branch: $("gate-target").value.trim() || "main",
      pr_ref: $("gate-pr").value.trim(),
      author: $("gate-author").value.trim(), payload});
    setStatus("Gate proposal created; it needs evidence + your approval.");
    await load();
  } catch (e) { setStatus(e.message); }
});
function renderAssists(assists) {
  const box = $("assists"); box.replaceChildren();
  if (!assists || !assists.length) {
    box.append(el("p", "No assist requests.", "empty"));
    return;
  }
  assists.forEach((a) => {
    const c = el("article", "", "card");
    c.append(el("h3", a.kind + " \u2014 " + a.status));
    c.append(el("p", a.context.slice(0, 300), "meta"));
    if (a.response) c.append(el("p", "Proposal: " + a.response.slice(0, 1000)));
    if (a.status === "answered") {
      const row = el("div", "", "row");
      const yes = el("button", "Accept (does not apply)"); yes.type = "button";
      yes.addEventListener("click", async () => {
        try {
          const out = await api("assist_decide", {assist_id: a.id, accept: true});
          setStatus(out.next_step);
          await load(true);
        } catch (e) { setStatus(e.message); }
      });
      const no = el("button", "Reject", "secondary"); no.type = "button";
      no.addEventListener("click", async () => {
        try {
          await api("assist_decide", {assist_id: a.id, accept: false});
          await load(true);
        } catch (e) { setStatus(e.message); }
      });
      row.append(yes, no); c.append(row);
    }
    box.append(c);
  });
}
$("assist-create").addEventListener("click", async () => {
  try {
    await api("assist_create", {kind: $("assist-kind").value,
      context: $("assist-context").value.trim(), repo: activeRepo || ""});
    setStatus("Assist requested; a partner answers with a proposal.");
    await load(true);
  } catch (e) { setStatus(e.message); }
});


// Offline relay actions.
$("offline-send").addEventListener("click", async () => {
  try {
    const out = await api("offline_enqueue", {
      recipient: $("offline-recipient").value.trim(),
      body: $("offline-body").value.trim(),
      priority: $("offline-priority").value,
      client_id: "ui-" + Date.now()});
    $("offline-body").value = "";
    setStatus("Queued for " + out.recipient + " (" + out.state + "; " +
      out.recipient_presence.label + "). It is delivered only when " +
      "they collect it.");
    await load(true);
  } catch (e) { setStatus(e.message); }
});
$("offline-flush").addEventListener("click", async () => {
  try {
    const out = await api("offline_flush");
    setStatus("Collected " + out.collected.length + " · attempted " +
      out.attempted.length + " · dropped " + out.dropped.length +
      " · still held " + out.still_held + ". Attempts never claim delivery.");
    await load(true);
  } catch (e) { setStatus(e.message); }
});
$("backup-create").addEventListener("click", async () => {
  try {
    const card = await api("key_backup_create", {
      label: $("backup-label").value.trim(),
      fingerprint: $("backup-fingerprint").value.trim()});
    $("backup-fingerprint").value = "";
    setStatus("Backup card " + card.label + " created. Next: write the " +
      "fingerprint groups on paper.");
    await load(true);
  } catch (e) { setStatus(e.message); }
});

// Teach-back: user teaches, app asks about gaps (Dec 13 fluency illusion).
$("tb-start").addEventListener("click", async () => {
  try {
    const r = await api("teachback_start",
      {source: $("tb-source").value, mode: $("tb-mode").value});
    $("tb-prompt").textContent = r.prompt;
    $("tb-source").hidden = true; $("tb-source-label").hidden = true;
    $("tb-result").replaceChildren();
  } catch (e) { setStatus(e.message); }
});
$("tb-check").addEventListener("click", async () => {
  try {
    const r = await api("teachback_check",
      {source: $("tb-source").value, explanation: $("tb-explain").value,
       mode: $("tb-mode").value});
    const box = $("tb-result"); box.replaceChildren();
    box.append(el("p", r.reply));
    (r.questions || []).forEach((q) => box.append(el("p", "? " + q)));
    if (r.gaps && r.gaps.length)
      box.append(el("p", "Gaps: " + r.gaps.join(", "), "meta"));
    box.append(el("p", "Confidence " + Math.round(r.confidence * 100) +
      "% — " + (r.confidence_note || ""), "meta"));
  } catch (e) { setStatus(e.message); }
});

// UI shell: one calm group at a time (Dec 13 overhaul). DOM/API unchanged.
(function uiShell(){
  const groups={overview:["hero-h","views-h","signin-h","activity-h","needs-h","flight-h","blocked-h","done-h"],
    work:["work-h","board-h","routines-h","ack-tracker-h","notifications-h"],
    partners:["presence-h","offline-h","seats-h","integrations-h","digest-h"],
    code:["lanes-h","gate-h"],
    more:["teachback-h","automation-h","bots-h","catalogue-h","moderation-h","optimizer-h","desk-h","stop-h"]};
  const owner={}; Object.entries(groups).forEach(([g,ids])=>ids.forEach(id=>owner[id]=g));
  function show(group){
    document.querySelectorAll("main section").forEach(s=>{
      const h=s.querySelector("h1,h2"); const g=h?owner[h.id]:null;
      s.hidden = g ? g!==group : group!=="overview";
    });
    document.querySelectorAll(".panel-grid").forEach(p=>{p.hidden=group!=="overview";});
    document.querySelectorAll(".rail button").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.group===group)));
    try{localStorage.setItem("kevoroom-ui-group",group);}catch(e){}
  }
  window.showGroup=show;
  window.showGroupFor=(id)=>{const g=owner[id]; if(g) show(g);};
  document.querySelectorAll(".rail button").forEach(b=>b.addEventListener("click",()=>{show(b.dataset.group);window.scrollTo({top:0,behavior:reducedMotion.matches?"auto":"smooth"});}));
  let start="overview"; try{start=localStorage.getItem("kevoroom-ui-group")||"overview";}catch(e){}
  const hashGroup=owner[location.hash.slice(1)];
  if(hashGroup && localStorage.getItem(tokenKey)) start=hashGroup;
  else if(!groups[start] || !localStorage.getItem(tokenKey)) start="overview";
  show(start);
  if(hashGroup && localStorage.getItem(tokenKey)){const jump=()=>{const sec=document.getElementById(location.hash.slice(1)).closest("section");
    window.scrollTo({top:sec.getBoundingClientRect().top+window.scrollY-190,behavior:"instant"});};
    jump(); requestAnimationFrame(jump);}
})();

async function loadDesk(gen) {
  try {
    const out = await api("desk_snapshot");
    if (gen !== generation) return;
    const first = document.getElementById("desk-first-run");
    if (first) first.textContent = "First-run local test: " +
      out.first_run.label + " \u2014 " + out.first_run.detail;
    const host = document.getElementById("desk-what-leaves");
    if (!host) return;
    const table = el("table", "", "desk-table");
    const head = el("tr");
    ["Route", "Tier", "Screen", "Mic", "Text", "Training"].forEach(
      (h) => head.append(el("th", h)));
    table.append(head);
    out.what_leaves.rows.forEach((r) => {
      const tr = el("tr");
      [r.label, r.tier, r.screen, r.mic, r.text, r.training].forEach(
        (v) => tr.append(el("td", v)));
      table.append(tr);
    });
    host.replaceChildren(table);
  } catch (e) { /* desk optional until owner sign-in */ }
}
async function loadOptimizer(gen) {
  try {
    const out = await api("optimizer_proposals");
    if (gen !== generation) return;
    const open = out.proposals.filter((p) => p.status === "held" || p.status === "ready_safe");
    fill("optimizer", open.map(optimizerCard),
         "No held proposals. Overnight review is clean.", open.length);
  } catch (e) { /* optimizer optional until first run */ }
}
function optimizerCard(p) {
  const c = el("article", "", "card");
  c.append(el("h3", p.file + ":" + p.line + " \u2014 " +
              (p.status === "held" ? "held for approval" : "safe, ready")));
  c.append(el("p", p.reason, "meta"));
  const pre = el("pre", p.diff); c.append(pre);
  const row = el("div", "", "row");
  const ok = el("button", "Approve patch"); ok.type = "button";
  ok.addEventListener("click", async () => {
    if (!confirm("Approve this exact patch? It is not applied here; you apply it in the source repo.")) return;
    try {
      const out = await api("optimizer_decide", {proposal_id: p.id, approve: true});
      setStatus("Approved. Patch: " + out.patch.replace(/\n/g, " "));
      await load();
    } catch (e) { setStatus(e.message); }
  });
  const no = el("button", "Reject", "secondary"); no.type = "button";
  no.addEventListener("click", async () => {
    try {
      await api("optimizer_decide", {proposal_id: p.id, approve: false});
      setStatus("Proposal rejected."); await load();
    } catch (e) { setStatus(e.message); }
  });
  row.append(ok, no); c.append(row);
  return c;
}

// Listening pill + parallel lanes (Skydive slice 1). Voice and typed
// fallback are one surface; approval class parks in confirm; Stop is
// the kill switch and always works.
let pillState = "idle";
let pillRecognition = null;
let pillGen = 0;
let pillTimer = null;
let pillTalkPending = false;
function renderPill(snap) {
  if (!snap) return;
  const prevPillState = pillState;
  pillState = snap.state;
  if (snap.state !== "listening" && pillRecognition) {
    const rec = pillRecognition; pillRecognition = null; rec.stop();
  }
  $("pill").dataset.state = snap.state;
  $("pill-label").textContent = snap.label;
  $("pill-text").textContent = snap.pill;
  $("pill-talk").setAttribute("aria-pressed", String(snap.state === "listening"));
  $("pill-talk").textContent = snap.state === "listening" ? "Listening\u2026" : "Talk";
  const busy = snap.state === "safety-check" || snap.state === "confirm";
  $("pill-talk").disabled = busy; $("pill-go").disabled = busy;
  $("pill-input").disabled = busy;
  if (snap.state === "confirm" && prevPillState !== "confirm")
    $("pill-confirm").focus();
  $("pill-confirm").hidden = snap.state !== "confirm";
  $("pill-reject").hidden = snap.state !== "confirm";
  const list = $("pill-lanes"); list.replaceChildren();
  const live = (snap.lanes || []).filter(
    (l) => !["done", "failed", "stopped"].includes(l.status));
  if (!live.length) list.append(el("li", "No lanes running"));
  live.forEach((lane) => {
    const li = el("li", lane.title + " \u00b7 " + lane.kind + " \u00b7 " +
                  lane.status.replace(/_/g, " "));
    if (lane.status === "running") {
      const done = el("button", "Done", "secondary"); done.type = "button";
      done.addEventListener("click", () => pillCall("pill_finish_lane",
        {lane_id: lane.id, ok: true}));
      const stop = el("button", "Stop lane", "secondary"); stop.type = "button";
      stop.addEventListener("click", () => pillCall("pill_stop_lane",
        {lane_id: lane.id}));
      li.append(done, stop);
    }
    list.append(li);
  });
}
async function pillCall(method, args) {
  const gen = pillGen;
  try {
    const snap = await api(method, args);
    if (gen !== pillGen) return null;  // stale response after kill/stop
    renderPill(snap); return snap;
  } catch (e) { setStatus(e.message); return null; }
}
async function loadPill(gen) {
  try {
    const snap = await api("pill_snapshot");
    if (gen === undefined || gen === generation) renderPill(snap);
  } catch (e) { /* pill stays idle until sign-in */ }
}
async function pillSubmit(title) {
  if (!title.trim()) return false;
  const gen = pillGen;
  try {
    renderPill(await api("pill_submit", {title}));
    // Safety-check is a named visible state, not a spinner. Timer is
    // generation-bound: kill/resubmit can never check the wrong lane.
    clearTimeout(pillTimer);
    pillTimer = setTimeout(() => {
      if (gen === pillGen) pillCall("pill_safety_check");
    }, 650);
    return true;
  } catch (e) { setStatus(e.message); return false; }
}
$("pill-go").addEventListener("click", async () => {
  const title = $("pill-input").value;
  if (await pillSubmit(title)) $("pill-input").value = "";
});
$("pill-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter") $("pill-go").click();
});
$("pill-confirm").addEventListener("click",
  () => pillCall("pill_confirm", {approve: true}));
$("pill-reject").addEventListener("click",
  () => pillCall("pill_confirm", {approve: false}));
$("pill-kill").addEventListener("click", () => {
  pillGen += 1; clearTimeout(pillTimer);
  if (pillRecognition) { pillRecognition.stop(); pillRecognition = null; }
  pillCall("pill_kill");
});
$("pill-talk").addEventListener("click", async () => {
  if (pillState === "listening") {
    pillGen += 1;  // a final transcript after manual stop is ignored
    if (pillRecognition) { pillRecognition.stop(); pillRecognition = null; }
    pillCall("pill_stop_listening"); return;
  }
  if (pillRecognition || pillTalkPending) return;
  pillTalkPending = true;
  const gen = pillGen;
  const snap = await pillCall("pill_listen", {mode: "push_to_talk"});
  pillTalkPending = false;
  if (!snap || snap.state !== "listening" || gen !== pillGen) {
    if (gen !== pillGen) pillCall("pill_stop_listening");
    return;  // mic never outruns server or a kill during the await
  }
  const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Rec) {
    setStatus("Mic speech not available in this browser \u2014 type instead.");
    await pillCall("pill_stop_listening");
    $("pill-input").focus(); return;
  }
  const rec = new Rec();
  pillRecognition = rec;
  rec.lang = "en-US"; rec.interimResults = false;
  rec.onresult = (e) => {
    if (gen === pillGen && pillRecognition === rec)
      pillSubmit(e.results[0][0].transcript);
  };
  rec.onerror = () => {
    setStatus("Mic stopped \u2014 type instead.");
    if (gen === pillGen && pillState === "listening")
      pillCall("pill_stop_listening");
  };
  rec.onend = () => {
    if (pillRecognition === rec) pillRecognition = null;
    if (gen === pillGen && pillState === "listening")
      pillCall("pill_stop_listening");
  };
  try { rec.start(); } catch (e) {
    if (pillRecognition === rec) pillRecognition = null;
    setStatus("Mic could not start \u2014 type instead.");
    pillCall("pill_stop_listening");
  }
});
/* Auto-update popup: the server checks GitHub (cached 6h); this
   device only asks the room. Silent offline / no release. Later
   snoozes 24h, Skip hides that version only -- a newer one pops.
   Update opens the asset/release page; nothing installs or
   restarts itself. Reload is offered for after the server update. */
const updateSkipKey = "kevoroom-update-skip";
const updateSnoozeKey = "kevoroom-update-snooze";
let updateShownFor = "";
function updateSize(bytes) {
  if (!bytes && bytes !== 0) return "";
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1048576) return Math.round(bytes / 102.4) / 10 + " KB";
  return Math.round(bytes / 104857.6) / 10 + " MB";
}
function showUpdate(info) {
  if (updateShownFor === info.latest) return;
  updateShownFor = info.latest;
  const dlg = el("dialog", "", "update-dialog");
  dlg.id = "update-dialog";
  dlg.setAttribute("aria-labelledby", "update-title");
  const title = el("h2", "Update available"); title.id = "update-title";
  dlg.append(el("p", "Kevo Room update", "eyebrow"), title);
  const when = info.published_at ? " \u00b7 " + info.published_at.slice(0, 10) : "";
  dlg.append(el("p", "Version " + info.latest + when +
    " (you have " + info.current + ")", "meta"));
  if (info.name) dlg.append(el("p", info.name));
  if (info.notes) dlg.append(el("p", info.notes, "update-notes"));
  if (info.asset) dlg.append(el("p", info.asset.name +
    (info.asset.size != null ? " \u00b7 " + updateSize(info.asset.size) : ""), "meta"));
  const row = el("div", "", "row update-actions");
  const now = el("button", "Update now"); now.type = "button";
  const later = el("button", "Later", "secondary"); later.type = "button";
  const skip = el("button", "Skip this version", "secondary"); skip.type = "button";
  row.append(now, later, skip);
  const after = el("div", "", "update-after"); after.hidden = true;
  after.append(el("p", "Opened the download/release page. After the room " +
    "server is updated, reload this app to pick up the new shell.", "meta"));
  const reload = el("button", "Reload app", "secondary"); reload.type = "button";
  reload.addEventListener("click", () => window.location.reload());
  after.append(reload);
  dlg.append(row, after);
  now.addEventListener("click", () => {
    window.open((info.asset && info.asset.url) || info.release_url,
                "_blank", "noopener");
    after.hidden = false; reload.focus();
  });
  later.addEventListener("click", () => {
    localStorage.setItem(updateSnoozeKey, String(Date.now() + 86400000));
    dlg.close();
  });
  skip.addEventListener("click", () => {
    localStorage.setItem(updateSkipKey, info.latest);
    dlg.close();
  });
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
  now.focus();
}
async function checkForUpdate() {
  try {
    const token = localStorage.getItem(tokenKey);
    if (!token || !lastDashboard) return;
    const gen = generation;
    const r = await fetch("/update-check", {
      cache: "no-store", mode: "same-origin",
      headers: {"Authorization": "Bearer " + token}
    });
    if (!r.ok) return;
    const info = await r.json();
    if (gen !== generation || token !== localStorage.getItem(tokenKey)) return;
    if (!info || !info.available || !info.latest) return;
    if (localStorage.getItem(updateSkipKey) === info.latest) return;
    if (Number(localStorage.getItem(updateSnoozeKey) || 0) > Date.now()) return;
    showUpdate(info);
  } catch (e) { /* offline: silent, room unaffected */ }
}
setInterval(checkForUpdate, 21600000);  // every 6 hours
