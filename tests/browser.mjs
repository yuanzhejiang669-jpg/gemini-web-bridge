// Exercise a real unpacked extension, local Node bridge and stdio MCP offline.
// No user profile and no live Google requests. Browser pages use an in-memory fixture.
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { readFileSync, mkdtempSync } from 'node:fs';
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
setup('install',['--port','0','--transport',mode]);
setup('bind',['--account-stdin'],'person@example.invalid\n');
setup('doctor');
const mcp = JSON.parse(readFileSync(join(home,'.gemini/config/mcp_config.json'),'utf8')).mcpServers;
function connect(entry){
  const processHandle = spawn(entry.command, entry.args, {cwd:home, env:{...env,...entry.env},stdio:['pipe','pipe','inherit']});
  const lines = createInterface({input:processHandle.stdout});
  let seq=0;
  async function rpc(method, params={}) {
    const id=++seq;
    const received=once(lines,'line',{signal:AbortSignal.timeout(48000)});
    processHandle.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n');
    const answer=JSON.parse((await received)[0]);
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
  return {rpc,call,close};
}
const context = await chromium.launchPersistentContext(join(home,'profile'),{
  headless:true, channel:'chromium', serviceWorkers:'allow',
  args:['--disable-extensions-except='+extension,'--load-extension='+extension,
        '--disable-background-networking','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost']
});
const client = connect(mcp.gemini_web);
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
  const page = context.pages()[0] || await context.newPage();
  await page.goto('https://gemini.google.com/app#codex-gemini');
  assert.equal(await page.locator('.ql-editor').count(),1);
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
  await delay(800);
} finally {
  await client.close();
  if (general) await general.close();
  await context.close();
}
setup('uninstall');
console.log('PASS uninstall');
