import { closeDialog, dialog } from "./dialog.js";
import { requestDeskReview, showDeskReview, showMatch, showOwnershipCheck, showPickup, showRecovery, showReport } from "./case-dialogs.js";
import { openDetective, openDetectiveContext, openReport, privateQuestions, readReport } from "./report-forms.js";
import { esc } from "./ui.js";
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

function pickup(id) {
  const match = state.matches.find((entry) => entry.id === id && entry.status === "verified");
  showPickup(match, boot.desk);
}

async function claim(id) {
  const heading = dialog.querySelector("#dialog-title");
  const checks = await api(`/api/matches/${id}/questions`);
  if (dialog.open && heading?.isConnected) showOwnershipCheck(id, checks);
}

async function submitReport(form) {
  const payload = await readReport(form, boot.photo_size);
  if (!dialog.open || !form.isConnected) return;
  await api("/api/reports", payload);
  const showingReport = dialog.open && form.isConnected;
  if (showingReport) {
    closeDialog();
    resetReportFilters();
    page = "reports";
  }
  await refresh();
  if (showingReport && !dialog.open) document.querySelector("#main").focus();
  message("Report filed. Findery will check for matches automatically.");
}

async function prepareDraft(form) {
  const data = Object.fromEntries(new FormData(form));
  const draft = await api("/api/detective", { ...detectiveDraft, ...data,
    event_at: Math.floor(new Date(data.event_at).valueOf() / 1000) });
  if (!dialog.open || !form.isConnected) return;
  detectiveDraft = null;
  openReport(draft.kind, boot, draft);
}

async function submitVerification(form) {
  const { id } = form.dataset;
  const fields = new FormData(form);
  const answers = [fields.get("answer-0"), fields.get("answer-1")];
  const result = await api(`/api/matches/${id}/verify`, { answers });
  if (!result.verified) {
    const { remaining } = result;
    if (dialog.open && form.isConnected) {
      document.querySelector("#attempt-count").hidden = true;
      if (!remaining) {
        const match = state.matches.find((entry) => entry.id === id);
        if (match) match.failures = 3;
        form.querySelectorAll("input").forEach((input) => { input.disabled = true; });
        form.querySelector('[type="submit"]').remove();
      }
    }
    throw new Error(remaining
      ? `Those answers did not match. ${remaining} ${remaining === 1 ? "attempt" : "attempts"} remaining.`
      : "This claim is now locked. Contact the Campus Services Desk for help.");
  }
  await refresh();
  if (dialog.open && form.isConnected) pickup(id);
  message("Ownership verified. The pickup code is ready.");
}

async function saveCaseChange(path, body, notice, origin) {
  await api(path, body);
  if (dialog.open && origin.isConnected) closeDialog();
  await refresh();
  message(notice);
}

async function signIn(form) {
  await api(`/api/${form.dataset.form}`, Object.fromEntries(new FormData(form)));
  sessionStorage.removeItem("findery-signed-out");
  return enter("overview", true);
}

function resolveReview(form) {
  const fields = new FormData(form);
  const data = { ...Object.fromEntries(fields), replace_hold: fields.has("replace_hold") };
  return saveCaseChange(`/api/disputes/${form.dataset.id}/resolve`, data,
    "Decision recorded. The claimant was notified.", form);
}

const formActions = Object.freeze({
  report: submitReport,
  "detective-first": (form) => {
    detectiveDraft = Object.fromEntries(new FormData(form));
    openDetectiveContext(boot.zones);
  },
  "detective-second": prepareDraft,
  dispute: (form) => saveCaseChange(`/api/matches/${form.dataset.id}/dispute`, Object.fromEntries(new FormData(form)),
    "Review request sent to the desk.", form),
  resolve: resolveReview,
  login: signIn,
  signup: signIn,
  claim: submitVerification,
  recover: (form) => saveCaseChange(`/api/matches/${form.dataset.id}/recover`,
    Object.fromEntries(new FormData(form)), "Return recorded. The owner and finder were notified.", form),
});

function resetReportFilters() {
  Object.assign(filters, { kind: "all", status: "all", query: "" });
}

async function switchDemo(role, focus = false) {
  if (sessionChanging) return;
  sessionChanging = true;
  try {
    await api("/api/demo", { role });
    sessionStorage.removeItem("findery-signed-out");
    resetReportFilters();
    flash.textContent = "";
    await enter(role === "desk" ? "desk" : "overview", focus);
  } finally {
    sessionChanging = false;
  }
}

async function signOut() {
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
}

async function readNotices() {
  await api("/api/notices/read", {});
  await refresh();
  document.querySelector("#main").focus();
}

const buttonActions = Object.freeze({
  navigate,
  "new-lost": () => openReport("lost", boot),
  "new-found": () => openReport("found", boot),
  detective: openDetective,
  "report-detail": (id) => showReport(state.reports.find((entry) => entry.id === id)),
  review: (id) => showMatch(state.matches.find((entry) => entry.id === id)),
  dispute: requestDeskReview,
  "desk-review": (id) => showDeskReview(deskDisputes.find((entry) => entry.id === id && !entry.decision)),
  dismiss: (id, control) => saveCaseChange(`/api/matches/${id}/dismiss`, {}, "Match dismissed.", control),
  renew: (id, control) => saveCaseChange(`/api/reports/${id}/renew`, {},
    "Report renewed. Findery will check for matches again.", control),
  claim,
  pickup,
  recover: (id) => showRecovery(deskQueue.find((entry) => entry.id === id && entry.status === "verified")),
  close: closeDialog,
  "mark-read": readNotices,
  logout: signOut,
  "show-signup": () => {
    renderAuth(true);
    document.querySelector("#name").focus();
  },
  "show-login": () => {
    renderAuth();
    document.querySelector("#username").focus();
  },
  sample: () => switchDemo("owner", true),
});

document.addEventListener("click", async (event) => {
  const control = event.target.closest("button[data-action]");
  if (!control || sessionChanging || !Object.hasOwn(buttonActions, control.dataset.action)) return;
  try {
    await buttonActions[control.dataset.action](control.dataset.id, control);
  } catch (error) {
    message(error.message);
  }
});

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!Object.hasOwn(formActions, form.dataset.form)) return;
  event.preventDefault();
  const submit = form.querySelector('button[type="submit"]');
  if (!submit || submit.disabled) return;
  const errors = form.querySelector(".form-error");
  errors.textContent = "";
  submit.disabled = true;
  try {
    await formActions[form.dataset.form](form);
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
  if (control.id === "category") privateQuestions(control.value, boot.categories);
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

function renderWorkspaceUpdates(before, deskStatus) {
  renderBadges();
  const notice = state.notices[0];
  const newNotice = notice?.id !== before.notices[0]?.id;
  const deskChanged = page === "desk" && deskStatus !== JSON.stringify([deskQueue, deskDisputes]);
  if (deskChanged || newNotice || state.queued !== before.queued) {
    const current = document.activeElement;
    const main = document.querySelector("#main");
    const hasFocusedControl = current !== main && main.contains(current);
    if (!hasFocusedControl) renderPage();
  }
  if (newNotice && notice?.kind === "match") {
    message("Findery identified a potential match. Check your notifications.");
  }
}

async function checkUpdates() {
  if (!state || sessionChanging || activeRefresh || document.hidden || dialog.open) return;
  const before = state;
  const request = stateRequest + 1;
  const deskStatus = page === "desk" ? JSON.stringify([deskQueue, deskDisputes]) : null;
  try {
    if (await refresh(false)) renderWorkspaceUpdates(before, deskStatus);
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
