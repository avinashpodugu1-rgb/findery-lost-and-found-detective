import { esc, iconButton } from "./ui.js";

export const dialog = document.querySelector("#dialog");
const content = document.querySelector("#dialog-content");
let opener;

export function openDialog(title, body) {
  const focus = !dialog.open;
  if (focus) opener = document.activeElement;
  content.innerHTML = `<header class="dialog-head"><h2 id="dialog-title" tabindex="-1">${esc(title)}</h2>
    ${iconButton("close", "Close dialog", "close")}</header>${body}`;
  if (focus) dialog.showModal();
  document.querySelector("#dialog-title").focus();
}

export function closeDialog() {
  if (dialog.open) dialog.close();
}

dialog.addEventListener("close", () => {
  if (dialog.open) return;
  content.replaceChildren();
  if (opener?.isConnected) opener.focus();
  else document.querySelector("#main")?.focus();
});
