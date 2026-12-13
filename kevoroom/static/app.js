"use strict";
const $ = (id) => document.getElementById(id);
const tokenKey = "kevoroom-owner-token";
let paused = null;
let publicPaused = null;
let generation = 0;
let lastDashboard = null;
let activeView = "all";
let askQuery = "";
let loading = false;
let activeAsk = "";
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
function scrollToId(id) {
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
  return c;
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
  ["needs", "flight", "blocked", "done", "presence", "recipes", "catalogue", "moderation", "activity", "partner-orbit", "counts"].forEach((id) => $(id).replaceChildren());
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
function renderOrbit(presence) {
  const box = $("partner-orbit"); box.replaceChildren();
  const spots = [[50,7],[82,24],[88,62],[68,88],[32,88],[12,62],[18,24],[50,94]];
  presence.slice(0, spots.length).forEach((p, i) => {
    const state = partnerState(p);
    const b = el("button", p.name, "planet");
    b.type = "button"; b.dataset.state = state;
    b.style.left = spots[i][0] + "%"; b.style.top = spots[i][1] + "%";
    b.setAttribute("aria-label", p.name + ", " + state + ". Show partner details.");
    b.addEventListener("click", () => {
      activeView = "partners"; askQuery = p.name.toLowerCase(); $("ask").value = p.name;
      if (document.body.dataset.interface === "mission" || document.body.dataset.interface === "timeline") setInterface("orbit");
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
                 public:"moderation-h", emergency:"stop-h", stop:"stop-h"};
  if (jumps[lower]) {
    activeView = "all"; askQuery = ""; activeAsk = "";
    renderViews(lastDashboard); applySearch(); scrollToId(jumps[lower]);
    if (announce) setStatus("Showing " + document.getElementById(jumps[lower]).textContent + ".");
    return;
  }
  const gen = generation;
  try {
    const out = await api("ask", {query: q});
    if (gen !== generation) return;
    activeAsk = q;
    if (["inbox","board"].includes(document.body.dataset.interface)) setInterface("mission");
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
    $("summary").textContent = d.summary;
    renderCounts(d); renderOrbit(d.presence); renderViews(d); renderActivity(d.activity || []);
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
    await loadRecipes(gen);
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
  document.body.dataset.interface = name;
  document.querySelectorAll("[data-interface]").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.interface === name)));
  const show = {
    orbit: ["hero","views","activity","panels","presence"],
    mission: ["hero","views","activity","panels"],
    inbox: ["views","panels"],
    board: ["views","panels","presence"],
    timeline: ["views","activity"]
  }[name] || ["hero","views","activity","panels","presence"];
  const map = {hero:document.querySelector(".hero"),
               views:document.querySelector(".views-panel"),
               activity:document.querySelector(".activity-panel"),
               panels:document.querySelector(".panel-grid"),
               presence:document.querySelector('[aria-labelledby="presence-h"]')};
  Object.entries(map).forEach(([key, node]) => { if (node) node.hidden = !show.includes(key); });
  localStorage.setItem("kevoroom-interface", name);
}
document.querySelectorAll("[data-interface]").forEach((b) =>
  b.addEventListener("click", () => setInterface(b.dataset.interface)));
const storedInterface = localStorage.getItem("kevoroom-interface");
setInterface(["orbit","mission","inbox","board","timeline"].includes(storedInterface)
  ? storedInterface : "orbit");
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
$("refresh").addEventListener("click", load);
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
