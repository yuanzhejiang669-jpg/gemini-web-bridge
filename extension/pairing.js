'use strict';
// Only loaded by managed installs. The first frame contains a random nonce.
// Neither side sends the shared secret or any tab data before authentication.
globalThis.geminiPair = async function pair(ws, token) {
  const hex = bytes => Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2,'0')).join('');
  const nonce = hex(crypto.getRandomValues(new Uint8Array(32)));
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey('raw',enc.encode(token),{name:'HMAC',hash:'SHA-256'},false,['sign','verify']);
  const response = await new Promise((resolve,reject) => {
    const timeout = setTimeout(()=>reject(Error('timeout')),3500);
    const receive = event => { clearTimeout(timeout); resolve(event.data); };
    ws.addEventListener('message',receive,{once:true});
    ws.send(JSON.stringify({type:'hello',nonce}));
  });
  const data = JSON.parse(response);
  if (data.type !== 'challenge' || !/^[a-f0-9]{64}$/.test(data.nonce) || !/^[a-f0-9]{64}$/.test(data.proof))
    throw Error('invalid_challenge');
  const context = nonce + ':' + data.nonce;
  const signature = Uint8Array.from(data.proof.match(/../g),v=>parseInt(v,16));
  if (!await crypto.subtle.verify('HMAC',key,signature,enc.encode('server:' + context)))
    throw Error('wrong_server');
  const proof = hex(await crypto.subtle.sign('HMAC',key,enc.encode('extension:' + context)));
  const ua = globalThis.navigator?.userAgent || '';
  const brands = globalThis.navigator?.userAgentData?.brands?.map(item => item.brand) || [];
  const family = brands.includes('Microsoft Edge') || /\bEdg\//.test(ua) ? 'edge' :
    brands.includes('Google Chrome') || /\b(?:Headless)?Chrome\//.test(ua) ? 'chrome' : '';
  ws.send(JSON.stringify({type:'pair',proof,family}));
  ws.geminiReady = true;
};

// Only the authenticated local service can request this one fixed, read-only
// landing page. No browser-wide tab permission is needed in focused mode.
let openingGemini;
globalThis.geminiOpenAnchor = function(slot = '') {
  if (typeof slot !== 'string' || !/^[0-9]*$/.test(slot)) throw Error('slot');
  if (openingGemini) return openingGemini;
  openingGemini = (async () => {
    const path = (slot ? '/u/' + slot : '') + '/app';
    const tabs = await chrome.tabs.query({});
    const matches = url => {
      try {
        const u = new URL(url);
        return u.origin === 'https://gemini.google.com' && !u.username && !u.password &&
          /^\/(?:u\/[0-9]+\/)?app(?:\/[\w-]+)?\/?$/.test(u.pathname) &&
          (!slot || u.pathname === path || u.pathname.startsWith(path + '/'));
      } catch { return false; }
    };
    if (tabs.some(t => !t.incognito && matches(t.pendingUrl || t.url))) return {opened:false};
    const target = tabs.find(t => t.active && !t.incognito && t.windowId > 0);
    if (!target) throw Error('window');
    const created = await chrome.tabs.create({windowId:target.windowId, active:false,
      url:'https://gemini.google.com' + path + '#codex-gemini'});
    return {opened:true, id:created.id};
  })().finally(() => { openingGemini = null; });
  return openingGemini;
};
