"""No network, browser profile, or live account is used by these tests."""
import base64
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gemini'))
os.environ['GEMINI_WEB_HOME'] = str(Path(__file__).parent / 'unused')
os.environ.pop('CODEX_FEISHU_INSTANCE_NAME', None)
import server as s
import assets
import capacity
import local_bridge


class Transfer:
    def __init__(self):
        self.chunks = {}
        self.indexes = []

    def page(self, tab, op, **payload):
        if op == 'stage_begin':
            self.exposed = json.dumps(payload)
            return {'ok': True}
        i=payload['index']
        if op=='stage_end':
            self.indexes.append(i)
            return {'ok':True}
        chunk=base64.b64decode(payload['block'])
        if hashlib.sha256(chunk).hexdigest()!=payload['sha']:raise AssertionError()
        buf=self.chunks.setdefault(i,bytearray())
        if len(buf)!=payload['offset']:raise AssertionError()
        buf.extend(chunk)
        return {'offset':len(buf)}


class FeatureTests(unittest.TestCase):
    def setUp(self):
        tree=tempfile.TemporaryDirectory(prefix='gemini-qa-')
        self.addCleanup(tree.cleanup)
        self.base=Path(tree.name)
        ctx=contextlib.ExitStack()
        self.addCleanup(ctx.close)
        for attr,val in [('ACCOUNT','a'*64),('OWNER',''),('DATA',self.base/'data'),('CFG',{'transport':'gemini'}),
                         ('start_worker',lambda:None)]:
            ctx.enter_context(patch.object(s,attr,val))
        self.db=s.database()
        self.addCleanup(self.db.close)
        self.args={'request_id':'test-0001','prompt':'  只转达原文\n\t  x=y\n'}

    def write(self,name='附件.txt',content=b'payload'):
        path=self.base/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(content)
        return str(path)

    def test_mcp_declares_new_tasks_without_length_cap(self):
        api={item['name']:item['inputSchema'] for item in s.TOOLS}
        options=api['gemini_submit']['properties']
        self.assertNotIn('maxLength',options['prompt'])
        self.assertNotIn('enum',options['model'])
        self.assertNotIn('maxItems',options['files'])
        self.assertTrue({'gemini_confirm_research','gemini_capabilities','gemini_select_conversation'} <= set(api))
        self.assertEqual(s.settings('Epoch 9','Extra high')['model'],'Epoch 9')
        with self.assertRaisesRegex(s.Failure,'invalid_options'):s.settings(autostart=True)
        with self.assertRaisesRegex(s.Failure,'invalid_quality'):s.settings(quality='highest')

    def test_exact_large_multibyte_stream(self):
        # Deliberately split through a multi-byte codepoint.
        text='\ufeff \t Ω中文🐾\n' * 78000 + '\n  '
        values=[self.write(str(n)+'_中文.txt',bytes([n])*((assets.CHUNK+1) if n==0 else n)) for n in range(12)]
        files=assets.describe(values,True)
        fake=Transfer()
        self.assertIsNone(assets.stage(fake,'11','tag',text,files,lambda *_:None))
        self.assertEqual(fake.indexes,list(range(-1,12)))
        self.assertEqual(bytes(fake.chunks[-1]).decode('utf8'),text)
        self.assertNotIn(str(self.base),fake.exposed)
        for n,p in enumerate(values):self.assertEqual(bytes(fake.chunks[n]),Path(p).read_bytes())
        out=s.call('gemini_submit',{**self.args,'prompt':text})
        self.assertEqual(self.db.execute('SELECT prompt FROM queue WHERE id=?',(out['job_id'],)).fetchone()[0],text)

    def test_transfer_changed_or_lost(self):
        path=self.write()
        files=assets.describe([path],True)
        def stage():assets.stage(Transfer(),'11','tag','test',files,lambda *_:None)
        with patch.object(Transfer,'page',side_effect=[{'ok':True},{'offset':0}]):
            with self.assertRaisesRegex(s.Failure,'transfer_unverified'):stage()
        self.write(content=b'changed before upload')
        with self.assertRaisesRegex(s.Failure,'file_changed'):stage()
        Path(path).unlink()
        with self.assertRaisesRegex(s.Failure,'file_unavailable'):stage()

    def test_missing_or_unapproved_never_enqueued(self):
        file=self.write()
        with self.assertRaisesRegex(s.Failure,'file_authorization_required'):
            s.call('gemini_submit',{**self.args,'files':[file]})
        for value in ('../other','relative',str(self.base),self.write('connection.json'),self.write('.env'),
                      str(self.base/'missing'),'https://example.org/report.pdf','\\\\host\\share\\file'):
            with self.assertRaises(s.Failure):
                s.call('gemini_submit',{**self.args,'files':[file,value],'files_authorized':True})
        with self.assertRaisesRegex(s.Failure,'image_required'):
            s.call('gemini_submit',{**self.args,'task':'edit_image','files':[file],'files_authorized':True})
        self.assertEqual(self.db.execute('select count(*) from queue').fetchone()[0],0)

    def test_file_retry_cancel_and_request_conflict(self):
        args=dict(self.args,files=[self.write()],files_authorized=True)
        result=s.call('gemini_submit',args)
        self.assertEqual(result['delivery'],'not_sent')
        self.assertEqual(s.call('gemini_submit',args)['job_id'],result['job_id'])
        self.write(content=b'changed')
        with self.assertRaisesRegex(s.Failure,'request_id_conflict'):s.call('gemini_submit',args)
        s.call('gemini_cancel',{'job_id':result['job_id']})
        row=self.db.execute('select state, options, prompt from queue').fetchone()
        self.assertEqual(tuple(row),('cancelled',None,None))

    def test_upload_failures_clear_local_paths(self):
        path=self.write()
        args=dict(self.args,files=[path],files_authorized=True)
        jid=s.call('gemini_submit',args)['job_id']
        with patch.object(s.Browser,'run',side_effect=s.Failure('incomplete_upload')):
            s.drain()
        result=s.call('gemini_result',{'job_id':jid})
        self.assertEqual(result['delivery'],'not_sent')
        self.assertNotIn(path,json.dumps(result,ensure_ascii=False))
        data=self.db.execute('select options,prompt from queue').fetchone()
        self.assertNotIn('"path"',data['options'])
        self.assertIsNone(data['prompt'])

    def test_private_chat_origin_and_staging(self):
        source=self.base/'.codex-feishu-attachments'
        path=self.write('.codex-feishu-attachments/2026-12-21/om_current/01-pdf.pdf')
        older=self.write('.codex-feishu-attachments/2026-12-21/om_previous/02-img.png')
        route={'chat':'oc_room','session':'session','state_dir':self.base,'workspace':str(self.base),'message':'om_current'}
        def chat(t):
            self.write('sessions.json',json.dumps({'chats':{'oc_room':{'chatType':t,'currentSessionId':'session'}}}).encode())
        with patch.object(s,'active_route',return_value=route):
            chat('p2p')
            self.assertEqual(s.feishu_upload_root(route,[path]),source)
            with patch.object(s,'incoming_message',return_value={'chat_id':'oc_other','msg_type':'image'}):
                with self.assertRaisesRegex(s.Failure,'unknown_file_source'):s.feishu_upload_root(route,[older])
            with patch.object(s,'incoming_message',return_value={'chat_id':'oc_room','msg_type':'image'}):
                self.assertEqual(s.feishu_upload_root(route,[older,path]),source)
            with self.assertRaisesRegex(s.Failure,'file_outside'):s.feishu_upload_root(route,[self.write()])
            chat('group')
            with self.assertRaisesRegex(s.Failure,'active_private'):s.feishu_upload_root(route,[path])

    def test_feedback_and_dynamic_capacity(self):
        with patch.dict(os.environ,{'GEMINI_WEB_MAX_PARALLEL':''}),patch.object(os,'cpu_count',return_value=8), \
             patch.object(capacity,'available_bytes',return_value=7*1024**3), \
             patch.object(os,'process_cpu_count',return_value=8,create=True):
            self.assertEqual(capacity.capacity()['max_parallel'],12)
            with patch.dict(os.environ,{'GEMINI_WEB_MAX_PARALLEL':'3'}):
                self.assertEqual(capacity.capacity()['max_parallel'],3)
            with patch.object(capacity,'available_bytes',return_value=1):
                self.assertEqual(capacity.capacity()['max_parallel'],1)
        with patch.object(capacity.time,'time',return_value=2000):
            capacity.feedback(self.db,'quota')
            capacity.feedback(self.db,'bridge_offline')
            self.assertEqual(capacity.status(self.db)['pause_reason'],'quota')
        with patch.object(capacity.time,'time',return_value=2400):
            self.assertNotIn('pause_reason',capacity.status(self.db))

    def test_twelve_parallel_distinct_ids_when_resources_allow(self):
        barrier=threading.Barrier(12,timeout=7)
        def reply(browser,row,mark):
            barrier.wait()
            return 'result'
        for n in range(12):s.enqueue(self.db,'test','direct','capacity-%02d'%n)
        with patch.object(capacity,'capacity',return_value={'max_parallel':12}), \
             patch.object(os,'process_cpu_count',return_value=8,create=True),patch.object(s.Browser,'run',reply):
            s.drain()
        self.assertEqual(self.db.execute("SELECT count(*) FROM queue WHERE state='done'").fetchone()[0],12)

    def test_plan_requires_owner_and_exact_consent(self):
        def plan(browser,row,mark):
            mark('10',{'plan_id':'a'*64,'plan':'plan text','phase':'awaiting_confirmation',
                       'accepted_at':time.time(),'conversation_id':'workshop1','turn':'question1'})
            raise s.PlanPending()
        jid=s.call('gemini_submit',dict(self.args,task='deep_research'))['job_id']
        with patch.object(s.Browser,'run',plan):s.drain()
        prompt=s.report(self.db,jid)
        self.assertEqual(prompt['state'],'awaiting_confirmation')
        self.assertEqual(prompt['plan_id'],'a'*64)
        args={'job_id':jid,'confirmed':True,'plan_id':prompt['plan_id']}
        with self.assertRaisesRegex(s.Failure,'unknown_job'):s.confirm_plan(self.db,'foreign',args)
        with self.assertRaisesRegex(s.Failure,'confirmation_required'):
            s.call('gemini_confirm_research',dict(args,confirmed=False))
        with self.assertRaisesRegex(s.Failure,'research_plan_changed'):
            s.call('gemini_confirm_research',dict(args,plan_id='changed'))
        self.assertEqual(s.call('gemini_cancel',{'job_id':jid})['state'],'cancelled')
        with self.assertRaisesRegex(s.Failure,'research_not_pending'):s.call('gemini_confirm_research',args)

    def test_foreign_browser_history_and_invalid_selection(self):
        s.remember(self.db,'other','existing01','previous01')
        data={'conversations':[{'conversation_id':'mychat01','label':'one'},
                               {'conversation_id':'existing01','label':'foreign'}]}
        with patch.object(s.Browser,'survey',return_value=data):
            self.assertEqual(len(s.call('gemini_history',{'source':'web'})['conversations']),1)
            with self.assertRaisesRegex(s.Failure,'unknown_conversation'):
                s.call('gemini_select_conversation',{'conversation_id':'existing01','confirmed':True})
            with self.assertRaisesRegex(s.Failure,'confirmation_required'):
                s.call('gemini_select_conversation',{'conversation_id':'mychat01','confirmed':False})
        with patch.object(s,'OWNER','bot'):
            with self.assertRaisesRegex(s.Failure,'desktop_only'):s.history_web(self.db,'owner')

    def test_image_integrity_and_partial_delivery(self):
        for invalid in (b'<html>login</html>',b'\x89PNG\r\n\x1a\n',b''):
            with self.assertRaises(s.Failure):assets.image_size(invalid)
        with patch.object(s.Browser,'page',return_value={'offset':0,'block':'AAAA','sha':'wrong','final':True}):
            with self.assertRaisesRegex(s.Failure,'image_transfer_unverified'):assets.fetch_images(s.Browser(),'1','tag',1)
        records=s.save_images('job',[(b'raw',{'kind':'png','sha256':hashlib.sha256(b'raw').hexdigest()})])
        s.verify_images(records)
        Path(records[0]['path']).write_bytes(b'changed')
        with self.assertRaisesRegex(s.Failure,'result_changed'):s.verify_images(records)

    def test_strict_background_never_focuses_even_when_site_defers(self):
        browser=s.Browser()
        clock=[0.0]
        def advance(n):clock[0]+=n
        with patch.object(s,'FOCUS_FALLBACK',False),patch.object(s.time,'monotonic',side_effect=lambda:clock[0]), \
             patch.object(s.time,'sleep',side_effect=advance),patch.object(browser,'activate') as switch, \
             patch.object(browser,'page',side_effect=lambda *a,**k:{'accepted':clock[0]>2}), \
             patch.object(browser,'until',return_value={'sent':True}):
            outcome=browser.submit_once('1','some','原文',{})
            self.assertFalse(outcome['focus_used'])
            switch.assert_not_called()

    def test_no_second_research_click_after_uncertain_delivery(self):
        browser=s.Browser()
        browser.auto_start=True
        state={'plan_id':'a'*64,'plan':'一个真实的计划'}
        with patch.object(browser,'page',side_effect=s.Failure('bridge_offline')) as click:
            with self.assertRaisesRegex(s.Failure,'bridge_offline'):browser.research_plan('123','tag',state)
            with self.assertRaisesRegex(s.Failure,'research_start_uncertain'):browser.research_plan('123','tag',state)
            self.assertEqual(click.call_count,1)

    def test_no_new_request_when_bridge_reconnects(self):
        instance=local_bridge.Transport(s.ACCOUNT,'gemini')
        with patch.object(local_bridge,'config',return_value={'account':s.ACCOUNT,'transport':'gemini','node':'mock'}), \
             patch.object(local_bridge,'connection',return_value={}), \
             patch.object(instance,'_ensure',return_value={'sockets':1,'sessions':[{}]}) as boot, \
             patch.object(instance,'_request',side_effect=[local_bridge.BridgeError('bridge_offline'),{'ready':True}]) as request:
            with self.assertRaisesRegex(local_bridge.BridgeError,'bridge_offline'):instance.request({'cmd':'write'})
            self.assertIsNone(instance.link)
            self.assertEqual(request.call_count,1)
            self.assertEqual(instance.request({'cmd':'read'}),{'ready':True})
            self.assertEqual(boot.call_count,2)

    def test_ambiguous_click_never_replayed(self):
        browser=s.Browser()
        with patch.object(browser,'until',side_effect=s.Failure('bridge_offline')) as send:
            with self.assertRaises(s.Failure):browser.submit_once('9','ref','once',{})
            self.assertEqual(browser.delivery,'unknown')
            self.assertEqual(send.call_count,1)
        with patch.object(browser,'until',side_effect=s.Failure('text_mismatch')):
            with self.assertRaises(s.Failure):browser.submit_once('9','ref','once',{})
            self.assertEqual(browser.delivery,'not_sent')

if __name__=='__main__':
    unittest.main()
