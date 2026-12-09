import { brand, button, date, empty, esc, glyph, matchReasons, option, photo, statusNames, tag } from "./ui.js";

export const titles = { overview: "Overview", reports: "My reports", matches: "Matches",
  inbox: "Notifications", analytics: "Analytics", desk: "Pickup desk" };
const navIcons = { overview: "grid", reports: "file", matches: "search", inbox: "bell", analytics: "chart", desk: "box" };

const signupName = '<div class="field"><label for="name">Name</label><input id="name" name="name" autocomplete="name" minlength="2" maxlength="60" required></div>';
const signupPasswordHint = '<span class="hint" id="password-hint">Use at least 12 characters.</span>';

function accountForm(signup, demo) {
  const title = signup ? "Create your account" : "Sign in";
  const submit = signup ? "Create account" : "Sign in";
  const alternate = signup
    ? button("show-login", "Back to sign in", "light")
    : button("show-signup", "Create account", "light");
  return `<h1>${title}</h1>
    <form data-form="${signup ? "signup" : "login"}">
      ${signup ? signupName : ""}
      <div class="field"><label for="username">Username</label><input id="username" name="username"
        autocomplete="username" minlength="3" maxlength="32" required></div>
      <div class="field"><label for="password">Password</label><input type="password" id="password" name="password"
        autocomplete="${signup ? "new-password" : "current-password"}" minlength="${signup ? 12 : 1}" maxlength="128"
        ${signup ? 'aria-describedby="password-hint"' : ""} required>
        ${signup ? signupPasswordHint : ""}</div>
      <div class="form-error" role="alert"></div>
      <div class="form-actions"><button class="btn" type="submit">${submit}</button>
        ${alternate}${demo ? button("sample", "Open sample cases", "light") : ""}</div>
    </form>`;
}

export function authPage(boot, signup) {
  const body = boot?.hosted
    ? `<h1>Open your judging demo</h1>
      <p class="meta">Your browser gets an isolated workspace with fictional campus cases.</p>
      <div class="form-actions">${button("sample", "Open sample cases")}</div>`
    : accountForm(signup, boot?.demo);
  return `<main id="main" class="auth" tabindex="-1"><section class="auth-card panel">
    ${brand()}${body}</section></main>`;
}

export function workspace(boot, user, page) {
  const initials = user.name.split(/\s+/).slice(0, 2).map((part) => Array.from(part)[0]).join("").toUpperCase();
  const nav = Object.keys(titles).filter((route) => route !== "desk" || user.role === "staff");
  return `<aside class="sidebar">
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
}

function activity(notices, expanded = false) {
  if (!notices.length) return empty("No activity yet", "New reports and recovery updates will appear here.", expanded ? 2 : 3);
  const icons = { report: "file", match: "search", verified: "check", recovered: "box" };
  const stories = expanded ? notices : notices.slice(0, 3);
  return `<ol class="panel activity">${stories.map((note) => `<li>
    <span class="event-icon ${esc(note.kind)}">${glyph(icons[note.kind] || "bell")}</span>
    <div><strong>${esc(note.title)}</strong><p>${esc(note.body)}</p>${date(note.created)}</div>
    ${note.seen ? "" : '<span class="dot" role="img" aria-label="Unread"></span>'}
  </li>`).join("")}</ol>`;
}

function matchCard(match, level = 2) {
  let action = button("review", "Review match", "", match.id);
  if (match.status === "verified") action = button("pickup", "View pickup code", "", match.id);
  if (match.status === "recovered") action = "";
  if (match.status === "expired") action = button("report-detail", "View report", "light", match.lost_id);
  return `<article class="panel match-card">
    ${photo(match, match.lost_id)}
    <div class="match-body">
      <div class="tags">${match.status === "candidate" ? tag(`${match.score}% match score`, "score")
        : tag(statusNames[match.status], "score")}${tag(match.category, "neutral")}</div>
      <h${level}>${esc(match.title)}</h${level}>
      <div class="row meta">${glyph("pin")} Found near ${esc(match.found_zone)}</div>
      ${match.status === "candidate" ? `<p class="meta match-reason">${esc(matchReasons(match.evidence).slice(0, 3).join(" · "))}</p>` : ""}
      ${action ? `<div class="card-action">${action}</div>` : ""}
    </div></article>`;
}

function reportRow(report, level = 2) {
  return `<article class="panel report-row">${photo(report)}
    <div class="report-body"><div class="tags">${tag(report.kind === "lost" ? "Lost" : "Found", report.kind === "lost" ? "amber" : "")}
      ${tag(statusNames[report.state], "neutral")}</div><h${level}>${esc(report.title)}</h${level}>
      <div class="row meta">${esc(report.zone)} <span aria-hidden="true">·</span> ${date(report.event_at)}</div>
    </div>${button("report-detail", "Details", "light small", report.id)}</article>`;
}

function overview(state, boot) {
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
        ${activeMatches.length ? matchCard(activeMatches[0], 3) : empty("No open matches", "Findery will notify you when it finds a candidate.", 3)}
        <div class="section-head space-top"><h2>My reports</h2>${button("navigate", "View reports", "light small", "reports")}</div>
        <div class="report-list">${state.reports.length ? reportRow(state.reports[0], 3)
          : empty("No reports yet", "Report a lost or found item to start.", 3)}</div>
      </section>
      <section><div class="section-head"><h2>Case activity</h2>${button("navigate", "Inbox", "light small", "inbox")}</div>
        ${activity(state.notices)}</section>
    </div>`;
}

function pageHead(title, summary, actions = "") {
  return `<header class="page-head"><div><h1>${title}</h1><p>${summary}</p></div>${actions}</header>`;
}

export function reportResults(state, filters) {
  const search = filters.query.trim().toLocaleLowerCase();
  const rows = state.reports.filter((report) => (filters.kind === "all" || report.kind === filters.kind)
    && (filters.status === "all" || report.state === filters.status)
    && [report.title, report.description, report.zone, report.category].some((value) => value.toLocaleLowerCase().includes(search)));
  return {
    summary: `${rows.length} ${rows.length === 1 ? "report" : "reports"} shown`,
    markup: rows.map((report) => reportRow(report)).join("")
      || empty("No matching reports", "Change a filter or file a new lost or found report."),
  };
}

function reports(state, filters) {
  const results = reportResults(state, filters);
  return `${pageHead("My reports", "Track your lost and found items through pickup.",
    `<div class="page-actions">${button("new-lost", "Report lost", "", "", "plus")}
    ${button("new-found", "Report found", "light")}${button("detective", "Ask the Detective", "light")}</div>`)}
    <div class="report-filters space-below">
      <div><label for="report-search">Search reports</label><input id="report-search" type="search"
         placeholder="Item, description, or zone" value="${esc(filters.query)}"></div>
      <div><label for="filter">Report type</label>
      <select id="filter"><option value="all">All reports</option><option value="lost">Lost items</option><option value="found">Found items</option></select>
      </div><div><label for="report-status">Status</label><select id="report-status">
        <option value="all">All statuses</option>
        ${["open", "reserved", "recovered", "expired"].map((item) => option(item, statusNames[item])).join("")}
      </select></div>
    </div>
    <p class="meta result-count" id="report-count" role="status">${results.summary}</p>
    <div id="report-results" class="report-list">${results.markup}</div>`;
}

function matches(state) {
  return `${pageHead("Matches", "Review the evidence, verify ownership, and find your pickup details.")}
    <div class="matches-list">${state.matches.map((match) => matchCard(match)).join("") ||
      empty("No matches yet", "You’ll get a notification when a report matches one of your lost items.")}</div>`;
}

function inbox(state) {
  return `${pageHead("Notifications", "Match alerts and recovery updates for your reports.",
    state.unread ? button("mark-read", "Mark all as read", "light") : "")}
    ${activity(state.notices, true)}`;
}

function desk(deskQueue, deskDisputes) {
  const queue = deskQueue.map((entry) => `<article class="panel queue-row">${photo(entry, entry.found_id)}
    <div class="queue-body">${tag(statusNames[entry.status], entry.status === "verified" ? "amber" : "score")}
      <h3>${esc(entry.title)}</h3><p class="meta">Claimant ${esc(entry.owner)} · Finder ${esc(entry.finder)}</p>
      <p class="meta">${entry.recovered ? "Returned" : "Verified"} ${date(entry.recovered || entry.verified)}</p></div>
    ${entry.status === "verified" ? button("recover", "Confirm pickup", "", entry.id) : ""}</article>`);
  const disputes = deskDisputes.map((entry) => `<article class="panel queue-row">
    <div class="queue-body">${tag(entry.decision ? entry.decision === "approve" ? "Approved" : "Denied" : "Awaiting review", "amber")}
      <h3>${esc(entry.item)}</h3><p class="meta">Claimant ${esc(entry.claimant)} · ${date(entry.created)}</p>
      ${entry.decision ? `<p class="meta">${esc(entry.note)}</p>` : ""}</div>
    ${entry.decision ? "" : button("desk-review", "Open review", "light", entry.id)}</article>`);
  return `${pageHead("Pickup desk", "Check pickup codes and review ownership disputes.")}
    <section aria-labelledby="desk-pickups"><div class="section-head"><h2 id="desk-pickups">Pickups</h2></div>
      <div class="queue-list">${queue.join("") || empty("No verified pickups", "Reservations appear once an owner passes verification.", 3)}</div>
    </section>
    <section class="space-top" aria-labelledby="desk-disputes"><div class="section-head"><h2 id="desk-disputes">Ownership reviews</h2></div>
      <div class="queue-list">${disputes.join("") || empty("No ownership reviews", "Requests appear when a claimant asks the desk for help.", 3)}</div>
    </section>`;
}

function analyticsPage(analyticsData) {
  if (!analyticsData) return pageHead("Analytics unavailable", "Reload the analytics to try again.");
  const { totals, categories, scope } = analyticsData;
  const elapsed = totals.average_seconds === null ? "—" : totals.average_seconds < 3600
    ? `${Math.round(totals.average_seconds / 60)} min` : `${(totals.average_seconds / 3600).toFixed(1)} h`;
  const cards = [["Lost reports", totals.lost], ["Found reports", totals.found], ["Successful recoveries", totals.recovered],
    ["Recovery rate", totals.rate === null ? "—" : `${totals.rate}%`], ["Average recovery time", elapsed],
    ["Pending pickups", totals.pending], ["Unsuccessful matches", totals.unsuccessful], ["Expired reports", totals.expired],
    ["Pending reviews", totals.reviews_pending]];
  return `${pageHead(scope === "campus" ? "Campus recovery analytics" : "Your recovery analytics",
    "Recovery rate is returned lost reports divided by lost reports filed. Average recovery time runs from loss to pickup.")}
    <dl class="stats analytics-stats">${cards.map(([label, value]) => `<div class="stat">
      <dt class="stat-label">${label}</dt><dd>${value}</dd></div>`).join("")}</dl>
    <section aria-labelledby="categories-heading"><div class="section-head"><h2 id="categories-heading">By category</h2></div>
    ${categories.length ? `<div class="panel table-wrap"><table aria-labelledby="categories-heading">
      <thead><tr><th scope="col">Category</th><th scope="col">Lost</th><th scope="col">Found</th>
      <th scope="col">Returned</th><th scope="col">Expired</th></tr></thead>
      <tbody>${categories.map((entry) => `<tr><th scope="row">${esc(entry.category)}</th><td>${entry.lost}</td>
        <td>${entry.found}</td><td>${entry.recovered}</td><td>${entry.expired}</td></tr>`).join("")}</tbody>
      </table></div>` : empty("No reports yet", "Category totals appear when items are reported.", 3)}</section>`;
}

export function renderView(page, { state, boot, filters, deskQueue, deskDisputes, analyticsData }) {
  switch (page) {
    case "overview": return overview(state, boot);
    case "reports": return reports(state, filters);
    case "matches": return matches(state);
    case "inbox": return inbox(state);
    case "desk": return desk(deskQueue, deskDisputes);
    case "analytics": return analyticsPage(analyticsData);
  }
  throw new Error("This workspace page is unavailable.");
}
