// background.js - Codex Browser Control Bridge
try {
  importScripts('bridge-token.local.js');
} catch {
  // Public repo fallback; real installs should provide bridge-token.local.js.
}

const BRIDGE_PORT = Number(globalThis.CODEX_BROWSER_BRIDGE_PORT || 18795);
const BRIDGE_TOKEN = String(globalThis.CODEX_BROWSER_BRIDGE_TOKEN || '<local-extension-token>');
const ALLOW_UNSAFE_CSP_BYPASS = false;
const ALLOW_EXTENSION_MANAGEMENT = false;
const ALLOW_CONTENT_SETTINGS = false;

chrome.runtime.onInstalled.addListener(() => {
  console.log('Codex Browser Control Bridge installed');
  if (!chrome.declarativeNetRequest) return;
  const addRules = ALLOW_UNSAFE_CSP_BYPASS ? [{
      id: 9999, priority: 1,
      action: { type: 'modifyHeaders', responseHeaders: [
        { header: 'content-security-policy', operation: 'remove' },
        { header: 'content-security-policy-report-only', operation: 'remove' }
      ]},
      condition: { urlFilter: '*', resourceTypes: ['main_frame', 'sub_frame'] }
    }] : [];
  chrome.declarativeNetRequest.updateDynamicRules({
    removeRuleIds: [9999],
    addRules
  });
});

async function handleExtMessage(msg, sender) {
  if (msg.cmd === 'cookies') return await handleCookies(msg, sender);
  if (msg.cmd === 'cdp') return await handleCDP(msg, sender);
  if (msg.cmd === 'batch') return await handleBatch(msg, sender);
  if (msg.cmd === 'tabs') {
    try {
      if (msg.method === 'create') {
        const tab = await chrome.tabs.create({
          url: msg.url,
          active: msg.active !== undefined ? msg.active : false,
          index: msg.index,
          windowId: msg.windowId,
          openerTabId: msg.openerTabId
        });
        return { ok: true, data: { id: tab.id, url: tab.url, title: tab.title, active: tab.active, windowId: tab.windowId } };
      }
      if (msg.method === 'switch') {
        const tab = await chrome.tabs.update(msg.tabId, { active: true });
        await chrome.windows.update(tab.windowId, { focused: true });
        return { ok: true };
      }
      if (msg.method === 'remove' || msg.method === 'close') {
        const targetId = msg.tabId || sender.tab?.id;
        if (!targetId) return { ok: false, error: 'no tabId' };
        await chrome.tabs.remove(Number(targetId));
        return { ok: true, data: { removedTabId: Number(targetId) } };
      }
      const tabs = (await chrome.tabs.query({})).filter(t => isScriptable(t.url));
      const data = tabs.map(t => ({ id: t.id, url: t.url, title: t.title, active: t.active, windowId: t.windowId }));
      return { ok: true, data };
    } catch (e) { return { ok: false, error: e.message }; }
  }
  if (msg.cmd === 'management') {
    if (!ALLOW_EXTENSION_MANAGEMENT || !chrome.management) {
      return { ok: false, error: 'extension management commands are disabled' };
    }
    try {
      if (msg.method === 'list') {
        const all = await chrome.management.getAll();
        return { ok: true, data: all.map(e => ({ id: e.id, name: e.name, enabled: e.enabled, type: e.type, version: e.version })) };
      }
      if (msg.method === 'reload') {
    chrome.alarms.create('codex-browser-bridge-self-reload', { when: Date.now() + 200 });
        return { ok: true };
      }
      if (msg.method === 'disable') {
        await chrome.management.setEnabled(msg.extId, false);
        return { ok: true };
      }
      if (msg.method === 'enable') {
        await chrome.management.setEnabled(msg.extId, true);
        return { ok: true };
      }
      return { ok: false, error: 'Unknown method: ' + msg.method };
    } catch (e) { return { ok: false, error: e.message }; }
  }
  if (msg.cmd === 'contentSettings') {
    if (!ALLOW_CONTENT_SETTINGS || !chrome.contentSettings) {
      return { ok: false, error: 'contentSettings commands are disabled' };
    }
    try {
      const type = msg.type || 'automaticDownloads';
      const setting = msg.setting || 'allow';
      const pattern = msg.pattern || '<all_urls>';
      await chrome.contentSettings[type].set({
        primaryPattern: pattern,
        setting: setting
      });
      return { ok: true };
    } catch (e) { return { ok: false, error: e.message }; }
  }
  return { ok: false, error: 'Unknown cmd: ' + msg.cmd };
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg === 'status' && sender.id === chrome.runtime.id) {
    ensureBridgeConnection();
    sendResponse({ready:Boolean(ws && ws.readyState === WebSocket.OPEN && ws.geminiReady)});
    return false;
  }
  handleExtMessage(msg, sender).then(sendResponse);
  return true;
});

async function handleCookies(msg, sender) {
  try {
    let url = msg.url || sender.tab?.url;
    if (!url && msg.tabId) {
      const tab = await chrome.tabs.get(msg.tabId);
      url = tab.url;
    }
    const origin = url.match(/^https?:\/\/[^\/]+/)[0];
    const all = await chrome.cookies.getAll({ url });
    const part = await chrome.cookies.getAll({ url, partitionKey: { topLevelSite: origin } }).catch(() => []);
    const merged = [...all];
    for (const c of part) {
      if (!merged.some(x => x.name === c.name && x.domain === c.domain)) merged.push(c);
    }
    return { ok: true, data: merged };
  } catch (e) {
    return { ok: false, error: e.message };
  }
}

async function handleBatch(msg, sender) {
  const R = [];
  const deadline = debuggerDeadline(msg);
  const resolve$N = (params) => JSON.parse(JSON.stringify(params || {}).replace(/"\$(\d+)\.([^"]+)"/g,
    (_, i, path) => { let v = R[+i]; for (const k of path.split('.')) v = v[k]; return JSON.stringify(v); }));
  try {
    for (let i = 0; i < msg.commands.length; i++) {
      const c = msg.commands[i];
      if (c.tabId === undefined && msg.tabId !== undefined) c.tabId = msg.tabId;
      if (c.cmd === 'cookies') {
        R.push(await handleCookies(c, sender));
      } else if (c.cmd === 'tabs') {
        const tabs = (await chrome.tabs.query({})).filter(t => isScriptable(t.url));
        R.push({ ok: true, data: tabs.map(t => ({ id: t.id, url: t.url, title: t.title, active: t.active, windowId: t.windowId })) });
      } else if (c.cmd === 'cdp') {
        const tabId = c.tabId || msg.tabId || sender.tab?.id;
        await withTabDebuggerLock(tabId, deadline, async send => {
          while (true) {
            const command = msg.commands[i];
            R.push(await send(command.method, resolve$N(command.params)));
            const next = msg.commands[i + 1];
            if (next?.cmd !== 'cdp' || (next.tabId || msg.tabId || sender.tab?.id) !== tabId) break;
            i++;
          }
        });
      } else {
        R.push({ ok: false, error: 'unknown cmd: ' + c.cmd });
      }
    }
    return { ok: true, results: R };
  } catch (e) {
    return { ok: false, error: e.message, results: R };
  }
}

// Serialize chrome.debugger attach/send/detach per tabId to prevent concurrent CDP collisions.
const tabDebuggerQueues = new Map();
function debuggerDeadline(msg) {
  const ms = Number(msg.timeoutMs ?? 15000);
  return Date.now() + (Number.isFinite(ms) ? Math.min(120000, Math.max(1000, ms)) : 15000);
}

async function beforeDeadline(deadline, run) {
  const remaining = deadline - Date.now();
  if (remaining <= 0) throw new Error('CDP timeout');
  let timer;
  try {
    return await Promise.race([run(), new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('CDP timeout')), remaining);
    })]);
  } finally {
    clearTimeout(timer);
  }
}

function withTabDebuggerLock(tabId, deadline, fn) {
  const key = Number(tabId);
  const prev = tabDebuggerQueues.get(key) || Promise.resolve();
  const next = prev.then(async () => {
    if (Date.now() >= deadline) throw new Error('CDP timeout waiting for tab');
    try {
      await beforeDeadline(deadline, () => chrome.debugger.attach({ tabId }, '1.3'));
      return await fn((method, params) => beforeDeadline(deadline,
        () => chrome.debugger.sendCommand({ tabId }, method, params)));
    } finally {
      const detach = chrome.debugger.detach({ tabId }).catch(() => {});
      if (Date.now() < deadline) await beforeDeadline(deadline, () => detach);
    }
  });
  const cleanup = next.catch(() => {}).finally(() => {
    if (tabDebuggerQueues.get(key) === cleanup) tabDebuggerQueues.delete(key);
  });
  tabDebuggerQueues.set(key, cleanup);
  // Expired waiters must leave the previous owner's queue intact.
  return beforeDeadline(deadline, () => next);
}

async function handleCDP(msg, sender) {
  const tabId = msg.tabId || sender.tab?.id;
  if (!tabId) return { ok: false, error: 'no tabId' };
  try {
    const data = await withTabDebuggerLock(tabId, debuggerDeadline(msg), send => send(msg.method, msg.params || {}));
    return { ok: true, data };
  } catch (e) {
    return { ok: false, error: e.message };
  }
}
// Filter out chrome:// and other internal tabs that can't be scripted
const isScriptable = url => url && /^https?:/.test(url);

// --- Shared page/CDP script builder core ---
function buildExecScript(code, errorHandler) {
  return `(async () => {
    function smartProcessResult(result) {
      if (result === null || result === undefined || typeof result !== 'object') return result;
      try { if (result.window === result && result.document) return '[Window: ' + (result.location?.href || 'about:blank') + ']'; } catch(_){}
      if (typeof jQuery !== 'undefined' && result instanceof jQuery) {
        const elements = []; for (let i = 0; i < result.length; i++) { if (result[i] && result[i].nodeType === 1) elements.push(result[i].outerHTML); } return elements;
      }
      if (result instanceof NodeList || result instanceof HTMLCollection) {
        const elements = []; for (let i = 0; i < result.length; i++) { if (result[i] && result[i].nodeType === 1) elements.push(result[i].outerHTML); } return elements;
      }
      if (result.nodeType === 1) return result.outerHTML;
      if (!Array.isArray(result) && typeof result === 'object' && 'length' in result && typeof result.length === 'number') {
        const firstElement = result[0];
        if (firstElement && firstElement.nodeType === 1) {
          const elements = []; const length = Math.min(result.length, 100);
          for (let i = 0; i < length; i++) { const elem = result[i]; if (elem && elem.nodeType === 1) elements.push(elem.outerHTML); } return elements;
        }
      }
      try { return JSON.parse(JSON.stringify(result, function(key, value) { if (typeof value === 'object' && value !== null) { if (value.nodeType === 1) return value.outerHTML; if (value === window || value === document) return '[Object]'; try { if (value.window === value && value.document) return '[Window]'; } catch(_){} } return value; })); } catch (e) { return '[鏃犳硶搴忓垪鍖? ' + e.message + ']'; }
    }
    try {
      const jsCode = ${JSON.stringify(code)}.trim();
      const lines = jsCode.split(/\\r?\\n/).filter(l => l.trim());
      const lastLine = lines.length > 0 ? lines[lines.length - 1].trim() : '';
      const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
      let r;
      function _air(c) { const ls = c.split(/\\r?\\n/); let i = ls.length - 1; while (i >= 0 && !ls[i].trim()) i--; if (i < 0) return c; const t = ls[i].trim(); if (/^(return |return;|return$|let |const |var |if |if\\(|for |for\\(|while |while\\(|switch|try |throw |class |function |async |import |export |\\/\\/|})/.test(t)) return c; ls[i] = ls[i].match(/^(\\s*)/)[1] + 'return ' + t; return ls.join('\\n'); }
      if (lastLine.startsWith('return')) {
        r = await (new AsyncFunction(jsCode))();
      } else {
        try { r = eval(jsCode); if (r instanceof Promise) r = await r; } catch (e) {
          if (e instanceof SyntaxError && (/return/i.test(e.message) || /await/i.test(e.message))) { r = await (new AsyncFunction(_air(jsCode)))(); } else throw e;
        }
      }
      return { ok: true, data: smartProcessResult(r) };
    } catch (e) {
      ${errorHandler}
    }
  })()`;
}

function buildPageScript(code) {
  return buildExecScript(code, `
      const errMsg = e.message || String(e);
      return { ok: false, error: { name: e.name || 'Error', message: errMsg, stack: e.stack || '' },
        csp: errMsg.includes('Refused to evaluate') || errMsg.includes('unsafe-eval') || errMsg.includes('Content Security Policy') };
  `);
}

function buildCdpScript(code) {
  return buildExecScript(code, `
      return { ok: false, error: { name: e.name || 'Error', message: e.message || String(e), stack: e.stack || '' } };
  `);
}

// --- WebSocket Client for TMWebDriver ---
let ws = null;
const MANAGED = typeof globalThis.geminiPair === 'function';
const WS_URL = MANAGED ? 'ws://127.0.0.1:' + BRIDGE_PORT + '/gemini' : `ws://127.0.0.1:${BRIDGE_PORT}/?token=${encodeURIComponent(BRIDGE_TOKEN)}`;

function scheduleProbe() {
  // Use chrome.alarms to survive MV3 service worker suspension
  chrome.alarms.create('codex-browser-bridge-ws-probe', { delayInMinutes: 0.083 }); // ~5s
}

function scheduleKeepalive() {
  // Keep SW alive while WS is connected (~25s, under 30s SW timeout)
  chrome.alarms.create('codex-browser-bridge-ws-keepalive', { delayInMinutes: 0.4 }); // ~24s
}

async function isServerAlive() {
  try {
    const ctrl = new AbortController();
    setTimeout(() => ctrl.abort(), 2000);
    await fetch(`http://127.0.0.1:${BRIDGE_PORT}`, { signal: ctrl.signal });
    return true; // The port is listening.
  } catch (e) {
    return false; // Unreachable.
  }
}

chrome.alarms.onAlarm.addListener(async (alarm) => {
  if (alarm.name === 'codex-browser-bridge-self-reload') {
    chrome.runtime.reload();
    return;
  }
  if (alarm.name === 'codex-browser-bridge-ws-keepalive') {
    // Keepalive: ping to keep SW alive + detect dead connections
    if (ws && ws.readyState === WebSocket.OPEN && ws.geminiReady) {
      try { ws.send('{"type":"ping"}'); } catch (_) {}
      scheduleKeepalive();
    } else {
      // Connection lost, switch to probe mode
      ws = null;
      scheduleProbe();
    }
  }
  if (alarm.name === 'codex-browser-bridge-ws-probe') {
    if (ws && ws.readyState <= 1) return; // Already connected/connecting
    if (await isServerAlive()) {
      console.log('[CodexBridge-WS] Server detected, connecting...');
      connectWS();
    } else {
      scheduleProbe(); // Server not up, keep probing
    }
  }
});

async function handleWsExec(data) {
  const tabId = data.tabId;
  console.log('[CodexBridge-WS] Exec request', data.id, 'on tab', tabId);
  ws.send(JSON.stringify({ type: 'ack', id: data.id }));
  if (!tabId) {
    ws.send(JSON.stringify({ type: 'error', id: data.id, error: 'No tabId provided' }));
    return;
  }
  // Use onCreated listener to reliably capture new tabs (avoids race condition with query-diff)
  const newTabIds = new Set();
  const onCreated = (tab) => { newTabIds.add(tab.id); };
  chrome.tabs.onCreated.addListener(onCreated);
  try {
    let res;
    try {
      const result = await chrome.scripting.executeScript({
        target: { tabId },
        world: 'MAIN',
        func: async (s) => await eval(s),
        args: [buildPageScript(data.code)]
      });
      res = result[0]?.result;
      if (res === null || res === undefined) {
        console.log('[CodexBridge-WS] executeScript returned null/undefined, treating as CSP issue');
        res = { ok: false, error: { name: 'Error', message: 'executeScript returned null (possible CSP or context issue)', stack: '' }, csp: true };
      }
    } catch (e) {
      console.log('[CodexBridge-WS] scripting.executeScript failed:', e.message);
      res = { ok: false, error: { name: e.name || 'Error', message: e.message || String(e), stack: e.stack || '' }, csp: true };
    }
    // CDP fallback for CSP-restricted pages
    if (res && !res.ok && res.csp) {
      console.log('[CodexBridge-WS] CDP fallback for tab', tabId);
      const wrappedCode = buildCdpScript(data.code);
      try {
        const cdpRes = await withTabDebuggerLock(tabId, debuggerDeadline(data), send => send('Runtime.evaluate', {
          expression: wrappedCode, awaitPromise: true, returnByValue: true
        }));
        if (cdpRes.exceptionDetails) {
          const desc = cdpRes.exceptionDetails.exception?.description || 'CDP Error';
          res = { ok: false, error: { name: 'Error', message: desc, stack: desc } };
        } else {
          res = cdpRes.result.value;
        }
      } catch (cdpErr) {
        res = { ok: false, error: { name: 'Error', message: 'CDP fallback failed: ' + cdpErr.message, stack: '' } };
      }
    }
    // Grace period for async tab creation (e.g. link click with target=_blank)
    if (newTabIds.size === 0) await new Promise(r => setTimeout(r, 200));
    chrome.tabs.onCreated.removeListener(onCreated);
    // Get full info for captured new tabs
    const newTabs = [];
    for (const id of newTabIds) {
      try { const t = await chrome.tabs.get(id); newTabs.push({id: t.id, url: t.url, title: t.title}); } catch (_) {}
    }
    if (res?.ok) {
      ws.send(JSON.stringify({ type: 'result', id: data.id, result: res.data, newTabs }));
    } else {
      // Never log evaluated page content.
      ws.send(JSON.stringify({ type: 'error', id: data.id, error: res?.error || 'Unknown error', newTabs }));
    }
  } catch (e) {
    ws.send(JSON.stringify({ type: 'error', id: data.id, error: { name: e.name || 'Error', message: e.message || String(e), stack: e.stack || '' } }));
  } finally {
    chrome.tabs.onCreated.removeListener(onCreated);
  }
}

function connectWS() {
  if (ws && ws.readyState <= 1) return; // CONNECTING or OPEN
  ws = null;
  console.log('[CodexBridge-WS] Connecting on local port', BRIDGE_PORT);
  try {
    ws = new WebSocket(WS_URL);
  } catch (e) {
    console.error('[CodexBridge-WS] Constructor error:', e);
    ws = null;
    scheduleProbe();
    return;
  }
  const current = ws;
  ws.onopen = async () => {
    if (MANAGED) {
      try { await globalThis.geminiPair(current, BRIDGE_TOKEN); }
      catch { current.close(); return; }
    } else { current.geminiReady = true; }
    if (current !== ws) return;
    console.log('[CodexBridge-WS] Connected!');
    scheduleKeepalive(); // Keep SW alive while connected
    const tabs = (await chrome.tabs.query({})).filter(t => isScriptable(t.url));
    ws.send(JSON.stringify({
      type: 'ext_ready',
      tabs: tabs.map(t => ({ id: t.id, url: t.url, title: t.title }))
    }));
    console.log('[CodexBridge-WS] Sent ext_ready with', tabs.length, 'tabs');
  };
  ws.onmessage = async (event) => {
    if (current !== ws || !current.geminiReady) return;
    try {
      const data = JSON.parse(event.data);
      if (data.id && data.code) {
        let code = data.code;
        if (MANAGED && code?.cmd === 'gemini_anchor') {
          try {
            const result = await geminiOpenAnchor(code.slot);
            current.send(JSON.stringify({type:'result',id:data.id,result}));
          } catch {
            current.send(JSON.stringify({type:'error',id:data.id,error:'anchor_unavailable'}));
          }
          return;
        }
        // If code is a JSON string representing an object, parse it
        if (typeof code === 'string') {
          try { const p = JSON.parse(code); if (p && typeof p === 'object') code = p; } catch (_) {}
        }
        if (typeof code === 'object' && code !== null && code.cmd) {
          // Custom protocol message 鈫?route to handleExtMessage
          if (code.tabId === undefined && data.tabId !== undefined) code.tabId = data.tabId;
          const res = await handleExtMessage(code, {});
          ws.send(JSON.stringify({ type: res.ok ? 'result' : 'error', id: data.id, result: res.data ?? res.results ?? res, error: res.error }));
        } else if (typeof code === 'string') {
          // Plain JS code
          await handleWsExec(data);
        } else if (typeof code === 'object' && code !== null) {
          // Object without cmd 鈫?legacy extension message
          const msg = code.tabId === undefined && data.tabId !== undefined ? { ...code, tabId: data.tabId } : code;
          const res = await handleExtMessage(msg, {});
          ws.send(JSON.stringify({ type: res.ok ? 'result' : 'error', id: data.id, result: res.data ?? res.results ?? res, error: res.error }));
        }
      }
    } catch (e) {
      console.error('[CodexBridge-WS] message parse error', e);
    }
  };
  ws.onclose = () => {
    if (current !== ws) return;
    if (MANAGED) setTimeout(ensureBridgeConnection,1800);
    console.log('[CodexBridge-WS] Disconnected');
    ws = null;
    scheduleProbe();
  };
  ws.onerror = (e) => {
    console.debug('[CodexBridge-WS] Connection unavailable');
    // onclose will fire after this, which triggers reconnect
  };
}

// Initial connect + wake-up hooks
connectWS();
chrome.runtime.onStartup.addListener(() => connectWS());
chrome.runtime.onInstalled.addListener(() => connectWS());

// Sync tab list on changes
function ensureBridgeConnection() {
  if (!ws || ws.readyState >= WebSocket.CLOSING) {
    connectWS();
  }
}

async function sendTabsUpdate() {
  if (!ws || ws.readyState !== WebSocket.OPEN || !ws.geminiReady) {
    ensureBridgeConnection();
    return;
  }
  const tabs = (await chrome.tabs.query({})).filter(t => isScriptable(t.url) && !/streamlit/i.test(t.title));
  ws.send(JSON.stringify({
    type: 'tabs_update',
    tabs: tabs.map(t => ({ id: t.id, url: t.url, title: t.title }))
  }));
}

function wakeAndSendTabsUpdate() {
  ensureBridgeConnection();
  sendTabsUpdate().catch(e => console.warn('[CodexBridge-WS] tabs_update failed:', e.message));
}

chrome.tabs.onUpdated.addListener((_, changeInfo) => {
  if (changeInfo.status === 'complete') wakeAndSendTabsUpdate();
});
chrome.tabs.onRemoved.addListener(() => wakeAndSendTabsUpdate());
chrome.tabs.onCreated.addListener(() => wakeAndSendTabsUpdate());
chrome.tabs.onActivated.addListener(() => wakeAndSendTabsUpdate());
chrome.windows.onFocusChanged.addListener(() => wakeAndSendTabsUpdate());
