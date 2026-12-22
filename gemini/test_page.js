// Offline regression checks for the actual injected script. No website requests.
'use strict';
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const {test}=require('node:test');
const {createHash,webcrypto}=require('node:crypto');
const code=fs.readFileSync(path.join(__dirname,'page.js'),'utf8');
const fingerprint=createHash('sha256').update('tester@example.org').digest('hex');
function fake(){
  const events={},questions=[],answers=[],clicks=[];
  const location={origin:'https://gemini.google.com',pathname:'/app',hash:'',search:''};
  const control={getClientRects:()=>[1],getAttribute:()=>'',matches:()=>false,closest:()=>null};
  const editor={...control,innerText:'',focus(){},querySelector(){return null}};
  const mode={...control,innerText:'4 Neon 高'};
  const button={...control,matches:q=>q.includes('button.send-button'),click:()=>{
    clicks.push(editor.innerText);
    add('turn000'+clicks.length,editor.innerText);
    editor.innerText='';
  }};
  function add(id,question){
    const pre={...control,textContent:'  answer '+id+'\n',querySelector:()=>null};
    const body={textContent:pre.textContent,querySelectorAll:q=>q==='pre'?[pre]:[]};
    const reply={querySelector:q=>q.includes('message-content')?body:null,
      querySelectorAll:q=>q==='button'?[{...control,matches:t=>t.includes('copy-button')}]:[]};
    const turn={id,querySelector:q=>q==='model-response'?reply:null};
    questions.push({textContent:question,closest:()=>turn});
    answers.push(reply);location.pathname='/app/thread01';
  }
  let tick=0;
  const document={
    hidden:true,hasFocus:()=>false,addEventListener:(k,f)=>events[k]=f,
    querySelector:q=>q.includes('user-query')?questions[0]:null,
    querySelectorAll:q=>{
      if(q.startsWith('a[href*='))return [{hostname:'accounts.google.com',getAttribute:()=>'tester@example.org'}];
      if(q.startsWith('rich-textarea'))return [editor];
      if(q.includes('bard-mode-menu'))return [mode];
      if(q==='button')return [button];
      if(q==='user-query')return questions;
      if(q==='model-response')return answers;
      return [];
    },
    execCommand(cmd,flag,text){
      if(cmd==='insertText')editor.innerText=text;
      else if(cmd==='delete')editor.innerText='';
      else throw Error(cmd);
      return true;
    },
    createRange:()=>({selectNodeContents(){}})
  };
  const sandbox={location,document,window:{},AbortController,File,Blob,TextDecoder,atob,Event,
    DataTransfer:class {constructor(){this.files=[];this.items={add:f=>this.files.push(f)}}},self:1,top:1,TextEncoder,crypto:webcrypto,
    getSelection:()=>({toString:()=>editor.innerText,removeAllRanges(){},addRange(){}}),
    getComputedStyle:()=>({visibility:'visible'}),performance:{now:()=>tick}};
  const evaluate=vm.runInNewContext('('+code+')',sandbox);
  const call=(op,a={})=>{tick+=2000;return evaluate({op,tag:'jobA',text:'原文 A',fingerprint,output:'code',...a})};
  return {events,call,editor,document,clicks,add,button};
}
async function complete(b,args={}){
  assert.equal((await b.call('loaded',args)).ready,true);
  assert.equal((await b.call('prepare',args)).prepared,true);
  assert.equal((await b.call('send',args)).sent,true);
  assert.equal((await b.call('accepted',args)).accepted,true);
  assert.equal((await b.call('poll',args)).pending,'settling');
  const out=await b.call('poll',args);
  assert.equal(out.complete,true);
  assert.equal(out.answer,'  answer '+out.turn+'\n');
  return out;
}
test('five independent tabs and exactly one send per turn',async()=>{
  const five=Array.from({length:5},fake);
  await Promise.all(five.map((b,i)=>complete(b,{tag:'job'+i,text:'task'+i})));
  for(const [i,b] of five.entries()){
    assert.deepEqual(b.clicks,['task'+i]);
    assert.equal((await b.call('poll',{tag:'different'})).error,'tab_changed');
  }
});
test('reuse only the parked tab with matching last turn',async()=>{
  const b=fake(), a=await complete(b);
  const ref={thread:a.thread,expected:a.turn};
  assert.equal((await b.call('park')).parked,true);
  assert.equal((await b.call('reusable',ref)).reuse,true);
  assert.equal((await b.call('reusable',{...ref,expected:'wrongone'})).reuse,false);
  const next=await complete(b,{...ref,tag:'jobB',reuse:'jobA',text:'原文 B'});
  assert.notEqual(a.turn,next.turn);
  assert.deepEqual(b.clicks,['原文 A','原文 B']);
  assert.equal((await b.call('close_ok',{tag:'jobB'})).close,true);
  b.events.pointerdown({isTrusted:true});
  assert.equal((await b.call('close_ok',{tag:'jobB'})).close,false);
});
test('active page, draft and changed history cannot be closed or reused',async()=>{
  const b=fake(), a=await complete(b);
  const ref={thread:a.thread,expected:a.turn};
  await b.call('park');
  b.document.hidden=false;
  assert.equal((await b.call('reusable',ref)).reuse,false);
  b.document.hidden=true;
  b.editor.innerText='user draft';
  assert.equal((await b.call('close_ok')).close,false);
  assert.equal((await b.call('prepare',{...ref,reuse:'jobA',tag:'jobB'})).error,'not_blank');
  assert.equal(b.editor.innerText,'user draft');
  b.editor.innerText='';
  b.add('manual001','new question');
  assert.equal((await b.call('prepare',{...ref,reuse:'jobA',tag:'jobB'})).error,'history_changed');
});
test('replace only verified, unclicked, unedited tool drafts',async()=>{
  for(const cause of ['unchanged','human','edited','visible','sent']){
    const b=fake();
    await b.call('prepare');
    if(cause==='sent')await b.call('send');
    if(cause==='human')b.events.keydown({isTrusted:true});
    if(cause==='edited')b.editor.innerText='manual';
    if(cause==='visible')b.document.hidden=false;
    const before=b.editor.innerText;
    assert.equal((await b.call('abandon')).safe,cause==='unchanged');
    assert.equal(b.editor.innerText,cause==='unchanged'?'':before);
  }
});
test('reattach is read-only and cannot collect a different turn',async()=>{
  const b=fake();b.add('saved001','test');
  assert.equal((await b.call('reattach',{thread:'thread01',expected:'wrong001'})).error,'history_changed');
  assert.equal((await b.call('reattach',{thread:'thread01',expected:'saved001'})).attached,true);
  await b.call('poll');
  assert.equal((await b.call('poll')).answer,'  answer saved001\n');
  assert.equal((await b.call('park')).parked,false);
  assert.deepEqual(b.clicks,[]);
});

test('Gemini split PDF tiles require the exact stem, type and all five original files',async()=>{
  for(const change of ['none','type','stem','missing','duplicate','full']){
    const b=fake(), bytes=Buffer.from('%PDF-1.4\nsample\n%%EOF\n');
    const files=['01-a.pdf','02-b.pdf','03-c.pdf','04-d.pdf','05-报告.v2.PDF'];
    const manifest=files.map(name=>({name,size:bytes.length,mime:'application/pdf'}));
    const q=b.document.querySelectorAll;
    let chips=[];
    const input={multiple:true,accept:'.pdf',dispatchEvent(){
      chips=this.files.map((f,i)=>({
        getClientRects:()=>[1],getAttribute:()=>null,closest:()=>null,contains:()=>false,
        matches:()=>false,querySelectorAll:()=>[],querySelector:selector=>{
          if(selector==='.gem-attachment-extension-label')return {innerText:change==='type'&&!i?'DOC':'PDF'};
          if(selector==='.gem-attachment-text')return {innerText:change==='stem'&&!i?'a':change==='full'?f.name:f.name.slice(0,-4)};
          return null;
        }
      }));
      if(change==='missing')chips.pop();
      if(change==='duplicate')chips[4]={...chips[0]};
    }};
    b.document.querySelectorAll=s=>s==='input[type=file]'?[input]:s.startsWith('.file-preview')?chips:q(s);
    assert.ok((await b.call('stage_begin',{manifest})).ok);
    for(const index of files.keys()){
      const block=bytes.toString('base64'),sha=createHash('sha256').update(bytes).digest('hex');
      assert.equal((await b.call('stage_chunk',{index,block,sha,offset:0})).offset,bytes.length);
      assert.ok((await b.call('stage_end',{index})).ok);
    }
    assert.ok((await b.call('configure')).configured);
    assert.ok((await b.call('upload')).dispatched);
    await b.call('upload_status');
    const result=await b.call('upload_status');
    if(change==='none'||change==='full'){
      assert.equal(result.count,5);
      assert.ok(result.evidence.every(e=>e===(change==='full'?'name':'pdf_stem_and_type')));
      assert.ok((await b.call('prepare')).prepared);
      assert.ok((await b.call('send')).sent);
      assert.equal(b.clicks.length,1);
    }else{
      assert.ok(!result.verified);
      assert.ok(!(await b.call('prepare')).prepared);
      assert.equal(b.clicks.length,0);
    }
  }
});

test('ignore only the screen reader duplicate when verifying a Gemini query',async()=>{
  for(const changed of [false,true]){
    const b=fake();
    const text='原文 A\n第二行';
    await b.call('prepare',{text});
    await b.call('send',{text});
    const question=b.document.querySelectorAll('user-query')[0];
    const lines=[{innerText:'原文 A'},{innerText:changed?'新的内容':'第二行'}];
    const content={innerText:'你说 '+text+'\n\n'+text,
      querySelector:s=>s.includes('screen-reader-user-query-label')?{}:null,
      querySelectorAll:s=>s==='.query-text-line'?lines:[]};
    question.querySelector=()=>content;
    const result=await b.call('accepted');
    if(changed)assert.equal(result.pending,'unconfirmed');
    else assert.equal(result.echo,'exact');
    assert.equal(b.clicks.length,1);
  }
});
