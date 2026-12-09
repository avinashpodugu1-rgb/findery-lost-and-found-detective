"use strict";

const shell = document.querySelector("#shell");
const dialog = document.querySelector("#dialog");
const dialogContent = document.querySelector("#dialog-content");
const flash = document.querySelector("#flash");
const titles = { overview: "Overview", reports: "My reports", matches: "Matches",
  inbox: "Notifications", analytics: "Analytics", desk: "Pickup desk" };
const navIcons = { overview: "grid", reports: "file", matches: "search", inbox: "bell", analytics: "chart", desk: "box" };
const statusNames = { open: "Open", reserved: "Reserved", recovered: "Returned",
  candidate: "Potential match", verified: "Ready for pickup", expired: "Expired", superseded: "Conflicting claim" };
const displayDate = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric",
  hour: "numeric", minute: "2-digit" });
const displayFullDate = new Intl.DateTimeFormat(undefined, { dateStyle: "long", timeStyle: "short" });
const glyph = (name) => `<span class="icon i-${name}" aria-hidden="true"></span>`;
let boot;
let state;
let deskQueue = [];
let deskDisputes = [];
let analyticsData;
let page = "overview";
let reportKind = "lost";
let reportFilter = "all";
let reportStatus = "all";
let reportSearch = "";
let detectiveDraft;
let opener;
let flashTimeout;
let sessionChanging = false;
let refreshing = false;

function esc(value) {
  const chars = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "").replace(/[&<>"']/g, (char) => chars[char]);
}

async function api(url, data) {
  const options = data === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Findery": "1" },
    body: JSON.stringify(data),
  };
  const response = await fetch(url, options);
  const output = await response.json();
  if (!response.ok) {
    const error = new Error(output.error || "The request failed. Try again.");
    error.status = response.status;
    error.details = output;
    throw error;
  }
  return output;
}

function message(text) {
  flash.textContent = text;
  clearTimeout(flashTimeout);
  flashTimeout = setTimeout(() => { flash.textContent = ""; }, 5500);
}

function iconButton(action, label, icon) {
  return `<button type="button" class="icon-button" data-action="${action}" aria-label="${label}">${glyph(icon)}</button>`;
}

function button(action, label, theme = "", id = "", icon = "") {
  return `<button type="button" class="btn ${theme}" data-action="${action}"${id ? ` data-id="${esc(id)}"` : ""}>
    ${icon ? glyph(icon) : ""}${esc(label)}</button>`;
}

function brand() {
  return `<div class="brand"><span class="brand-mark">${glyph("search")}</span>
    <span><span class="brand-name">findery.</span><small>Campus lost &amp; found</small></span></div>`;
}

function date(epoch, full = false) {
  const value = new Date(epoch * 1000);
  return `<time datetime="${value.toISOString()}">${esc((full ? displayFullDate : displayDate).format(value))}</time>`;
}

function photo(report, identifier = report.id) {
  return report.has_photo
    ? `<img class="item-photo" src="/api/photos/${esc(identifier)}" width="160" height="160" alt="Photo of ${esc(report.title)}">`
    : `<div class="item-photo item-placeholder" aria-hidden="true">${glyph("box")}</div>`;
}

function tag(label, theme = "") {
  return `<span class="tag ${theme}">${esc(label)}</span>`;
}

function empty(title, body) {
  return `<div class="panel empty"><h3>${esc(title)}</h3><p>${esc(body)}</p></div>`;
}

function option(value, label) {
  return `<option value="${esc(value)}">${esc(label)}</option>`;
}

function renderAuth(signup = false) {
  if (boot?.hosted) {
    shell.innerHTML = `<main id="main" class="auth"><section class="auth-card panel">
      ${brand()}<h1>Open your judging demo</h1>
      <p class="meta">Your browser gets an isolated workspace with fictional campus cases.</p>
      <div class="form-actions">${button("sample", "Open sample cases")}</div>
      </section></main>`;
    return;
  }
  shell.innerHTML = `<main id="main" class="auth"><section class="auth-card panel">
    ${brand()}<h1>${signup ? "Create your account" : "Sign in"}</h1>
    <form data-form="${signup ? "signup" : "login"}">
      ${signup ? '<div class="field"><label for="name">Name</label><input id="name" name="name" autocomplete="name" minlength="2" maxlength="60" required></div>' : ""}
      <div class="field"><label for="username">Username</label><input id="username" name="username"
        autocomplete="username" minlength="3" maxlength="32" required></div>
      <div class="field"><label for="password">Password</label><input type="password" id="password" name="password"
        autocomplete="${signup ? "new-password" : "current-password"}" minlength="${signup ? 12 : 1}" maxlength="128" required>
        ${signup ? '<span class="hint">Use at least 12 characters.</span>' : ""}</div>
      <div class="form-error" role="alert"></div>
      <div class="form-actions"><button class="btn" type="submit">${signup ? "Create account" : "Sign in"}</button>
        ${button(signup ? "show-login" : "show-signup", signup ? "Back to sign in" : "Create account", "light")}
        ${boot?.demo ? button("sample", "Open sample cases", "light") : ""}</div>
    </form></section></main>`;
}

function renderShell() {
  const user = state.user;
  const initials = user.name.split(/\s+/).slice(0, 2).map((part) => Array.from(part)[0]).join("").toUpperCase();
  const nav = Object.keys(titles).filter((route) => route !== "desk" || user.role === "staff");
  shell.innerHTML = `<aside class="sidebar">
    ${brand()}
    <nav aria-label="Workspace">${nav.map((route) => `<button type="button" class="nav-item"
      data-action="navigate" data-id="${route}"${route === page ? ' aria-current="page"' : ""}>
      ${glyph(navIcons[route])}<span>${titles[route]}</span>
      ${route === "inbox" ? '<span class="tag nav-count" id="nav-count" hidden></span>' : ""}
      </button>`).join("")}</nav>
    <div class="sidebar-foot">
      <div class="desk-note"><strong>${esc(boot.desk.name)}</strong><span>${esc(boot.desk.location)}</span></div>
      <button type="button" class="side-action" data-action="logout">${glyph("exit")} Sign out</button>
    </div>
    </aside>
    <div class="workarea">
      <header class="topbar">
        <div class="top-context">${glyph("pin")} Campus Services</div>
        <div class="top-controls">
          ${boot.demo ? `<select id="demo-role" class="role-select" aria-label="Switch demo role">
              <option value="owner">Demo · Owner</option><option value="finder">Demo · Finder</option>
              <option value="desk">Demo · Desk</option></select>` : ""}
          <button type="button" class="icon-button" data-action="navigate" data-id="inbox" id="bell" aria-label="Notifications">
            ${glyph("bell")}<span class="indicator" id="indicator" hidden aria-hidden="true"></span></button>
          <div class="profile"><span class="avatar" aria-hidden="true">${esc(initials)}</span><span class="profile-name">${esc(user.name)}</span></div>
        </div>
      </header>
      <main class="content" id="main" tabindex="-1"></main>
    </div>`;
  const switcher = document.querySelector("#demo-role");
  if (switcher) {
    const demoRole = { avery: "owner", jordan: "finder", campusdesk: "desk" }[user.username];
    if (!demoRole) switcher.prepend(new Option("Switch demo role", ""));
    switcher.value = demoRole || "";
  }
}

function renderBadges() {
  const count = document.querySelector("#nav-count");
  count.hidden = !state.unread;
  count.textContent = state.unread;
  document.querySelector("#indicator").hidden = !state.unread;
  document.querySelector("#bell").setAttribute("aria-label", state.unread
    ? `Notifications, ${state.unread} unread` : "Notifications");
}

function activity(notices, expanded = false) {
  if (!notices.length) return empty("No activity yet", "New reports and recovery updates will appear here.");
  const icons = { report: "file", match: "search", verified: "check", recovered: "box" };
  const stories = expanded ? notices : notices.slice(0, 3);
  return `<ol class="panel activity">${stories.map((note) => `<li>
    <span class="event-icon ${esc(note.kind)}">${glyph(icons[note.kind] || "bell")}</span>
    <div><strong>${esc(note.title)}</strong><p>${esc(note.body)}</p>${date(note.created)}</div>
    ${note.seen ? "" : '<span class="dot" role="img" aria-label="Unread"></span>'}
  </li>`).join("")}</ol>`;
}

function matchCard(match) {
  let action = button("review", "Review match", "", match.id);
  if (match.status === "verified") action = button("pickup", "View pickup code", "", match.id);
  if (match.status === "recovered") action = "";
  if (match.status === "expired") action = button("report-detail", "View report", "light", match.lost_id);
  return `<article class="panel match-card">
    ${photo(match, match.lost_id)}
    <div class="match-body">
      <div class="tags">${match.status === "candidate" ? tag(`${match.score}% match score`, "score")
        : tag(statusNames[match.status], "score")}${tag(match.category, "neutral")}</div>
      <h3>${esc(match.title)}</h3>
      <div class="row meta">${glyph("pin")} Found near ${esc(match.found_zone)}</div>
      ${match.status === "candidate" ? `<p class="meta match-reason">${esc(matchReasons(match.evidence).slice(0, 3).join(" · "))}</p>` : ""}
      ${action ? `<div class="card-action">${action}</div>` : ""}
    </div></article>`;
}

function reportRow(report) {
  return `<article class="panel report-row">${photo(report)}
    <div class="report-body"><div class="tags">${tag(report.kind === "lost" ? "Lost" : "Found", report.kind === "lost" ? "amber" : "")}
      ${tag(statusNames[report.state], "neutral")}</div><h2>${esc(report.title)}</h2>
      <div class="row meta">${esc(report.zone)} <span aria-hidden="true">·</span> ${date(report.event_at)}</div>
    </div>${button("report-detail", "Details", "light small", report.id)}</article>`;
}

function overview() {
  const activeMatches = state.matches.filter((match) => ["candidate", "verified"].includes(match.status));
  const stats = [
    ["file", "Active reports", state.reports.filter((report) => ["open", "reserved"].includes(report.state)).length, ""],
    ["search", "Potential matches", activeMatches.filter((match) => match.status === "candidate").length, "warm"],
    ["check", "Items returned", state.reports.filter((report) => report.state === "recovered").length, "sage"],
  ];
  return `<section class="hero" aria-labelledby="hero-heading">
    <div class="radar" aria-hidden="true"><div class="radar-grid"></div><div class="radar-rings">
      <div class="radar-sweep"></div><div class="radar-center">${glyph("search")}</div>
      <span class="beacon one"></span><span class="beacon two"></span><span class="beacon three"></span>
    </div></div>
    <div class="hero-copy"><div class="eyeline"><span class="dot"></span> Campus-wide matching</div>
      <h1 id="hero-heading">Lost something?<br><span>Let’s find it.</span></h1>
      <p>Report an item and Findery looks for matches while you get on with your day.</p>
      <div class="hero-actions">${button("new-lost", "Report a lost item", "pale", "", "plus")}
        ${button("new-found", "Report a found item", "hero-outline")}
        ${button("detective", "Ask the Detective", "hero-outline", "", "search")}</div>
    </div></section>
    <section class="stats" aria-label="Your case counts">
      ${stats.map(([icon, label, count, theme]) => `<div class="stat"><span class="stat-icon ${theme}">${glyph(icon)}</span>
        <div><span class="stat-label">${label}</span><strong>${count}</strong></div></div>`).join("")}
  </section>
    ${boot.hosted ? '<p class="hosting-note meta"><strong>Judging demo</strong> · Use fictional details. To claim the seeded bottle, answer “white mountain sticker” and “violet triangle.”</p>' : ""}
    <div class="dashboard-grid">
      <section><div class="section-head"><h2>Matches to review</h2>${button("navigate", "View matches", "light small", "matches")}</div>
        ${activeMatches.length ? matchCard(activeMatches[0]) : empty("No open matches", "Findery will notify you when it finds a candidate.")}
        <div class="section-head space-top"><h2>My reports</h2>${button("navigate", "View reports", "light small", "reports")}</div>
        <div class="report-list">${state.reports.length ? reportRow(state.reports[0])
          : empty("No reports yet", "Report a lost or found item to start.")}</div>
      </section>
      <section><div class="section-head"><h2>Case activity</h2>${button("navigate", "Inbox", "light small", "inbox")}</div>
        ${activity(state.notices)}</section>
    </div>`;
}

function pageHead(title, summary, actions = "") {
  return `<header class="page-head"><div><h1>${title}</h1><p>${summary}</p></div>${actions}</header>`;
}

function reportResults() {
  const search = reportSearch.trim().toLocaleLowerCase();
  const rows = state.reports.filter((report) => (reportFilter === "all" || report.kind === reportFilter)
    && (reportStatus === "all" || report.state === reportStatus)
    && [report.title, report.description, report.zone, report.category].some((value) => value.toLocaleLowerCase().includes(search)));
  return rows.map(reportRow).join("") || empty("No matching reports", "Change a filter or file a new lost or found report.");
}

function reports() {
  return `${pageHead("My reports", "Track your lost and found items through pickup.",
    `<div class="page-actions">${button("new-lost", "Report lost", "", "", "plus")}
    ${button("new-found", "Report found", "light")}${button("detective", "Ask the Detective", "light")}</div>`)}
    <div class="report-filters space-below">
      <div><label for="report-search">Search reports</label><input id="report-search" type="search"
         placeholder="Item, description, or zone" value="${esc(reportSearch)}"></div>
      <div><label for="filter">Report type</label>
      <select id="filter"><option value="all">All reports</option><option value="lost">Lost items</option><option value="found">Found items</option></select>
      </div><div><label for="report-status">Status</label><select id="report-status">
        <option value="all">All statuses</option>
        ${["open", "reserved", "recovered", "expired"].map((item) => option(item, statusNames[item])).join("")}
      </select></div>
    </div>
    <div id="report-results" class="report-list" aria-live="polite">${reportResults()}</div>`;
}

function matches() {
  return `${pageHead("Matches", "Review the evidence, verify ownership, and find your pickup details.")}
    <div class="matches-list">${state.matches.map(matchCard).join("") ||
      empty("No matches yet", "You’ll get a notification when a report matches one of your lost items.")}</div>`;
}

function inbox() {
  return `${pageHead("Notifications", "Match alerts and recovery updates for your reports.",
    state.unread ? button("mark-read", "Mark all as read", "light") : "")}
    ${activity(state.notices, true)}`;
}

function desk() {
  const queue = deskQueue.map((entry) => `<article class="panel queue-row">${photo(entry, entry.found_id)}
    <div class="queue-body">${tag(statusNames[entry.status], entry.status === "verified" ? "amber" : "score")}
      <h2>${esc(entry.title)}</h2><p class="meta">Claimant ${esc(entry.owner)} · Finder ${esc(entry.finder)}</p>
      <p class="meta">${entry.recovered ? "Returned" : "Verified"} ${date(entry.recovered || entry.verified)}</p></div>
    ${entry.status === "verified" ? button("recover", "Confirm pickup", "", entry.id) : ""}</article>`);
  const disputes = deskDisputes.map((entry) => `<article class="panel queue-row">
    <div class="queue-body">${tag(entry.decision ? entry.decision === "approve" ? "Approved" : "Denied" : "Awaiting review", "amber")}
      <h2>${esc(entry.item)}</h2><p class="meta">Claimant ${esc(entry.claimant)} · ${date(entry.created)}</p>
      ${entry.decision ? `<p class="meta">${esc(entry.note)}</p>` : ""}</div>
    ${entry.decision ? "" : button("desk-review", "Open review", "light", entry.id)}</article>`);
  return `${pageHead("Pickup desk", "Check pickup codes and review ownership disputes.")}
    <section aria-labelledby="desk-pickups"><div class="section-head"><h2 id="desk-pickups">Pickups</h2></div>
      <div class="queue-list">${queue.join("") || empty("No verified pickups", "Reservations appear once an owner passes verification.")}</div>
    </section>
    <section class="space-top" aria-labelledby="desk-disputes"><div class="section-head"><h2 id="desk-disputes">Ownership reviews</h2></div>
      <div class="queue-list">${disputes.join("") || empty("No ownership reviews", "Requests appear when a claimant asks the desk for help.")}</div>
    </section>`;
}

function analyticsPage() {
  if (!analyticsData) return empty("Analytics unavailable", "Reload the analytics to try again.");
  const { totals, categories, scope } = analyticsData;
  const elapsed = totals.average_seconds === null ? "—" : totals.average_seconds < 3600
    ? `${Math.round(totals.average_seconds / 60)} min` : `${(totals.average_seconds / 3600).toFixed(1)} h`;
  const cards = [["Lost reports", totals.lost], ["Found reports", totals.found], ["Successful recoveries", totals.recovered],
    ["Recovery rate", totals.rate === null ? "—" : `${totals.rate}%`], ["Average recovery time", elapsed],
    ["Pending pickups", totals.pending], ["Unsuccessful matches", totals.unsuccessful], ["Expired reports", totals.expired],
    ["Pending reviews", totals.reviews_pending]];
  return `${pageHead(scope === "campus" ? "Campus recovery analytics" : "Your recovery analytics",
    "Recovery rate is returned lost reports divided by lost reports filed. Average recovery time runs from loss to pickup.")}
    <dl class="stats analytics-stats">${cards.map(([label, value]) => `<div class="stat"><div>
      <dt class="stat-label">${label}</dt><dd>${value}</dd></div></div>`).join("")}</dl>
    <section aria-labelledby="categories-heading"><div class="section-head"><h2 id="categories-heading">By category</h2></div>
    ${categories.length ? `<div class="panel table-wrap"><table aria-labelledby="categories-heading">
      <thead><tr><th scope="col">Category</th><th scope="col">Lost</th><th scope="col">Found</th>
      <th scope="col">Returned</th><th scope="col">Expired</th></tr></thead>
      <tbody>${categories.map((entry) => `<tr><th scope="row">${esc(entry.category)}</th><td>${entry.lost}</td>
        <td>${entry.found}</td><td>${entry.recovered}</td><td>${entry.expired}</td></tr>`).join("")}</tbody>
      </table></div>` : empty("No reports yet", "Category totals appear when items are reported.")}</section>`;
}

function renderPage(focus = false) {
  const content = document.querySelector("#main");
  const pages = { overview, reports, matches, inbox, desk, analytics: analyticsPage };
  const progress = state.queued ? `<p class="status-line" role="status">Checking open reports for potential matches…</p>` : "";
  content.innerHTML = progress + pages[page]();
  document.title = `${titles[page]} | Findery`;
  document.querySelectorAll(".nav-item").forEach((item) => {
    if (item.dataset.id === page) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  const filter = document.querySelector("#filter");
  if (filter) filter.value = reportFilter;
  const status = document.querySelector("#report-status");
  if (status) status.value = reportStatus;
  renderBadges();
  if (focus) {
    content.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
}

async function refresh(render = true) {
  const requested = state?.user.id;
  const next = await api("/api/state");
  if (requested && (state?.user.id !== requested || next.user.id !== requested)) return;
  state = next;
  if (page === "desk") {
    const result = await api("/api/desk");
    if (state?.user.id !== next.user.id) return;
    deskQueue = result.queue;
    deskDisputes = result.disputes;
  }
  if (page === "analytics") analyticsData = await api("/api/analytics");
  if (render) renderPage();
}

async function enter(initial = "overview") {
  page = initial;
  state = await api("/api/state");
  if (initial === "desk") ({ queue: deskQueue, disputes: deskDisputes } = await api("/api/desk"));
  renderShell();
  renderPage();
}

function openDialog(title, body) {
  const focus = !dialog.open;
  if (focus) opener = document.activeElement;
  dialogContent.innerHTML = `<header class="dialog-head"><h2 id="dialog-title" tabindex="-1">${esc(title)}</h2>
    ${iconButton("close", "Close dialog", "close")}</header>${body}`;
  if (focus) dialog.showModal();
  document.querySelector("#dialog-title").focus();
}

function closeDialog() {
  if (dialog.open) dialog.close();
}

dialog.addEventListener("close", () => {
  if (dialog.open) return;
  dialogContent.replaceChildren();
  if (opener?.isConnected) opener.focus();
  else document.querySelector("#main")?.focus();
});

function localNow() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function openReport(kind, draft = null) {
  reportKind = kind;
  const isFound = kind === "found";
  openDialog(isFound ? "Report a found item" : "Report a lost item", `
    ${draft ? `<p class="draft-note">Draft prepared. ${esc(draft.explanation)} Review the fields before filing.</p>` : ""}
    <form data-form="report">
    <div class="form-grid">
      <div class="full"><label for="title">Item name</label>
        <input id="title" name="title" placeholder="e.g. Forest green water bottle" minlength="3" maxlength="80" required></div>
      <div><label for="category">Category</label><select required name="category" id="category">
        <option value="">Choose category</option>${Object.keys(boot.categories).map((category) => option(category, category)).join("")}</select></div>
      <div><label for="zone">Campus zone</label><select required name="zone" id="zone">
        <option value="">Choose zone</option>${boot.zones.map((zone) => option(zone, zone)).join("")}</select></div>
      <div class="full"><label for="event_at">When was it ${isFound ? "found" : "last seen"}?</label>
        <input type="datetime-local" id="event_at" name="event_at" value="${localNow()}" max="${localNow()}" required></div>
      <div class="full"><label for="description">Description</label><textarea rows="3" id="description" name="description"
        minlength="12" maxlength="700" aria-describedby="description-help" required></textarea>
        <span class="hint" id="description-help">Include color, material, and distinctive details. Keep private answers, contact details, and ID numbers out of this field.</span></div>
      <div class="full"><label for="photo">Photo (optional)</label><input type="file" id="photo" name="photo"
        accept="image/jpeg,image/png,image/webp" aria-describedby="photo-help">
        <span class="hint" id="photo-help">JPG, PNG, or WebP up to 8 MB. Crop or cover sensitive details before uploading.</span></div>
      ${isFound ? '<div id="private-fields" class="full"></div>' : ""}
    </div><div class="form-error" role="alert"></div>
    <div class="form-actions">${button("close", "Cancel", "light")}<button type="submit" class="btn">File report</button></div></form>`);
  if (draft) {
    for (const field of ["title", "category", "zone", "description"]) {
      document.getElementById(field).value = draft[field];
    }
    document.querySelector("#event_at").value = localTimestamp(draft.event_at);
    if (isFound) privateQuestions(draft.category);
  }
}

function localTimestamp(epoch) {
  const target = new Date(epoch * 1000);
  return new Date(target.getTime() - target.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function startDetective() {
  detectiveDraft = null;
  openDialog("Lost Item Detective", `<p>Tell me what happened. I’ll prepare an editable report for you to review.</p>
    <form data-form="detective-first"><div class="field"><label for="detective-kind">What happened?</label>
      <select id="detective-kind" name="kind"><option value="lost">I lost an item</option>
      <option value="found">I found an item</option></select></div>
      <div class="field"><label for="detective-item">What is the item?</label>
      <input id="detective-item" name="item" minlength="3" maxlength="80" required></div>
      <div class="field"><label for="detective-appearance">What does it look like?</label>
      <textarea id="detective-appearance" name="appearance" rows="3" minlength="12" maxlength="300" required></textarea>
      <span class="hint">Describe the material, color, and shape. Keep ID numbers and private details out.</span></div>
      <div class="form-error" role="alert"></div>
      <div class="form-actions"><button type="submit" class="btn">Continue</button></div>
    </form>`);
}

function detectiveContext() {
  openDialog("Add the campus details", `<p>Where and when did you last see or find it?</p>
    <form data-form="detective-second"><div class="form-grid">
      <div><label for="detective-zone">Campus zone</label><select id="detective-zone" name="zone" required>
        <option value="">Choose zone</option>${boot.zones.map((zone) => option(zone, zone)).join("")}</select></div>
      <div><label for="detective-time">Incident date and time</label>
        <input id="detective-time" type="datetime-local" name="event_at" value="${localNow()}" max="${localNow()}" required></div>
      <div class="full"><label for="detective-detail">Anything else that could help? (optional)</label>
        <textarea id="detective-detail" name="detail" rows="3" maxlength="250"></textarea></div></div>
      <div class="form-error" role="alert"></div>
      <div class="form-actions"><button type="submit" class="btn">Prepare report</button></div></form>`);
}

function privateQuestions(category) {
  const fields = document.querySelector("#private-fields");
  if (!fields) return;
  const questions = boot.categories[category];
  if (!questions) {
    fields.replaceChildren();
    return;
  }
  fields.innerHTML = `<fieldset><legend>Private ownership questions</legend>
    <p>Choose two details only the owner is likely to know. Accepted answers stay private. Put alternate phrasings on separate lines.</p>
    ${[0, 1].map((slot) => `<div class="field">
      <label for="question-${slot}">Question ${slot + 1}</label>
      <select name="question-${slot}" id="question-${slot}">
        ${questions.map((question, index) => option(index, question)).join("")}</select>
      <label for="proof-${slot}">Accepted answer ${slot + 1}</label>
      <textarea name="proof-${slot}" id="proof-${slot}" rows="2" minlength="4" maxlength="240" required></textarea>
    </div>`).join("")}</fieldset>`;
  document.querySelector("#question-1").value = "1";
}

function reportDetail(id) {
  const entry = state.reports.find((report) => report.id === id);
  if (!entry) return;
  openDialog(entry.title, `${photo(entry)}
    <div class="tags">${tag(entry.kind === "lost" ? "Lost" : "Found", "neutral")}
      ${tag(entry.category)}${tag(statusNames[entry.state])}</div>
    <p>${esc(entry.description)}</p><p>${esc(entry.zone)} · ${date(entry.event_at, true)}</p>
    ${entry.state === "expired" ? `<p>This report is no longer included in new matching.</p>
    <div class="form-actions">${button("renew", "Renew for 30 days", "", id)}</div>` : ""}`);
}

function matchReasons(signals) {
  const descriptions = { description: signals.semantic == null ? "Similar description" : "Similar item meaning",
    photo: signals.vision == null ? "Similar photo details" : "Similar visual features",
    location: signals.location === 100 ? "Same campus zone" : "Nearby campus zones",
    time: "Compatible incident times" };
  return Object.keys(descriptions).filter((key) => signals[key] !== null && signals[key] >= 55)
    .map((key) => descriptions[key]);
}

function review(id) {
  const match = state.matches.find((entry) => entry.id === id);
  if (!match) return;
  const labels = { description: "Description similarity", photo: "Photo similarity",
    location: "Location similarity", time: "Time compatibility" };
  openDialog(match.title, `<div class="tags">${tag(`${match.score}% match score`, "score")}</div>
    <p>A report for this category was filed near ${esc(match.found_zone)}. Answer two private questions to claim it.</p>
    <dl class="evidence-list">${Object.entries(labels).map(([key, label]) => {
      const score = match.evidence[key];
      return `<div><dt>${label}</dt><dd>${score === null ? "Unavailable" : `${score}%`}</dd></div>`;
    }).join("")}</dl>
    <p>${match.evidence.semantic != null || match.evidence.vision != null
      ? "Pretrained features contribute to this evidence score." : "This score uses the available description, image, time, and place evidence."}
      ${match.evidence.photo === null ? "No photo pair was available, so the remaining signals carry the score." : ""}</p>
    ${match.evidence.conflicting_details?.length ? `<p><strong>Conflicting details</strong> ${esc(match.evidence.conflicting_details.join(", "))}.</p>` : ""}
    ${match.failures >= 3 ? "<p>The automatic ownership check is locked. You can ask the desk to review your claim.</p>" : ""}
    ${match.review_status === "pending" ? "<p>Your desk review is pending.</p>" : ""}
    ${match.review_status === "deny" ? "<p>The desk denied the review. See your notifications for the reason.</p>" : ""}
    <div class="form-actions">
      ${match.status === "candidate" && match.review_status !== "pending" ? button("dismiss", "Dismiss match", "light", id) : ""}
      ${!match.review_status && ["candidate", "superseded"].includes(match.status)
        ? button("dispute", "Request desk review", "light", id) : ""}
      ${match.status === "candidate" && match.failures < 3 ? button("claim", "Verify ownership", "", id) : ""}
    </div>`);
}

function requestDeskReview(id) {
  openDialog("Request an ownership review", `<p>Tell the desk what makes you believe this item is yours. Bring any supporting evidence to the desk.</p>
    <form data-form="dispute" data-id="${esc(id)}"><label for="review-reason">Reason for review</label>
      <textarea id="review-reason" name="reason" minlength="12" maxlength="500" rows="4" required></textarea>
      <div class="form-error" role="alert"></div>
      <div class="form-actions"><button type="submit" class="btn">Send to desk</button></div></form>`);
}

function deskReview(id) {
  const item = deskDisputes.find((entry) => entry.id === id && !entry.decision);
  if (!item) return;
  openDialog("Review ownership request", `<p><strong>${esc(item.claimant)}</strong> · ${esc(item.item)}</p><p>${esc(item.reason)}</p>
    <form data-form="resolve" data-id="${esc(id)}"><div class="field"><label for="decision">Decision</label>
      <select id="decision" name="decision" required><option value="">Choose decision</option>
        <option value="approve">Approve after checking evidence</option><option value="deny">Deny ownership request</option></select></div>
      <div class="field"><label for="decision-note">Reason shared with claimant</label>
        <textarea id="decision-note" name="note" minlength="12" maxlength="500" rows="4" required></textarea></div>
      <label class="inline-check"><input type="checkbox" name="replace_hold"> Cancel an existing pickup if this approval replaces it</label>
      <div class="form-error" role="alert"></div>
      <div class="form-actions"><button type="submit" class="btn">Record decision</button></div></form>`);
}

async function claim(id) {
  const checks = await api(`/api/matches/${id}/questions`);
  openDialog("Verify ownership", `<p id="attempt-count">${checks.remaining} attempts remaining. Both answers must match.</p>
    <form data-form="claim" data-id="${esc(id)}">
      ${checks.questions.map((question, index) => `<div class="field"><label for="answer-${index}">${esc(question)}</label>
        <input name="answer-${index}" id="answer-${index}" autocomplete="off" maxlength="120" required></div>`).join("")}
      <div class="form-error" role="alert"></div>
      <div class="form-actions">${button("review", "Back to evidence", "light", id)}<button type="submit" class="btn">Check answers</button></div>
    </form>`);
}

function pickup(id) {
  const match = state.matches.find((row) => row.id === id && row.status === "verified");
  if (!match) return;
  openDialog("Ready for pickup", `<p>Show this code to staff when collecting <strong>${esc(match.title)}</strong>.</p>
    <code class="pickup-code">${esc(match.pickup_code)}</code>
    <p><strong>${esc(boot.desk.name)}</strong><br>${esc(boot.desk.location)}<br>${esc(boot.desk.hours)}</p>`);
}

function recover(id) {
  const match = deskQueue.find((row) => row.id === id && row.status === "verified");
  if (!match) return;
  openDialog("Confirm pickup", `<p>Confirm you have ${esc(match.title)} at the desk. Ask ${esc(match.owner)} for their pickup code.</p>
    <form data-form="recover" data-id="${esc(id)}"><label for="code">Pickup code</label>
      <input id="code" name="code" autocomplete="off" minlength="8" maxlength="8" required>
      <div class="form-error" role="alert"></div>
      <div class="form-actions">${button("close", "Cancel", "light")}<button type="submit" class="btn">Record return</button></div>
    </form>`);
}

async function normalizePhoto(file) {
  if (!file?.size) return null;
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 8 * 1024 * 1024) {
    throw new Error("Choose a JPG, PNG, or WebP photo under 8 MB.");
  }
  let image;
  try {
    image = await createImageBitmap(file);
  } catch {
    throw new Error("This photo could not be opened. Try a different file.");
  }
  try {
    if (image.width * image.height > 32_000_000) throw new Error("Reduce the photo to 32 megapixels or less.");
    const size = boot.photo_size;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = size;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    const scale = size / Math.max(image.width, image.height);
    const width = Math.round(image.width * scale);
    const height = Math.round(image.height * scale);
    context.fillStyle = "#ecefeb";
    context.fillRect(0, 0, size, size);
    context.drawImage(image, (size - width) / 2, (size - height) / 2, width, height);
    const rgba = context.getImageData(0, 0, size, size).data;
    const rgb = new Uint8Array(size * size * 3);
    for (let source = 0, target = 0; source < rgba.length; source += 4, target += 3) {
      rgb[target] = rgba[source];
      rgb[target + 1] = rgba[source + 1];
      rgb[target + 2] = rgba[source + 2];
    }
    let binary = "";
    for (let offset = 0; offset < rgb.length; offset += 8192) {
      binary += String.fromCharCode(...rgb.subarray(offset, offset + 8192));
    }
    return btoa(binary);
  } finally {
    image.close();
  }
}

async function submitReport(form) {
  const fields = new FormData(form);
  const when = new Date(fields.get("event_at"));
  if (Number.isNaN(when.valueOf())) throw new Error("Enter a valid date and time.");
  const payload = {
    kind: reportKind, title: fields.get("title"), category: fields.get("category"),
    zone: fields.get("zone"), description: fields.get("description"),
    event_at: Math.floor(when.valueOf() / 1000), photo: await normalizePhoto(fields.get("photo")),
    confirm_duplicate: form.dataset.confirmDuplicate === "true",
  };
  if (reportKind === "found") payload.questions = [0, 1].map((slot) => ({
    index: Number(fields.get(`question-${slot}`)), answer: fields.get(`proof-${slot}`),
  }));
  await api("/api/reports", payload);
  closeDialog();
  reportFilter = "all";
  page = "reports";
  await refresh();
  message("Report filed. Findery will check for matches automatically.");
}

async function handleSubmit(form) {
  const fields = new FormData(form);
  const action = form.dataset.form;
  const id = form.dataset.id;
  if (action === "report") return submitReport(form);
  if (action === "detective-first") {
    detectiveDraft = Object.fromEntries(fields);
    return detectiveContext();
  }
  if (action === "detective-second") {
    const data = Object.fromEntries(fields);
    const draft = await api("/api/detective", { ...detectiveDraft, ...data,
      event_at: Math.floor(new Date(data.event_at).valueOf() / 1000) });
    detectiveDraft = null;
    return openReport(draft.kind, draft);
  }
  if (action === "dispute" || action === "resolve") {
    const path = action === "dispute" ? `/api/matches/${id}/dispute` : `/api/disputes/${id}/resolve`;
    const data = Object.fromEntries(fields);
    if (action === "resolve") data.replace_hold = fields.has("replace_hold");
    await api(path, data);
    closeDialog();
    await refresh();
    return message(action === "dispute" ? "Review request sent to the desk." : "Decision recorded. The claimant was notified.");
  }
  if (action === "login" || action === "signup") {
    await api(`/api/${action}`, Object.fromEntries(fields));
    sessionStorage.removeItem("findery-signed-out");
    return enter();
  }
  if (action === "claim") {
    const answers = [fields.get("answer-0"), fields.get("answer-1")];
    const result = await api(`/api/matches/${id}/verify`, { answers });
    if (!result.verified) {
      const text = result.remaining
        ? `Those answers did not match. ${result.remaining} ${result.remaining === 1 ? "attempt" : "attempts"} remaining.`
        : "This claim is now locked. Contact the Campus Services Desk for help.";
      document.querySelector("#attempt-count").hidden = true;
      if (!result.remaining) {
        state.matches.find((match) => match.id === id).failures = 3;
        form.querySelectorAll("input").forEach((input) => { input.disabled = true; });
        form.querySelector('[type="submit"]').remove();
      }
      throw new Error(text);
    }
    await refresh();
    pickup(id);
    message("Ownership verified. The pickup code is ready.");
  }
  if (action === "recover") {
    await api(`/api/matches/${id}/recover`, { code: fields.get("code") });
    closeDialog();
    await refresh();
    message("Return recorded. The owner and finder were notified.");
  }
}

async function switchDemo(role) {
  if (sessionChanging) return;
  sessionChanging = true;
  try {
    await api("/api/demo", { role });
    sessionStorage.removeItem("findery-signed-out");
    reportFilter = "all";
    reportStatus = "all";
    reportSearch = "";
    flash.textContent = "";
    await enter(role === "desk" ? "desk" : "overview");
  } finally {
    sessionChanging = false;
  }
}

async function clickAction(action, id) {
  switch (action) {
    case "navigate":
      page = id;
      if (id === "desk") ({ queue: deskQueue, disputes: deskDisputes } = await api("/api/desk"));
      if (id === "analytics") analyticsData = await api("/api/analytics");
      renderPage(true);
      break;
    case "new-lost": openReport("lost"); break;
    case "new-found": openReport("found"); break;
    case "detective": startDetective(); break;
    case "report-detail": reportDetail(id); break;
    case "review": review(id); break;
    case "dispute": requestDeskReview(id); break;
    case "desk-review": deskReview(id); break;
    case "dismiss":
      await api(`/api/matches/${id}/dismiss`, {});
      closeDialog();
      await refresh();
      message("Match dismissed.");
      break;
    case "renew":
      await api(`/api/reports/${id}/renew`, {});
      closeDialog();
      await refresh();
      message("Report renewed. Findery will check for matches again.");
      break;
    case "claim": await claim(id); break;
    case "pickup": pickup(id); break;
    case "recover": recover(id); break;
    case "close": closeDialog(); break;
    case "mark-read":
      await api("/api/notices/read", {});
      await refresh();
      document.querySelector("#main").focus();
      break;
    case "logout":
      sessionChanging = true;
      try {
        await api("/api/logout", {});
        sessionStorage.setItem("findery-signed-out", "1");
        state = null;
        renderAuth();
      } finally {
        sessionChanging = false;
      }
      break;
    case "show-signup": renderAuth(true); document.querySelector("#name").focus(); break;
    case "show-login": renderAuth(); document.querySelector("#username").focus(); break;
    case "sample": await switchDemo("owner"); break;
  }
}

document.addEventListener("click", async (event) => {
  const control = event.target.closest("button[data-action]");
  if (!control) return;
  try {
    await clickAction(control.dataset.action, control.dataset.id);
  } catch (error) {
    message(error.message);
  }
});

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!form.dataset.form) return;
  event.preventDefault();
  const submit = form.querySelector('button[type="submit"]');
  if (!submit || submit.disabled) return;
  const errors = form.querySelector(".form-error");
  errors.textContent = "";
  submit.disabled = true;
  try {
    await handleSubmit(form);
  } catch (error) {
    if (errors.isConnected && error.details?.duplicate && form.dataset.form === "report") {
      errors.textContent = `“${error.details.duplicate.title}” is already open. Select File anyway only if this is a separate item.`;
      form.dataset.confirmDuplicate = "true";
      submit.textContent = "File anyway";
    } else if (errors.isConnected) errors.textContent = error.message;
    else message(error.message);
  } finally {
    if (submit.isConnected) submit.disabled = false;
  }
});

document.addEventListener("change", async (event) => {
  const control = event.target;
  if (control.id === "category") privateQuestions(control.value);
  if (control.id === "filter") {
    reportFilter = control.value;
    document.querySelector("#report-results").innerHTML = reportResults();
  }
  if (control.id === "report-status") {
    reportStatus = control.value;
    document.querySelector("#report-results").innerHTML = reportResults();
  }
  if (control.id === "demo-role") {
    control.disabled = true;
    try {
      await switchDemo(control.value);
      document.querySelector("#main").focus();
    } catch (error) {
      message(error.message);
    } finally {
      control.disabled = false;
    }
  }
});

document.addEventListener("input", (event) => {
  const control = event.target;
  if (control.id === "report-search") {
    reportSearch = control.value;
    document.querySelector("#report-results").innerHTML = reportResults();
  }
  const form = control.closest('form[data-form="report"]');
  if (form?.dataset.confirmDuplicate) {
    delete form.dataset.confirmDuplicate;
    form.querySelector('[type="submit"]').textContent = "File report";
    form.querySelector(".form-error").textContent = "";
  }
});

async function checkUpdates() {
  if (!state || sessionChanging || refreshing || document.hidden || dialog.open) return;
  const before = state;
  const deskStatus = JSON.stringify([deskQueue, deskDisputes]);
  refreshing = true;
  try {
    await refresh(false);
    if (!state || sessionChanging) return;
    renderBadges();
    const deskChanged = page === "desk" && deskStatus !== JSON.stringify([deskQueue, deskDisputes]);
    if (deskChanged || state.notices[0]?.id !== before.notices[0]?.id || state.queued !== before.queued) {
      const current = document.activeElement;
      const hasControl = document.querySelector("#main").contains(current) && current.id !== "main";
      if (!hasControl) renderPage();
      if (state.notices[0]?.kind === "match" && state.notices[0]?.id !== before.notices[0]?.id) {
        message("Findery identified a potential match. Check your notifications.");
      }
    }
  } catch (error) {
    if (error.status === 401 && !sessionChanging) {
      state = null;
      renderAuth();
      message("Your session ended. Sign in again.");
    }
  } finally {
    refreshing = false;
  }
}

async function start() {
  try {
    boot = await api("/api/bootstrap");
    if (boot.user) await enter(boot.user.role === "staff" ? "desk" : "overview");
    else if (boot.demo && !sessionStorage.getItem("findery-signed-out")) await switchDemo("owner");
    else renderAuth();
    setInterval(checkUpdates, 3000);
  } catch (error) {
    shell.innerHTML = `<main class="auth" id="main"><div class="auth-card panel"><h1>Findery could not load</h1>
      <p>${esc(error.message)} Refresh this page to try again.</p></div></main>`;
  }
}

start();
