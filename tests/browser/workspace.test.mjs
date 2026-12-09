import assert from "node:assert/strict";
import { once } from "node:events";
import { spawn } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import axe from "axe-core";
import { chromium } from "playwright";

const project = fileURLToPath(new URL("../../", import.meta.url));
let browser;
let server;
let directory;
let origin;

before(async () => {
  directory = await mkdtemp(join(tmpdir(), "findery-browser-"));
  server = spawn(process.env.FINDERY_PYTHON || "python",
    ["-B", "-m", "findery", "--demo", "--port", "0", "--data", join(directory, "test.sqlite3")],
    { cwd: project, stdio: ["ignore", "pipe", "inherit"] });
  origin = await new Promise((resolve, reject) => {
    const lines = createInterface({ input: server.stdout });
    server.once("error", reject);
    server.once("exit", (code) => reject(new Error(`Findery exited with status ${code}`)));
    lines.on("line", (line) => {
      const match = line.match(/Findery is ready at (http:\/\/127\.0\.0\.1:\d+)/);
      if (match) resolve(match[1]);
    });
  });
  browser = await chromium.launch({ executablePath: process.env.FINDERY_CHROME });
}, { timeout: 20_000 });

after(async () => {
  await browser?.close();
  if (server?.pid && server.exitCode === null && server.signalCode === null) {
    const exited = once(server, "exit");
    server.kill();
    await exited;
  }
  if (directory) await rm(directory, { recursive: true, force: true });
});

async function openDemo(t, width = 1280) {
  const page = await browser.newPage({ viewport: { width, height: 900 }, reducedMotion: "reduce" });
  t.after(() => page.context().close());
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  t.after(() => assert.deepEqual(errors, [], "Browser runtime errors"));
  await page.goto(origin);
  await page.getByRole("heading", { name: /Lost something/ }).waitFor();
  return page;
}

async function audit(page, label) {
  if (!await page.evaluate(() => Boolean(window.axe))) await page.evaluate(axe.source);
  const violations = await page.evaluate(async () => {
    const result = await window.axe.run({
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] },
    });
    return result.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) }));
  });
  assert.deepEqual(violations, [], label);
  const fits = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  assert.equal(fits, true, `${label} creates horizontal page scrolling`);
}

const workspace = (page, label) => page.getByRole("navigation", { name: "Workspace" }).getByRole("button", { name: label });

for (const width of [320, 1280]) {
  test(`Accessible dashboard, reports, analytics, notifications and pickup at ${width}px`, { timeout: 40_000 }, async (t) => {
    const page = await openDemo(t, width);
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement.textContent), "Skip to content");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.activeElement.id === "main");
    await audit(page, "Overview");

    await workspace(page, "My reports").click();
    await page.getByRole("heading", { name: "My reports", exact: true }).waitFor();
    await audit(page, "My reports");
    const search = page.getByRole("searchbox", { name: "Search reports" });
    await search.fill("no-item-with-this-name");
    await page.getByText("0 reports shown").waitFor();
    assert.equal(await search.evaluate((el) => el === document.activeElement), true);
    await search.clear();

    await workspace(page, "Matches").click();
    const review = page.getByRole("button", { name: "Review match" });
    await review.waitFor();
    await audit(page, "Matches");
    await review.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog");
    await dialog.waitFor();
    assert.match(await dialog.getByRole("heading").textContent(), /bottle/i);
    assert.equal(await page.evaluate(() => document.activeElement.id), "dialog-title");
    await audit(page, "Match evidence dialog");
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    await page.waitForFunction(() => document.activeElement.dataset.action === "review");

    await workspace(page, "Analytics").click();
    await page.getByRole("heading", { name: "Your recovery analytics" }).waitFor();
    await audit(page, "Analytics");
    await workspace(page, /Notifications/).click();
    await page.getByRole("heading", { name: "Notifications", exact: true }).waitFor();
    await audit(page, "Notifications");

    await page.getByRole("combobox", { name: "Switch demo role" }).selectOption("desk");
    await page.getByRole("heading", { name: "Pickup desk", exact: true }).waitFor();
    await audit(page, "Pickup desk");
  });
}

test("A late analytics response cannot replace newer navigation", { timeout: 15_000 }, async (t) => {
  const page = await openDemo(t);
  let requestStarted;
  let finishRequest;
  let responseFulfilled;
  const started = new Promise((resolve) => { requestStarted = resolve; });
  const held = new Promise((resolve) => { finishRequest = resolve; });
  const fulfilled = new Promise((resolve) => { responseFulfilled = resolve; });
  t.after(finishRequest);
  await page.route("**/api/analytics", async (route) => {
    requestStarted();
    await held;
    await route.fulfill({ json: { totals: {}, categories: [], scope: "own" } });
    responseFulfilled();
  });
  await workspace(page, "Analytics").click();
  await started;
  await workspace(page, "My reports").click();
  await page.getByRole("heading", { name: "My reports", exact: true }).waitFor();
  finishRequest();
  await fulfilled;
  await page.waitForFunction(() => document.querySelector("main h1").textContent === "My reports");
  assert.equal(await workspace(page, "My reports").getAttribute("aria-current"), "page");
});

test("Owner verification leads to a desk-confirmed return and notifications", { timeout: 25_000 }, async (t) => {
  const page = await openDemo(t);
  await page.getByRole("button", { name: "Review match" }).click();
  await page.getByRole("button", { name: "Verify ownership" }).click();
  const dialog = page.getByRole("dialog", { name: "Verify ownership" });
  await dialog.getByRole("textbox").nth(0).fill("white mountain sticker");
  await dialog.getByRole("textbox").nth(1).fill("violet triangle");
  await dialog.getByRole("button", { name: "Check answers" }).click();
  const pickupDialog = page.getByRole("dialog", { name: "Ready for pickup" });
  await pickupDialog.waitFor();
  const code = await pickupDialog.locator("code").textContent();
  assert.match(code, /^[A-Z0-9]{8}$/);
  await page.keyboard.press("Escape");
  await page.getByRole("combobox", { name: "Switch demo role" }).selectOption("desk");
  await page.getByRole("button", { name: "Confirm pickup" }).click();
  await page.getByRole("textbox", { name: "Pickup code" }).fill(code);
  await page.getByRole("button", { name: "Record return" }).click();
  await page.getByRole("dialog").waitFor({ state: "hidden" });

  for (const role of ["owner", "finder"]) {
    await page.getByRole("combobox", { name: "Switch demo role" }).selectOption(role);
    await page.getByRole("heading", { name: /Lost something/ }).waitFor();
    await workspace(page, /Notifications/).click();
    await page.getByRole("heading", { name: "Notifications", exact: true }).waitFor();
    await page.getByText(/item returned|return recorded|pickup confirmed/i).first().waitFor();
  }
});

test("The Detective prepares an editable report and keeps its uploaded photo", { timeout: 20_000 }, async (t) => {
  const page = await openDemo(t, 320);
  await page.getByRole("button", { name: "Ask the Detective" }).click();
  const dialog = page.getByRole("dialog");
  await audit(page, "Detective first step");
  await dialog.getByRole("textbox", { name: "What is the item?" }).fill("Copper calculus notebook");
  await dialog.getByRole("textbox", { name: "What does it look like?" }).fill("Copper cover with thick ruled paper");
  await dialog.getByRole("button", { name: "Continue" }).click();
  await dialog.getByRole("combobox", { name: "Campus zone" }).selectOption("Central Library");
  await dialog.getByRole("textbox", { name: /Anything else/ }).fill("Silver tab on the front");
  await dialog.getByRole("button", { name: "Prepare report" }).click();
  await dialog.getByText("Draft prepared.", { exact: false }).waitFor();
  assert.equal(await dialog.getByRole("combobox", { name: "Category" }).inputValue(), "Book");
  assert.match(await dialog.getByRole("textbox", { name: "Description" }).inputValue(), /Silver tab/);
  await dialog.getByRole("textbox", { name: "Item name" }).fill("Copper calculus notebook with tab");

  const image = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 64;
    const context = canvas.getContext("2d");
    context.fillStyle = "#b87333";
    context.fillRect(0, 0, 64, 64);
    context.fillStyle = "#dddddd";
    context.fillRect(5, 5, 14, 14);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  await dialog.getByLabel("Photo (optional)").setInputFiles({
    name: "notebook.png", mimeType: "image/png", buffer: Buffer.from(image, "base64"),
  });
  await audit(page, "Editable report");
  await dialog.getByRole("button", { name: "File report" }).click();
  await page.getByRole("heading", { name: "Copper calculus notebook with tab" }).waitFor();
  const photo = page.getByRole("img", { name: "Photo of Copper calculus notebook with tab" });
  await page.waitForFunction((alt) => [...document.images].some((img) => img.alt === alt && img.naturalWidth > 0),
    await photo.getAttribute("alt"));
  assert.equal(await page.evaluate(() => document.activeElement.id), "main");
});

test("An abandoned Detective response leaves the current dialog intact", { timeout: 15_000 }, async (t) => {
  const page = await openDemo(t);
  const started = Promise.withResolvers();
  const released = Promise.withResolvers();
  t.after(released.resolve);
  await page.route("**/api/detective", async (route) => {
    started.resolve();
    await released.promise;
    await route.fulfill({ json: { kind: "lost", title: "Discarded draft" } });
  });

  await page.getByRole("button", { name: "Ask the Detective" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox", { name: "What is the item?" }).fill("Grey camera");
  await dialog.getByRole("textbox", { name: "What does it look like?" }).fill("Grey camera with a brown leather strap");
  await dialog.getByRole("button", { name: "Continue" }).click();
  await dialog.getByRole("combobox", { name: "Campus zone" }).selectOption("Central Library");
  await dialog.getByRole("button", { name: "Prepare report" }).click();
  await started.promise;

  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "hidden" });
  await page.getByRole("button", { name: "Report a found item" }).click();
  await dialog.getByRole("textbox", { name: "Item name" }).fill("Green calculator");
  const response = page.waitForResponse("**/api/detective");
  released.resolve();
  await (await response).finished();
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.equal(await dialog.getByRole("heading").textContent(), "Report a found item");
  assert.equal(await dialog.getByRole("textbox", { name: "Item name" }).inputValue(), "Green calculator");
});
