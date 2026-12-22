// Exercise a real unpacked extension, local Node bridge and stdio MCP offline.
// No user profile and no live Google requests. Browser pages use an in-memory fixture.
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync, mkdtempSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(join(root,'codex-browser-control-mcp/package.json'));
const {chromium} = require(process.env.PLAYWRIGHT_CORE_PATH || 'playwright-core');
const fixture = readFileSync(join(root,'tests/fixture.html'),'utf8');
const python = process.env.TEST_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const mode = process.argv[2] || 'gemini';
const home = mkdtempSync(join(tmpdir(), 'gw-'));
const base = join(home,'.gemini-web-bridge');
const extension = join(base,'extension');
const env = {...process.env, GEMINI_WEB_KEEP_WARM:'0'};
for (const key of Object.keys(env)) if (/^(CODEX_FEISHU_|CODEX_THREAD_ID|BROWSER_CONTROL_)/i.test(key)) delete env[key];
function setup(command,args=[],input=''){
  const run = spawnSync(python,['-I','-B','-X','utf8',join(root,'setup.py'),command,'--home',home,...args],
    {cwd:home, env, encoding:'utf8', input, timeout:45000});
  assert.equal(run.status,0,run.stderr || run.stdout);
}
console.log('Isolated test home',home);
setup('install',['--port','0','--transport',mode,'--startup','tab']);
setup('bind',['--account-stdin'],'person@example.invalid\n');
setup('doctor');
const mcp = JSON.parse(readFileSync(join(home,'.gemini/config/mcp_config.json'),'utf8')).mcpServers;
function connect(entry){
  const processHandle = spawn(entry.command, entry.args, {cwd:home, env:{...env,...entry.env},stdio:['pipe','pipe','inherit']});
  const lines = createInterface({input:processHandle.stdout});
  const replies=lines[Symbol.asyncIterator]();
  const events=[];
  let seq=0;
  async function rpc(method, params={}) {
    const id=++seq;
    processHandle.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n');
    let answer;
    const timeout=AbortSignal.timeout(48000);
    const expired=new Promise((_,reject)=>timeout.addEventListener('abort',()=>reject(Error('RPC deadline')),{once:true}));
    for (;;) {
      const {value,done}=await Promise.race([replies.next(),expired]);
      assert.ok(!done,'stdio server stopped');
      answer=JSON.parse(value);
      if(answer.method!=='notifications/progress')break;
      events.push(answer.params);
    }
    assert.equal(answer.id,id);
    assert.ok(answer.result, 'RPC error');
    return answer.result;
  }
  async function call(name,args={}) {
    const result = await rpc('tools/call',{name,arguments:args});
    return JSON.parse(result.content[0].text);
  }
  async function close() {
    if (processHandle.exitCode !== null) return;
    const closed=once(processHandle,'exit',{signal:AbortSignal.timeout(6500)});
    processHandle.stdin.end();
    try {await closed;} catch {processHandle.kill(); throw Error('MCP process did not exit');}
  }
  return {rpc,call,close,events};
}
const context = await chromium.launchPersistentContext(join(home,'profile'),{
  headless:true, channel:'chromium', serviceWorkers:'allow',
  args:['--disable-extensions-except='+extension,'--load-extension='+extension,
        '--disable-background-networking','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost']
});
let client = connect(mcp.gemini_web);
let general;
try {
  await context.route('**/*', route=>{
    const u = new URL(route.request().url());
    if (u.origin === 'https://gemini.google.com' && u.pathname.startsWith('/app'))
      return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body:fixture});
    if (u.protocol === 'chrome-extension:') return route.continue();
    return route.abort();
  });
  const worker = context.serviceWorkers()[0] || await context.waitForEvent('serviceworker',{timeout:10000});
  assert.ok(worker.url().startsWith('chrome-extension://'));
  console.log('Extension loaded', mode);
  if (process.env.TEST_TRACE) {
    context.on('pageerror',error=>console.log('fixture error',error.message.slice(0,110)));
    context.on('page',p=>p.on('framenavigated',f=>console.log('fixture navigation',new URL(f.url()).pathname)));
    if (mode === 'gemini') await worker.evaluate(() => {
      const saved = globalThis.perform;
      globalThis.steps=[];
      globalThis.perform = async (anchor, command) => {
        const item = {op:command.params?.op || command.method,anchor,id:command.tabId};
        globalThis.steps.push(item);
        try {
          const result = await saved(anchor, command);
          item.reply = result?.pending || result?.error || 'ok';
          return result;
        } catch (error) {item.failed=error.message.slice(0,100);throw error;}
      };
    });
  }
  let page;
  // Chromium can begin extension-created navigations before Playwright attaches.
  // Replay that local fixture navigation through the context interceptor if needed.
  context.on('page', async tab => {
    try {
      if (tab === page) return;
      if (process.env.TEST_TRACE) console.log('new fixture',tab.url(),await tab.evaluate(()=>location.protocol));
      if (await tab.evaluate(()=>location.protocol) === 'chrome-error:') {
        const dest = await worker.evaluate(async () => {
          const tabs = await chrome.tabs.query({});
          const t = tabs.filter(t=>t.url?.startsWith('https://gemini.google.com/app') && !t.active).at(-1);
          return t?.url;
        });
        if (!dest) return;
        const actual = new URL(dest);
        if (actual.origin === 'https://gemini.google.com') await tab.goto(actual.href);
      }
    } catch { /* a closed test tab */ }
  });
  if (mode==='browser-control') {
    general=connect(mcp.codex_browser_control);
    const listing=await general.rpc('tools/list');
    assert.ok(listing.tools.some(t=>t.name==='browser_extension_command'));
    console.log('Browser Control MCP tools',listing.tools.length);
  }
  const status=await client.call('gemini_status');
  console.log('Account check', status.ready, status.reason || '');
  assert.equal(status.ready,true);
  assert.equal(status.connected_browser,'chrome');
  assert.equal(readFileSync(join(base,'last-browser'),'utf8'),'chrome');
  page=context.pages().find(p=>p.url().endsWith('/app#codex-gemini'));
  assert.ok(page,'the paired browser should create the missing anchor');
  assert.equal(await page.locator('.ql-editor').count(),1);
  assert.equal((await client.call('gemini_status')).ready,true);
  assert.equal(context.pages().filter(p=>p.url().endsWith('/app#codex-gemini')).length,1);
  console.log('PASS automatic background landing from no Gemini tabs and reuse');
  await page.locator('a').evaluate(a=>a.setAttribute('aria-label','other@example.invalid'));
  const wrong = await client.call('gemini_status');
  assert.equal(wrong.reason,'account');
  await page.locator('a').evaluate(a=>a.setAttribute('aria-label','person@example.invalid'));
  const task = {prompt:'离线测试 中文与符号 +#? 42', request_id:'demo-browser-001',wait_seconds:22};
  const first = await client.call('gemini_submit', task);
  console.log('Test turn', first.state, first.error || '', first.metrics?.phase || '');
  if (process.env.TEST_TRACE) {
    console.log('steps',JSON.stringify(await worker.evaluate(()=>globalThis.steps?.slice(-14))));
    for (const t of context.pages()) console.log(await t.evaluate(()=>[location.pathname,document.hidden,document.querySelectorAll('button').length,document.querySelectorAll('user-query').length]));
  }
  assert.equal(first.state,'done');
  assert.equal(first.text,'离线回复 '+task.prompt);
  assert.equal(readFileSync(first.path,'utf8'),first.text);
  assert.equal((await client.call('gemini_submit', task)).job_id, first.job_id);
  assert.ok(first.conversation_id);
  const second = await client.call('gemini_submit',{prompt:'继续 2',request_id:'demo-browser-002',conversation:'continue',wait_seconds:22});
  console.log('Follow-up', second.state, second.error || '');
  assert.equal(second.state,'done');
  assert.equal(second.conversation_id,first.conversation_id);
  assert.equal(second.text,'离线回复 继续 2');
  const history = await client.call('gemini_history');
  assert.equal(history.conversations.length,1);
  assert.equal(await page.evaluate(()=>Object.values(localStorage).map(x=>JSON.parse(x).length).reduce((a,b)=>a+b,0)),2);
  assert.equal(await page.locator('.ql-editor').innerText(),'');
  console.log('PASS matched account, rejected mismatch, submit, result file, idempotency, follow-up and history');
  const ask=async (title,opts={},expected='done')=>{
    const id='extended-'+createHash('sha256').update(title).digest('hex').slice(0,16);
    const result=await client.call('gemini_submit',{prompt:title,request_id:id,wait_seconds:28,...opts});
    console.log('Action',id,opts.task||'chat',result.state,result.error||result.metrics?.phase);
    if (result.state!==expected&&process.env.TEST_TRACE)
      console.log('steps',JSON.stringify(await worker.evaluate(()=>globalThis.steps?.slice(-16))));
    assert.equal(result.state,expected,result.error||result.metrics?.phase||'unknown');
    return result;
  };
  const saved=async key=>page.evaluate(k=>JSON.parse(localStorage.getItem(k)).at(-1),key);
  const streamed=await client.rpc('tools/call',{name:'gemini_submit',_meta:{progressToken:0},
    arguments:{prompt:'stream-fixture',stream:true,wait_seconds:20,request_id:'demo-stream-001'}});
  const done=JSON.parse(streamed.content[0].text);
  assert.equal(done.state,'done',JSON.stringify(done));
  assert.equal(done.text,'离线回复 stream-fixture');
  assert.ok(!done.live && !done.metrics.live);
  assert.ok(client.events.some(e=>e.message.includes('部分文字')),JSON.stringify(client.events));
  assert.ok(client.events.every((e,i)=>e.progressToken===0&&e.progress===i+1));
  console.log('PASS opt-in live preview, ordered progress and clean final text');
  const caps=await client.call('gemini_capabilities');
  assert.ok(caps.models?.some(entry=>entry.name==='Test Horizon'),JSON.stringify(caps));
  assert.ok(caps.thinking.some(entry=>entry.name==='Maximum'));
  assert.ok(caps.tools.some(entry=>entry.id==='image')&&caps.tools.some(entry=>entry.id==='deep_research'));
  const known=await client.call('gemini_history',{source:'web'});
  assert.ok(known.conversations?.some(row=>row.conversation_id===first.conversation_id));
  const picked=await client.call('gemini_select_conversation',{confirmed:true,conversation_id:first.conversation_id});
  assert.equal(picked.selected,true,JSON.stringify(picked));
  const third=await ask('第三个问题',{conversation:'continue'});
  assert.equal(third.conversation_id,first.conversation_id);
  console.log('PASS dynamic capabilities, sidebar selection and confirmed follow-up');
  const model=await ask('动态模型选择',{model:'Test Horizon',thinking:'highest'});
  assert.equal((await saved(model.conversation_id)).level,'Maximum');
  assert.equal((await saved(model.conversation_id)).model,'Test Horizon');
  const denied=await ask('拒绝降级',{model:'Missing model'},'failed');
  assert.equal(denied.error,'model_unavailable');
  assert.equal(denied.delivery,'not_sent');
  const original='  原文  \n    if (a > b) {\n        x += 42;\n    }\n'+('实验 🧪 '+String.fromCharCode(35)).repeat(38000)+'  ';
  const long=await ask(original);
  const received=await saved(long.conversation_id);
  assert.ok(received.text===original,'long prompt, spaces or indentation truncated');
  assert.ok(readFileSync(long.path,'utf8')==='离线回复 '+original.trimEnd());
  console.log('PASS unknown model, no downgrade, long prompt and whitespace',original.length);
  const paths=[];
  const wanted=[];
  for(const name of ['实验照片.png','参考论文.pdf','记录.docx','数据.xlsx','答辩.pptx','代码.py','样例.ogg','样例.mp4','数据.csv','资料.txt']){
    // Opaque test bytes probe transport integrity, not a real site's file parsing.
    const payload=Buffer.alloc(name.endsWith('.mp4')?900000:110,name.charCodeAt(0)&255);
    const path=join(home,name);
    writeFileSync(path,payload);paths.push(path);
    wanted.push({name,size:payload.length,sha:createHash('sha256').update(payload).digest('hex')});
  }
  const batch=await ask('核实这批材料',{files:paths,files_authorized:true});
  assert.deepEqual((await saved(batch.conversation_id)).files,wanted);
  assert.equal(batch.files.length,10);
  assert.ok(batch.files.every(f=>f.state==='submitted_with_prompt'&&!f.path));
  const documents=[],expectedPDFs=[];
  for(const name of ['01-sample.pdf','02-试卷.pdf','03-有 空格.pdf','04-复核.PDF','05-修订.v2.pdf']){
    const payload=Buffer.concat([Buffer.from('%PDF-1.4\n'+name+'\n'),Buffer.alloc(documents.length===4?450000:128,32),Buffer.from('\n%%EOF\n')]);
    const path=join(home,name);
    writeFileSync(path,payload);
    documents.push(path);
    expectedPDFs.push({name,size:payload.length,sha:createHash('sha256').update(payload).digest('hex')});
  }
  const request='核对这五份资料\n保留顺序';
  const pdfOptions={files:documents,files_authorized:true};
  const pdfBatch=await ask(request,pdfOptions);
  const originalTurn=await saved(pdfBatch.conversation_id);
  assert.equal(originalTurn.text,request);
  assert.deepEqual(originalTurn.files,expectedPDFs);
  assert.deepEqual(pdfBatch.metrics.attachment_evidence,documents.map(()=>'pdf_stem_and_type'));
  assert.equal(pdfBatch.metrics.receipt_count,5);
  assert.equal(pdfBatch.metrics.echo,'exact');
  assert.equal((await ask(request,pdfOptions)).job_id,pdfBatch.job_id);
  assert.equal(await page.evaluate(key=>JSON.parse(localStorage.getItem(key)).length,pdfBatch.conversation_id),1);
  console.log('PASS five split PDF tiles, original bytes, hidden duplicate label and single submission');
  const broken=join(home,'broken.pdf');
  writeFileSync(broken,'expected failure');
  const partial=await ask('不能漏件',{files:[paths[0],broken],files_authorized:true},'failed');
  assert.equal(partial.delivery,'not_sent');
  assert.equal(partial.error,'upload_rejected');
  console.log('PASS ten original file byte digests, multi-block transfer, partial failure');
  const photo=await ask('生成完整图片',{task:'image',quality:'highest'});
  assert.equal(photo.metrics.quality,'4K');
  assert.equal(photo.images[0].width,79);
  assert.equal(photo.images[0].height,43);
  assert.equal(createHash('sha256').update(readFileSync(photo.path)).digest('hex'),photo.images[0].sha256);
  const followImage=await ask('修改上一轮',{task:'edit_image',conversation:photo.conversation_id});
  assert.equal(followImage.conversation_id,photo.conversation_id);
  assert.equal(followImage.images[0].width,79);
  const edit=await ask('局部处理',{task:'edit_image',files:[paths[0]],files_authorized:true});
  assert.equal(edit.images[0].width,83);
  assert.equal(edit.images[0].height,47);
  const preview=await ask('preview-only',{task:'image'},'failed');
  assert.equal(preview.error,'original_unavailable');
  assert.equal(preview.delivery,'web_acknowledged');
  console.log('PASS two full-size download paths and preview-only failure');
  const research=await ask('研究主题',{task:'deep_research'},'awaiting_confirmation');
  assert.ok(research.plan.includes('离线研究提纲'));
  assert.ok(!(await saved(research.conversation_id)).confirmed);
  const decision={job_id:research.job_id,plan_id:research.plan_id,confirmed:true};
  assert.equal((await client.call('gemini_confirm_research',{...decision,plan_id:'bad'})).error,'research_plan_changed');
  // Terminate the clients and the original tab at the approval boundary.
  // Recovery must verify the same plan and turn without submitting the question twice.
  await client.close();
  if(general) { await general.close(); general=null; }
  await delay(550);
  const originalTab=context.pages().find(p=>p.url().endsWith('/app/'+research.conversation_id));
  assert.ok(originalTab);
  await originalTab.close();
  client=connect(mcp.gemini_web);
  await client.call('gemini_confirm_research',decision);
  const finished=await client.call('gemini_result',{job_id:research.job_id,wait_seconds:25});
  assert.equal(finished.state,'done',JSON.stringify(finished));
  assert.ok(finished.text.includes('离线报告正文'));
  assert.deepEqual(finished.sources,['https://example.org/source']);
  assert.equal(finished.metrics.reattached,true);
  assert.equal(await page.evaluate(k=>JSON.parse(localStorage.getItem(k)).length,research.conversation_id),1);
  console.log('PASS restart + closed tab reattachment without a new message');
  await client.call('gemini_confirm_research',decision);
  assert.equal((await saved(research.conversation_id)).confirmed,1);
  const auto=await ask('明确授权的研究',{task:'deep_research',research_autostart:true});
  assert.equal((await saved(auto.conversation_id)).confirmed,1);
  assert.equal((await saved(auto.conversation_id)).text,'Start research');
  assert.equal(await page.evaluate(k=>JSON.parse(localStorage.getItem(k)).length,auto.conversation_id),2);
  console.log('PASS approval, plan ID, replay protection, final report, sources and autostart');
  await delay(800);
} finally {
  await client.close();
  if (general) await general.close();
  await context.close();
}
setup('uninstall');
console.log('PASS uninstall');
