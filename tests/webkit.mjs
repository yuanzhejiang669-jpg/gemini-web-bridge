// WebKit integration without Apple Events or a personal profile. Only Safari's
// synchronous window API is simulated. Production JXA dispatch and page.js run unchanged.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { runInNewContext } from 'node:vm';
import { isMainThread, parentPort, workerData, Worker, MessageChannel, receiveMessageOnPort } from 'node:worker_threads';
const root=join(dirname(fileURLToPath(import.meta.url)),'..');

if(!isMainThread) {
  const {port, signal}=workerData;
  const state=new Int32Array(signal);
  function remote(type, id, body) {
    Atomics.store(state,0,0);
    port.postMessage({type,id,body});
    if(Atomics.wait(state,0,0,20000)==='timed-out')throw Error('WebKit timeout');
    const response=receiveMessageOnPort(port).message;
    if(response.error)throw Error(response.error);
    return response.data;
  }
  const bindings=new Map();
  function tab(id) {
    if(!bindings.has(id)) bindings.set(id,{
      id,index:()=>remote('index',id),url:()=>remote('url',id),close:()=>remote('close',id)
    });
    return bindings.get(id);
  }
  const tabs=()=>remote('tabs').map(tab);
  tabs.push=item=>remote('new',0,item.url);
  const win={tabs,id:()=>1,get currentTab(){return tab(0)},set currentTab(t){assert.equal(t.id,0)}};
  const app={windows:()=>[win],running:()=>true,Tab:opts=>opts,
    doJavaScript:(script,opts)=>remote('script',opts.in.id,script)};
  const dispatch=runInNewContext(readFileSync(join(root,'gemini/safari.js'),'utf8')+'\ndispatchSafari');
  const nap=sec=>Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,sec*1000);
  parentPort.on('message',cmd=>{
    try{ parentPort.postMessage({data:dispatch(app,cmd,nap)}); }
    catch(e){parentPort.postMessage({error:String(e.message).slice(0,120)});}
  });
} else {
  const require=createRequire(join(root,'codex-browser-control-mcp/package.json'));
  const {webkit}=require(process.env.PLAYWRIGHT_CORE_PATH||'playwright-core');
  const fixture=readFileSync(join(root,'tests/fixture.html'),'utf8');
  const browser=await webkit.launch({headless:true});
  const context=await browser.newContext({serviceWorkers:'block'});
  const pages=new Map([[0,await context.newPage()]]);
  let serial=0;
  await context.route('**/*',route=>{
    const u=new URL(route.request().url());
    if(u.origin==='https://gemini.google.com'&&u.pathname.startsWith('/app'))
      return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body:fixture});
    return route.abort();
  });
  const {port1,port2}=new MessageChannel();
  const signal=new SharedArrayBuffer(4),state=new Int32Array(signal);
  const worker=new Worker(new URL(import.meta.url),{workerData:{port:port2,signal},transferList:[port2]});
  const dispatch=async({type,id,body})=>{
    if(type==='tabs')return [...pages.keys()];
    if(type==='new'){
      const p=await context.newPage();
      pages.set(++serial,p);
      await p.goto(body);
      return serial;
    }
    const p=pages.get(id);
    if(type==='index')return [...pages.keys()].indexOf(id)+1;
    if(type==='url')return p.url();
    if(type==='script'){
      assert.equal(new URL(p.url()).origin,'https://gemini.google.com');
      return p.evaluate(body);
    }
    if(type==='close'){
      assert.ok(id>0 && !p.url().endsWith('#codex-gemini'));
      await p.close();pages.delete(id);
      return true;
    }
    throw Error(type);
  };
  port1.on('message',async msg=>{
    try{port1.postMessage({data:await dispatch(msg)});}
    catch(e){port1.postMessage({error:String(e.message).slice(0,120)});}
    Atomics.store(state,0,1);Atomics.notify(state,0);
  });
  const py=process.env.TEST_PYTHON||(process.platform==='win32'?'python':'python3');
  const child=spawn(py,['-I','-B','-X','utf8',join(root,'tests/safari_fixture.py')],{stdio:['pipe','pipe','inherit']});
  const ended=once(child,'exit');
  const timer=setTimeout(()=>child.kill(),155000);
  try{
    for await(const line of createInterface({input:child.stdout})){
      const command=JSON.parse(line);
      const response=once(worker,'message');
      worker.postMessage(command);
      const [reply]=await response;
      if(reply.error)console.error('Apple Events simulator',command.action,reply.error);
      child.stdin.write(JSON.stringify(reply)+'\n');
    }
    assert.equal((await ended)[0],0);
    assert.equal(pages.get(0).url(),'about:blank');
    const anchors=[...pages.values()].filter(p=>p.url().endsWith('#codex-gemini'));
    assert.equal(anchors.length,1);
    assert.equal(await anchors[0].locator('user-query').count(),0);
    console.log('PASS WebKit + Safari adapter: start, account, model picker, one send, follow-up, upload, image, research');
  } finally {
    clearTimeout(timer);port1.close();
    if(child.exitCode===null)child.kill();
    await worker.terminate();
    await browser.close();
  }
}
