import { createServer } from "node:net";
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const server = path.join(root, "src", "server.mjs");
const extensionPort = await new Promise((resolve, reject) => {
  const srv = createServer();
  srv.on("error", reject);
  srv.listen(0, "127.0.0.1", () => {
    const port = srv.address().port;
    srv.close(() => resolve(port));
  });
});
// A checkout itself may be under TEMP. Give the child its own isolated
// allowed root and exercise the boundary with a sibling inside our fixture.
const suiteRoot = mkdtempSync(path.join(os.tmpdir(), "codex-browser-control-smoke-"));
const smokeTraceDir = path.join(suiteRoot, "allowed");
mkdirSync(smokeTraceDir);
const rejectedPackageOutput = path.join(suiteRoot, "outside.jsonl");
const child = spawn(process.execPath, [server], {
  cwd: root,
  stdio: ["pipe", "pipe", "pipe"],
  env: {
    ...process.env,
    TEMP: smokeTraceDir, TMP: smokeTraceDir, TMPDIR: smokeTraceDir,
    BROWSER_CONTROL_ALLOWED_OUTPUT_DIRS: "",
    BROWSER_CONTROL_EXTENSION_PORT: String(extensionPort),
    BROWSER_CONTROL_EXTENSION_TOKEN: "smoke-test-token",
    BROWSER_CONTROL_OUTPUT_DIR: smokeTraceDir,
  },
});

const lines = readline.createInterface({ input: child.stdout, crlfDelay: Infinity });
const pending = new Map();
let nextId = 1;

lines.on("line", (line) => {
  const message = JSON.parse(line);
  const waiter = pending.get(message.id);
  if (!waiter) return;
  pending.delete(message.id);
  if (message.error) waiter.reject(new Error(message.error.message));
  else waiter.resolve(message.result);
});

child.stderr.on("data", (chunk) => process.stderr.write(chunk));

function request(method, params) {
  const id = nextId++;
  const payload = { jsonrpc: "2.0", id, method, params };
  child.stdin.write(`${JSON.stringify(payload)}\n`);
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error(`Timed out waiting for ${method}`));
    }, 10000);
    pending.set(id, {
      resolve: (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      reject: (error) => {
        clearTimeout(timer);
        reject(error);
      },
    });
  });
}

try {
  const initialized = await request("initialize", {
    protocolVersion: "2024-11-05",
    capabilities: {},
    clientInfo: { name: "protocol-smoke-test", version: "0.1.0" },
  });
  if (initialized.serverInfo?.name !== "codex-browser-control") {
    throw new Error("Unexpected serverInfo");
  }

  const listed = await request("tools/list", {});
  const names = listed.tools.map((tool) => tool.name);
  for (const required of [
    "browser_trace_start",
    "browser_trace_status",
    "browser_trace_stop",
    "browser_trace_export",
    "browser_backend_status",
    "browser_workflow",
    "browser_observe",
    "browser_start",
    "browser_status",
    "browser_stop",
    "browser_open",
    "browser_wait_for_new_tab",
    "browser_dialog",
    "browser_set_download_behavior",
    "browser_wait_for_download",
    "browser_grant_permissions",
    "browser_reset_permissions",
    "browser_playwright_status",
    "browser_playwright_start",
    "browser_playwright_open",
    "browser_playwright_click",
    "browser_playwright_type",
    "browser_playwright_screenshot",
    "browser_playwright_stop",
    "browser_click",
    "browser_type",
    "browser_screenshot",
    "browser_element_screenshot",
    "browser_region_screenshot",
    "browser_visual_analyze",
    "browser_visual_compare",
    "browser_scan",
    "browser_accessibility_snapshot",
    "browser_page_diagnostics",
    "browser_locator_find",
    "browser_actionability_check",
    "browser_locator_click",
    "browser_locator_type",
    "browser_execute_js_rich",
    "browser_cookies",
    "browser_cdp_batch",
    "browser_set_file_input_files",
    "browser_iframe_eval",
    "browser_dom_pierce",
    "browser_generic_command",
    "browser_extension_status",
    "browser_extension_list_tabs",
    "browser_extension_scan",
    "browser_extension_execute_js",
    "browser_extension_command",
  ]) {
    if (!names.includes(required)) throw new Error(`Missing tool ${required}`);
  }

  const status = await request("tools/call", { name: "browser_status", arguments: { port: 65530 } });
  if (!status.content?.[0]?.text?.includes('"connected": false')) {
    throw new Error("browser_status did not return the expected disconnected result");
  }

  const playwrightStatus = await request("tools/call", { name: "browser_playwright_status", arguments: {} });
  const playwrightStatusJson = JSON.parse(playwrightStatus.content?.[0]?.text || "{}");
  if (!playwrightStatusJson.ok || !Array.isArray(playwrightStatusJson.sessions)) {
    throw new Error("browser_playwright_status did not return a stable status payload");
  }

  const backendStatus = await request("tools/call", {
    name: "browser_backend_status",
    arguments: { port: 65530 },
  });
  const backendStatusJson = JSON.parse(backendStatus.content?.[0]?.text || "{}");
  if (!backendStatusJson.backends?.extension || !backendStatusJson.backends?.cdp || !backendStatusJson.backends?.playwright) {
    throw new Error("browser_backend_status did not report all three backends");
  }
  if (backendStatusJson.preferred !== null || !backendStatusJson.preserveLogin) {
    throw new Error("browser_backend_status silently recommended a context-changing fallback");
  }

  const workflow = await request("tools/call", {
    name: "browser_workflow",
    arguments: {
      steps: [
        { tool: "browser_status", args: { port: 65530 } },
        { tool: "browser_status", args: { port: "$0.data.port" } },
      ],
    },
  });
  const workflowJson = JSON.parse(workflow.content?.[0]?.text || "{}");
  if (!workflowJson.ok || workflowJson.completedSteps !== 2 || workflowJson.results?.[1]?.data?.port !== 65530) {
    throw new Error(`browser_workflow did not resolve and execute step references: ${JSON.stringify(workflowJson)}`);
  }

  const rejectedTracePath = await request("tools/call", {
    name: "browser_trace_start",
    arguments: { path: rejectedPackageOutput },
  });
  if (!rejectedTracePath.isError || !rejectedTracePath.content?.[0]?.text?.includes("allowed output root")) {
    throw new Error(`Trace path outside the output root was not rejected: ${JSON.stringify(rejectedTracePath)}`);
  }

  mkdirSync(smokeTraceDir, { recursive: true });
  const fakeChrome = path.join(smokeTraceDir, "chrome.exe");
  writeFileSync(fakeChrome, "not a browser", "utf8");
  const rejectedExecutable = await request("tools/call", {
    name: "browser_start",
    arguments: { port: 65528, executablePath: fakeChrome },
  });
  const rejectedExecutableText = rejectedExecutable.content?.[0]?.text || "";
  if (!rejectedExecutable.isError || !/(approved Chrome\/Edge installation path|real executable path)/.test(rejectedExecutableText)) {
    throw new Error(`Fake chrome.exe outside approved install roots was not rejected: ${JSON.stringify(rejectedExecutable)}`);
  }

  const traceStarted = await request("tools/call", {
    name: "browser_trace_start",
    arguments: { name: "smoke", dir: smokeTraceDir, includeConsole: true, includeNetwork: true },
  });
  const traceStartedJson = JSON.parse(traceStarted.content?.[0]?.text || "{}");
  if (!traceStartedJson.ok || !traceStartedJson.active?.id) {
    throw new Error("browser_trace_start did not create a trace");
  }

  await request("tools/call", { name: "browser_status", arguments: { port: 65529 } });
  const typedSecret = "TRACE_TYPED_SECRET_47d164";
  const workflowTypedSecret = "TRACE_WORKFLOW_TYPED_SECRET_f2cb19";
  const scriptSecret = "TRACE_SCRIPT_SECRET_c42b93";
  await request("tools/call", { name: "browser_playwright_type", arguments: { value: typedSecret, selector: "input" } });
  await request("tools/call", {
    name: "browser_workflow",
    arguments: { steps: [{ tool: "browser_type", args: { selector: "input", value: workflowTypedSecret } }] },
  });
  await request("tools/call", { name: "browser_extension_execute_js", arguments: { script: `return ${JSON.stringify(scriptSecret)}` } });

  const traceStatus = await request("tools/call", { name: "browser_trace_status", arguments: {} });
  const traceStatusJson = JSON.parse(traceStatus.content?.[0]?.text || "{}");
  if (!traceStatusJson.active || traceStatusJson.active.steps < 1) {
    throw new Error("browser_trace_status did not report traced tool calls");
  }

  const traceStopped = await request("tools/call", { name: "browser_trace_stop", arguments: {} });
  const traceStoppedJson = JSON.parse(traceStopped.content?.[0]?.text || "{}");
  if (!traceStoppedJson.ok || !traceStoppedJson.exported) {
    throw new Error("browser_trace_stop did not export the trace");
  }
  const traceText = readFileSync(traceStoppedJson.exported, "utf8");
  if (traceText.includes(typedSecret) || traceText.includes(workflowTypedSecret) || traceText.includes(scriptSecret) || traceText.includes('"preview"')) {
    throw new Error("Trace export retained typed text, script content, or a script preview");
  }
  const traceJson = JSON.parse(traceText);
  const typedStep = traceJson.steps.find((step) => step.tool === "browser_playwright_type");
  const workflowStep = traceJson.steps.find((step) => step.tool === "browser_workflow");
  const scriptStep = traceJson.steps.find((step) => step.tool === "browser_extension_execute_js");
  if (!String(typedStep?.args?.value || "").includes("redacted typed text")) {
    throw new Error(`Playwright typed text was not explicitly redacted: ${JSON.stringify(typedStep)}`);
  }
  if (!String(workflowStep?.args?.steps?.[0]?.args?.value || "").includes("redacted typed text")) {
    throw new Error(`Workflow typed text was not explicitly redacted: ${JSON.stringify(workflowStep)}`);
  }
  if (scriptStep?.args?.script?.length !== `return ${JSON.stringify(scriptSecret)}`.length || Object.keys(scriptStep.args.script).join(",") !== "length") {
    throw new Error(`Script trace metadata did not retain only length: ${JSON.stringify(scriptStep)}`);
  }

  const traceExported = await request("tools/call", { name: "browser_trace_export", arguments: {} });
  const traceExportedJson = JSON.parse(traceExported.content?.[0]?.text || "{}");
  if (!traceExportedJson.ok || !traceExportedJson.exported) {
    throw new Error("browser_trace_export did not export the last trace");
  }

  await new Promise((resolve) => setTimeout(resolve, 250));
  const unauthorized = await fetch(`http://127.0.0.1:${extensionPort}/link`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ cmd: "get_all_sessions" }),
  });
  if (unauthorized.status !== 401) {
    throw new Error(`Extension bridge accepted an unauthenticated request: HTTP ${unauthorized.status}`);
  }

  const authorized = await fetch(`http://127.0.0.1:${extensionPort}/link`, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-codex-browser-token": "smoke-test-token",
    },
    body: JSON.stringify({ cmd: "get_all_sessions" }),
  });
  const authorizedJson = await authorized.json();
  if (!authorized.ok || !Array.isArray(authorizedJson.r)) {
    throw new Error(`Extension bridge rejected an authenticated request: HTTP ${authorized.status}`);
  }

  const unsafe = await request("tools/call", {
    name: "browser_extension_command",
    arguments: { command: { cmd: "management", method: "list" } },
  });
  const unsafeText = unsafe.content?.[0]?.text || "";
  if (!unsafe.isError || !unsafeText.includes("management commands are disabled")) {
    throw new Error(`Unsafe extension management command was not rejected: ${unsafeText}`);
  }

  console.log(`OK: ${names.length} tools listed, protocol calls succeeded, bridge auth is enforced, and unsafe extension commands are gated.`);
} finally {
  child.kill();
  rmSync(suiteRoot, { recursive: true, force: true });
}
