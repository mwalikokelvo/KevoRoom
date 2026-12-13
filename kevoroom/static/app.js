"use strict";
const $ = (id) => document.getElementById(id);
const tokenKey = "kevoroom-owner-token";
let paused = null;
let publicPaused = null;
let generation = 0;
let lastDashboard = null;
let activeView = "all";
let askQuery = "";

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
  c.append(el("p", bits.join(" · "), "meta"));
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
  $("digest").textContent = "No digest loaded yet.";
  $("pause-state").textContent = "Pause state unknown until loaded.";
  paused = null; publicPaused = null; lastDashboard = null; activeView = "all"; askQuery = ""; $("ask").value = ""; renderViews(null);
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
  const initials = p.name.split(/\s+/).map((x) => x[0]).join("").slice(0,2).toUpperCase() || "✦";
  c.append(el("div", initials, "avatar"));
  const body = el("div");
  body.append(el("h3", p.name + " — " + state));
  const bits = [p.role, p.current_claim ? "Claim: " + p.current_claim : ""].filter(Boolean);
  body.append(el("p", bits.join(" · "), "meta"));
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
  [["Needs you", needs], ["In flight", d.counts.in_flight],
   ["Blocked", d.counts.blocked], ["Done today", d.counts.done_today],
   ["Moderation", d.counts.moderation || 0]].forEach(([label, value]) => {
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
      askQuery = p.name.toLowerCase(); $("ask").value = p.name;
      applySearch(); document.getElementById("presence-h").scrollIntoView({behavior:"smooth"});
    });
    box.append(b);
  });
}
function savedViews() {
  try { return JSON.parse(localStorage.getItem("kevoroom-views") || "[]"); }
  catch (e) { return []; }
}
function viewButton(label, value) {
  const b = el("button", label, "view-chip");
  b.type = "button"; b.setAttribute("aria-pressed", String(activeView === value));
  b.addEventListener("click", () => {
    activeView = value;
    askQuery = value.startsWith("search:") ? value.slice(7) : "";
    $("ask").value = askQuery;
    renderViews(lastDashboard); applySearch();
    setStatus(label + " view.");
  });
  return b;
}
function renderViews(d) {
  const box = $("views"); box.replaceChildren();
  box.append(viewButton("All", "all"), viewButton("Needs you", "needs"),
             viewButton("In flight", "flight"), viewButton("Blocked", "blocked"),
             viewButton("Done today", "done"), viewButton("Partners", "partners"));
  const rooms = new Set();
  if (d) [...d.decisions, ...d.needs_tasks, ...d.in_flight, ...d.blocked, ...d.done_today]
    .forEach((x) => { if (x.room) rooms.add(x.room); });
  [...rooms].sort().forEach((room) => box.append(viewButton(room, "room:" + room)));
  savedViews().forEach((view) => box.append(viewButton("✦ " + view, "search:" + view.toLowerCase())));
}
function renderActivity(d) {
  const items = [
    ...d.decisions.map((x) => ({title:x.question, meta:"Decision waiting · " + x.room, at:x.created, room:x.room})),
    ...d.needs_tasks.map((x) => ({title:x.title, meta:"Needs Kelvin · " + x.room, at:x.updated, room:x.room})),
    ...d.blocked.map((x) => ({title:x.title, meta:"Blocked · " + x.room, at:x.updated, room:x.room})),
    ...d.in_flight.map((x) => ({title:x.title, meta:x.status + " · " + x.room, at:x.updated, room:x.room})),
    ...d.done_today.map((x) => ({title:x.title, meta:"Done · " + x.room, at:x.updated, room:x.room}))
  ].sort((a,b) => (b.at || 0) - (a.at || 0)).slice(0, 12);
  const cards = items.map((item) => {
    const c = el("article", "", "timeline-item");
    c.dataset.room = item.room || "";
    c.dataset.search = (item.title + " " + item.meta).toLowerCase();
    c.append(el("span", relativeTime(item.at), "timeline-time"),
             el("span", "", "timeline-dot"));
    const body = el("div"); body.append(el("h3", item.title), el("p", item.meta, "meta"));
    c.append(body); return c;
  });
  fill("activity", cards, "No activity yet. The room is quiet.");
}
function applySearch() {
  const q = askQuery.trim().toLowerCase();
  const sectionForView = {needs:"needs", flight:"flight", blocked:"blocked", done:"done", partners:"presence"};
  document.querySelectorAll("[data-search]").forEach((card) => {
    let show = !q || card.dataset.search.includes(q);
    if (activeView.startsWith("room:"))
      show = show && card.dataset.room === activeView.slice(5);
    if (sectionForView[activeView])
      show = show && card.closest("section")?.querySelector("[id]")?.id === sectionForView[activeView];
    card.hidden = !show;
  });
}
function askRoom(raw) {
  const q = raw.trim().toLowerCase();
  askQuery = q; activeView = "all";
  const jumps = [
    [["decision","needs","approve","reject"], "needs-h", "needs"],
    [["blocked","stuck"], "blocked-h", "blocked"],
    [["flight","working","claimed"], "flight-h", "flight"],
    [["done","finished"], "done-h", "done"],
    [["partner","online","stale","who"], "presence-h", "partners"],
    [["automation","recipe"], "automation-h", "all"],
    [["catalogue","marketplace","skill"], "catalogue-h", "all"],
    [["public","moderation","report"], "moderation-h", "all"],
    [["pause","stop","emergency"], "stop-h", "all"],
    [["activity","waiting","timeline"], "activity-h", "all"]
  ];
  for (const [words, id, view] of jumps) {
    if (words.some((w) => q.includes(w))) {
      activeView = view; askQuery = "";
      renderViews(lastDashboard); applySearch();
      document.getElementById(id).scrollIntoView({behavior:"smooth"});
      setStatus("Showing " + document.getElementById(id).textContent + ".");
      return;
    }
  }
  renderViews(lastDashboard); applySearch();
  setStatus(q ? "Ask results for “" + raw.trim() + "”." : "Showing the whole room.");
  document.getElementById("activity-h").scrollIntoView({behavior:"smooth"});
}
async function load() {
  try {
    setStatus("Loading…");
    const midnight = new Date(); midnight.setHours(0, 0, 0, 0);
    const gen = generation;
    const d = await api("dashboard", {day_start: Math.floor(midnight.getTime() / 1000)});
    if (gen !== generation) return;  // forgotten/cleared while loading
    lastDashboard = d;
    $("summary").textContent = d.summary;
    renderCounts(d); renderOrbit(d.presence); renderViews(d); renderActivity(d);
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
    applySearch();
    await loadRecipes(gen);
    await loadCatalogue(gen);
    setStatus("Loaded " + new Date(d.generated_at * 1000).toLocaleTimeString() + ".");
  } catch (e) { clearDashboard(); setStatus(e.message); }
}
$("ask-form").addEventListener("submit", (e) => {
  e.preventDefault(); askRoom($("ask").value);
});
$("new-view").addEventListener("click", () => {
  const name = $("ask").value.trim();
  if (!name) {
    $("ask").focus();
    setStatus("Type an Ask search first, then save it as a view.");
    return;
  }
  const views = savedViews();
  if (!views.includes(name)) views.push(name);
  localStorage.setItem("kevoroom-views", JSON.stringify(views.slice(-12)));
  activeView = "search:" + name.toLowerCase(); askQuery = name.toLowerCase();
  renderViews(lastDashboard); applySearch();
  setStatus("Saved view: " + name + ".");
});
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
  c.append(el("h3", r.name + " — " + (r.enabled ? "enabled" : "disabled")));
  c.append(el("p", "When " + r.trigger + " then " + r.action + " · v" + r.version +
              " · max " + r.rate_limit + "/hour", "meta"));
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
    ? " · installed v" + item.installed_version : " · not installed";
  c.append(el("h3", item.name + " — " + item.kind + " v" + item.version + installed));
  c.append(el("p", item.description, "meta"));
  c.append(el("p", "Sandbox scopes: " + item.scopes.join(", ") +
              " · signer " + item.signer_fingerprint.slice(0, 19) + "…", "meta"));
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
    c.append(el("h3", "Pending post · " + m.room));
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
    c.append(el("h3", "Report · " + r.category + " · " + r.room));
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
    c.append(el("h3", "Join request · " + j.room));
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
    c.append(el("h3", "Appeal · " + a.action + " · " + a.room));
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
