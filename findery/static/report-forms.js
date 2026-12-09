import { openDialog } from "./dialog.js";
import { button, esc, option } from "./ui.js";

function localDate(date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

export function openReport(kind, { categories, zones }, draft = null) {
  const isFound = kind === "found";
  const now = localDate(new Date());
  openDialog(isFound ? "Report a found item" : "Report a lost item", `
    ${draft ? `<p class="draft-note">Draft prepared. ${esc(draft.explanation)} Review the fields before filing.</p>` : ""}
    <form data-form="report" data-kind="${esc(kind)}">
    <div class="form-grid">
      <div class="full"><label for="title">Item name</label>
        <input id="title" name="title" placeholder="e.g. Forest green water bottle" minlength="3" maxlength="80" required></div>
      <div><label for="category">Category</label><select required name="category" id="category">
        <option value="">Choose category</option>${Object.keys(categories).map((category) => option(category, category)).join("")}</select></div>
      <div><label for="zone">Campus zone</label><select required name="zone" id="zone">
        <option value="">Choose zone</option>${zones.map((zone) => option(zone, zone)).join("")}</select></div>
      <div class="full"><label for="event_at">When was it ${isFound ? "found" : "last seen"}?</label>
        <input type="datetime-local" id="event_at" name="event_at" value="${now}" max="${now}" required></div>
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
    document.querySelector("#event_at").value = localDate(new Date(draft.event_at * 1000));
    if (isFound) privateQuestions(draft.category, categories);
  }
}

export function openDetective() {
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

export function openDetectiveContext(zones) {
  const now = localDate(new Date());
  openDialog("Add the campus details", `<p>Where and when did you last see or find it?</p>
    <form data-form="detective-second"><div class="form-grid">
      <div><label for="detective-zone">Campus zone</label><select id="detective-zone" name="zone" required>
        <option value="">Choose zone</option>${zones.map((zone) => option(zone, zone)).join("")}</select></div>
      <div><label for="detective-time">Incident date and time</label>
        <input id="detective-time" type="datetime-local" name="event_at" value="${now}" max="${now}" required></div>
      <div class="full"><label for="detective-detail">Anything else that could help? (optional)</label>
        <textarea id="detective-detail" name="detail" rows="3" maxlength="250"></textarea></div></div>
      <div class="form-error" role="alert"></div>
      <div class="form-actions"><button type="submit" class="btn">Prepare report</button></div></form>`);
}

export function privateQuestions(category, categories) {
  const fields = document.querySelector("#private-fields");
  if (!fields) return;
  const questions = categories[category];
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

async function normalizePhoto(file, size) {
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

export async function readReport(form, photoSize) {
  const fields = new FormData(form);
  const { kind } = form.dataset;
  const when = new Date(fields.get("event_at"));
  if (Number.isNaN(when.valueOf())) throw new Error("Enter a valid date and time.");
  const payload = {
    kind, title: fields.get("title"), category: fields.get("category"),
    zone: fields.get("zone"), description: fields.get("description"),
    event_at: Math.floor(when.valueOf() / 1000), photo: await normalizePhoto(fields.get("photo"), photoSize),
    confirm_duplicate: form.dataset.confirmDuplicate === "true",
  };
  if (kind === "found") payload.questions = [0, 1].map((slot) => ({
    index: Number(fields.get(`question-${slot}`)), answer: fields.get(`proof-${slot}`),
  }));
  return payload;
}
