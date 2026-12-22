"""Local functional tests. No Gemini traffic, token or files required."""
import concurrent.futures
import contextlib
import io
import sqlite3
import json
import threading
import unittest
from unittest.mock import patch
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
# No credentials or identifiers from an installed profile are needed.
os.environ['GEMINI_WEB_HOME']=str(Path(__file__).resolve().parent/'unused-test-home')
os.environ.pop('CODEX_FEISHU_INSTANCE_NAME',None)
import server as s
s.ALLOWED=frozenset('example-%02d'%i for i in range(20))
s.ACCOUNT=s.hashlib.sha256(b'test@example.invalid').hexdigest()
s.CFG={'account':s.ACCOUNT,'transport':'browser-control'}
import deliver as ship

class FakeBrowser:
    def __init__(self):
        self.sent=[]
        self.answers={}
        self.complete=[]
    def run(self,row,save_tab):
        self.sent.append(row['id'])
        save_tab(str(row['seq']))
        self.chat_id=self.resume['gid'] if getattr(self,'resume',None) else f"chat{row['seq']:08d}"
        self.turn_id=f"turn{row['seq']:08d}"
        return '结果 '+row['prompt']
    def finish(self,tab,tag):
        self.complete.append(tab)
    def collect(self,tab,tag,timeout,kind,save_tab):
        return self.receive(tab,tag,timeout,kind)

class MemoryFile:
    def __init__(self, jid,kind='md'):
        self.value=None
        self.name=jid
        self.kind=kind
    def __str__(self):
        return self.name+'.'+self.kind
    def open(self,*args,**kwargs):
        buf=io.BytesIO() if args and 'b' in args[0] else io.StringIO()
        buf.fileno=lambda: 1
        buf.close=lambda: setattr(self,'value',buf.getvalue())
        return buf
    def is_file(self): return self.value is not None
    def read_bytes(self): return self.value

class RouteTest(unittest.TestCase):
    def setUp(self):
        self.rows=[dict(chatId='oc_room',sessionId='abc',messageId='om_1',startedAt=101)]
        self.msg=dict(role='user',content='我要写实版的 SVG',at=102)
        def read(path,*a,**kw):
            if path.name=='active-runs.json': return json.dumps(dict(runs=self.rows))
            return json.dumps({'chats':{'oc_room':{'sessions':[dict(id='abc',codexThreadId='native',messages=[self.msg])]}}})
        ctx=contextlib.ExitStack()
        self.addCleanup(ctx.close)
        ctx.enter_context(patch.object(Path,'read_text',read))
        ctx.enter_context(patch.dict(os.environ,{'CODEX_THREAD_ID':'','CODEX_FEISHU_STATE_DIR':''}))

    def test_owner_words_only_before_queue_or_worker(self):
        with patch.object(s,'OWNER',next(iter(s.ALLOWED))),patch.object(s,'database') as database,patch.object(s,'start_worker') as start:
            r=s.active_route()
            s.verify_user_words(r,'我要写实版的 SVG')
            for edit in ['我要写实版的 SVG。','我要写实版的 SVG，加入晨雾','请重画','我要写实版的SVG','Make it realistic']:
                with self.assertRaisesRegex(s.Failure,'prompt_not_verbatim'):
                    s.call('gemini_submit',dict(prompt=edit,request_id='verbatim-example',mode='research'))
            self.msg['content']='用 Gemini 高档，做一个纯 SVG，然后发我'
            s.verify_user_words(r,'做一个纯 SVG')
            database.assert_not_called()
            start.assert_not_called()

    def test_cannot_read_older_text_or_other_session(self):
        with patch.object(s,'OWNER',next(iter(s.ALLOWED))):
            r=s.active_route()
            text=self.msg['content']
            for bad in [dict(role='assistant'),dict(role='user',at=100),dict(role='user',at=103,content='')]:
                self.msg.update(bad)
                with self.assertRaisesRegex(s.Failure,'source_message_unavailable'):s.verify_user_words(r,text)
            self.msg.update(at=103,content=text)
            self.rows[0]['messageId']='om_different'
            with self.assertRaisesRegex(s.Failure,'session_changed'):s.verify_user_words(r,text)

    def test_truncated_history_checks_only_the_current_message(self):
        self.msg['content']='长文🧭'*1000
        body=self.msg['content']+'最后一行'
        with patch.object(s,'OWNER',next(iter(s.ALLOWED))),patch.object(s.subprocess,'run') as run:
            route=s.active_route()
            source=dict(content=body,msg_type='text',message_id='om_1',chat_id='oc_room')
            run.return_value.returncode=0
            def reply(): return json.dumps(dict(ok=True,identity='bot',data=dict(messages=[source]))).encode()
            run.return_value.stdout=reply()
            s.verify_user_words(route,body)
            args=run.call_args.args[0]
            self.assertIn('+messages-mget',args)
            self.assertEqual(args[args.index('--message-ids')+1],'om_1')
            self.assertNotIn(body,args)
            with self.assertRaisesRegex(s.Failure,'prompt_not_verbatim'):s.verify_user_words(route,body+'补写')
            source['message_id']='om_other'
            run.return_value.stdout=reply()
            with self.assertRaisesRegex(s.Failure,'source_message_unavailable'):s.verify_user_words(route,body)

    def test_twenty_bots_and_windows(self):
        keys=set()
        for bot in s.ALLOWED:
            with patch.object(s,'OWNER',bot),patch.object(s,'SCOPE',s.hashlib.sha256(bot.encode()).hexdigest()):
                for room in ('oc_room','oc_room2'):
                    for session in ('abc','def'):
                        self.rows=[dict(chatId=room,sessionId=session,messageId='om_1')]
                        key=s.scope()
                        self.rows[0]['messageId']='om_2'
                        self.assertEqual(key,s.scope())
                        keys.add(key)
        self.assertEqual(len(keys),80)

    def test_no_guessing_between_windows(self):
        with patch.object(s,'OWNER',next(iter(s.ALLOWED))):
            first=s.scope()
            self.rows.append(dict(chatId='oc_room',sessionId='def',messageId='om_2'))
            with self.assertRaisesRegex(s.Failure,'ambiguous_session'): s.scope()
            os.environ['CODEX_THREAD_ID']='native'
            self.assertEqual(first,s.scope())
            self.rows.pop(0)
            with self.assertRaisesRegex(s.Failure,'ambiguous_session'): s.scope()
            self.rows.clear()
            self.assertIsNone(s.active_route())

class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.files={}
        # memdb gives each connection a private cache and normal SQLite busy timeouts.
        self.uri='file:/'+s.secrets.token_hex(10)+'?vfs=memdb'
        self.orig=sqlite3.connect
        self.guard=threading.Lock()
        self.fake=FakeBrowser()
        self.ctx=contextlib.ExitStack()
        self.addCleanup(self.ctx.close)
        def connect(*args,**kwargs):
            return self.orig(self.uri,uri=True,isolation_level=None)
        for target,value in [('server.OWNER',next(iter(s.ALLOWED))),('server.active_route',lambda:{'owner':'ctx:'+s.SCOPE}),('server.verify_user_words',lambda route,prompt:None),('server.sqlite3.connect',connect),('server.os.fsync',lambda fd:None),
            ('server.output',lambda jid,kind='md':self.files.setdefault(jid,MemoryFile(jid,kind))),
            ('server.start_worker',lambda:None),('server.worker_lock',self.simlock),
            ('server.Browser',lambda:self.fake),('server.DATA',unittest.mock.MagicMock())]:
            self.ctx.enter_context(patch(target,value))
        self.db=s.database()
        self.addCleanup(self.db.close)

    @contextlib.contextmanager
    def simlock(self):
        locked=self.guard.acquire(False)
        try: yield locked
        finally:
            if locked: self.guard.release()

    def request(self,n):
        return dict(request_id='local-test-%02d'%n,mode='analysis',prompt='示例 '+str(n))

    def test_twenty_producers_single_delivery(self):
        def submit(n):
            return s.call('gemini_submit',self.request(n))['job_id']
        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
            ids=list(pool.map(submit,range(20)))
            order=[row[0] for row in self.db.execute('select id from queue order by seq')]
            list(pool.map(lambda _:s.drain(),range(20)))
        self.assertEqual(len(set(ids)),20)
        # Independent browser loads may finish in any order. Prove exactly-once
        # delivery here and verify per-conversation FIFO separately.
        self.assertCountEqual(self.fake.sent,order)
        self.assertEqual(len(self.fake.complete),20)
        for n,jid in enumerate(ids):
            out=s.call('gemini_result',dict(job_id=jid))
            self.assertEqual(out['text'],'结果 示例 '+str(n))
        self.assertEqual(len(self.files),20)
        self.assertFalse(self.db.execute('SELECT count(*) FROM queue WHERE prompt IS NOT NULL').fetchone()[0])

    @patch('capacity.capacity',return_value={'max_parallel':5})
    def test_five_in_flight_across_twenty_owners_and_late_arrival(self,capacity):
        lock=threading.Lock()
        release=threading.Event()
        five=threading.Event()
        active=set()
        seen=[]
        peaks=[]
        class Hold(FakeBrowser):
            def run(inner,row,save_tab):
                with lock:
                    active.add(row['id'])
                    seen.append(row['id'])
                    peaks.append(len(active))
                    if len(active)==5: five.set()
                if not release.wait(5): raise RuntimeError('timeout')
                with lock: active.remove(row['id'])
                return super(Hold,inner).run(row,save_tab)
        def put(n):
            return s.enqueue(self.db,'并发任务 '+str(n),'direct','request-repeat',owner='bot-'+str(n))
        with patch.object(s,'Browser',Hold),concurrent.futures.ThreadPoolExecutor(4) as pool:
            ids=[put(0)]
            main=pool.submit(s.drain)
            try:
                # New work must enter while the first tab is still generating.
                for _ in range(100):
                    if seen: break
                    threading.Event().wait(.01)
                self.assertEqual(len(seen),1)
                ids.extend(put(n) for n in range(1,20))
                self.assertTrue(five.wait(3))
                list(pool.map(lambda _:s.drain(),range(4)))
                self.assertCountEqual(seen,ids[:5])
                self.assertEqual(dict(self.db.execute("select state,count(*) from queue group by state")),
                                 {'running':5,'queued':15})
                self.assertEqual(s.report(self.db,ids[5],owner='bot-5')['state'],'queued')
            finally:
                release.set()
            main.result(timeout=6)
        self.assertEqual(max(peaks),5)
        self.assertCountEqual(seen,ids)
        for n,jid in enumerate(ids):
            out=s.report(self.db,jid,owner='bot-'+str(n))
            self.assertEqual(out['text'],'结果 并发任务 '+str(n))
            self.assertEqual(len(s.history(self.db,'bot-'+str(n))['conversations']),1)

    def test_same_thread_fifo_without_blocking_others(self):
        gid='same-thread-01'
        s.remember(self.db,s.scope(),gid,'previous01')
        order=[]
        lock=threading.Lock()
        working=threading.Event()
        other=threading.Event()
        let_go=threading.Event()
        class Ordered(FakeBrowser):
            def run(inner,row,save_tab):
                if inner.resume:
                    with lock: order.append((row['seq'],inner.resume['turn']))
                    if row['seq']==1:
                        working.set()
                        if not let_go.wait(4): raise RuntimeError('timeout')
                else: other.set()
                return super(Ordered,inner).run(row,save_tab)
        ids=[s.call('gemini_submit',{**self.request(i),'conversation':gid})['job_id'] for i in range(8)]
        free=s.call('gemini_submit',self.request(9))['job_id']
        with patch.object(s,'Browser',Ordered),concurrent.futures.ThreadPoolExecutor(1) as pool:
            main=pool.submit(s.drain)
            try:
                self.assertTrue(working.wait(2))
                self.assertTrue(other.wait(2))
                self.assertEqual(order,[(1,'previous01')])
                self.assertEqual(s.call('gemini_cancel',dict(job_id=ids[-1]))['state'],'cancelled')
                with self.assertRaisesRegex(s.Failure,'previous_job_in_progress'):
                    s.call('gemini_submit',{**self.request(10),'conversation':'continue'})
            finally: let_go.set()
            main.result(timeout=5)
        self.assertEqual(order,[(1,'previous01')]+[(j,'turn%08d'%(j-1)) for j in range(2,8)])
        self.assertEqual(s.report(self.db,free)['state'],'done')
        self.assertEqual(s.get_thread(self.db,s.scope(),gid)['job'],ids[-2])

    @patch('capacity.capacity',return_value={'max_parallel':7})
    def test_failure_does_not_block_siblings_and_preserves_source_link(self,capacity):
        class Variable(FakeBrowser):
            def run(inner,row,save_tab):
                answer=super(Variable,inner).run(row,save_tab)
                if row['seq']==1: raise s.Failure('quota')
                if row['seq']==2:
                    inner.kind='svg'
                    return '<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'
                return answer
        ids=[s.call('gemini_submit',self.request(n))['job_id'] for n in range(7)]
        with patch.object(s,'Browser',Variable): s.drain()
        self.assertEqual(s.report(self.db,ids[0])['error'],'quota')
        out=s.report(self.db,ids[1])
        self.assertEqual(out['error'],'non_static_or_invalid_svg')
        self.assertEqual(out['metrics']['validation'],'element script')
        self.assertEqual(out['url'],s.SITE+'/app/chat00000002')
        self.assertNotIn(ids[1],self.files)
        self.assertTrue(all(s.report(self.db,j)['state']=='done' for j in ids[2:]))

    @patch('capacity.capacity',return_value={'max_parallel':5})
    def test_parallel_web_flow_distinct_tabs_and_serial_picker(self,capacity):
        barrier=threading.Barrier(5,timeout=5)
        mutex=threading.Lock()
        active_picker=set()
        events=[]
        class Web(BrowserImpl):
            def __init__(self):
                with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
                    super().__init__()
            def fresh_tab(self):
                return str(threading.get_ident())
            def prewarm(self,tab): pass
            def finish(self,tab,tag): pass
            def page(self,tab,op,**kw):
                if op=='loaded':
                    barrier.wait()
                    return {'ready':True}
                if op=='prepare':
                    with mutex:
                        if active_picker: raise AssertionError('concurrent model change')
                        active_picker.add(tab)
                        self.title=kw['text']
                        self.tag=kw['tag']
                        self.model=kw['model']
                        events.append((tab,self.tag,self.title,self.model))
                    threading.Event().wait(.005)
                    return {'prepared':True}
                if kw['tag']!=self.tag: raise AssertionError('mismatched tag')
                if op=='send':
                    if kw['text']!=self.title or kw['model']!=self.model: raise AssertionError('mismatch')
                    return dict(sent=True,model=self.model,thinking='high')
                meta=dict(thread='chat-'+self.tag,turn='reply-'+self.tag)
                if op=='accepted':
                    with mutex: active_picker.remove(tab)
                    return dict(accepted=True,**meta)
                if op=='poll':
                    barrier.wait()
                    return dict(answer=self.title,complete=True,kind='txt',**meta)
                raise AssertionError(op)
        ids=[s.call('gemini_submit',{**self.request(n),'model':('neon','carbon')[n%2]})['job_id'] for n in range(5)]
        with patch.object(s,'Browser',Web): s.drain()
        self.assertEqual(len(set(e[0] for e in events)),5)
        self.assertEqual(len(set(e[1] for e in events)),5)
        for n,jid in enumerate(ids):
            out=s.report(self.db,jid)
            self.assertEqual(out.get('state'),'done',out.get('error'))
            self.assertEqual(out['text'],self.request(n)['prompt'])
            self.assertEqual(out['metrics']['model'],('neon','carbon')[n%2])
        intervals=[s.report(self.db,jid)['metrics'] for jid in ids]
        self.assertLessEqual(max(t['accepted_at'] for t in intervals),min(t['reply_done_at'] for t in intervals))

    def test_retry_old_request_scope_and_cancellation(self):
        first=s.call('gemini_submit',self.request(1))['job_id']
        self.assertEqual(first,s.call('gemini_submit',self.request(1))['job_id'])
        with self.assertRaisesRegex(s.Failure,'request_id_conflict'):
            s.call('gemini_submit',{**self.request(1),'prompt':'other'})
        with patch.object(s,'SCOPE','another-bot'):
            with self.assertRaisesRegex(s.Failure,'unknown_job'): s.call('gemini_cancel',dict(job_id=first))
            with self.assertRaisesRegex(s.Failure,'unknown_job'): s.call('gemini_result',dict(job_id=first))
            self.assertNotEqual(s.call('gemini_submit',self.request(1))['job_id'],first)
        self.assertEqual(s.call('gemini_cancel',dict(job_id=first))['state'],'cancelled')
        s.drain()
        self.assertNotIn(first,self.fake.sent)

    def test_recover_waiting_without_replay(self):
        jid=s.call('gemini_submit',self.request(5))['job_id']
        self.db.execute("""update queue set state='running',tab='1001',prompt=NULL,info=? where id=?""",
                        (json.dumps(dict(phase='waiting',model='neon',thinking='high')),jid))
        self.fake.chat_id='geminichat01'
        self.fake.turn_id='firstturn01'
        with patch.object(self.fake,'receive',create=True,return_value='已完成') as receive: s.drain()
        self.assertEqual(receive.call_count,1)
        self.assertEqual(receive.call_args.args[:2],('1001','G'+jid[:14]))
        self.assertEqual(self.fake.sent,[])
        self.assertTrue(s.report(self.db,jid)['metrics']['recovered'])
        self.assertEqual(s.report(self.db,jid)['conversation_id'],'geminichat01')
        self.assertEqual(s.report(self.db,jid)['text'],'已完成')

    def test_stop_on_unknown_state(self):
        jid=s.call('gemini_submit',self.request(3))['job_id']
        self.db.execute("update queue set state='running'")
        s.drain()
        self.assertEqual(s.report(self.db,jid)['error'],'interrupted_check_tab')
        self.assertFalse(self.fake.sent)
        with patch.object(self.fake,'run',side_effect=s.Failure('account')):
            j=s.call('gemini_submit',self.request(4))['job_id']
            s.drain()
            self.assertEqual(s.report(self.db,j)['error'],'account')
            self.assertFalse(self.files)

    def test_no_raw_credential_requests_or_paths(self):
        with patch.object(s,'OWNER','disabled-client'):
            with self.assertRaisesRegex(s.Failure,'bot_not_enabled'):s.call('gemini_submit',self.request(0))
        for prompt in ('  ','authorization: Basic test','Bearer '+'A'*32,'password=testing'):
            with self.assertRaises(s.Failure): s.call('gemini_submit',{**self.request(1),'prompt':prompt})
        with self.assertRaises(s.Failure):s.call('gemini_submit',{**self.request(1),'url':'https://example.org'})
        with self.assertRaises(s.Failure):s.call('gemini_result',{'job_id':'../../sensitive'})

    def test_long_output(self):
        prompt='一二三\\中文 🧭\nabc'*3000
        j=s.call('gemini_submit',{**self.request(6),'prompt':prompt})['job_id']
        s.drain()
        self.assertNotIn('text',s.report(self.db,j,limit=0))
        off=0; full=''
        while True:
            out=s.report(self.db,j,offset=off,limit=2048)
            full+=out['text']
            if 'next_offset' not in out: break
            off=out['next_offset']
        self.assertEqual(full,'结果 '+prompt)

    def test_direct_options_and_format_idempotency(self):
        args={**self.request(1),'mode':'direct','model':'neo','thinking':'highest','output':'svg'}
        j=s.call('gemini_submit',args)['job_id']
        self.assertEqual(j,s.call('gemini_submit',{**args,'model':'neon','thinking':'highest'})['job_id'])
        with self.assertRaisesRegex(s.Failure,'request_id_conflict'):
            s.call('gemini_submit',{**args,'thinking':'medium'})
        with self.assertRaisesRegex(s.Failure,'invalid_model'):
            s.call('gemini_submit',{**args,'model':'\n'})
        with self.assertRaisesRegex(s.Failure,'invalid_thinking'):
            s.call('gemini_submit',{**args,'thinking':None})
        self.fake.kind='svg'
        with patch.object(self.fake,'run',return_value='<svg xmlns="http://www.w3.org/2000/svg"><rect width="1"/></svg>'):
            s.drain()
        report=s.report(self.db,j)
        self.assertTrue(report['path'].endswith('.svg'))
        self.assertEqual(report['metrics']['kind'],'svg')

    def test_original_bytes_preserved_and_edits_detected(self):
        xml='  <svg xmlns="http://www.w3.org/2000/svg">\r\n  <rect width="4"/>\r\n</svg>  '
        j=s.call('gemini_submit',dict(prompt='照原话',request_id='unmodified-2026',output='svg'))['job_id']
        self.fake.kind='svg'
        with patch.object(self.fake,'run',return_value=xml): s.drain()
        self.assertEqual(self.files[j].value,xml.encode('utf8'))
        self.assertEqual(s.report(self.db,j)['text'],xml)
        self.assertEqual(self.db.execute('SELECT mode FROM queue WHERE id=?',(j,)).fetchone()[0],'direct')
        self.files[j].value+=b' '
        with self.assertRaisesRegex(s.Failure,'result_changed'):s.report(self.db,j)

    def test_static_soft_shadow_roundtrip(self):
        xml=('<svg xmlns="http://www.w3.org/2000/svg"><defs>'
             '<filter id="softShadow" x="-15%" y="-15%" width="130%" height="130%">'
             '<feGaussianBlur in="SourceAlpha" stdDeviation="6"/><feOffset dx="0" dy="6"/>'
             '<feComponentTransfer><feFuncA type="linear" slope="0.22"/></feComponentTransfer>'
             '<feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge>'
             '</filter></defs><g filter="url(#softShadow)"><circle r="5"/></g></svg>')
        for idx,kind in enumerate(('svg','auto')):
            j=s.call('gemini_submit',{**self.request(idx),'mode':'direct','output':kind})['job_id']
            self.fake.kind='svg'
            with patch.object(self.fake,'run',return_value=xml): s.drain()
            out=s.report(self.db,j)
            self.assertEqual(out['state'],'done')
            self.assertEqual(out['text'],xml)
            self.assertEqual(self.files[j].value,xml.encode('utf8'))
            self.assertEqual(out['metrics']['sha256'],s.hashlib.sha256(xml.encode('utf8')).hexdigest())

    def test_shadow_only_local_and_bounded(self):
        template='<svg xmlns="http://www.w3.org/2000/svg"><filter id="x">{}</filter><g filter="url(#x)"/></svg>'
        s.check_svg(template.format('<feGaussianBlur in="SourceAlpha" stdDeviation="3 5" result="blur"/>'
                                    '<feOffset in="blur" dy="-3"/>'))
        for bad in ('<feImage href="https://example.org/i"/>','<feFlood/>','<feMergeNode/>',
                    '<feOffset onload="alert(1)"/>','<feOffset style="fill:red"/>','<feOffset href="#x"/>',
                    '<feOffset><animate/></feOffset>','<feComponentTransfer><feFuncA type="table"/></feComponentTransfer>',
                    '<feMerge><feMergeNode in="missing"/></feMerge>','<feOffset dx="100000"/>',
                    '<feGaussianBlur stdDeviation="NaN"/>','<feGaussianBlur stdDeviation="-1"/>',
                    '<feGaussianBlur stdDeviation="3 7000"/>','<feOffset/>'*9):
            with self.subTest(bad=bad),self.assertRaises(ValueError):s.check_svg(template.format(bad))
        for bad in ('<feGaussianBlur stdDeviation="4"/>','<g filter="url(#missing)"/>',
                    '<g id="other" filter="url(#other)"/>','<g filter="url(https://example.org/f#x)"/>',
                    '<filter id="x" width="500000%"><feOffset/></filter>',
                    '<filter id="x"><feOffset/></filter><feOffset dx="3"/>'):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                s.check_svg('<svg xmlns="http://www.w3.org/2000/svg">'+bad+'</svg>')

    def test_unsafe_svg_not_written(self):
        for idx,xml in enumerate(['<image href="https://x.com"/>','<script/>','<animate/>','<use href="#nope"/>','<g onload="f()"/>','<path fill="url(file:///xx)" />']):
            j=s.call('gemini_submit',{**self.request(idx),'mode':'direct','output':'svg'})['job_id']
            self.fake.kind='svg'
            with patch.object(self.fake,'run',return_value='<svg xmlns="http://www.w3.org/2000/svg">'+xml+'</svg>'):
                s.drain()
            self.assertEqual(s.report(self.db,j)['error'],'non_static_or_invalid_svg')
            self.assertNotIn(j,self.files)

    def test_resume_named_switch_and_idempotency(self):
        def ask(i,conv='new',label=''):
            a={**self.request(i),'conversation':conv,'label':label}
            job=s.call('gemini_submit',a)['job_id']
            s.drain()
            return s.call('gemini_result',{'job_id':job})
        with self.assertRaisesRegex(s.Failure,'no_previous_conversation'): ask(1,'continue')
        first=ask(1,label='骑车')
        second=ask(2,label='始皇')
        again=ask(3,'continue')
        self.assertNotEqual(first['conversation_id'],second['conversation_id'])
        self.assertEqual(again['url'],second['url'])
        self.assertEqual(again['label'],'始皇')
        alternate=ask(4,first['conversation_id'])
        self.assertEqual(alternate['url'],first['url'])
        saved=s.call('gemini_history',{})['conversations']
        self.assertEqual([v['label'] for v in saved],['骑车','始皇'])
        self.assertEqual(saved[0]['last_job_id'],alternate['job_id'])
        retry=ask(3,'continue')
        self.assertEqual(retry['job_id'],again['job_id'])
        self.assertEqual(len(self.fake.sent),4)
        self.assertEqual(ask(5,'continue')['url'],first['url'])

    def test_wrong_session_and_foreign_id(self):
        j=s.call('gemini_submit',self.request(6))['job_id']
        s.drain()
        conv=s.report(self.db,j)['conversation_id']
        with patch.object(s,'active_route',return_value={'owner':'other-context'}):
            self.assertEqual(s.call('gemini_history',{})['conversations'],[])
            with self.assertRaisesRegex(s.Failure,'unknown_job'):s.report(self.db,j)
            with self.assertRaisesRegex(s.Failure,'unknown_conversation'):
                s.call('gemini_submit',{**self.request(7),'conversation':conv})
            with self.assertRaisesRegex(s.Failure,'conversation_in_use'):
                s.remember(self.db,s.scope(),conv,'anotherturn')
            self.assertNotEqual(s.call('gemini_submit',self.request(6))['job_id'],j)
        with self.assertRaisesRegex(s.Failure,'invalid_conversation'):
            s.call('gemini_submit',{**self.request(7),'conversation':'https://gemini.google.com/app/'+conv})
        with patch.object(s,'active_route',return_value=None):
            with self.assertRaisesRegex(s.Failure,'no_active_session'):
                s.call('gemini_submit',{**self.request(8),'conversation':'continue'})

    def test_unbound_keeps_tab_and_requires_explicit_chat(self):
        j=s.call('gemini_submit',self.request(1))['job_id']
        s.drain()
        old=s.report(self.db,j)['conversation_id']
        j2=s.call('gemini_submit',self.request(2))['job_id']
        self.fake.chat_id=''
        with patch.object(self.fake,'run',return_value='usable content'): s.drain()
        self.assertTrue(s.report(self.db,j2)['unbound'])
        self.assertEqual(len(self.fake.complete),1)
        with self.assertRaisesRegex(s.Failure,'latest_conversation_unbound'):
            s.call('gemini_submit',{**self.request(3),'conversation':'continue'})
        self.assertEqual(s.get_thread(self.db,s.scope(),old)['gid'],old)

    def test_follow_cli_does_not_replay(self):
        fake=unittest.mock.MagicMock()
        fake.buffer.read.return_value=b'{}'
        with patch.object(s.sys,'argv',['server.py','--call','gemini_submit','--follow']),patch.object(s.sys,'stdin',fake),contextlib.redirect_stdout(io.StringIO()):
            with patch.object(s,'call',side_effect=[{'state':'running','job_id':'abc'},{'state':'done','text':'new'}]) as tool:
                self.assertEqual(s.main(),0)
                self.assertEqual([p.args[0] for p in tool.call_args_list],['gemini_submit','gemini_result'])
                self.assertEqual(tool.call_args_list[1].args[1]['job_id'],'abc')

    def test_stale_turn_no_answer_reuse(self):
        j=s.call('gemini_submit',self.request(1))['job_id']
        s.drain()
        j2=s.call('gemini_submit',{**self.request(2),'conversation':'continue'})['job_id']
        with patch.object(self.fake,'run',return_value='same old result'):s.drain()
        self.assertEqual(s.report(self.db,j2)['error'],'reply_mismatch')
        self.assertNotIn(j2,self.files)
        self.assertEqual(s.history(self.db,s.scope())['conversations'][0]['last_job_id'],j)

    def test_stdio(self):
        tools=s.rpc({'method':'tools/list','id':7})['result']['tools']
        self.assertEqual(len(tools),8)
        for t in tools:
            if t['name'] in ('gemini_submit','gemini_result'):self.assertIn(s.RELAY,t['description'])
        self.assertEqual(s.rpc({'method':'initialize','id':4})['result']['instructions'],s.RELAY)
        self.assertIsNone(s.rpc({'method':'notifications/initialized'}))
        self.assertEqual(s.rpc({'method':'initialize','params':{'protocolVersion':'2025-06-18'},'id':1})['result']['protocolVersion'],'2025-06-18')

class FileDeliveryTest(unittest.TestCase):
    def setUp(self):
        self.r={'message':'om_current','owner':'ctx','chat':'oc_test','workspace':str(Path.cwd())}
        self.jid='3'*40
        self.env=patch.dict(os.environ,{'LARK_CLI_BIN':'fake-cli','CODEX_FEISHU_LARK_PROFILE_HOME':'test'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_offline_and_names(self):
        with patch.object(ship,'render',return_value=b'png'),patch.object(ship.subprocess,'run') as run:
            files=ship.contents('本地测试',b'xml',True)
            self.assertEqual([f[1] for f in files],['本地测试.svg','本地测试-预览.png'])
            for invalid in ['../write','test.svg','file:foo','a/b','http://host','NUL','COM1','PREVIEW ','--key']:
                with self.assertRaisesRegex(s.Failure,'invalid_title'):ship.contents(invalid,b'xml',False)
            run.assert_not_called()
        with self.assertRaisesRegex(s.Failure,'not_static_svg'):ship.render(b'<svg><script>alert()</script></svg>')

    def test_file_conflict(self):
        # Verify against the existing test source. No real writes.
        src=Path(__file__).resolve()
        ship.verify(src,src.read_bytes())
        with self.assertRaisesRegex(s.Failure,'file_conflict_or_changed'):
            ship.stage(src.parent,[('file',src.name,b'not equal')],False)

    def test_reject_tampering_or_cross_session(self):
        with patch.object(ship,'context',return_value=self.r),patch.object(ship,'lark') as post:
            with self.assertRaisesRegex(s.Failure,'wrong_trigger'):
                ship.deliver(self.jid,'test',send_for='om_other')
            meta={'state':'done','metrics':{'kind':'svg','sha256':'0'*64}}
            with patch.object(s,'database'),patch.object(s,'report',return_value=meta),patch.object(s,'output',return_value=Path(__file__).resolve()):
                with self.assertRaisesRegex(s.Failure,'source_changed'):
                    ship.deliver(self.jid,'test',send_for='om_current')
            post.assert_not_called()
        with patch.object(ship,'context',return_value={**self.r,'chat':'oc_other'}),patch.object(ship,'verify'),patch.object(ship.subprocess,'run') as run:
            with self.assertRaisesRegex(s.Failure,'session_changed'):
                ship.lark(self.r,'file','测试.svg',b'xml',self.jid,False)
            run.assert_not_called()

    def test_delivery_only_current_p2p(self):
        with patch.object(s,'active_route',return_value={**self.r,'state_dir':Path.cwd(),'session':'local','workspace':str(Path.home()/'Documents/Codex/workspaces'/('feishu-bridge-'+s.OWNER))}):
            with patch.object(Path,'read_text',return_value=json.dumps({'chats':{'oc_test':{'currentSessionId':'local','chatType':'group'}}})):
                with self.assertRaisesRegex(s.Failure,'active_private_session_required'):ship.context()

    def test_follow_rechecks_trigger_before_delivery(self):
        with patch.object(ship,'context',side_effect=[self.r,{**self.r,'message':'om_other'}]), \
             patch.object(s,'database'),patch.object(s,'report',return_value={'state':'running'}),patch.object(ship,'lark') as post:
            with self.assertRaisesRegex(s.Failure,'session_changed'):
                ship.deliver(self.jid,'test',send_for='om_current',follow=True)
            post.assert_not_called()

    def test_dry_run_and_receipt(self):
        with patch.object(ship,'context',return_value=self.r),patch.object(ship,'verify'),patch.object(ship.subprocess,'run') as run:
            run.return_value.returncode=0
            def simulated(cmd,**kw):
                key=cmd[cmd.index('--idempotency-key')+1]
                self.assertEqual(cmd[cmd.index('--chat-id')+1],self.r['chat'])
                self.assertEqual(cmd[cmd.index('--as')+1],'bot')
                out={'identity':'bot','ok':True}
                if '--dry-run' in cmd:
                    out.update(dry_run=True,data={'api':[{'body':dict(msg_type='file',receive_id=self.r['chat'],uuid=key)}]})
                else:
                    out.update(data=dict(message_id='om_ok',chat_id=self.r['chat']))
                run.return_value.stdout=json.dumps(out).encode()
                return run.return_value
            run.side_effect=simulated
            params=(self.r,'file','A.svg',b'xml',self.jid)
            self.assertEqual(ship.lark(*params,True),'dry-run')
            self.assertIn('--dry-run',run.call_args.args[0])
            self.assertEqual(ship.lark(*params,False),'om_ok')
            self.assertNotIn('--dry-run',run.call_args.args[0])
            run.side_effect=None
            run.return_value.stdout=b'{"identity":"bot","ok":true,"data":{"message_id":"om_ok","chat_id":"oc_wrong"}}'
            with self.assertRaisesRegex(s.Failure,'delivery_uncertain'):ship.lark(*params,False)

BrowserImpl=s.Browser
class DeliveryTest(unittest.TestCase):
    def browser(self):
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        b.pool=s.TabPool()
        return b

    def test_warm_lease_and_recent_reuse(self):
        b=self.browser()
        c=self.browser()
        c.pool=b.pool
        with patch.object(b,'fresh_tab',return_value='91'),patch.object(c,'fresh_tab',return_value='91'):
            self.assertEqual(b.pool.acquire(b),'91')
            with self.assertRaisesRegex(s.Failure,'tab_in_use'): c.pool.acquire(c)
        b.chat_id='same-chat-01'
        b.turn_id='new-turn-01'
        b.start='/app'
        c.resume={'gid':b.chat_id,'turn':b.turn_id}
        with patch.object(b,'page',side_effect=[{'parked':True},{'reuse':True}]),patch.object(c,'fresh_tab') as fresh:
            b.finish('91','tag1')
            b.pool.release(b)
            self.assertEqual(c.pool.acquire(c),'91')
            self.assertEqual(c.reuse,'tag1')
            fresh.assert_not_called()

    def test_expiry_and_takeover(self):
        b=self.browser()
        b.chat_id='parked-chat'
        b.turn_id='parked-turn'
        clock=[0]
        with patch.object(s.time,'monotonic',side_effect=lambda:clock[0]),patch.object(b,'page',side_effect=[
                {'parked':True},{'close':True},{'standby':True}]),patch.object(b,'remove_hidden') as remove:
            b.finish('22','tag')
            b.pool.standby=(b,'23')
            b.pool.release(b)
            clock[0]=299
            self.assertTrue(b.pool.idle())
            remove.assert_not_called()
            clock[0]=301
            self.assertTrue(b.pool.idle())
            remove.assert_called_once_with('22')
            clock[0]=901
            self.assertFalse(b.pool.idle())
            self.assertEqual([x.args[0] for x in remove.call_args_list],['22','23'])
        with patch.object(b,'page',return_value={'parked':False}),patch.object(b,'remove_hidden') as remove:
            b.finish('24','tag')
            self.assertIsNone(b.pool.recent)
            remove.assert_not_called()
        with patch.object(b,'command',return_value=[dict(id=24,url=s.SITE+'/app',active=True)]) as cmd:
            self.assertFalse(b.remove_hidden('24'))
            self.assertEqual(cmd.call_count,1)

    def test_google_verification_stops_only_redirected_child(self):
        b=self.browser()
        b.routes={'22':'11','23':'11'}
        tabs=[{'id':22,'url':'https://www.google.com/sorry/index?continue=https://gemini.google.com/app'},
              {'id':23,'url':s.SITE+'/app'}]
        with patch.object(b,'command',return_value=tabs),patch.object(b,'submit_once') as send,patch.object(b,'request',return_value=[]):
            b.check_redirect('23')
            for issue in [{'error':'site'},s.Failure('bridge_tab')]:
                with patch.object(b,'page',side_effect=[issue]) as page:
                    with self.assertRaisesRegex(s.Failure,'verification'): b.until('22','loaded',5)
                    self.assertEqual(page.call_count,1)
            send.assert_not_called()

    def test_lost_warm_parent_adopts_own_tab_only_during_load(self):
        b=self.browser()
        b.routes['211']='111'
        waiting=[['212',{'url':s.SITE+'/app'}]]
        ready=waiting+[['211',{'url':s.SITE+'/app'}]]
        def command(session,cmd):
            if session=='111' and cmd['cmd']=='tabs': return []
            if session=='111': raise s.Failure('bridge_tab')
            self.assertEqual(session,'211')
            self.assertNotIn('tabId',cmd)
            return {'result':{'value':{'ready':True}}}
        with patch.object(b,'request',side_effect=[waiting,ready]),patch.object(b,'command',side_effect=command) as cmd:
            self.assertTrue(b.until('211','loaded',3)['ready'])
            self.assertEqual([x.args[0] for x in cmd.call_args_list if x.args[1]['cmd']=='cdp'],['111','111','211'])
            self.assertNotIn('211',b.routes)
        b.routes['211']='111'
        with patch.object(b,'request',return_value=[['211',{'url':'https://example.org/app'}]]):
            with self.assertRaisesRegex(s.Failure,'tab_changed'): b.adopt_tab('211')
        for op in ['prepare','send']:
            with patch.object(b,'page',side_effect=s.Failure('bridge_tab')) as page,patch.object(b,'adopt_tab') as adopt:
                with self.assertRaisesRegex(s.Failure,'bridge_tab'): b.until('211',op,3)
                page.assert_called_once()
                adopt.assert_not_called()

    def test_recover_only_the_known_reply(self):
        b=self.browser()
        b.chat_id='chat12345'
        b.turn_id='turn12345'
        with patch.object(b,'receive',side_effect=[s.Failure('bridge_tab'),'answer']), \
             patch.object(b,'anchor',return_value=('2','/app')),patch.object(b,'open_background',return_value='17') as opened, \
             patch.object(b,'until',return_value={'attached':True}) as attach,patch.object(b,'submit_once') as send:
            self.assertEqual(b.collect('16','tag',60,'txt',lambda *args:None),'answer')
            opened.assert_called_once_with('2',s.SITE+'/app/chat12345')
            self.assertEqual(attach.call_args.args[1],'reattach')
            self.assertEqual(attach.call_args.kwargs['expected'],'turn12345')
            send.assert_not_called()
        with self.assertRaisesRegex(s.Failure,'reply_mismatch'):
            b.note_turn(dict(thread='chat12345',turn='turn67890'))
        with patch.object(b,'receive',side_effect=s.Failure('bridge_tab')),patch.object(b,'open_background') as again:
            with self.assertRaisesRegex(s.Failure,'bridge_tab'): b.collect('17','tag',60,'txt',lambda *args:None)
            again.assert_not_called()

    def test_warm_fallback_only_if_definitely_unclicked(self):
        for failure,safe,retry in [('send_button',True,True),('send_button',False,False),
                                   ('unconfirmed_check_tab',True,False),('bridge_tab',True,False),
                                   ('quota',True,False),('verification',True,False)]:
            b=self.browser()
            b.warm='11'
            j=dict(id='3'*40,mode='direct',prompt='精确原文',options='{}')
            def page(tab,op,**kw):
                if op=='loaded': return {'ready':True}
                if op=='prepare': return {'prepared':True}
                if op=='abandon': return {'safe':safe}
                if op=='poll': return dict(complete=True,answer='result')
                raise AssertionError(op)
            with patch.object(b,'fresh_tab',side_effect=['11','12']) as fresh,patch.object(b,'page',side_effect=page), \
                 patch.object(b,'submit_once',side_effect=[s.Failure(failure),dict(model='neon',thinking='high',confirm_ms=1,focus_used=False)]) as submit, \
                 patch.object(b,'remove_hidden',return_value=True) as remove,patch.object(b,'prewarm'):
                if retry:
                    self.assertEqual(b.run(j,lambda *args:None),'result')
                    remove.assert_called_once_with('11')
                    self.assertTrue(b.force_fresh)
                else:
                    with self.assertRaisesRegex(s.Failure,failure): b.run(j,lambda *args:None)
                    remove.assert_not_called()
                self.assertEqual(submit.call_count,2 if retry else 1)
                self.assertEqual(fresh.call_count,2 if retry else 1)

    def test_incomplete_response_and_disconnection(self):
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        timer=[0]
        with patch.object(s.time,'monotonic',side_effect=lambda:timer[0]),patch.object(s.time,'sleep',side_effect=lambda n:timer.__setitem__(0,timer[0]+n)):
            sequence=[{'pending':'generating'},{'answer':'partial'},{'pending':'settling','delay':350},s.Failure('bridge_tab'),{'answer':'complete','complete':True,'kind':'md'}]
            with patch.object(b,'page',side_effect=sequence):
                self.assertEqual(b.receive('123','tag',50),'complete')
            with patch.object(b,'page',return_value={'pending':'generating'}):
                with self.assertRaisesRegex(s.Failure,'answer_timeout'): b.receive('123','tag',5)
            with patch.object(b,'page',side_effect=s.Failure('bridge_tab')) as fn:
                with self.assertRaises(s.Failure): b.until('123','send',10)
                self.assertEqual(fn.call_count,1)

    def test_wrong_target(self):
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        li=[['1',{'url':'https://evil.example/?q=https://gemini.google.com/app'}],['2',{'url':'https://gemini.google.com/app'}]]
        with patch.object(b,'request',return_value=li),patch.object(b,'page',return_value={'error':'account'}) as fn:
            with self.assertRaisesRegex(s.Failure,'account'): b.fresh_tab()
            fn.assert_called_once_with('2','probe')
        with patch.object(b,'request',return_value=li),patch.object(b,'page',return_value={'matched':True,'start':'/app','editor':True,'pinned':False}):
            self.assertEqual(b.anchor(),('2','/app'))
            self.assertIsNone(b.warm)

    def test_pinned_context(self):
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        li=[['2',{'url':'https://gemini.google.com/app#codex-gemini'}]]
        with patch.object(b,'request',return_value=li),patch.object(b,'page',return_value={'matched':True,'start':'/app','editor':True,'pinned':True}):
            self.assertEqual(b.anchor(),('2','/app'))
            with patch.object(b,'command',return_value={'id':456}) as cmd:
                self.assertEqual(b.fresh_tab(),'456')
                cmd.assert_called_once_with('2',{'cmd':'tabs','method':'create','url':'https://gemini.google.com/app','active':False})

    def test_warm_skip_open_and_ambiguous_browser(self):
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        li=[['1',{'url':'https://gemini.google.com/app#codex-gemini-ready'}]]
        with patch.object(b,'request',return_value=li),patch.object(b,'page',return_value={'matched':True,'start':'/app','editor':True,'standby':True}),patch.object(b,'command') as cmd:
            self.assertEqual(b.fresh_tab(),'1')
            cmd.assert_not_called()
        li=[['1',{'url':s.SITE+'/app'}],['2',{'url':s.SITE+'/app'}]]
        with patch.object(b,'request',return_value=li),patch.object(b,'page',return_value={'matched':True,'start':'/app','editor':True}),patch.object(b,'command',return_value=[{'id':1}]):
            with self.assertRaisesRegex(s.Failure,'choose_browser'): b.fresh_tab()

    def test_direct_does_not_wrap_and_no_send_on_unconfirmed_model(self):
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        j=dict(id='1234567890abcdef',mode='direct',prompt='请原样返回。',options='{"model":"neon","thinking":"high","output":"text"}')
        with patch.object(b,'fresh_tab',return_value='12'),patch.object(b,'page',return_value={'error':'model_unavailable'}) as fn:
            with self.assertRaisesRegex(s.Failure,'model_unavailable'):
                b.run(j,lambda *a:None)
            self.assertEqual(fn.call_count,1)
            self.assertEqual(fn.call_args.kwargs['text'],j['prompt'])

    def test_legacy_modes_never_append_any_instructions(self):
        prompt='  用原话\n  我要写实版的 SVG  '
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        for mode in ('direct','draft','analysis','research'):
            j=dict(id='1234567890abcdef',mode=mode,prompt=prompt,options='{}')
            with patch.object(b,'fresh_tab',return_value='12'),patch.object(b,'until',return_value={'prepared':True}) as prep, \
                 patch.object(b,'submit_once',side_effect=s.Failure('stop_before_click')) as submit:
                with self.assertRaisesRegex(s.Failure,'stop_before_click'): b.run(j,lambda *a:None)
                self.assertEqual(prep.call_args.kwargs['text'],prompt)
                self.assertEqual(submit.call_args.args[2],prompt)

    def test_confirmation_one_click_then_return_to_previous_tab(self):
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        timer=[0]
        with patch.object(s.time,'monotonic',side_effect=lambda:timer[0]),patch.object(s.time,'sleep',side_effect=lambda n:timer.__setitem__(0,timer[0]+n)), \
             patch.object(b,'until',return_value={'sent':True,'model':'neon','thinking':'high'}) as send, \
             patch.object(b,'page',side_effect=lambda *a,**k:{'accepted':timer[0]>1.8}), \
             patch.object(b,'active_in_window',side_effect=[7,9]),patch.object(b,'activate') as activate:
            info=b.submit_once('9','ref','test',{})
            self.assertGreaterEqual(info['confirm_ms'],550)
            self.assertTrue(info['focus_used'])
            self.assertEqual([c.args for c in activate.call_args_list],[('9','9'),('9',7)])
            self.assertEqual(send.call_count,1)

    def test_no_duplicate_if_no_echo_and_no_focus_steal(self):
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        timer=[0]
        with patch.object(s.time,'monotonic',side_effect=lambda:timer[0]),patch.object(s.time,'sleep',side_effect=lambda n:timer.__setitem__(0,timer[0]+n)), \
             patch.object(b,'until',return_value={'sent':True}) as send,patch.object(b,'page',return_value={'pending':'unconfirmed'}), \
             patch.object(b,'active_in_window',side_effect=[7,11]),patch.object(b,'activate') as activate:
            with self.assertRaisesRegex(s.Failure,'unconfirmed_check_tab'): b.submit_once('9','ref','test',{})
            activate.assert_called_once_with('9','9')
            self.assertEqual(send.call_count,1)

    def test_no_focus_when_background_accepted(self):
        with patch.dict(os.environ,{'BROWSER_CONTROL_EXTENSION_TOKEN':'dummy'}):
            b=BrowserImpl()
        with patch.object(b,'until',return_value={'sent':True}),patch.object(b,'page',return_value={'accepted':True}),patch.object(b,'activate') as activate:
            self.assertFalse(b.submit_once('9','ref','test',{})['focus_used'])
            activate.assert_not_called()

class BrowserEnvironmentTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows desktop bridge")
    def test_only_feishu_child_uses_real_browser_directory(self):
        profile = Path.cwd() / "example-profile"
        native = profile / "AppData" / "Local"
        isolated = str(native / "CodexFeishuBridgeDesktop" / "runtime-localappdata")
        with patch.dict(os.environ, {"USERPROFILE":str(profile), "LOCALAPPDATA":isolated,
                                    "CODEX_FEISHU_INSTANCE_NAME":"example",
                                    "BROWSER_CONTROL_EXTENSION_TOKEN":"fake"}, clear=True), \
             patch.object(Path, "is_dir", return_value=True):
            child = s.launcher.browser_env()
            self.assertEqual(child["LOCALAPPDATA"], str(native))
            self.assertEqual(s.launcher.candidates("chrome"), [native / "Google/Chrome/Application/chrome.exe"])
            self.assertEqual(s.launcher.candidates("edge"), [native / "Microsoft/Edge/Application/msedge.exe"])
            self.assertNotIn("BROWSER_CONTROL_EXTENSION_TOKEN", child)
            self.assertNotIn("CODEX_FEISHU_INSTANCE_NAME", child)
            self.assertEqual(os.environ["LOCALAPPDATA"], isolated)
            with patch.object(Path, "is_dir", return_value=False):
                self.assertEqual(s.launcher.browser_env()["LOCALAPPDATA"], isolated)
            custom = str(profile / "custom-data")
            with patch.dict(os.environ, {"LOCALAPPDATA":custom}):
                self.assertEqual(s.launcher.browser_env()["LOCALAPPDATA"], custom)
            os.environ.pop("CODEX_FEISHU_INSTANCE_NAME")
            self.assertEqual(s.launcher.browser_env()["LOCALAPPDATA"], isolated)


class CapabilityStartupTest(unittest.TestCase):
    def survey(self, delay, never=False, switch=False):
        b=s.Browser()
        clock=[0.]
        observed=[]
        def page(tab,op):
            if op=='probe':
                if switch and clock[0]>=.5: return {'matched':False,'error':'account'}
                return {'matched':True,'editor':True,'model':'' if never or clock[0]<delay else 'Neon'}
            if op=='capabilities':
                observed.append(clock[0])
                return {'models':[] if never or clock[0]<delay else ['Neon']}
            if op=='disposable':return {'safe':False}
            if op=='observe_tab':return {}
            raise AssertionError('Unexpected page operation '+op)
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(b,'anchor',return_value=('1','/app')))
            stack.enter_context(patch.object(b,'open_background',return_value='2'))
            stack.enter_context(patch.object(b,'adopt_tab',return_value=True))
            stack.enter_context(patch.object(b,'page',side_effect=page))
            stack.enter_context(patch.object(s.time,'monotonic',side_effect=lambda: clock[0]))
            stack.enter_context(patch.object(s.time,'sleep',side_effect=lambda n:clock.__setitem__(0,clock[0]+n)))
            r=b.survey('capabilities')
            self.assertEqual(len(observed),1)
            return r,observed[0]

    def test_delay_does_not_hide_models(self):
        result,when=self.survey(2.25)
        self.assertEqual(result['models'],['Neon'])
        self.assertEqual(when,2.25)
        self.assertEqual(self.survey(0)[1],0)

    def test_no_picker_still_surveys_other_tools(self):
        result,when=self.survey(0,never=True)
        self.assertEqual(result['models'],[])
        self.assertGreater(when,0)
        self.assertLess(when,30)

    def test_identity_change_stops_probe(self):
        with self.assertRaisesRegex(s.Failure,'account'):self.survey(3,switch=True)

if __name__=='__main__': unittest.main()
