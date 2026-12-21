// Evaluated only on an account-checked Gemini tab. User text is a JSON argument, never code.
async ({op, fingerprint, tag, text, model='current', thinking='current', output='auto', warm=false, thread='', expected='', reuse=''}) => {
  const here=()=>location.origin==='https://gemini.google.com' && self===top &&
    /^\/(?:u\/\d+\/)?app(?:\/[\w-]+)?\/?$/.test(location.pathname);
  if(!here()) return {error:'site'};
  const all=(s,root=document)=>Array.from(root.querySelectorAll(s));
  const visible=e=>!!e?.getClientRects().length && getComputedStyle(e).visibility!=='hidden';
  const norm=s=>(s||'').replace(/[\s\u200b]+/gu,' ').trim();
  const label=e=>[e.getAttribute('aria-label'),e.getAttribute('data-test-id'),e.title].join(' ');
  const which=()=>[...new Set(all('a[href*="accounts.google.com/SignOutOptions"][aria-label]')
    .filter(a=>a.hostname==='accounts.google.com')
    .flatMap(a=>(a.getAttribute('aria-label')||'').toLowerCase().match(/[\w.%+-]+@[\w.-]+\.\w+/g)||[]))];
  const accounts=which();
  if(!accounts.length) return {error:'login'};
  const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(accounts[0]));
  if(accounts.length!==1 || Array.from(new Uint8Array(bytes),v=>v.toString(16).padStart(2,'0')).join('')!==fingerprint)
    return {error:'account'};
  const same=()=>here() && which().join()===accounts[0];
  const editor=()=>all('rich-textarea .ql-editor[contenteditable="true"],div.ql-editor[role="textbox"]').find(visible);
  const start=location.pathname.match(/^\/(?:u\/\d+\/)?app/)[0];
  const key='__localGeminiJob';
  const state=window[key];
  const controls=()=>all('button').filter(visible);
  const busy=()=>!!document.querySelector('pending-request')||controls().some(b=>
    /stop[- ]?(generating|response|button)|停止生成|停止回答|停止回复/i.test(label(b)) ||
    b.matches('.stop,.stop-button,button[aria-label="Stop"],button[aria-label="停止"]'));
  const blank=()=>!document.querySelector('user-query,model-response,.file-preview,[data-test-id="attachment-preview"]') &&
    !busy() && location.pathname.replace(/\/$/,'')===start;
  // A resumed chat must still end with the exact turn verified on the last run.
  // Never type on the conversation list, a redirected page, or a stale thread.
  const identifier=s=>/^[a-zA-Z0-9_-]{8,128}$/.test(s||'')?s:'';
  const chatId=()=>identifier(location.pathname.match(/^\/(?:u\/\d+\/)?app\/([\w-]+)\/?$/)?.[1]);
  const turn=q=>q?.closest('.conversation-container');
  const turnId=q=>identifier(turn(q)?.id);
  const queryList=()=>all('user-query');
  const lastQuestion=()=>queryList().at(-1);
  const lastReady=()=>{
    const q=lastQuestion(), response=turn(q)?.querySelector('model-response');
    return !!(q && turnId(q) && response && response===all('model-response').at(-1) &&
      response.querySelector('message-content,.markdown-main-panel,.response-content .markdown'));
  };
  const readyForInput=()=>thread ?
    chatId()===thread && !!expected && lastReady() && turnId(lastQuestion())===expected && !busy() &&
      !document.querySelector('input-area-v2 .file-preview,input-area-v2 [data-test-id="attachment-preview"]') : blank();
  if(op==='inspect')return {thread:chatId(),turn:turnId(lastQuestion()),ready:lastReady()&&!busy(),hidden:document.hidden};
  const clear=()=>document.hidden&&!document.hasFocus()&&!!editor()&&!norm(editor().innerText)&&
    !state?.touched&&!busy()&&!document.querySelector('input-area-v2 .file-preview,input-area-v2 [data-test-id="attachment-preview"],rich-textarea img')&&
    !all('[role=dialog]').some(visible)&&!all('input[type=file]').some(x=>x.files?.length);
  const canReuse=prev=>!!(prev&&state?.tag===prev&&state.parked&&state.bound===thread&&
    state.savedTurn===expected&&clear()&&readyForInput());
  if(op==='reusable')return {reuse:canReuse(tag)};
  if(op==='abandon'){
    // Only the exact unsent draft this job inserted. Close neither an edited
    // draft nor a tab with a pending request, attachments or a human takeover.
    const e=editor(), plain=x=>x.replace(/\r\n/g,'\n');
    if(!e||!state||!tag||state.tag!==tag||state.clicked||state.touched||state.thread||state.parked||
       !document.hidden||document.hasFocus()||!blank()||all('[role=dialog]').some(visible)||
       all('input[type=file]').some(x=>x.files?.length)||e.querySelector('img')||
       ![plain(text),plain(text)+'\n'].includes(plain(e.innerText))||
       state.signature!==norm(text).replace(/\s/g,''))return {safe:false};
    e.focus({preventScroll:true});
    const range=document.createRange(),selection=getSelection();
    range.selectNodeContents(e);
    selection.removeAllRanges();
    selection.addRange(range);
    if(!same()||!document.hidden||state.touched||state.clicked||!blank()||
       plain(selection.toString()).trim()!==plain(text).trim())return {safe:false};
    if(!document.execCommand('delete',false,null))return {safe:false};
    return {safe:clear()&&blank()&&!state.clicked};
  }
  if(op==='reattach'){
    // Read-only recovery on a new background tab. It must be the same saved
    // answer, not just another turn in the same conversation.
    if(!thread||!expected||!tag||state||!document.hidden)return {error:'tab_changed'};
    if(chatId()&&chatId()!==thread)return {error:'wrong_conversation'};
    if(!chatId()||!lastReady()||!editor())return {pending:'loading_history'};
    if(turnId(lastQuestion())!==expected)return {error:'history_changed'};
    if(norm(editor().innerText))return {error:'not_blank'};
    const reading={tag,thread,expected,clicked:true,bound:thread,
      old:new Set(queryList().slice(0,-1).map(turnId)),sawBusy:busy(),readOnly:true,
      signature:norm(lastQuestion().textContent).replace(/\s/g,'')};
    Object.defineProperty(window,key,{value:reading});
    for(const ev of ['pointerdown','keydown','paste','drop','wheel'])document.addEventListener(ev,event=>{if(event.isTrusted)reading.touched=true},true);
    return {attached:true};
  }
  const toggle=()=>all('button[data-test-id="bard-mode-menu-button"],button[aria-label*="模式选择器"],button[aria-label*="mode picker"]').find(visible);
  const modelOf=v=>(v.match(/\b(neon|carbon|hydrogen|auto)\b/i)?.[1]||(v.includes('自动')?'auto':'')).toLowerCase();
  const levelOf=v=>/\bhigh\b|^高$/i.test(v)?'high':/\bmedium\b|^中$/i.test(v)?'medium':/\blow\b|^低$/i.test(v)?'low':'';
  // On this UI the low level hides its suffix. Only infer low after reading the checked option.
  let lowFor=state?.lowFor;
  function current(){
    const b=toggle(), desc=norm(b?.innerText||b?.getAttribute('aria-label'));
    const selected=modelOf(desc);
    const strength=levelOf(desc.match(/(?:^|\s|[“”])([低中高])(?:$|\s|[“”])/)?.[1]||desc);
    return {model:selected,thinking:strength || (selected && lowFor===selected?'low':'')};
  }
  const matches=()=>{
    const s=current();
    return (model==='current'||s.model===model) && (thinking==='current'||s.thinking===thinking);
  };
  if(!same()) return {error:'account'};
  const readyURL=location.hash==='#codex-gemini-ready'||(location.hash==='#codex-gemini'&&location.search==='?codex_ready=1');
  if(op==='probe') return {matched:true,start,editor:!!editor(),pinned:location.hash==='#codex-gemini'&&!readyURL,
    standby:readyURL&&document.hidden&&!state&&blank()&&!!editor()&&!norm(editor().innerText),
    ...current()};
  // React to the actual menu/editor mutation instead of sleeping between clicks.
  const waitFor=(test,ms=1250)=>new Promise(resolve=>{
    let timer;
    const observer=new MutationObserver(check);
    function check(){
      const found=test();
      if(found){observer.disconnect();clearTimeout(timer);resolve(found);}
    }
    observer.observe(document.documentElement,{subtree:true,childList:true,attributes:true,characterData:true});
    timer=setTimeout(()=>{observer.disconnect();resolve(null);},ms);
    check();
  });
  const items=()=>all('.cdk-overlay-pane [role="menuitemradio"],[role="menu"] [role="menuitemradio"]').filter(visible);
  const models=()=>items().filter(e=>e.getAttribute('data-test-id')?.startsWith('bard-mode-option-')||modelOf(e.innerText));
  function tap(node){
    if(!node || !same() || !readyForInput() || node.disabled || node.getAttribute('aria-disabled')==='true')return false;
    node.click();return true;
  }
  async function openMenu(){
    if(models().length)return true;
    return tap(toggle()) && await waitFor(()=>models().length);
  }
  async function showLevels(){
    const open=()=>items().some(e=>!modelOf(e.innerText)&&levelOf(e.innerText.trim().split('\n')[0]));
    if(open())return true;
    if(!await openMenu())return false;
    const entries=all('.cdk-overlay-pane [role=menuitem], [role=menu] [role=menuitem]').filter(visible)
        .filter(e=>/思考等级|思考强度|thinking level|thinking effort/i.test(e.innerText));
    return entries.length===1 && tap(entries[0]) && await waitFor(open);
  }
  async function choose(){
    if(matches())return null;
    if(!toggle())return 'mode_loading';
    if(model!=='current' && current().model!==model){
      if(!await openMenu())return 'menu_unavailable';
      const found=models().filter(e=>modelOf(e.innerText)===model);
      if(found.length!==1 || !tap(found[0]))return 'model_unavailable';
      if(!await waitFor(()=>current().model===model&&!models().length))return 'model_not_confirmed';
    }
    if(thinking!=='current' && current().thinking!==thinking){
      if(!await showLevels())return 'thinking_unavailable';
      const ranks=()=>items().filter(e=>!modelOf(e.innerText)&&levelOf(e.innerText.trim().split('\n')[0])===thinking);
      if(ranks().length!==1)return 'thinking_unavailable';
      let checked=ranks()[0].getAttribute('aria-checked')==='true';
      if(!tap(ranks()[0]))return 'thinking_unavailable';
      if(thinking==='low'){
        if(!await waitFor(()=>!items().length))return 'thinking_not_confirmed';
        if(!checked){
          if(!await showLevels()||ranks().length!==1)return 'thinking_not_confirmed';
          checked=ranks()[0].getAttribute('aria-checked')==='true';
          if(!tap(ranks()[0])||!checked)return 'thinking_not_confirmed';
        }
        lowFor=current().model;
      }
      if(!await waitFor(matches))return 'thinking_not_confirmed';
    }
    return matches()?null:'setting_mismatch';
  }
  if(op==='loaded'||op==='prepare'||op==='send'||op==='configure'){
    if(thread){
      if(chatId() && chatId()!==thread)return {error:'wrong_conversation'};
      if(!chatId() || !lastReady())return op==='send'?{error:'history_changed'}:{pending:'loading_history'};
      if(turnId(lastQuestion())!==expected)return {error:'history_changed'};
    }
    if(op==='loaded'&&!document.hidden)return {error:'tab_changed'};
    if(op==='loaded'&&!thread&&busy()&&!queryList().length)return {pending:'editor'};
    if(!readyForInput())return {error:'not_blank'};
    if(!editor())return {pending:'editor'};
    if(op!=='send'){
      if(norm(editor().innerText)||((state||reuse)&&!canReuse(reuse)))return {error:'not_blank'};
      if(op==='loaded')return toggle()&&current().model?{ready:true}:{pending:'mode_loading'};
      if(warm&&(!document.hidden||!readyURL))return {error:'tab_changed'};
      const err=await choose();
      if(err==='mode_loading')return {pending:err};
      if(err)return {error:err};
      if(!same()||!readyForInput()||!editor()||norm(editor().innerText)||!matches())return {error:'tab_changed'};
      if(op==='configure')return {configured:true,...current()};
      if(reuse&&!canReuse(reuse))return {error:'tab_changed'};
      if(warm && readyURL){
        history.replaceState(history.state,'',location.pathname);
      }
      const info={tag,lowFor,thread,expected,clicked:false,sawBusy:false,
        old:new Set(queryList().map(turnId)),signature:norm(text).replace(/\s/g,'')};
      if(reuse){
        Object.assign(state,info,{parked:false,savedTurn:'',sample:null,since:0});
      }else{
        Object.defineProperty(window,key,{value:info});
        const protect=event=>{if(event.isTrusted)info.touched=true};
        for(const ev of ['pointerdown','keydown','paste','drop','wheel'])document.addEventListener(ev,protect,true);
      }
      editor().focus({preventScroll:true});
      if(!document.execCommand('insertText',false,text))return {error:'insert'};
      return {prepared:true,...current()};
    }
    if(state?.tag!==tag||state.thread!==thread||state.expected!==expected||state.touched||state.clicked)return {error:'tab_changed'};
    if(!matches())return {error:'setting_mismatch'};
    if(norm(editor().innerText)!==norm(text))return {error:'text_mismatch'};
    const send=controls().find(b=>b.matches('button.send-button,button[data-test-id="send-button"]')||
      /^(发送(请求|提示|消息|提示词)?|提交|Send( message| prompt)?|Submit)\s/i.test(label(b)));
    if(!send||send.disabled||send.getAttribute('aria-disabled')==='true')return {pending:'send_button'};
    if(/stop|停止|cancel|取消/i.test(label(send))||!same()||!matches())return {error:'not_blank'};
    const selected=current();
    state.clicked=true;
    send.click();
    return {sent:true,...selected};
  }
  if(!['accepted','poll','close_ok','park'].includes(op))return {error:'op'};
  if(!state&&op==='poll')return {error:'lost_state'};
  if(!state?.clicked || state.tag!==tag)return {error:'tab_changed'};
  if(state.thread && chatId()!==state.thread)return {error:'wrong_conversation'};
  if(state.bound && chatId()!==state.bound)return {error:'tab_changed'};
  const currentQueries=queryList().filter(q=>!state.old.has(turnId(q)));
  if(currentQueries.length>1)return {error:'tab_changed'};
  const q=currentQueries[0];
  const container=turn(q);
  const r=container?.querySelector('model-response');
  const questionMatches=()=>q && (!state.readOnly||turnId(q)===state.expected) && q===lastQuestion() && norm(q.textContent).replace(/\s/g,'').includes(state.signature);
  const ids=()=>chatId()&&turnId(q)&&q===lastQuestion()?{thread:chatId(),turn:turnId(q)}:{};
  if(op==='accepted'){
    if(questionMatches()){
      state.sawBusy=state.sawBusy || busy();
      return {accepted:true,...ids()};
    }
    return {pending:'unconfirmed'};
  }
  if(op==='close_ok'||op==='park'){
    const safe=!!(!(op==='park'&&state.readOnly)&&state.bound&&state.bound===chatId()&&state.savedTurn===turnId(q)&&lastReady()&&questionMatches()&&clear());
    if(op==='park'){state.parked=safe;return {parked:safe}}
    return {close:safe};
  }
  const warning=all('[role=alert],.error-message,mat-snack-bar-container,.response-error,bard-snackbar')
    .filter(visible).map(e=>e.innerText).join(' ');
  if(/unusual traffic|captcha|verify you|异常流量|人机验证|验证您/i.test(warning))return {error:'verification'};
  if(/quota|reached your limit|usage limit|达到.{0,8}上限|额度已用完/i.test(warning))return {error:'quota'};
  if(/something went wrong|出错了|出现问题|无法生成|try again later/i.test(warning))return {error:'remote_error'};
  if(q&&!questionMatches())return {error:'tab_changed'};
  if(busy()){
    state.sawBusy=true;
    state.sample=null;
    return {pending:'generating',...ids()};
  }
  if(!q || !r)return {pending:'awaiting_reply',...ids()};
  if(r!==all('model-response').at(-1))return {error:'reply_mismatch'};
  const body=r.querySelector('message-content .markdown, .markdown-main-panel, message-content, .response-content .markdown');
  if(!body)return {pending:'awaiting_text'};
  const finished=all('button',r).some(b=>!b.closest('pre,code,code-block,thinking-panel,model-thoughts,svg-code-block') &&
    (/copy[- ]?(message|response|answer)|复制回答|复制回复|复制内容|good response|thumb[- ]?up|回答不错|有帮助|赞同/i.test(label(b))
    || b.matches('button.copy-button,button[aria-label="复制"],button[aria-label="Copy"]')));
  // In background tabs the UI can omit all footer controls and keep "processing" CSS forever.
  if(!finished&&!state.sawBusy&&!r.querySelector('.response-footer,.response-container-footer'))return {pending:'awaiting_completion'};
  const raw=body.textContent;
  if(!norm(raw))return {pending:'awaiting_text'};
  if(state.sample!==raw){
    state.sample=raw;
    state.since=performance.now();
  }
  const remaining=Math.ceil((finished||state.sawBusy?350:1150)-(performance.now()-state.since));
  if(remaining>0)return {pending:'settling',delay:remaining};
  if(!same()||busy()||!questionMatches())return {error:'tab_changed'};
  const locationId=chatId(), newest=turnId(q);
  if(!locationId||!newest){
    if(performance.now()-state.since<3500)return {pending:'settling',delay:250};
    if(state.thread)return {error:'missing_turn'};
  }
  if(locationId){state.bound=locationId;state.savedTurn=newest;}
  const complete=(answer,kind)=>same()&&questionMatches()&&chatId()===locationId&&turnId(q)===newest
    ?{answer,kind,complete:true,thread:locationId,turn:newest}:{error:'tab_changed'};
  const svgs=all('svg-code-block',body);
  // The native SVG viewer exposes only its label to innerText. Read this tab's own
  // Copy SVG payload for the synchronous click. Never read or modify the OS clipboard.
  async function svgSource(block){
    const btn=block.querySelector('.copy-button button,button[aria-label="复制 SVG"],button[aria-label="Copy SVG"]');
    const clip=navigator.clipboard;
    if(!btn||btn.disabled||!clip)return '';
    const original=Object.getOwnPropertyDescriptor(clip,'writeText');
    let value='';
    try {
      Object.defineProperty(clip,'writeText',{configurable:true,value:async s=>{value=String(s);}});
      btn.click();
      await Promise.resolve();
    } finally {
      if(original)Object.defineProperty(clip,'writeText',original);else delete clip.writeText;
    }
    return value;
  }
  const codes=all('pre',body).filter(p=>!p.closest('thinking-panel,model-thoughts')).map(p=>(p.querySelector('code')||p).textContent);
  if(svgs.length && (output==='svg'||output==='auto')){
    if(svgs.length!==1)return {error:'multiple_svg'};
    const xml=await svgSource(svgs[0]);
    if(!xml||!xml.includes('</svg>'))return {error:'incomplete_svg'};
    return complete(xml,'svg');
  }
  if(output==='svg'){
    const xml=codes.length===1?codes[0]:raw;
    if(!/^<svg[\s>]/.test(xml.trimStart())||!xml.trimEnd().endsWith('</svg>'))return {error:'no_svg'};
    return complete(xml,'svg');
  }
  if(output==='code'){
    if(codes.length!==1)return {error:'code_block_count'};
    return complete(codes[0],'txt');
  }
  // Detached clone preserves paragraphs/code even when hidden in a background tab.
  const clean=body.cloneNode(true);
  for(const node of all('button,follow-up,script,style,thinking-panel,model-thoughts,.code-block-decoration,.hide-from-message-actions,mat-icon',clean))node.remove();
  for(const [index,svg] of all('svg-code-block',clean).entries()){
    const xml=await svgSource(svgs[index]);
    if(!xml)return {error:'incomplete_svg'};
    svg.replaceWith('\n'+xml+'\n');
  }
  const md=output!=='text';
  for(const a of all('a[href]',clean)){
    if(/^https?:$/.test(a.protocol)&&!a.username&&!a.password){
      const t=norm(a.textContent);
      a.replaceWith(t&&t!==a.href?(md?'['+t+']('+a.href+')':t+' ('+a.href+')'):a.href);
    }
  }
  const fence=String.fromCharCode(96).repeat(3);
  for(const block of all('code-block, pre',clean)){
    if(!clean.contains(block))continue;
    const value=(block.querySelector('pre code, pre, code')||block).textContent.trimEnd();
    block.replaceWith(md?'\n\n'+fence+'\n'+value+'\n'+fence+'\n\n':'\n'+value+'\n');
  }
  for(const br of all('br',clean))br.replaceWith('\n');
  for(const e of all('strong,b',clean))if(md){e.prepend('**');e.append('**');}
  for(const e of all('li',clean))e.prepend(e.parentElement?.tagName==='OL'?(Array.from(e.parentElement.children).indexOf(e)+1)+'. ':'- ');
  for(const e of all('h1,h2,h3,h4,h5,h6',clean))if(md)e.prepend('#'.repeat(+e.tagName[1])+' ');
  for(const tr of all('tr',clean))tr.replaceWith([...tr.cells].map(td=>td.textContent.trim()).join('\t')+'\n');
  for(const e of all('p,li,h1,h2,h3,h4,h5,h6,blockquote,response-element',clean))e.append(e.closest('li')?'\n':'\n\n');
  const answer=clean.textContent.trim();
  if(!answer)return {error:'empty_response'};
  return complete(answer,md?'md':'txt');
}
