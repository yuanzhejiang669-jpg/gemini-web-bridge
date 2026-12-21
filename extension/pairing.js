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
  ws.send(JSON.stringify({type:'pair',proof}));
  ws.geminiReady = true;
};
