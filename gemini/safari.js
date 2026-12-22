// Standalone JXA helper run by osascript. No OS keystrokes or global input.
'use strict';

function dispatchSafari(app, req, pause) {
  if (!app.running()) throw Error('safari_offline');
  const windows = app.windows();
  if (!windows.length) throw Error('safari_window');
  const valid = url => /^https:\/\/gemini\.google\.com\/(?:u\/[0-9]+\/)?app(?:\/[\w-]+)?\/?(?:[?#].*)?$/.test(url || '');
  const quote = value => JSON.stringify(value).replace(/\u2028/g,'\\u2028').replace(/\u2029/g,'\\u2029');
  const key = quote('__gwTab' + req.runId);
  const site = "location.origin==='https://gemini.google.com' && self===top";
  function scalar(tab, script) {
    if (!valid(tab.url())) throw Error('bridge_tab');
    const value = app.doJavaScript(script, {in:tab});
    if (typeof value !== 'string') throw Error('safari_javascript_denied');
    return value;
  }
  function identify(tab, url, fallback) {
    if (!req.owned.length) return fallback;
    // This marker only names a tab created during this worker's lifetime. It is
    // never sufficient by itself to authorize an edit or identify an account.
    const marker = url.match(/#gw-([0-9]+)$/);
    const initial = marker && req.owned.indexOf(Number(marker[1])) >= 0 ? Number(marker[1]) : 0;
    const identity = scalar(tab, "(function(){if(!(" + site + "))return '';if(" + initial +
      " && location.hash==='#gw-" + initial + "' && !window[" + key + "])" +
      "Object.defineProperty(window," + key + ",{value:" + initial + "});" +
      "return String(window[" + key + "]||'');})()");
    const id = Number(identity);
    return req.owned.indexOf(id) >= 0 ? id : fallback;
  }
  function list() {
    const result = [];
    for (const win of windows) {
      const tabs = win.tabs();
      const wid = Number(win.id());
      if (!Number.isSafeInteger(wid) || wid < 0 || wid > 4294967295) continue;
      for (let i=0;i<tabs.length;i++) {
        const tab=tabs[i], url=tab.url();
        if (!valid(url)) continue;
        const id=identify(tab,url,wid*1000000+i+1);
        if (result.some(x=>x.id===id)) throw Error('tab_changed');
        result.push({id,win,tab,url,windowId:wid,active:tab.index()===win.currentTab.index()});
      }
    }
    return result;
  }
  function create(win, url) {
    if (!valid(url)) throw Error('bridge_tab');
    const previous=win.currentTab.index();
    const before=win.tabs().find(t=>t.index()===previous);
    if (!before) throw Error('tab_changed');
    win.tabs.push(app.Tab({url}));
    // If Safari selected the new tab, restore only this exact selection.
    if (win.currentTab.url()===url && win.currentTab.index()!==previous) win.currentTab=before;
    return true;
  }
  if (req.action==='anchor') return create(windows[0],req.url);
  const items=list();
  if (req.action==='list') return items.map(item=>({
    id:item.id, windowId:item.windowId, url:item.url, active:item.active
  }));
  const target = req.action==='create' ? req.parent : req.id;
  const item=items.find(t=>t.id===target);
  if (!item) throw Error('bridge_tab');
  if (req.action==='create') return create(item.win,req.url+'#gw-'+req.id);
  const tab=item.tab;
  const owned = req.owned.indexOf(req.id)>=0;
  const guard = site + (owned ? ' && window['+key+']==='+req.id : ' && location.href==='+quote(item.url));
  if (req.action==='remove') {
    if (!owned || item.active || scalar(tab, "String(("+guard+") && document.hidden && !document.hasFocus())")!=='true'
        || tab.index()===item.win.currentTab.index() || tab.url()!==item.url) throw Error('tab_changed');
    tab.close();
    return true;
  }
  if (req.action!=='page' || (!owned && !['probe','inspect'].includes(req.params.op))) throw Error('bridge_tab');
  // Safari Apple Events return scalar values synchronously. A unique one-shot
  // mailbox transfers asynchronous DOM results. A timed-out action is not replayed.
  const slot=quote('__gwResponse'+req.receipt);
  const start="(function(){'use strict';if(!("+guard+"))return 'changed';const k="+slot+
    ";if(Object.prototype.hasOwnProperty.call(window,k))return 'changed';window[k]='';"+
    "const put=v=>{if(window[k]==='')window[k]=JSON.stringify(v)};("+
    req.source+"\n)("+quote(req.params)+").then(put,()=>put({error:'page_script'}));return 'started';})()";
  if (scalar(tab,start)!=='started') throw Error('tab_changed');
  const collect="(function(){if(!("+guard+"))return '!';const k="+slot+
    ";const s=window[k];if(s)delete window[k];return typeof s==='string'?s:'!';})()";
  const deadline=Date.now()+12000;
  for (;;) {
    const value=scalar(tab,collect);
    if (value==='!') throw Error('bridge_tab');
    if (value) return JSON.parse(value);
    if (Date.now()>=deadline) {
      scalar(tab,"(function(){if("+guard+")delete window["+slot+"];return '';})()");
      throw Error('safari_timeout');
    }
    pause(.06);
  }
}

function run() {
  ObjC.import('Foundation');
  try {
    const bytes=$.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
    const raw=ObjC.unwrap($.NSString.alloc.initWithDataEncoding(bytes,$.NSUTF8StringEncoding));
    const data=dispatchSafari(Application('com.apple.Safari'),JSON.parse(raw),seconds=>$.NSThread.sleepForTimeInterval(seconds));
    return JSON.stringify({data});
  } catch (error) {
    let code=String(error.message||'');
    if (Number(error.errorNumber)===-1743 || /not authorized|not permitted|Apple event.*denied/i.test(code)) code='safari_automation_denied';
    else if (/JavaScript.*Apple Events|Apple Events.*JavaScript|JavaScript.*disabled/i.test(code)) code='safari_javascript_denied';
    else if (!/^(bridge_tab|tab_changed|safari_window|safari_timeout|safari_offline|safari_javascript_denied)$/.test(code)) code='safari_automation_failed';
    return JSON.stringify({error:code});
  }
}
