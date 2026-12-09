import { closeDialog, dialog, openDialog } from "./dialog.js";
import { button, date, esc, option, photo, statusNames, tag } from "./ui.js";
import { authPage, renderView, reportResults, titles, workspace } from "./views.js";

const shell = document.querySelector("#shell");
const flash = document.querySelector("#flash");
let boot;
let state;
let deskQueue = [];
let deskDisputes = [];
let analyticsData;
let page = "overview";
const filters = { kind: "all", status: "all", query: "" };
let detectiveDraft;
let flashTimeout;
let sessionChanging = false;
let activeRefresh = 0;
let navigation = 0;
let stateRequest = 0;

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

function renderAuth(signup = false) {
  shell.innerHTML = authPage(boot, signup);
}

function renderShell() {
  const { user } = state;
  shell.innerHTML = workspace(boot, user, page);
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

function renderPage(focus = false) {
  const content = document.querySelector("#main");
  const progress = state.queued ? `<p class="status-line" role="status">Checking open reports for potential matches…</p>` : "";
  content.innerHTML = progress + renderView(page, { state, boot, filters, deskQueue, deskDisputes, analyticsData });
  document.title = `${titles[page]} | Findery`;
  document.querySelectorAll(".nav-item").forEach((item) => {
    if (item.dataset.id === page) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  const filter = document.querySelector("#filter");
  if (filter) filter.value = filters.kind;
  const status = document.querySelector("#report-status");
  if (status) status.value = filters.status;
  renderBadges();
  if (focus) {
    content.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
}

async function loadViewData(route) {
  if (route === "desk") {
    const { queue, disputes } = await api("/api/desk");
    return { deskQueue: queue, deskDisputes: disputes };
  }
  if (route === "analytics") return { analyticsData: await api("/api/analytics") };
  return {};
}

function applyViewData(data) {
  if (data.deskQueue) ({ deskQueue, deskDisputes } = data);
  if (data.analyticsData) ({ analyticsData } = data);
}

async function navigate(route) {
  const request = ++navigation;
  const user = state.user.id;
  const data = await loadViewData(route);
  if (request !== navigation || state?.user.id !== user || sessionChanging) return;
  page = route;
  applyViewData(data);
  renderPage(true);
}

async function refresh(render = true) {
  const request = ++stateRequest;
  activeRefresh = request;
  const user = state?.user.id;
  const route = page;
  const isCurrent = () => request === stateRequest && state?.user.id === user && !sessionChanging;
  try {
    const next = await api("/api/state");
    if (!isCurrent() || next.user.id !== user) return false;
    const data = await loadViewData(route);
    if (!isCurrent()) return false;
    state = next;
    if (page === route) {
      applyViewData(data);
      if (render) renderPage();
    } else {
      renderBadges();
    }
    return true;
  } finally {
    if (activeRefresh === request) activeRefresh = 0;
  }
}

async function enter(initial = "overview", focus = false) {
  ++navigation;
  ++stateRequest;
  const next = await api("/api/state");
  const data = await loadViewData(initial);
  state = next;
  page = initial;
  deskQueue = [];
  deskDisputes = [];
  analyticsData = undefined;
  applyViewData(data);
  renderShell();
  renderPage(focus);
}

function localNow() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function openReport(kind, draft = null) {
  const isFound = kind === "found";
  openDialog(isFound ? "Report a found item" : "Report a lost item", `
    ${draft ? `<p class="draft-note">Draft prepared. ${esc(draft.explanation)} Review the fields before filing.</p>` : ""}
    <form data-form="report" data-kind="${esc(kind)}">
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
      <textarea id="detective-appearance" name="appearance" rows="3" minlength="12" maxlength="300" aria-describedby="appearance-help" required></textarea>
      <span class="hint" id="appearance-help">Describe the material, color, and shape. Keep ID numbers and private details out.</span></div>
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

function reportNextStep(report) {
  if (report.state === "expired") return "Renew this report to include it in new matching.";
  if (report.state === "recovered") return "The pickup desk has recorded the return.";
  if (report.state === "reserved" && report.kind === "lost") {
    return "Open Matches for your pickup code and desk location.";
  }
  if (report.state === "reserved") return "An owner has verified the claim. The desk will confirm pickup.";
  if (report.kind === "found") return "Keep the item secure or leave it at the pickup desk while Findery checks new reports.";
  return "Findery will check new found reports. Potential matches will appear in Notifications.";
}

function reportDetail(id) {
  const entry = state.reports.find((report) => report.id === id);
  if (!entry) return;
  openDialog(entry.title, `${photo(entry)}
    <div class="tags">${tag(entry.kind === "lost" ? "Lost" : "Found", "neutral")}
      ${tag(entry.category)}${tag(statusNames[entry.state])}</div>
    <p>${esc(entry.description)}</p><p>${esc(entry.zone)} · ${date(entry.event_at, true)}</p>
    <p>${esc(reportNextStep(entry))}</p>
    ${entry.state === "expired" ? `<div class="form-actions">${button("renew", "Renew for 30 days", "", id)}</div>` : ""}`);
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

async function submitReport(form, fields) {
  const { kind } = form.dataset;
  const when = new Date(fields.get("event_at"));
  if (Number.isNaN(when.valueOf())) throw new Error("Enter a valid date and time.");
  const payload = {
    kind, title: fields.get("title"), category: fields.get("category"),
    zone: fields.get("zone"), description: fields.get("description"),
    event_at: Math.floor(when.valueOf() / 1000), photo: await normalizePhoto(fields.get("photo")),
    confirm_duplicate: form.dataset.confirmDuplicate === "true",
  };
  if (kind === "found") payload.questions = [0, 1].map((slot) => ({
    index: Number(fields.get(`question-${slot}`)), answer: fields.get(`proof-${slot}`),
  }));
  await api("/api/reports", payload);
  closeDialog();
  filters.kind = "all";
  filters.status = "all";
  filters.query = "";
  page = "reports";
  await refresh();
  document.querySelector("#main").focus();
  message("Report filed. Findery will check for matches automatically.");
}

async function handleSubmit(form) {
  const fields = new FormData(form);
  const action = form.dataset.form;
  const id = form.dataset.id;
  if (action === "report") return submitReport(form, fields);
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
    return enter("overview", true);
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

async function switchDemo(role, focus = false) {
  if (sessionChanging) return;
  sessionChanging = true;
  try {
    await api("/api/demo", { role });
    sessionStorage.removeItem("findery-signed-out");
    filters.kind = "all";
    filters.status = "all";
    filters.query = "";
    flash.textContent = "";
    await enter(role === "desk" ? "desk" : "overview", focus);
  } finally {
    sessionChanging = false;
  }
}

async function clickAction(action, id) {
  switch (action) {
    case "navigate":
      await navigate(id);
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
        document.querySelector("#main").focus();
      } finally {
        sessionChanging = false;
      }
      break;
    case "show-signup": renderAuth(true); document.querySelector("#name").focus(); break;
    case "show-login": renderAuth(); document.querySelector("#username").focus(); break;
    case "sample": await switchDemo("owner", true); break;
  }
}

document.addEventListener("click", async (event) => {
  const control = event.target.closest("button[data-action]");
  if (!control || sessionChanging) return;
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

function updateReportResults() {
  const { summary, markup } = reportResults(state, filters);
  document.querySelector("#report-results").innerHTML = markup;
  document.querySelector("#report-count").textContent = summary;
}

document.addEventListener("change", async (event) => {
  const control = event.target;
  if (control.id === "category") privateQuestions(control.value);
  if (control.id === "filter") {
    filters.kind = control.value;
    updateReportResults();
  }
  if (control.id === "report-status") {
    filters.status = control.value;
    updateReportResults();
  }
  if (control.id === "demo-role") {
    control.disabled = true;
    try {
      await switchDemo(control.value, true);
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
    filters.query = control.value;
    updateReportResults();
  }
  const form = control.closest('form[data-form="report"]');
  if (form?.dataset.confirmDuplicate) {
    delete form.dataset.confirmDuplicate;
    form.querySelector('[type="submit"]').textContent = "File report";
    form.querySelector(".form-error").textContent = "";
  }
});

async function checkUpdates() {
  if (!state || sessionChanging || activeRefresh || document.hidden || dialog.open) return;
  const before = state;
  const request = stateRequest + 1;
  const deskStatus = JSON.stringify([deskQueue, deskDisputes]);
  try {
    if (!await refresh(false)) return;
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
    if (error.status === 401 && !sessionChanging && request === stateRequest) {
      state = null;
      renderAuth();
      message("Your session ended. Sign in again.");
    }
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
    shell.innerHTML = `<main class="auth" id="main" tabindex="-1"><div class="auth-card panel"><h1>Findery could not load</h1>
      <p>${esc(error.message)} Refresh this page to try again.</p></div></main>`;
  }
}

start();
