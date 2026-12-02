// Drives one non-activating Windows review window through its dedicated local CDP port.
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { readFile, writeFile } from "node:fs/promises";
import { createServer } from "node:net";
import { basename, join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";

const [binary, qa, fixture] = process.argv.slice(2);
if (!binary || !qa || !fixture || !existsSync(binary)) process.exit(2);

async function choosePort() {
  const socket = createServer();
  const result = await new Promise((resolve, reject) => {
    socket.once("error", reject);
    socket.listen(0, "127.0.0.1", () => resolve(socket.address().port));
  });
  await new Promise((resolve, reject) => socket.close(error => error ? reject(error) : resolve()));
  return result;
}

const port = await choosePort();
const endpoint = "http://127.0.0.1:" + port;
const app = spawn(binary, ["--review-full", qa, String(port)], {
  windowsHide: true,
  stdio: "ignore",
});
const exit = new Promise((resolve, reject) => {
  app.on("error", reject);
  app.on("exit", (code, signal) => resolve({ code, signal }));
});
const receipt = { builds: [basename(binary)], resolution: [], checks: {} };
let ws;
let sequence = 0;
const waiting = new Map();

async function until(label, check, milliseconds = 12_000) {
  const end = Date.now() + milliseconds;
  while (Date.now() < end) {
    if (app.exitCode !== null) throw new Error("App exited while " + label);
    if (await check()) return;
    await pause(125);
  }
  throw new Error("Timeout " + label);
}

async function attach() {
  let target;
  await until("connecting to the review window", async () => {
    try {
      const response = await fetch(endpoint + "/json/list", { signal: AbortSignal.timeout(800) });
      target = (await response.json()).find(item =>
        item.type === "page" && item.title === "Video Tools" && item.url.startsWith("http://127.0.0.1:"));
      return target;
    } catch (error) {
      return false;
    }
  }, 24_000);
  const targetUrl = new URL(target.webSocketDebuggerUrl);
  if (targetUrl.hostname !== "127.0.0.1" || Number(targetUrl.port) !== port) {
    throw new Error("Unexpected review target");
  }
  ws = new WebSocket(targetUrl);
  ws.addEventListener("message", event => {
    const data = JSON.parse(event.data);
    const handler = waiting.get(data.id);
    if (!handler) return;
    waiting.delete(data.id);
    clearTimeout(handler.timer);
    if (data.error) handler.reject(new Error(data.error.message));
    else handler.resolve(data.result);
  });
  await new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve, { once: true });
    ws.addEventListener("error", reject, { once: true });
  });
}

function send(method, params = {}) {
  const id = ++sequence;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      waiting.delete(id);
      reject(new Error("Review RPC timed out: " + method));
    }, 7_000);
    waiting.set(id, { resolve, reject, timer });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evaluate(expression) {
  const result = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  }
  return result.result.value;
}

async function shot(name) {
  const size = await evaluate("[innerWidth, innerHeight, devicePixelRatio]");
  const result = await send("Page.captureScreenshot", { format: "png", fromSurface: true });
  await writeFile(join(qa,name), Buffer.from(result.data, "base64"));
  receipt.resolution.push({ screenshot: name, css: size });
}

async function select(command) {
  await evaluate("document.querySelector('[data-command=" + command + "]').click()");
}

async function fill(fields) {
  for (const [id, value] of Object.entries(fields)) {
    await evaluate("document.getElementById(" + JSON.stringify("tool-" + id) + ").value = " + JSON.stringify(value));
  }
}

async function runTool() {
  await evaluate("document.querySelector('.vt-tool-run').click()");
  await until("waiting for the visible tool result",
    () => evaluate("!window.VideoToolsCommandTools.isBusy() && !!document.querySelector('.vt-tool-receipt h4')"), 25_000);
  const status = await evaluate("document.querySelector('.vt-tool-status').textContent");
  if (status.includes("errors")) throw new Error(status);
}

async function openButtons() {
  return evaluate("[...document.querySelectorAll('.vt-tool-result-actions button')].map(btn => btn.textContent)");
}

try {
  await attach();
  await send("Page.enable");
  await until("loading the editor", () => evaluate("!!window.VideoToolsCommandTools && !document.querySelector('#desktop-tools-tab').disabled"));
  await evaluate("document.querySelector('#desktop-tools-tab').click()");
  const catalog = await evaluate("window.VideoToolsDesktop.request('/api/desktop/tools').then(value => value.groups.flatMap(group => group.commands.map(command => command.id)))");
  if (!["review-delivery", "verify", "recover"].every(command => catalog.includes(command))) throw new Error("Missing current narrated delivery tool");
  await until("rendering all current tool forms", () => evaluate(
    "JSON.stringify([...document.querySelectorAll('#desktop-tools [data-command]')].map(button => button.dataset.command).sort()) === " +
    JSON.stringify(JSON.stringify([...catalog].sort()))
  ));
  receipt.toolCount = catalog.length;
  receipt.checks.all_current_tools_visible = true;
  await select("review-delivery");
  if (!await evaluate(
    "document.getElementById('tool-review-delivery-plan').required && document.getElementById('tool-review-delivery-encoded').required && !document.getElementById('tool-review-delivery-output').required"
  )) throw new Error("Delivery review form has incorrect required inputs");
  receipt.checks.delivery_review_form = true;
  await select("preview");
  await shot("desktop-tools-native.png");
  await send("Emulation.setDeviceMetricsOverride", { width: 420, height: 720, deviceScaleFactor: 1, mobile: false });
  await select("preview");
  if (await evaluate("innerWidth <= 650")) {
    if (!await evaluate("document.getElementById('desktop-tools').classList.contains('vt-tools-list-collapsed')")) {
      throw new Error("The compact command form did not get the full available height");
    }
    await shot("desktop-tools-compact.png");
    receipt.checks.compact_form_reclaims_list_space = true;
  }
  await send("Emulation.clearDeviceMetricsOverride");
  await evaluate("document.querySelector('#desktop-tools input[type=radio][value=marker]').click()");
  if (!await evaluate("document.getElementById('tool-preview-end').disabled")) {
    throw new Error("Marker mode exposed irrelevant End field");
  }
  receipt.checks.marker_and_range_modes = true;
  await select("project");
  const source = join(fixture, "Source – tide shot.mp4");
  const saved = join(qa, "Harbor cut.json");
  await fill({ "project-inputs": source, "project-seconds": "1.25", "project-output": saved });
  await runTool();
  if (!existsSync(saved) || !(await openButtons()).includes("Open project")) {
    throw new Error("Missing generated project or Open project action");
  }
  await evaluate("document.querySelector('.vt-tool-receipt').scrollIntoView()");
  await shot("desktop-tools-new-project-result.png");
  await evaluate("[...document.querySelectorAll('.vt-tool-result-actions button')].find(button => button.textContent === 'Open project').click()");
  await until("opening the generated project", () => evaluate(
    "!document.getElementById('desktop-tools').open && window.VideoToolsDesktop.currentProject() === " + JSON.stringify(saved)
  ));
  receipt.checks.created_and_opened_result_project = true;

  await evaluate("document.querySelector('#desktop-tools-tab').click()");
  await select("motion-check");
  const jsonReport = join(qa, "project.json");
  await fill({ "motion-check-plan": join(fixture, "Landmarks.json"), "motion-check-output": jsonReport });
  await runTool();
  if (!existsSync(jsonReport) || (await openButtons()).includes("Open project")) {
    throw new Error("Nonproject JSON received an Open project action");
  }
  receipt.checks.diagnostic_json_stays_copy_only = true;

  await select("apply");
  const original = await readFile(saved);
  const planPath = join(qa, "Dry run edit.json");
  await writeFile(planPath, JSON.stringify({
    version: 1,
    expected_sha256: createHash("sha256").update(original).digest("hex"),
    operations: [{ op: "set_hold", target: { collection: "clips", index: 1 }, freeze_at: .4, duration: 1.1 }],
  }));
  const predicted = join(qa, "Planned but unwritten.json");
  await fill({ "apply-project": saved, "apply-plan": planPath, "apply-output": predicted });
  await evaluate("document.getElementById('tool-apply-dry_run').click()");
  await runTool();
  if (existsSync(predicted) || (await openButtons()).includes("Open project")
      || !await evaluate("document.querySelector('.vt-tool-planned-output')?.textContent === 'Planned path'")) {
    throw new Error("Dry run was presented as a completed project");
  }
  if (!(await readFile(saved)).equals(original)) throw new Error("A dry run wrote the source");
  receipt.checks.dry_run_explicitly_planned_and_unchanged = true;

  await select("review-media");
  await evaluate("document.querySelector('[data-field=range] .vt-tool-add-row').click()");
  if (!await evaluate("document.querySelectorAll('[data-field=range] .vt-tool-value-row').length === 2")) {
    throw new Error("Could not add a repeatable range");
  }
  receipt.checks.repeatable_range_form = true;
  await evaluate("document.querySelector('#desktop-tools .vt-tools-header button:not(.vt-tools-compact-list)').click(); document.getElementById('quit').click()");
  const appExit = await Promise.race([exit, pause(12_000).then(() => null)]);
  if (appExit?.code !== 0) throw new Error("The owned review app did not close cleanly.");
  receipt.checks.clean_owned_app_exit = true;
  console.log(JSON.stringify(receipt.checks));
} finally {
  ws?.close();
  if (app.exitCode === null) {
    app.kill();
    await Promise.race([exit, pause(6_000)]);
  }
  await writeFile(join(qa, "native-tools-checks.json"), JSON.stringify(receipt, null, 2) + "\n");
}
