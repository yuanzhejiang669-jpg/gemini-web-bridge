// Evaluated only on an account-checked Gemini tab. User text is a JSON argument, never code.
async ({op, fingerprint, tag, text, model='current', thinking='current', output='auto', warm=false, thread='', expected='', reuse='',
  task='chat', stream=false, quality='current', manifest, textSize=0, index, offset, block, sha, planId}) => {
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
  const editor=()=>all('rich-textarea .ql-editor[contenteditable="true"],div.ql-editor[role="textbox"],div.ql-editor[contenteditable="true"],rich-textarea [contenteditable="true"],[role="textbox"][contenteditable="true"]').find(e=>visible(e)&&!e.closest?.('nav,aside,[role=dialog],user-query,model-response'));
  const start=location.pathname.match(/^\/(?:u\/\d+\/)?app/)[0];
  const key='__localGeminiJob';
  const state=window[key];
  const controls=()=>all('button').filter(visible);
  const busy=()=>!!document.querySelector('pending-request')||controls().some(b=>
    /stop[- ]?(generating|response|button)|停止生成|停止回答|停止回复/i.test(label(b)) ||
    b.matches('.stop,.stop-button,button[aria-label="Stop"],button[aria-label="停止"]'));
  const blank=()=>!document.querySelector('user-query,model-response') && (!previews().length || mine?.uploaded) &&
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
  // Keep bytes in this tab only. No file paths, no clipboard writes and no URL fetches.
  const transferKey='__localGeminiTransfer';
  const staging=window[transferKey];
  const mine=staging && staging.tag===tag ? staging : null;
  const hash=async data=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),
    v=>v.toString(16).padStart(2,'0')).join('');
  const composer=()=>editor()?.closest?.('input-area-v2,input-area,form,.input-area,.input-container') || document;
  const chipSelector=[
    '.file-preview','file-preview','uploaded-file','[data-test-id="attachment-preview"]',
    '[data-test-id="file-chip"]','[data-test-id*="file-preview"]','[data-test-id="uploaded-file"]','[data-test-id*="image-preview"]',
    'uploader-file-preview','.attachment-preview','[data-testid="attachment-preview"]',
    '.image-preview-container','uploader-image-preview','[data-test-id="image-preview"]'
  ].join(',');
  const previews=()=>{
    const chips=all(chipSelector,composer()).filter(e=>visible(e) && !e.closest?.('user-query,model-response'));
    return chips.filter(e=>!chips.some(parent=>parent!==e && parent.contains(e)));
  };
  const errors=()=>all('[role=alert],.error-message,mat-snack-bar-container,.response-error,bard-snackbar,[data-test-id="upload-error"]')
    .filter(visible).map(e=>e.innerText).join(' ');
  const warningCode=()=>{
    const warning=errors();
    if(/unusual traffic|captcha|verify you|异常流量|人机验证|验证您/i.test(warning))return 'verification';
    if(/quota|usage limit|reached your limit|rate limit|额度已用完|用量上限/i.test(warning))return 'quota';
    if(/too large|too many files|unsupported file|upload failed|文件过大|文件数量|不支持.{0,6}文件|上传失败|附件.{0,6}上限/i.test(warning))return 'upload_rejected';
    if(/too long|character limit|文本过长|字符.{0,4}上限/i.test(warning))return 'prompt_rejected';
    if(/something went wrong|出错了|出现问题|无法生成|try again later/i.test(warning))return 'remote_error';
    return '';
  };
  function chipCheck(list, chips=previews()){
    if(chips.length>list.length)return {error:'unexpected_attachment'};
    if(chips.some(c=>c.matches?.('.error,[data-state=failed],[data-status=error]') ||
        c.querySelector?.('.error,[data-state=failed],[data-status=error]')))return {error:'upload_rejected'};
    if(chips.length!==list.length || chips.some(c=>c.matches?.('[aria-busy=true],[data-state=uploading]') ||
        c.querySelector?.('[role=progressbar],mat-spinner,mat-progress-bar,mat-progress-spinner,[data-state=uploading],[aria-busy=true]')))
      return {pending:'uploading'};
    const remaining=[...list];
    const evidence=[];
    for(const item of chips){
      // The current Gemini PDF tile renders the type and the exact stem separately.
      const ext=item.querySelector?.('.gem-attachment-extension-label')?.innerText?.trim();
      const stem=item.querySelector?.('.gem-attachment-text')?.innerText?.trim();
      if(ext?.toLowerCase()==='pdf'&&stem){
        const hit=remaining.findIndex(f=>f.mime==='application/pdf'&&/\.pdf$/i.test(f.name)&&f.name.slice(0,-4)===stem);
        const match=hit===-1?remaining.findIndex(f=>f.mime==='application/pdf'&&f.name===stem):hit;
        if(match===-1)return {pending:'attachment_unverified'};
        remaining.splice(match,1);
        evidence.push(hit===-1?'name':'pdf_stem_and_type');
        continue;
      }
      const labels=[item,...all('[title],[alt],[aria-label],[data-file-name]',item)]
        .flatMap(e=>['data-file-name','title','alt','aria-label'].map(prop=>e.getAttribute(prop)))
        .concat([item.innerText,item.textContent]).filter(Boolean);
      const index=remaining.findIndex(f=>labels.some(v=>v===f.name ||
          v.split(/\r?\n/).some(x=>x.trim()===f.name) ||
          ['Remove ','Remove file ','Delete ','移除','删除','移除文件','删除文件'].some(p=>v===p+f.name||v===p+' '+f.name)));
      if(index!==-1){
        remaining.splice(index,1);
        evidence.push('name');
      }else if(item.querySelector?.('img') && !labels.some(x=>/\.[\w]{1,6}$/u.test(x.trim()))){
        const i=remaining.findIndex(f=>f.mime.startsWith('image/'));
        if(i<0)return {error:'attachment_mismatch'};
        remaining.splice(i,1);
        evidence.push('image_preview');
      }else return {pending:'attachment_unverified'};
    }
    return {ok:true,evidence};
  }
  function clearStaging(){
    if(!mine)return;
    mine.controller?.abort();
    mine.parts=[];mine.files=[];delete mine.text;
    delete window[transferKey];
  }
  if(op==='stage_clear'){
    clearStaging();
    return {ok:true};
  }
  if(op==='stage_begin'){
    if(!tag||!document.hidden||staging||busy()||!editor()||norm(editor().innerText)||previews().length||
       (state&&!state.parked))return {error:'not_blank'};
    if(!Array.isArray(manifest)||manifest.some(f=>typeof f.name!=='string'||/[\\/\0]/.test(f.name)||
       !Number.isSafeInteger(f.size)||f.size<0))return {error:'invalid_manifest'};
    const entry={tag,manifest,controller:new AbortController(),files:[],size:textSize,parts:[],received:0,next:textSize?-1:0,touched:false};
    Object.defineProperty(window,transferKey,{value:entry,configurable:true});
    for(const ev of ['pointerdown','keydown','paste','drop','wheel']){
      document.addEventListener(ev,event=>{if(event.isTrusted&&window[transferKey]===entry)entry.touched=true},{capture:true,signal:entry.controller.signal});
    }
    return {ok:true};
  }
  if(op==='stage_end'||op==='stage_chunk'){
    if(!mine||mine.touched||!document.hidden||mine.next!==index||index>=mine.manifest.length)
      return {error:'transfer_changed'};
    const limit=index===-1?mine.size:mine.manifest[index].size;
    if(op==='stage_chunk'){
      if(offset!==mine.received)return {error:'out_of_order'};
      const data=Uint8Array.from(atob(block),c=>c.charCodeAt(0));
      if(offset+data.length>limit||await hash(data)!==sha||!same())return {error:'transfer_unverified'};
      mine.parts.push(new Blob([data]));
      mine.received+=data.length;
      return {offset:mine.received};
    }
    if(mine.received!==limit)return {error:'incomplete_transfer'};
    if(index===-1){
      mine.text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await new Blob(mine.parts).arrayBuffer());
    }else{
      const f=mine.manifest[index];
      mine.files.push(new File(mine.parts,f.name,{type:f.mime}));
    }
    mine.parts=[];mine.received=0;mine.next++;
    return {ok:true};
  }
  if(mine?.size&&typeof mine.text==='string')text=mine.text;
  const pendingFiles=mine?.manifest||[];
  const filesOK=()=>pendingFiles.length ? !!mine.uploaded && !!chipCheck(pendingFiles).ok : !previews().length;
  const fileInputs=()=>all('input[type=file]',composer()).filter(f=>!f.disabled&& !f.closest?.('model-response,user-query'));
  if(op==='upload'||op==='upload_status'){
    if(!mine||mine.touched||!document.hidden||!same()||!pendingFiles.length||mine.next!==pendingFiles.length||
       (mine.thread?chatId()!==mine.thread||turnId(lastQuestion())!==mine.expected:!!chatId()||queryList().length>0)||
       !editor()||norm(editor().innerText)||busy()||!mine.configured)return {error:'upload_target_changed'};
    const error=warningCode();
    if(error)return {error};
    if(op==='upload'){
      if(mine.dispatched||previews().length)return {error:'unexpected_attachment'};
      const transfer=new DataTransfer();
      for(const f of mine.files)transfer.items.add(f);
      if(transfer.files.length!==pendingFiles.length)return {error:'incomplete_transfer'};
      const candidates=fileInputs().filter(e=>e.multiple||pendingFiles.length===1);
      const input=candidates.find(e=>!e.accept||e.accept==='*/*')||candidates.find(e=>
        pendingFiles.every(f=>e.accept.toLowerCase().split(',').some(a=>{
          a=a.trim();
          return a===f.mime || (a.endsWith('/*') && f.mime.startsWith(a.slice(0,-1))) ||
            (a.startsWith('.')&&f.name.toLowerCase().endsWith(a));
        })));
      mine.dispatched=true;
      if(input){
        input.files=transfer.files;
        if(input.files.length!==pendingFiles.length)return {error:'incomplete_transfer'};
        input.dispatchEvent(new Event('change',{bubbles:true}));
      }else{
        const target=editor();
        target.focus({preventScroll:true});
        target.dispatchEvent(new ClipboardEvent('paste',{clipboardData:transfer,bubbles:true,cancelable:true}));
      }
      mine.files=[];
      return {dispatched:true};
    }
    if(!mine.dispatched)return {error:'upload_not_started'};
    if(!previews().length&&!composer().querySelector('[role=progressbar],mat-spinner,mat-progress-bar,mat-progress-spinner')){
      return {pending:'no_receipt'};
    }
    const result=chipCheck(pendingFiles);
    if(!result.ok){
      mine.since=0;
      return result;
    }
    if(!mine.since)mine.since=performance.now();
    if(performance.now()-mine.since<550)return {pending:'uploading'};
    mine.uploaded=true;
    return {verified:true,evidence:result.evidence,count:pendingFiles.length};
  }
  const readyForInput=()=>thread ?
    chatId()===thread && !!expected && lastReady() && turnId(lastQuestion())===expected && !busy() &&
      (!previews().length || mine?.uploaded) : blank();
  if(op==='observe_tab'){
    if(!document.hidden||state||!same())return {error:'tab_changed'};
    if(!window.__geminiObservation){
      const guard={touched:false};
      Object.defineProperty(window,'__geminiObservation',{value:guard});
      for(const ev of ['keydown','pointerdown','wheel','paste','drop'])document.addEventListener(ev,e=>{if(e.isTrusted)guard.touched=true},true);
    }
    return {observed:true};
  }
  if(op==='disposable')return {safe:!!window.__geminiObservation&&!window.__geminiObservation.touched&&document.hidden&&!document.hasFocus()&&!state&&!mine&&!!editor()&&!norm(editor().innerText)&&!previews().length&&!busy()};
  if(op==='inspect')return {thread:chatId(),turn:turnId(lastQuestion()),ready:lastReady()&&!busy(),hidden:document.hidden};
  const clear=()=>!staging&&document.hidden&&!document.hasFocus()&&!!editor()&&!norm(editor().innerText)&&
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
      task,old:new Set(queryList().slice(0,-1).map(turnId)),sawBusy:busy(),readOnly:true,
      signature:norm(lastQuestion().textContent).replace(/\s/g,'')};
    Object.defineProperty(window,key,{value:reading});
    for(const ev of ['pointerdown','keydown','paste','drop','wheel'])document.addEventListener(ev,event=>{if(event.isTrusted)reading.touched=true},true);
    return {attached:true};
  }
  // Read actual labels from scoped menus. Unknown model names remain usable.
  const cleanLabel=e=>norm(e?.innerText?.split('\n').find(t=>norm(t))||e?.getAttribute?.('aria-label')||e?.title||'');
  const isUI=e=>!e.closest?.('user-query,model-response,message-content,.conversation-container,article,pre,code');
  const enabled=e=>!!e && !e.disabled && e.getAttribute('aria-disabled')!=='true';
  const toggle=()=>all('button[data-test-id*="bard-mode-menu-button"],button[aria-label*="模式选择器"],button[aria-label*="mode picker" i],button[data-test-id*="model-selector"],[role=combobox][aria-label*="model" i],button[aria-label*="选择模型"],button[aria-label*="模型选择"]').find(e=>visible(e)&&isUI(e));
  const keyOf=v=>norm(v).toLowerCase();
  const modelOf=v=>{
    const stripped=norm(v).replace(/^(?:(?:Gemini )?model(?: picker)?|模型选择器|模式选择器)\s*[:：]\s*/i,'')
      .replace(/(?:\s+| · )(low|medium|high|maximum|低|中|高|最高)$/i,'');
    return stripped.match(/^(?:Gemini\s+)?(?:\d+(?:\.\d+)?\s+)?(neon|carbon|hydrogen|auto)$/i)?.[1]?.toLowerCase() ||
      (stripped==='自动'?'auto':stripped);
  };
  const levelOf=v=>({低:'low',中:'medium',高:'high',最高:'maximum','最大':'maximum'})[norm(v)]||keyOf(v);
  const isLevel=s=>/^(?:low|medium|high|very high|max(?:imum)?|minimal|standard|extended|xhigh|低|中|高|最高|最大)$/i.test(norm(s));
  const levelTrigger=()=>all('button,[role=menuitem],[role=button]').find(e=>visible(e)&&isUI(e)&&
    /思考等级|思考强度|思考深度|thinking level|thinking effort|thinking depth/i.test(label(e)+' '+cleanLabel(e)));
  let verifiedLevel=state?.verifiedLevel || mine?.verifiedLevel;
  function current(){
    const b=toggle(), desc=norm(b?.innerText||b?.getAttribute('aria-label'));
    const selected=modelOf(desc);
    const suffix=desc.match(/(?:^|\s|[“”])([低中高]|最高|low|medium|high|maximum)(?:$|\s|[“”])/i)?.[1];
    const control=levelTrigger();
    const strength=suffix||control?.getAttribute?.('data-value')||'';
    return {model:selected,thinking:strength ? levelOf(strength) :
      verifiedLevel?.model===selected ? verifiedLevel.value : ''};
  }
  const matches=()=>{
    const s=current();
    return (model==='current'||keyOf(s.model)===keyOf(model)||keyOf(cleanLabel(toggle()))===keyOf(model)) &&
      (thinking==='current'||(thinking==='highest' ? verifiedLevel?.highest&&s.thinking===verifiedLevel.value :
        keyOf(s.thinking)===levelOf(thinking)));
  };
  if(!same())return {error:'account'};
  const readyURL=location.hash==='#codex-gemini-ready'||(location.hash==='#codex-gemini'&&location.search==='?codex_ready=1');
  if(op==='probe')return {matched:true,start,editor:!!editor(),pinned:location.hash==='#codex-gemini'&&!readyURL,
    standby:readyURL&&document.hidden&&!state&&!staging&&blank()&&!!editor()&&!norm(editor().innerText),...current()};
  const waitFor=(test,ms=1100)=>new Promise(resolve=>{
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
  const items=()=>all('.cdk-overlay-pane [role=menuitemradio],[role=menu] [role=menuitemradio],[role=listbox] [role=option],.cdk-overlay-pane [role=option],[role=menu] [role=menuitem],[data-test-id^="bard-mode-option-"],[data-test-id^="model-option-"]')
    .filter(e=>visible(e)&&isUI(e)&&cleanLabel(e));
  const levelItem=e=>isLevel(cleanLabel(e))||/thinking-(?:level-)?option/i.test(e.getAttribute('data-test-id')||'');
  const models=()=>items().filter(e=>!levelItem(e)&&e!==levelTrigger()&&
    (/mode-option|model-option/.test(e.getAttribute('data-test-id')||'')||['option','menuitemradio'].includes(e.getAttribute('role'))));
  function tap(node){
    if(!enabled(node)||!same()||!readyForInput()||!document.hidden||!isUI(node)||mine?.touched)return false;
    node.click();return true;
  }
  async function openMenu(){
    if(models().length)return true;
    return tap(toggle())&&await waitFor(()=>models().length);
  }
  const levels=()=>items().filter(levelItem);
  async function showLevels(){
    if(levels().length)return true;
    if(!levelTrigger()&&!await openMenu())return false;
    if(levels().length)return true;
    return tap(levelTrigger())&&await waitFor(()=>levels().length);
  }
  const normalizeChoice=(v,fn)=>keyOf(fn(v));
  const findChoice=(entries,value,fn)=>{
    const exact=entries.filter(e=>keyOf(cleanLabel(e))===keyOf(value));
    const options=exact.length?exact:entries.filter(e=>normalizeChoice(cleanLabel(e),fn)===keyOf(value));
    return options.length===1?options[0]:null;
  };
  const highest=(entries,kind)=>{
    const ranked=entries.filter(enabled).map(e=>{
      const v=levelOf(cleanLabel(e));
      const pix=kind==='quality' && v.match(/\b(\d+(?:\.\d+)?)\s*(k|p|px|mp|像素)\b/i);
      let score=pix?Number(pix[1])*(pix[2].toLowerCase()==='k'?1024:1):
        ({minimal:1,low:2,standard:3,medium:4,high:5,extended:6,'very high':7,xhigh:8,max:9,maximum:9,
           'highest':9,'原图':10,'original':10,'高清':5,'超高清':8,'full size':10,'4k':4096})[v]||0;
      return {e,score};
    }).sort((a,b)=>b.score-a.score);
    return ranked.length&&ranked.every(x=>x.score)&&ranked[0].score!==ranked[1]?.score?ranked[0].e:null;
  };
  const checked=e=>e?.getAttribute('aria-checked')==='true'||e?.getAttribute('aria-selected')==='true';
  async function choose(){
    if(matches())return null;
    if(!toggle())return 'mode_loading';
    if(model!=='current' && keyOf(current().model)!==keyOf(model)){
      if(!await openMenu())return 'menu_unavailable';
      const chosen=findChoice(models(),model,modelOf);
      if(!chosen||!tap(chosen))return 'model_unavailable';
      if(!await waitFor(()=>(keyOf(current().model)===keyOf(model)||keyOf(cleanLabel(toggle()))===keyOf(model))&&!models().length))
        return 'model_not_confirmed';
      verifiedLevel=null;
    }
    if(thinking!=='current' && (thinking==='highest'||current().thinking!==levelOf(thinking))){
      if(!await showLevels())return 'thinking_unavailable';
      const rank=thinking==='highest'?highest(levels(),'thinking'):findChoice(levels(),thinking,levelOf);
      if(!rank)return 'thinking_unavailable';
      const selected=levelOf(cleanLabel(rank)),wasChecked=checked(rank);
      if(!tap(rank))return 'thinking_unavailable';
      if(!await waitFor(()=>!levels().length || current().thinking===selected))return 'thinking_not_confirmed';
      if(current().thinking!==selected&&!wasChecked){
        if(!await showLevels())return 'thinking_not_confirmed';
        const saved=findChoice(levels(),selected,levelOf);
        if(!checked(saved)||!tap(saved))return 'thinking_not_confirmed';
      }
      verifiedLevel={value:selected,model:current().model,highest:thinking==='highest'};
      if(!await waitFor(matches))return 'thinking_not_confirmed';
    }
    return matches()?null:'setting_mismatch';
  }
  const availableTools=()=>all('button,[role=menuitem],[role=option],[role=menuitemcheckbox],[role=menuitemradio],[role=button]').filter(e=>visible(e)&&isUI(e));
  const actionName=e=>norm(cleanLabel(e)||label(e));
  const featureLabels={
    image:/^(?:Create (?:an? )?(?:image|images)|Generate (?:an? )?images?|Create images? with .+|绘图|生成图片|生成图像|制作图片|创建图片|创作图片)(?:\s+.*)?$/i,
    deep_research:/^(?:Deep Research|深度研究|深入研究)(?:\s+.*)?$/i
  };
  const trigger=()=>availableTools().find(e=>/^(?:tools|tool|more tools|upload & tools|open tools|工具|更多工具|上传和工具|打开工具|添加文件和工具|研究|업로드 및 도구)$/i.test(actionName(e))||
    /^(?:toolbox-drawer-button|input-area-tools-button|tools-menu-button|toolbox-trigger)$/.test(e.getAttribute('data-test-id')||''));
  const featureNode=kind=>availableTools().find(e=>featureLabels[kind].test(actionName(e)));
  const selectedTool=kind=>availableTools().find(e=>{
    const names=actionName(e)+' '+label(e);
    const id=e.getAttribute('data-test-id')||'';
    const known=featureLabels[kind].test(actionName(e))||((kind==='image'?/image|图片|图像|绘图/i:/deep research|深度研究|深入研究/i).test(names)&&
      /remove|deactivate|deselect|关闭|取消|移除|停用/i.test(names));
    return known&&(checked(e)||e.getAttribute('aria-pressed')==='true'||/active-tool|selected-tool|tool-chip/.test(id)||
      !!e.closest?.('.selected-tool,.tool-chip,[data-selected=true]')||/remove|deactivate|deselect|关闭|取消|移除|停用/i.test(names));
  });
  async function revealTools(kind){
    if(featureNode(kind))return true;
    const button=trigger();
    if(!button||!tap(button))return false;
    if(await waitFor(()=>featureNode(kind),620))return true;
    const more=availableTools().find(e=>/^(?:More tools|更多工具)$/i.test(actionName(e))&&e!==button);
    return !!(more&&tap(more)&&await waitFor(()=>featureNode(kind),650));
  }
  const taskKind=task==='edit_image'?'image':task;
  const qualityPicker=()=>availableTools().find(e=>/image-quality|image-resolution/.test(e.getAttribute('data-test-id')||'')||
    /(?:image quality|image resolution|图片质量|图像质量|图像分辨率|图片分辨率|画质)/i.test(label(e)));
  const qualityItems=()=>items().filter(e=>/\d+k|\d+p|high|standard|original|full size|高清|原图|超高清|标准|最高/i.test(cleanLabel(e)));
  const qualityText=node=>norm(node?.getAttribute('data-value')||node?.innerText||'');
  async function setFeature(){
    if(taskKind==='chat'){
      if(!thread&&(selectedTool('image')||selectedTool('deep_research')))return {error:'unexpected_tool'};
      return {};
    }
    if(!featureLabels[taskKind])return {error:'unsupported_task'};
    if(!selectedTool(taskKind)){
      if(!await revealTools(taskKind)||!tap(featureNode(taskKind)))return {error:'tool_unavailable'};
      if(!same())return {error:'account'};
      if(!await waitFor(()=>selectedTool(taskKind)))return {error:'tool_not_confirmed'};
    }
    if(taskKind!=='image')return {};
    const picker=qualityPicker();
    if(!picker){
      if(quality!=='current' && quality!=='highest')return {error:'quality_unavailable'};
      return {quality:'site_default',quality_control:false};
    }
    if(quality==='current')return {quality:qualityText(picker)||'site_default',quality_control:true};
    if(!tap(picker)||!await waitFor(()=>qualityItems().length))return {error:'quality_unavailable'};
    const chosen=quality==='highest'?highest(qualityItems(),'quality'):findChoice(qualityItems(),quality,keyOf);
    if(!chosen)return {error:'quality_unavailable'};
    const value=cleanLabel(chosen);
    if(!tap(chosen)||!await waitFor(()=>keyOf(qualityText(qualityPicker()))===keyOf(value)))
      return {error:'quality_not_confirmed'};
    return {quality:value,quality_control:true};
  }
  if(op==='capabilities'){
    if(!document.hidden||!editor()||norm(editor().innerText)||!blank())return {error:'not_blank'};
    const item=e=>({name:cleanLabel(e),enabled:enabled(e),selected:checked(e)});
    const snapshot={current:current(),models:[],thinking:[],tools:[],file_input:fileInputs().length>0};
    if(await openMenu()){
      snapshot.models=models().map(item);
      if(await showLevels())snapshot.thinking=levels().map(item);
      if(items().length)document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    }
    if(!snapshot.models.length&&toggle())snapshot.models=[{name:cleanLabel(toggle()),enabled:enabled(toggle()),selected:true}];
    for(const name of Object.keys(featureLabels)){
      if(!featureNode(name))await revealTools(name);
      if(featureNode(name))snapshot.tools.push({id:name,...item(featureNode(name))});
    }
    if(!same())return {error:'account'};
    return {...snapshot,observed:true};
  }
  if(op==='web_history'){
    if(!document.hidden||!editor()||norm(editor().innerText)||!blank())return {error:'not_blank'};
    const links=()=>all('nav a[href],aside a[href],side-navigation-content a[href],conversations-list a[href],.conversation-items-container a[href],a.conversation[href],a[data-test-id*="conversation"][href],[role=navigation] a[href]');
    if(!links().length){
      const button=availableTools().find(e=>/^(?:expand menu|show sidebar|open menu|展开菜单|打开菜单|展开侧边栏)$/i.test(actionName(e)));
      if(button)tap(button);
      await waitFor(()=>links().length,1300);
    }
    const list=new Map();
    for(const el of links()){
      const u=new URL(el.href,location.origin);
      if(u.origin!==location.origin||!u.pathname.startsWith(start+'/'))continue;
      const id=identifier(u.pathname.slice(start.length+1).replace(/\/$/,''));
      if(id && !list.has(id))list.set(id,{conversation_id:id,label:cleanLabel(el)});
    }
    return same()?{conversations:[...list.values()],coverage:'sidebar_loaded',loaded:list.size}:{error:'account'};
  }
  if(['loaded','prepare','send','configure'].includes(op)){
    if(thread){
      if(chatId()&&chatId()!==thread)return {error:'wrong_conversation'};
      if(!chatId()||!lastReady())return op==='send'?{error:'history_changed'}:{pending:'loading_history'};
      if(turnId(lastQuestion())!==expected)return {error:'history_changed'};
    }
    const siteError=warningCode();
    if(siteError)return {error:siteError};
    if(op==='loaded'&&!document.hidden)return {error:'tab_changed'};
    if(op==='loaded'&&!thread&&busy()&&!queryList().length)return {pending:'editor'};
    if(!readyForInput()||mine?.touched)return {error:'not_blank'};
    if(!editor())return {pending:'editor'};
    if(op!=='send'){
      if(norm(editor().innerText)||((state||reuse)&&!canReuse(reuse)))return {error:'not_blank'};
      if(op==='loaded')return toggle()||model==='current'&&thinking==='current'?{ready:true}:{pending:'mode_loading'};
      if(warm&&(!document.hidden||!readyURL))return {error:'tab_changed'};
      if(!document.hidden)return {error:'tab_changed'};
      let settings=mine?.settings;
      if(!mine?.configured){
        const err=await choose();
        if(err==='mode_loading')return {pending:err};
        if(err)return {error:err};
        settings=await setFeature();
        if(settings.error)return settings;
      }
      if(!same()||!readyForInput()||!editor()||norm(editor().innerText)||!matches())return {error:'tab_changed'};
      if(op==='configure'){
        if(mine){mine.settings=settings;mine.configured=true;mine.verifiedLevel=verifiedLevel;mine.thread=thread;mine.expected=expected;}
        return {configured:true,...current(),...settings};
      }
      if(!filesOK())return {error:'attachment_mismatch'};
      if(typeof text!=='string'||!text.trim())return {error:'missing_text'};
      if(reuse&&!canReuse(reuse))return {error:'tab_changed'};
      if(warm&&readyURL)history.replaceState(history.state,'',location.pathname);
      const info={tag,verifiedLevel,thread,expected,clicked:false,sawBusy:false,task,settings,
        fileNames:pendingFiles.map(f=>f.name),old:new Set(queryList().map(turnId)),signature:norm(text).replace(/\s/g,''),submittedText:text};
      if(reuse){
        Object.assign(state,info,{parked:false,savedTurn:'',sample:null,since:0});
      }else{
        Object.defineProperty(window,key,{value:info});
        const protect=event=>{if(event.isTrusted)info.touched=true};
        for(const ev of ['pointerdown','keydown','paste','drop','wheel'])document.addEventListener(ev,protect,true);
      }
      const input=editor();
      input.focus({preventScroll:true});
      if(!document.execCommand('insertText',false,text))return {error:'insert'};
      return {prepared:true,...current(),...settings};
    }
    if(state?.tag!==tag||state.thread!==thread||state.expected!==expected||state.touched||state.clicked||
       state.task!==task||!document.hidden)return {error:'tab_changed'};
    if(!matches())return {error:'setting_mismatch'};
    const canon=v=>v.replace(/\r\n?/g,'\n');
    if(typeof text!=='string'||canon(editor().innerText)!==canon(text))return {error:'text_mismatch'};
    if(!filesOK()||state.fileNames.length!==pendingFiles.length)return {error:'attachment_mismatch'};
    if(taskKind!=='chat'&&!selectedTool(taskKind))return {error:'tool_not_confirmed'};
    if(state.settings?.quality_control&&quality!=='current'&&keyOf(qualityText(qualityPicker()))!==keyOf(state.settings.quality))
      return {error:'quality_not_confirmed'};
    const send=controls().find(b=>isUI(b)&&(b.matches('button.send-button,button[data-test-id="send-button"]')||
      /^(发送(请求|提示|消息|提示词)?|提交|Send( message| prompt)?|Submit)\s/i.test(label(b))));
    if(!send||send.disabled||send.getAttribute('aria-disabled')==='true')return {pending:'send_button'};
    if(/stop|停止|cancel|取消/i.test(label(send))||!same()||!matches())return {error:'not_blank'};
    const selected=current();
    state.clicked=true;
    clearStaging();
    send.click();
    return {sent:true,...selected,...state.settings};
  }
  if(!['accepted','poll','close_ok','park','image_chunk','start_research'].includes(op))return {error:'op'};
  if(!state&&op==='poll')return {error:'lost_state'};
  if(!state?.clicked || state.tag!==tag)return {error:'tab_changed'};
  if(state.thread && chatId()!==state.thread)return {error:'wrong_conversation'};
  if(state.bound && chatId()!==state.bound)return {error:'tab_changed'};
  const currentQueries=queryList().filter(q=>!state.old.has(turnId(q)));
  // Some web versions insert an explicit "Start research" turn when the
  // approved UI button is clicked. Bind exactly that transition, never a reply
  // from another device, changed topic, third question or modified plan.
  if(currentQueries.length>1){
    const [original,next]=currentQueries;
    const transition=state.startedPlan&&state.task==='deep_research'&&!state.touched&&
      currentQueries.length===2&&state.planThread===chatId()&&state.planTurn===turnId(original)&&
      next===lastQuestion()&&!!turnId(next)&&
      /^(?:start (?:deep )?research|begin research|开始研究|开始深度研究|开始调研|开始深入研究)$/i.test(norm(next.textContent));
    if(!transition||state.nextTurn&&state.nextTurn!==turnId(next))return {error:'tab_changed'};
    state.nextTurn=turnId(next);
  }
  const q=currentQueries.at(-1);
  const container=turn(q);
  const r=container?.querySelector('model-response');
  const plainQuestion=()=>{
    if(!q)return '';
    const content=q.querySelector?.('[data-test-id="user-query-text"],.query-text,.user-query-text');
    if(content){
      // Gemini duplicates the whole question in its screen-reader heading.
      // Match only the rendered query lines, retaining user line breaks.
      if(content.querySelector?.('.screen-reader-user-query-label.cdk-visually-hidden')){
        const lines=all('.query-text-line',content);
        if(lines.length)return lines.map(e=>e.innerText??e.textContent??'').join('\n');
      }
      return content.innerText||content.textContent||'';
    }
    if(q.cloneNode){
      const clean=q.cloneNode(true);
      for(const el of all(chipSelector+',button,mat-icon,.cdk-visually-hidden,.sr-only',clean))el.remove();
      return clean.textContent||'';
    }
    return q.textContent||'';
  };
  const questionMatches=()=>q&&q===lastQuestion()&&
    (state.nextTurn?turnId(q)===state.nextTurn:state.readOnly?turnId(q)===state.expected:norm(plainQuestion()).replace(/\s/g,'')===state.signature);
  const ids=()=>chatId()&&turnId(q)&&q===lastQuestion()?{thread:chatId(),turn:turnId(q),
    ...(state.nextTurn?{previous_plan_turn:state.planTurn}:{})}:{};
  if(op==='accepted'){
    const error=warningCode();
    if(error)return {error};
    if(questionMatches()){
      state.sawBusy=state.sawBusy || busy();
      const echo=plainQuestion()===state.submittedText?'exact':'rendered';
      delete state.submittedText;
      const receipt_count=q?.querySelectorAll?all(chipSelector,q).filter(e=>!e.parentElement?.closest(chipSelector)).length:0;
      return {accepted:true,echo,receipt_count,...ids()};
    }
    return {pending:'unconfirmed'};
  }
  if(op==='close_ok'||op==='park'){
    const safe=!!(!(op==='park'&&state.readOnly)&&state.bound&&state.bound===chatId()&&state.savedTurn===turnId(q)&&lastReady()&&questionMatches()&&clear());
    if(op==='park'){state.parked=safe;return {parked:safe}}
    return {close:safe};
  }
  const problem=warningCode();
  if(problem)return {error:problem};
  if(q&&!questionMatches())return {error:'tab_changed'};
  function originalControls(){
    if(!r)return [];
    const buttons=all('a[download],button,[role="button"],a[data-full-size-url]',r);
    return buttons.filter(el=>{
      if(el.closest('pre,code,message-content .text-content,thinking-panel'))return false;
      const desc=label(el)+' '+actionName(el)+' '+(el.getAttribute('mattooltip')||'')+' '+(el.getAttribute('data-test-id')||'');
      return enabled(el)&&(/download.{0,8}(?:full[- ]?(?:size|resolution)|original)|下载(?:完整尺寸|原始大小|原图|原始尺寸|高清原图|全尺寸)|download[-_]generated[-_]image/i.test(desc)||
         el.hasAttribute('data-full-size-url')||
         (el.closest('generated-image,generated-image-container,image-generation-response')&&/^(download|下载)$/i.test(actionName(el))));
    });
  }
  const requestOriginal=async el=>{
    const eligible=address=>{
      const u=new URL(address,location.href);
      return !u.username&&!u.password&&(
        u.protocol==='blob:'&&u.origin===location.origin||
        u.protocol==='data:'&&/^data:image\/(?:jpeg|png|webp|gif);base64,/i.test(address)||
        u.protocol==='https:'&&(u.origin===location.origin||u.hostname.endsWith('.googleusercontent.com')));
    };
    const fetchOriginal=async address=>{
      if(!eligible(address))throw Error('unexpected_url');
      const response=await fetch(address,{credentials:'same-origin',referrerPolicy:'no-referrer'});
      if(!response.ok||!eligible(response.url||address))throw Error('download');
      const file=await response.blob();
      if(!file.size||!/^image\/(?:png|jpeg|webp|gif)\b|^application\/octet-stream/i.test(file.type))throw Error('invalid');
      if(typeof createImageBitmap==='function'){
        const decoded=await createImageBitmap(file);
        decoded.close();
      }
      return file;
    };
    const url=el.getAttribute('data-full-size-url')||el.href;
    if(url)return fetchOriginal(url);
    // The native full-size control may produce an ephemeral download anchor.
    // Only accept its actual file on this owned, still-hidden turn. Never use img.src.
    if(state.readOnly || !document.hidden || state.touched || !same() || !questionMatches())throw Error('unsafe');
    return new Promise((resolve,reject)=>{
      const proto=HTMLAnchorElement.prototype;
      const original=Object.getOwnPropertyDescriptor(proto,'click');
      const click=proto.click;
      let done=false;
      const restore=()=>{
        clearTimeout(timer);
        if(proto.click===capture){
          if(original)Object.defineProperty(proto,'click',original);
          else delete proto.click;
        }
      };
      const fail=()=>{if(!done){done=true;restore();reject(Error('no_original'));}};
      function capture(...args){
        if(!done&&this.hasAttribute('download')&&this.href&&eligible(this.href)&&document.hidden&&
           !state.touched&&same()&&questionMatches()&&state.bound===chatId()&&state.savedTurn===turnId(q)){
          done=true;restore();
          fetchOriginal(this.href).then(resolve,reject);
          return;
        }
        return click.apply(this,args);
      }
      const timer=setTimeout(fail,45000);
      try {
        Object.defineProperty(proto,'click',{value:capture,configurable:true,writable:true});
        el.click();
      } catch {fail();}
    });
  };
  if(op==='image_chunk'){
    if(!questionMatches()||!same()||state.touched||state.savedTurn!==turnId(q)||state.bound!==chatId()||
       !Number.isInteger(index)||index<0||index>=state.imageControls?.length||!Number.isSafeInteger(offset)||offset<0)
      return {error:'image_turn_changed'};
    let asset=state.asset;
    if(!asset||asset.index!==index){
      const control=state.imageControls?.[index];
      if(offset||!control||!r.contains(control)||!enabled(control)||index!==(state.nextImage||0))
        return {error:'original_unavailable'};
      asset=state.asset={index};
      requestOriginal(control).then(blob=>asset.blob=blob,()=>asset.error=true);
      return {pending:'downloading_original'};
    }
    if(asset.error)return {error:'original_download_unverified'};
    if(!asset.blob)return {pending:'downloading_original'};
    const file=asset.blob;
    if(offset>=file.size)return {error:'invalid_image_offset'};
    const bytes=new Uint8Array(await file.slice(offset,offset+96*1024).arrayBuffer());
    let value='';
    for(let i=0;i<bytes.length;i+=8192)value+=String.fromCharCode(...bytes.subarray(i,i+8192));
    const digest=await hash(bytes);
    if(!same()||!questionMatches()||state.touched||turnId(q)!==state.savedTurn)return {error:'image_turn_changed'};
    const final=offset+bytes.length===file.size;
    if(final){state.asset=null;state.nextImage=index+1;}
    return {offset,size:file.size,block:btoa(value),sha:digest,final};
  }
  if(state.task==='image'||state.task==='edit_image'){
    if(!questionMatches()||!r||busy())return {pending:'generating_image',...ids()};
    const full=originalControls();
    if(!full.length){
      const ended=r.querySelector('.response-footer,.response-container-footer,button.copy-button,button[aria-label="Copy response"]');
      if(ended){
        if(!state.missingAt)state.missingAt=performance.now();
        if(performance.now()-state.missingAt>3500)return {error:'original_unavailable'};
      }
      return {pending:'waiting_for_full_size',...ids()};
    }
    if(!chatId()||!turnId(q))return {pending:'waiting_for_turn'};
    const displayed=all('generated-image img,.generated-image img,[data-test-id="generated-image"] img',r).filter(visible);
    if(displayed.length>full.length)return {error:'original_count_mismatch'};
    if(state.fullCount!==full.length){
      state.fullCount=full.length;state.fullSince=performance.now();
      return {pending:'settling',delay:750,...ids()};
    }
    if(performance.now()-state.fullSince<710)return {pending:'settling',delay:350,...ids()};
    state.bound=chatId();state.savedTurn=turnId(q);state.imageControls=full;
    const caption=r.querySelector('message-content .markdown,message-content,.markdown-main-panel');
    return {complete:true,kind:'image',count:full.length,caption:caption?.innerText||'',...ids()};
  }
  let reportNode=null;
  if(state.task==='deep_research'){
    if(!questionMatches()||!r||!chatId()||!turnId(q))return {pending:'awaiting_research',...ids()};
    const root=container;
    const plan=root.querySelector('deep-research-plan,research-plan,[data-test-id="research-plan"],[data-test-id*="deep-research-plan"],.research-plan');
    const researchActions=all('button,[role=button]',root).filter(e=>visible(e)&&enabled(e)&&
      !e.closest('code,pre,a,thinking-panel')&&
      (/^(?:Start research|Start deep research|Begin research|开始研究|开始深度研究|启动研究|开始调研|开始深入研究)$/i.test(actionName(e))||
       /^(?:start-research|deep-research-start|start-deep-research)(?:-button)?$/.test(e.getAttribute('data-test-id')||'')));
    if(researchActions.length>1)return {error:'ambiguous_research_action'};
    if(researchActions.length){
      const button=researchActions[0];
      const textNode=plan||root.querySelector('model-response message-content,model-response .markdown-main-panel');
      const planText=textNode?.innerText||'';
      if(!norm(planText)||busy())return {pending:'preparing_plan',...ids()};
      const id=await hash(new TextEncoder().encode([chatId(),turnId(q),planText].join('\0')));
      if(!same()||!questionMatches()||textNode.innerText!==planText||!root.contains(button))
        return {error:'research_plan_changed'};
      if(op==='start_research'){
        if(!document.hidden||state.touched||!planId||planId!==id||state.startedPlan||!enabled(button))
          return {error:'research_plan_changed'};
        state.startedPlan=id;
        state.planTurn=turnId(q);state.planThread=chatId();
        button.click();
        return {clicked:true,...ids()};
      }
      if(!state.startedPlan)return {pending:'research_plan',plan:planText,plan_id:id,...ids()};
      return {pending:'starting_research',...ids()};
    }
    if(op==='start_research')return {error:'research_plan_changed'};
    const reportSelector='deep-research-report,research-report,[data-test-id="research-report"],[data-test-id="deep-research-report"],.deep-research-report,[data-test-id="research-result"]';
    reportNode=root.querySelector(reportSelector);
    // Some releases put the report in a sibling canvas. Accept it only if the turn
    // explicitly links to the panel, or after clicking this turn's own report card.
    if(!reportNode){
      const viewer=all('button,[role=button]',root).filter(e=>visible(e)&&enabled(e)&&
        (/^(?:Open report|View report|查看报告|打开报告|查看研究报告)$/i.test(actionName(e))||
          (/^(?:打开|Open)$/i.test(actionName(e))&&!!e.closest('deep-research-card,research-card,[data-test-id*="research"],[data-test-id*="report"]'))));
      if(viewer.length===1){
        const control=viewer[0];
        const panelId=control.getAttribute('aria-controls');
        if(panelId&&identifier(panelId))reportNode=document.getElementById(panelId);
        if(!reportNode&&!state.expanded&&!state.touched&&document.hidden){
          state.expanded=true;control.click();
          return {pending:'opening_report',...ids()};
        }
      }
      if(!reportNode&&state.expanded&&!state.touched){
        const panels=all(reportSelector+',immersive-panel .markdown,canvas-panel .markdown',document)
          .filter(e=>visible(e)&&!e.closest('model-response,.conversation-container'));
        if(panels.length===1)reportNode=panels[0];
      }
    }
    if(busy()||!reportNode||reportNode.matches('[aria-busy=true],[data-state=running]')||
       reportNode.querySelector('[role=progressbar],mat-spinner'))return {pending:'researching',...ids()};
  }

  if(busy()){
    state.sawBusy=true;
    state.sample=null;
    const live={pending:'generating',...ids()};
    if(state.task==='chat' && questionMatches() && live.turn && live.thread && r &&
       r===all('model-response').at(-1) && !state.touched){
      const content=r.querySelector('message-content .markdown, message-content, .response-content .markdown, .model-response-text');
      if(content && !content.closest('thinking-panel,model-thoughts,[aria-hidden=true]') &&
         !content.querySelector('thinking-panel,model-thoughts,[aria-hidden=true],svg-code-block') && visible(content)){
        const current=content.innerText || '';
        live.chars=current.length;
        if(stream && current){
          let from=Math.max(0,current.length-1600);
          if(from && /[\uDC00-\uDFFF]/.test(current[from]))from++;
          live.preview=current.slice(from);
        }
      }
    }
    return live;
  }
  if(!q || !r)return {pending:'awaiting_reply',...ids()};
  if(r!==all('model-response').at(-1))return {error:'reply_mismatch'};
  const body=reportNode||r.querySelector('message-content .markdown, .markdown-main-panel, message-content, .response-content .markdown, .response-container-content .markdown, .model-response-text');
  if(!body)return {pending:'awaiting_text'};
  const finished=!!reportNode||all('button',r).some(b=>!b.closest('pre,code,code-block,thinking-panel,model-thoughts,svg-code-block') &&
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
  const remaining=Math.ceil((reportNode?2000:finished||state.sawBusy?350:1150)-(performance.now()-state.since));
  if(remaining>0)return {pending:'settling',delay:remaining};
  if(!same()||busy()||!questionMatches())return {error:'tab_changed'};
  const locationId=chatId(), newest=turnId(q);
  if(!locationId||!newest){
    if(performance.now()-state.since<3500)return {pending:'settling',delay:250};
    if(state.thread)return {error:'missing_turn'};
  }
  if(locationId){state.bound=locationId;state.savedTurn=newest;}
  const complete=(answer,kind)=>same()&&questionMatches()&&chatId()===locationId&&turnId(q)===newest
    ?{answer,kind,complete:true,thread:locationId,turn:newest,...(state.nextTurn?{previous_plan_turn:state.planTurn}:{}),...(reportNode?{report:true,sources:[...new Set(all('a[href]',reportNode)
        .filter(a=>/^https?:$/.test(a.protocol)&&!a.username&&!a.password).map(a=>a.href))]}:{})}:{error:'tab_changed'};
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
