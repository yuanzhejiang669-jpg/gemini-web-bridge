'use strict';
// setup.py builds this static file from gemini/page.js. Never evaluate received JavaScript.
importScripts('pairing.js','page-entry.js');
const operations = new Set(['probe', 'inspect', 'reusable', 'abandon', 'reattach', 'loaded',
  'configure', 'prepare', 'send', 'accepted', 'close_ok', 'park', 'poll',
  'capabilities', 'web_history', 'observe_tab', 'disposable', 'stage_begin', 'stage_end', 'stage_chunk', 'stage_clear',
  'upload', 'upload_status', 'image_chunk', 'start_research']);
const seen = new Map(), restore = new Map();
let socket, connecting = false, refreshTimer, retryTimer, ready = false;
const app = url => /^https:\/\/gemini\.google\.com\/(?:u\/\d+\/)?app(?:\/[\w-]+)?\/?(?:[?#].*)?$/.test(url || '');
const usable = t => !!t && app(t.url) && (!t.pendingUrl || app(t.pendingUrl)) && !t.incognito;
const visibleTab = t => ({id:t.id, windowId:t.windowId, url:t.url, active:t.active, pinned:t.pinned, audible:t.audible});

async function own(id) {
  if (!Number.isSafeInteger(id) || id < 1) return false;
  const key = 'created-' + id;
  return (await chrome.storage.session.get(key))[key] === true;
}
async function allowed(id) {
  const tab = await chrome.tabs.get(id);
  if (!usable(tab)) throw Error('tab');
  return tab;
}
async function perform(anchor, command) {
  if (!command || typeof command !== 'object' || !Number.isSafeInteger(anchor)) throw Error('command');
  const parent = await allowed(anchor);
  const id = command.tabId ?? anchor;
  if (!Number.isSafeInteger(id)) throw Error('id');
  if (command.cmd === 'gemini') {
    const args = command.params;
    if (!args || !operations.has(args.op) || !/^[a-f0-9]{64}$/.test(args.fingerprint)) throw Error('operation');
    if (id !== anchor) {
      if (!(await own(id)) || (await allowed(id)).windowId !== parent.windowId) throw Error('owner');
    }
    // Only the bridge's background tabs receive edits. A user's anchor is read-only.
    if (!['probe','inspect'].includes(args.op) && !(await own(id))) throw Error('owner');
    const result = await chrome.scripting.executeScript({
      target: {tabId:id, frameIds:[0]}, world:'MAIN', func:geminiPage, args:[args]
    });
    if (!result[0]?.result) throw Error('page');
    return result[0].result;
  }
  if (command.cmd !== 'tabs') throw Error('command');
  if (command.method === 'list') {
    const tabs = await chrome.tabs.query({windowId:parent.windowId});
    return tabs.filter(t => usable(t) || t.active).map(t => usable(t) ? visibleTab(t) :
      {id:t.id, windowId:t.windowId, active:true, url:''});
  }
  if (command.method === 'create') {
    if (!app(command.url) || command.active !== false ||
        !/^https:\/\/gemini\.google\.com\/(?:u\/\d+\/)?app(?:\/[\w-]+)?(?:\?codex_ready=1#codex-gemini)?$/.test(command.url))
      throw Error('destination');
    const created = await chrome.tabs.create({windowId:parent.windowId, active:false, url:command.url});
    await chrome.storage.session.set({['created-' + created.id]:true});
    refresh();
    return {id:created.id};
  }
  if (command.method === 'remove') {
    if (!(await own(id))) throw Error('owner');
    const tab = await allowed(id);
    if (tab.windowId !== parent.windowId || tab.active || tab.pinned || tab.audible) throw Error('unsafe');
    await chrome.tabs.remove(id);
    return {removed:true};
  }
  if (command.method === 'activate') {
    const origin = command.origin;
    if (!await own(origin) || (await allowed(origin)).windowId !== parent.windowId) throw Error('owner');
    const target = await chrome.tabs.get(id);
    if (target.windowId !== parent.windowId) throw Error('window');
    if (id === origin) {
      const [previous] = await chrome.tabs.query({windowId:parent.windowId,active:true});
      if (!previous) throw Error('inactive');
      restore.set(origin, previous.id);
    } else {
      if (restore.get(origin) !== id || !(await allowed(origin)).active) throw Error('focus');
      restore.delete(origin);
    }
    await chrome.tabs.update(id,{active:true});
    return {activated:true};
  }
  throw Error('command');
}

function send(ws, message) {
  if (socket === ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(message));
}
async function announce(ws, type = 'tabs_update') {
  const tabs = (await chrome.tabs.query({})).filter(usable).map(visibleTab);
  send(ws,{type,tabs});
}
function refresh() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    if (ready) announce(socket).catch(() => {});
    else connect();
  }, 80);
}
async function receive(ws, event) {
  if (socket !== ws || !ready) return;
  let data;
  try { data = JSON.parse(event.data); } catch { return; }
  if (!data?.id || seen.has(data.id)) return;
  seen.set(data.id, true);
  if (seen.size > 2048) seen.delete(seen.keys().next().value);
  send(ws,{type:'ack',id:data.id});
  try {
    const result = data.code?.cmd === 'gemini_anchor' ?
      await geminiOpenAnchor(data.code.slot) : await perform(data.tabId, data.code);
    send(ws,{type:'result',id:data.id,result});
  } catch {
    send(ws,{type:'error',id:data.id,error:'gemini_command_failed'});
  }
}
function retry() {
  clearTimeout(retryTimer);
  retryTimer = setTimeout(connect, 1750);
}
async function connect() {
  if (connecting || socket && socket.readyState < WebSocket.CLOSING) return;
  connecting = true;
  try {
    const {port, token} = await (await fetch(chrome.runtime.getURL('connection.json'),{cache:'no-store'})).json();
    if (!Number.isInteger(port) || port < 1024 || port > 65535 || !/^[a-f0-9]{64}$/.test(token)) return;
    // Authenticate the local server before sharing tab URLs. No secret in the URL.
    const ws = new WebSocket('ws://127.0.0.1:' + port + '/gemini');
    socket = ws;
    const timer = setTimeout(() => { if (!ready && socket === ws) ws.close(); }, 4000);
    ws.onopen = async () => {
      try {
        await geminiPair(ws, token);
        if (socket !== ws || ws.readyState !== WebSocket.OPEN) return;
        ws.onmessage = event => receive(ws, event);
        ready = true;
        clearTimeout(timer);
        await announce(ws,'ext_ready');
      } catch { ws.close(); }
    };
    ws.onclose = () => {
      clearTimeout(timer);
      if (socket !== ws) return;
      ready = false;
      socket = null;
      retry();
    };
    ws.onerror = () => ws.close();
  } catch { retry(); }
  finally { connecting = false; }
}
setInterval(() => { if (ready) send(socket,{type:'ping'}); }, 20000);
chrome.runtime.onInstalled.addListener(() => { chrome.alarms.create('reconnect',{periodInMinutes:1}); connect(); });
chrome.runtime.onStartup.addListener(connect);
chrome.alarms.onAlarm.addListener(connect);
chrome.tabs.onUpdated.addListener((id, change) => { if (change.url || change.status === 'complete') refresh(); });
chrome.tabs.onCreated.addListener(refresh);
chrome.tabs.onActivated.addListener(refresh);
chrome.tabs.onRemoved.addListener(id => {
  restore.delete(id);
  chrome.storage.session.remove('created-' + id).catch(() => {});
  refresh();
});
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg === 'status' && sender.id === chrome.runtime.id) { connect(); reply({ready}); }
});
connect();
