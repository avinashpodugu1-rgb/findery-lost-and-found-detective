export const statusNames = { open: "Open", reserved: "Reserved", recovered: "Returned",
  candidate: "Potential match", verified: "Ready for pickup", expired: "Expired", superseded: "Conflicting claim" };
const displayDate = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric",
  hour: "numeric", minute: "2-digit" });
const displayFullDate = new Intl.DateTimeFormat(undefined, { dateStyle: "long", timeStyle: "short" });
export const glyph = (name) => `<span class="icon i-${name}" aria-hidden="true"></span>`;

export function esc(value) {
  const chars = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "").replace(/[&<>"']/g, (char) => chars[char]);
}

export function iconButton(action, label, icon) {
  return `<button type="button" class="icon-button" data-action="${action}" aria-label="${label}">${glyph(icon)}</button>`;
}

export function button(action, label, theme = "", id = "", icon = "") {
  return `<button type="button" class="btn ${theme}" data-action="${action}"${id ? ` data-id="${esc(id)}"` : ""}>
    ${icon ? glyph(icon) : ""}${esc(label)}</button>`;
}

export function brand() {
  return `<div class="brand"><span class="brand-mark">${glyph("search")}</span>
    <span><span class="brand-name">findery.</span><small>Campus lost &amp; found</small></span></div>`;
}

export function date(epoch, full = false) {
  const value = new Date(epoch * 1000);
  return `<time datetime="${value.toISOString()}">${esc((full ? displayFullDate : displayDate).format(value))}</time>`;
}

export function photo(report, identifier = report.id) {
  return report.has_photo
    ? `<img class="item-photo" src="/api/photos/${esc(identifier)}" width="160" height="160" alt="Photo of ${esc(report.title)}">`
    : `<div class="item-photo item-placeholder" aria-hidden="true">${glyph("box")}</div>`;
}

export function tag(label, theme = "") {
  return `<span class="tag ${theme}">${esc(label)}</span>`;
}

export function empty(title, body, level = 2) {
  return `<div class="panel empty"><h${level}>${esc(title)}</h${level}><p>${esc(body)}</p></div>`;
}

export function option(value, label) {
  return `<option value="${esc(value)}">${esc(label)}</option>`;
}

export function matchReasons(signals) {
  const descriptions = { description: signals.semantic == null ? "Similar description" : "Similar item meaning",
    photo: signals.vision == null ? "Similar photo details" : "Similar visual features",
    location: signals.location === 100 ? "Same campus zone" : "Nearby campus zones",
    time: "Compatible incident times" };
  return Object.keys(descriptions).filter((key) => signals[key] !== null && signals[key] >= 55)
    .map((key) => descriptions[key]);
}
