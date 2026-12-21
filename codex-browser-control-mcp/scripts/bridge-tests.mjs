import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { once } from "node:events";
import { createServer } from "node:net";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

// Exercise the actual stdio server and /link proxy. Intercept CDP in each
// child so these tests never contact a developer's browser on port 9222.
const failure = { exceptionDetails: { exception: { description: "fixture exception" } } };
if (process.argv[2] === "--fixture") {
  const request = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    const { pathname, port } = new URL(url);
    if (pathname === "/link") return request(url, options);
    if (port === "9222") throw new TypeError("fetch failed", { cause: { code: "ECONNREFUSED" } });
    if (pathname === "/json/list") {
      return Response.json([{ type: "page", id: "raw", webSocketDebuggerUrl: "ws://fixture/" }]);
    }
    if (pathname === "/json/new" && options.method === "PUT") throw new Error("lost PUT reply");
    throw new Error("unexpected CDP request");
  };
  globalThis.WebSocket = class extends EventTarget {
    constructor() {
      super();
      queueMicrotask(() => this.dispatchEvent(new Event("open")));
    }
    send(text) {
      const { id, method } = JSON.parse(text);
      const result = method === "Runtime.evaluate" ? failure : {};
      this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify({ id, result }) }));
    }
    close() {}
  };
  await import("../src/server.mjs");
} else {
  await runTests();
}

async function runTests() {
  const address = createServer();
  address.listen(0, "127.0.0.1");
  await once(address, "listening");
  const { port } = address.address();
  await new Promise((resolve) => address.close(resolve));
  const token = randomUUID();
  const children = [];
  function start() {
    const child = spawn(process.execPath, [fileURLToPath(import.meta.url), "--fixture"], {
      windowsHide: true,
      stdio: ["pipe", "pipe", "inherit"],
      env: {
        ...process.env,
        BROWSER_CONTROL_HOST: "", BROWSER_CONTROL_PORT: "",
        BROWSER_CONTROL_EXTENSION_BRIDGE: "1", BROWSER_CONTROL_EXTENSION_HOST: "127.0.0.1",
        BROWSER_CONTROL_EXTENSION_PORT: String(port), BROWSER_CONTROL_EXTENSION_TOKEN: token,
      },
    });
    children.push(child);
    const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
    let id = 0;
    return async (name, args = {}, expectError = false) => {
      const params = { name, arguments: args };
      child.stdin.write(JSON.stringify({ jsonrpc: "2.0", method: "tools/call", id: ++id, params }) + "\n");
      const { value } = await lines.next();
      const reply = JSON.parse(value);
      assert.equal(reply.id, id);
      assert.equal(Boolean(reply.result.isError), expectError, value);
      return JSON.parse(reply.result.content[0].text);
    };
  }

  const timer = setTimeout(() => children.forEach(child => child.kill()), 15000);
  let socket;
  try {
    const direct = start();
    assert.equal((await direct("browser_extension_status")).listening, true);
    socket = new WebSocket(`ws://127.0.0.1:${port}/?token=${token}`);
    await once(socket, "open");
    socket.send(JSON.stringify({ type: "ext_ready", tabs: [{ id: 23, url: "https://example.test/" }] }));
    const calls = [];
    const newTabs = [{ id: 19 }];
    const nested = { data: "page data", newTabs: [], exceptionDetails: "page data" };
    socket.onmessage = ({ data }) => {
      const { id, code } = JSON.parse(data);
      calls.push(code);
      let result = { result: { value: 42 } };
      if (typeof code === "string") result = nested;
      else if (code.cmd === "batch") result = [failure];
      else if (code.cmd === "tabs") result = { id: 24 };
      else if (code.params?.expression === "fail") result = failure;
      else if (code.params?.expression !== "6*7") result = { result: { value: { text: "snapshot", elements: [] } } };
      socket.send(JSON.stringify({ id, type: "result", result, newTabs }));
    };
    const proxy = start();
    assert.equal((await proxy("browser_extension_status")).diagnostics.mode, "proxy");
    const command = { cmd: "cdp", method: "Runtime.evaluate", params: { expression: "6*7" } };
    const bad = { ...command, params: { expression: "fail" } };
    for (const call of [direct, proxy]) {
      const list = await call("browser_list_tabs");
      assert.equal(list.backend, "extension");
      assert.equal(list.tabs[0].id, "23");
      const reply = await call("browser_extension_command", { command });
      assert.equal(reply.result.result.value, 42);
      assert.deepEqual(reply.newTabs, newTabs);
      const script = await call("browser_extension_execute_js", { script: "fixture" });
      assert.deepEqual(script.js_return, nested);
      assert.deepEqual(script.newTabs, newTabs);
      for (const command of [bad, { cmd: "batch", commands: [bad] }]) {
        assert.match((await call("browser_extension_command", { command }, true)).error, /fixture exception/);
      }
      const snap = await call("browser_snapshot", { incremental: true });
      assert.equal(snap.cacheKey, "extension:23");
      assert.equal(snap.snapshot.text, "snapshot");
      assert.equal((await call("browser_snapshot", { backend: "extension", tabId: "23", incremental: true })).changed, false);
      const url = "https://example.test/";
      assert.equal((await call("browser_open", { url })).tabId, "24");
      assert.deepEqual(calls.at(-1), { cmd: "tabs", method: "create", url, active: false });
      const count = calls.length;
      await call("browser_snapshot", { backend: "extension", tabId: "gone" }, true);
      await call("browser_snapshot", { tabId: "23" }, true);
      await call("browser_list_tabs", { port: 9222 }, true);
      await call("browser_list_tabs", { backend: "cdp" }, true);
      await call("browser_open", { url: "file:///fixture" }, true);
      await call("browser_open", { url, backend: "extension", port: 9222 }, true);
      assert.match((await call("browser_open", { url, port: 9333 }, true)).error, /lost PUT reply/);
      assert.match((await call("browser_cdp", { port: 9333, method: bad.method }, true)).error, /fixture exception/);
      const batch = await call("browser_cdp_batch", { port: 9333, commands: [bad, command] }, true);
      assert.equal(batch.results.length, 1);
      assert.equal(calls.length, count);
    }
    console.log("OK: direct and proxy results, CDP exceptions, tab selection and single-dispatch navigation.");
  } finally {
    clearTimeout(timer);
    socket?.close();
    for (const child of children) child.kill();
  }
}
