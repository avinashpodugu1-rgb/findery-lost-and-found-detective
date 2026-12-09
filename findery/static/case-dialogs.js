import { openDialog } from "./dialog.js";
import { button, date, esc, photo, statusNames, tag } from "./ui.js";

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

export function showReport(entry) {
  if (!entry) return;
  openDialog(entry.title, `${photo(entry)}
    <div class="tags">${tag(entry.kind === "lost" ? "Lost" : "Found", "neutral")}
      ${tag(entry.category)}${tag(statusNames[entry.state])}</div>
    <p>${esc(entry.description)}</p><p>${esc(entry.zone)} · ${date(entry.event_at, true)}</p>
    <p>${esc(reportNextStep(entry))}</p>
    ${entry.state === "expired" ? `<div class="form-actions">${button("renew", "Renew for 30 days", "", entry.id)}</div>` : ""}`);
}

function evidenceNotes(evidence) {
  return `<p>${evidence.semantic != null || evidence.vision != null
      ? "Pretrained features contribute to this evidence score." : "This score uses the available description, image, time, and place evidence."}
      ${evidence.photo === null ? "No photo pair was available, so the remaining signals carry the score." : ""}</p>
    ${evidence.conflicting_details?.length ? `<p><strong>Conflicting details</strong> ${esc(evidence.conflicting_details.join(", "))}.</p>` : ""}`;
}

export function showMatch(match) {
  if (!match) return;
  const { id } = match;
  const labels = { description: "Description similarity", photo: "Photo similarity",
    location: "Location similarity", time: "Time compatibility" };
  openDialog(match.title, `<div class="tags">${tag(`${match.score}% match score`, "score")}</div>
    <p>A report for this category was filed near ${esc(match.found_zone)}. Answer two private questions to claim it.</p>
    <dl class="evidence-list">${Object.entries(labels).map(([key, label]) => {
      const score = match.evidence[key];
      return `<div><dt>${label}</dt><dd>${score === null ? "Unavailable" : `${score}%`}</dd></div>`;
    }).join("")}</dl>
    ${evidenceNotes(match.evidence)}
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

export function requestDeskReview(id) {
  openDialog("Request an ownership review", `<p>Tell the desk what makes you believe this item is yours. Bring any supporting evidence to the desk.</p>
    <form data-form="dispute" data-id="${esc(id)}"><label for="review-reason">Reason for review</label>
      <textarea id="review-reason" name="reason" minlength="12" maxlength="500" rows="4" required></textarea>
      <div class="form-error" role="alert"></div>
      <div class="form-actions"><button type="submit" class="btn">Send to desk</button></div></form>`);
}

export function showDeskReview(item) {
  if (!item) return;
  openDialog("Review ownership request", `<p><strong>${esc(item.claimant)}</strong> · ${esc(item.item)}</p><p>${esc(item.reason)}</p>
    <form data-form="resolve" data-id="${esc(item.id)}"><div class="field"><label for="decision">Decision</label>
      <select id="decision" name="decision" required><option value="">Choose decision</option>
        <option value="approve">Approve after checking evidence</option><option value="deny">Deny ownership request</option></select></div>
      <div class="field"><label for="decision-note">Reason shared with claimant</label>
        <textarea id="decision-note" name="note" minlength="12" maxlength="500" rows="4" required></textarea></div>
      <label class="inline-check"><input type="checkbox" name="replace_hold"> Cancel an existing pickup if this approval replaces it</label>
      <div class="form-error" role="alert"></div>
      <div class="form-actions"><button type="submit" class="btn">Record decision</button></div></form>`);
}

export function showOwnershipCheck(id, checks) {
  openDialog("Verify ownership", `<p id="attempt-count">${checks.remaining} attempts remaining. Both answers must match.</p>
    <form data-form="claim" data-id="${esc(id)}">
      ${checks.questions.map((question, index) => `<div class="field"><label for="answer-${index}">${esc(question)}</label>
        <input name="answer-${index}" id="answer-${index}" autocomplete="off" maxlength="120" required></div>`).join("")}
      <div class="form-error" role="alert"></div>
      <div class="form-actions">${button("review", "Back to evidence", "light", id)}<button type="submit" class="btn">Check answers</button></div>
    </form>`);
}

export function showPickup(match, desk) {
  if (!match) return;
  openDialog("Ready for pickup", `<p>Show this code to staff when collecting <strong>${esc(match.title)}</strong>.</p>
    <code class="pickup-code">${esc(match.pickup_code)}</code>
    <p><strong>${esc(desk.name)}</strong><br>${esc(desk.location)}<br>${esc(desk.hours)}</p>`);
}

export function showRecovery(match) {
  if (!match) return;
  openDialog("Confirm pickup", `<p>Confirm you have ${esc(match.title)} at the desk. Ask ${esc(match.owner)} for their pickup code.</p>
    <form data-form="recover" data-id="${esc(match.id)}"><label for="code">Pickup code</label>
      <input id="code" name="code" autocomplete="off" minlength="8" maxlength="8" required>
      <div class="form-error" role="alert"></div>
      <div class="form-actions">${button("close", "Cancel", "light")}<button type="submit" class="btn">Record return</button></div>
    </form>`);
}
