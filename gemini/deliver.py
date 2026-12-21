"""Optional, foreground-only SVG delivery. This is not an MCP tool or a worker."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import server as s

RENDER=r"""
const sharp=require(process.argv[1]);
const input=require('fs').readFileSync(0);
sharp(input,{density:144,limitInputPixels:64000000,failOn:'error'})
  .resize(2400,2400,{fit:'inside'}).png().toBuffer({resolveWithObject:true})
  .then(async ({data,info})=>{
    const {width,height}=info;
    if(Math.min(width,height)<16 || data.length>10000000)throw Error();
    const {channels}=await sharp(data).ensureAlpha().stats();
    if(!channels.at(-1).max || channels.every(c=>c.max===c.min))throw Error();
    process.stdout.write(data);
  }).catch(()=>process.exitCode=1);
"""

def render(data):
    try: s.check_svg(data.decode('utf8'))
    except (ValueError,s.ET.ParseError): raise s.Failure('not_static_svg') from None
    node=Path(s.CFG.get('node') or Path(os.environ.get('ProgramFiles',''))/'nodejs/node.exe')
    sharp=Path(os.environ.get('GEMINI_WEB_SHARP') or Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/sharp')
    result=subprocess.run([node,'-e',RENDER,str(sharp)],input=data,capture_output=True,timeout=20)
    if result.returncode or not result.stdout.startswith(b'\x89PNG\r\n\x1a\n'):
        raise s.Failure('preview_failed')
    return result.stdout

def context():
    r=s.active_route()
    if not r or not re.fullmatch('om_[A-Za-z0-9_-]+',r['message'] or ''): raise s.Failure('no_trigger')
    workspace=Path.home()/'Documents/Codex/workspaces'/('feishu-bridge-'+s.OWNER)
    if not r.get('workspace') or Path(r['workspace'])!=workspace or workspace.resolve()!=workspace:
        raise s.Failure('wrong_workspace')
    chats=json.loads((r['state_dir']/'sessions.json').read_text('utf-8-sig'))['chats']
    chat=chats.get(r['chat'],{})
    if chat.get('chatType')!='p2p' or chat.get('currentSessionId')!=r['session']:
        raise s.Failure('active_private_session_required')
    if os.environ.get('CODEX_FEISHU_LARK_PROFILE')!=s.OWNER:
        raise s.Failure('wrong_profile')
    return r

def contents(title,data,preview):
    if not re.fullmatch(r'[\w\u3400-\u9fff][\w \u3400-\u9fff（）()·-]{0,58}',title) or title!=title.strip() or Path(title+'.svg').is_reserved():
        raise s.Failure('invalid_title')
    image=render(data)
    files=[('file',title+'.svg',data)]
    if preview: files.append(('image',title+'-预览.png',image))
    return files

def verify(path,data):
    if path.resolve()!=path or path.is_symlink() or not path.is_file() or path.stat().st_size!=len(data) or path.read_bytes()!=data:
        raise s.Failure('file_conflict_or_changed')

def stage(folder,files,check):
    for _,name,data in files:
        p=folder/name
        if p.exists() or p.is_symlink(): verify(p,data)
    if not check:
        for _,name,data in files:
            p=folder/name
            if not p.exists():
                with p.open('xb') as out: out.write(data)
            verify(p,data)

def lark(r,kind,name,data,jid,check):
    folder=Path(r['workspace'])
    if not check: verify(folder/name,data)
    key=hashlib.sha256(('\0'.join([r['owner'],r['message'],jid,kind])).encode()).hexdigest()[:40]
    env=os.environ.copy()
    env['HOME']=env['USERPROFILE']=env['CODEX_FEISHU_LARK_PROFILE_HOME']
    cmd=[env['LARK_CLI_BIN'],'--profile',s.OWNER,'im','+messages-send','--as','bot',
         '--chat-id',r['chat'],'--'+kind,'./'+name,'--idempotency-key',key,'--format','json']
    if check: cmd.append('--dry-run')
    if context()!=r: raise s.Failure('session_changed')
    result=subprocess.run(cmd,cwd=folder,env=env,capture_output=True,timeout=45)
    fail=s.Failure('preflight_failed' if check else 'delivery_uncertain_check_chat')
    if result.returncode: raise fail
    try:
        raw=result.stdout.decode('utf8')
        obj=json.loads(raw[raw.index('{'):])
        if obj['identity']!='bot' or obj['ok'] is not True: raise fail
        out=obj['data']
        if check:
            body=out['api'][0]['body']
            if not obj.get('dry_run') or (body['msg_type'],body['receive_id'],body['uuid'])!=(kind,r['chat'],key):
                raise fail
            return 'dry-run'
        if obj.get('dry_run') or out['chat_id']!=r['chat'] or not out['message_id'].startswith('om_'):
            raise fail
        return out['message_id']
    except (ValueError,KeyError,IndexError,AttributeError,TypeError): raise fail from None

def deliver(jid,title,preview=False,check=False,send_for=None,follow=False):
    r=context()
    if send_for is not None and (check or send_for!=r['message']):
        raise s.Failure('wrong_trigger')
    waiting=time.monotonic()
    with contextlib.closing(s.database()) as db:
        report=s.report(db,jid,limit=0,launch=False,owner=r['owner'])
        # The caller already submitted this job. Never enqueue or send a new
        # prompt here. A read-only dry-run must not start workers either.
        while follow and report['state'] in ('queued','running'):
            if context()!=r: raise s.Failure('session_changed')
            if time.monotonic()-waiting>=s.LIMIT: raise s.Failure('job_still_pending')
            report=s.report(db,jid,wait=5,limit=0,launch=not check,owner=r['owner'])
    start=time.monotonic()
    meta=report['metrics']
    if report['state']!='done' or meta.get('kind')!='svg': raise s.Failure('finished_svg_required')
    src=s.output(jid,'svg')
    data=src.read_bytes()
    if src.is_symlink() or src.resolve()!=src or hashlib.sha256(data).hexdigest()!=meta.get('sha256'):
        raise s.Failure('source_changed')
    files=contents(title,data,preview)
    folder=Path(r['workspace'])
    if context()!=r: raise s.Failure('session_changed')
    stage(folder,files,check)
    result={'wait_ms':round((start-waiting)*1000),'prepare_ms':s.elapsed(start),'trigger':r['message'],'files':[] if check else [str(folder/name) for _,name,_ in files],
            'preflight':check,'receipts':{}}
    if check or send_for is not None:
        for kind,name,body in files:
            try:
                result['receipts'][kind]=lark(r,kind,name,body,jid,check)
            except (s.Failure,OSError,subprocess.SubprocessError) as error:
                result['failed_kind']=kind
                result['error']=str(error) if isinstance(error,s.Failure) else 'preflight_failed' if check else 'delivery_uncertain_check_chat'
                break
            result[kind+'_ms']=s.elapsed(start)
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--job',required=True)
    parser.add_argument('--title',required=True)
    parser.add_argument('--preview',action='store_true')
    parser.add_argument('--follow',action='store_true',help='Wait for this exact job before preparing and optionally delivering it.')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--dry-run',action='store_true')
    group.add_argument('--send-for',help='Only after explicit permission to send. Current inbound Feishu message ID.')
    args=parser.parse_args()
    try:
        result=deliver(args.job,args.title,args.preview,args.dry_run,args.send_for,args.follow)
        print(json.dumps(result,ensure_ascii=False))
        if 'error' in result: sys.exit(1)
    except Exception as e:
        code=str(e) if isinstance(e,s.Failure) else 'delivery_uncertain_check_chat' if args.send_for else 'local_failure'
        print(json.dumps({'error':code}))
        sys.exit(1)
