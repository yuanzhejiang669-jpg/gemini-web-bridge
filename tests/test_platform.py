"""Local lifecycle, macOS/Safari, and progress contracts. No real browser or account."""
import concurrent.futures
import contextlib
import hashlib
import io
import json
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
setup = runpy.run_path(str(ROOT / "setup.py"))
sys.path.insert(0, str(ROOT / "gemini"))
os.environ["GEMINI_WEB_HOME"] = str(ROOT / "unused-test-home")
os.environ.pop("CODEX_FEISHU_INSTANCE_NAME", None)
from storage import Problem
import launcher
import capacity
import local_bridge
import safari
import feedback
import server as s

FP = hashlib.sha256(b"fixture@example.invalid").hexdigest()
AUTO = dict(browser="chrome", startup="auto", profile="dedicated", slot="", focus="never")
SAFARI = dict(AUTO,browser="safari",profile="existing")
SITE = "https://gemini.google.com/app"
OFF = {"sockets":0,"sessions":[]}
EMPTY = {"sockets":1,"sessions":[], "anchorSupported":True}
READY = dict(EMPTY,sessions=[{"id":"42","url":SITE}])


class Clock:
    def __init__(self):
        self.elapsed=1
    def monotonic(self):
        return self.elapsed
    def sleep(self,n):
        self.elapsed+=n


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.ctx=contextlib.ExitStack()
        self.addCleanup(self.ctx.close)
        self.home=Path(self.ctx.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.cfg={"account":FP,"transport":"gemini","node":"node","launch":AUTO.copy()}
        self.ctx.enter_context(patch.object(local_bridge,"config",return_value=self.cfg))
        self.ctx.enter_context(patch.object(local_bridge,"HOME",self.home))
        self.ctx.enter_context(patch.object(local_bridge,"connection",return_value={"port":12345,"token":"fixture"}))
        self.launch=self.ctx.enter_context(patch.object(launcher,"launch"))
        self.t=local_bridge.Transport(FP,"gemini")

    def test_existing_connection_wins_over_new_launch(self):
        with patch.object(self.t,"_ensure",return_value=READY),patch.object(self.t,"_request") as send:
            self.t.bootstrap()
            send.assert_not_called()
        self.launch.assert_not_called()
        self.assertFalse((self.home/"launch.lock").exists())

    def test_no_replay_after_pairing_loss(self):
        clock=Clock()
        with patch.object(local_bridge,"time",clock),patch.object(self.t,"_ensure",return_value=OFF):
            with self.assertRaisesRegex(local_bridge.BridgeError,"extension_offline"):
                self.t.bootstrap()
            with self.assertRaisesRegex(local_bridge.BridgeError,"extension_offline"):
                self.t.bootstrap()
        self.launch.assert_called_once()

    def test_launcher_handles_slow_start_and_resets_dedup(self):
        clock=Clock()
        def health(_):
            return READY if self.launch.called else OFF
        with patch.object(local_bridge,"time",clock),patch.object(self.t,"_ensure",side_effect=health):
            self.t.bootstrap()
        self.launch.assert_called_once()
        self.assertEqual(self.t.started,"browser")
        self.assertEqual((self.home/"launch.lock").stat().st_size,0)

    def test_managed_connection_waits_for_native_reconnect(self):
        with patch.object(local_bridge,"time",Clock()),patch.object(self.t,"_ensure",side_effect=[OFF,OFF,READY]):
            self.t.bootstrap()
        self.launch.assert_not_called()

    def test_many_clients_create_one_missing_anchor(self):
        sent=[]
        def ensure(*_):
            return READY if sent else dict(EMPTY,sessions=[dict(url="https://example.invalid/")])
        def request(self,body,*_):
            time.sleep(.04)
            sent.append(body)
            return {"opened":True}
        with patch.object(local_bridge.Transport,'_ensure',ensure), patch.object(local_bridge.Transport,'_request',request):
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(lambda _:local_bridge.Transport(FP,"gemini").bootstrap(),range(12)))
        self.assertEqual(sent,[{"cmd":"gemini_anchor","slot":""}])
        self.launch.assert_not_called()

    def test_legacy_full_uses_only_background_create(self):
        old=dict(EMPTY,anchorSupported=False,sessions=[dict(type="ext_ws",url="https://example.org/",id="5")])
        self.cfg.update(transport="browser-control")
        t=local_bridge.Transport(FP,"browser-control")
        with patch.object(t,'_ensure',side_effect=[old,old,READY]),patch.object(t,'_request') as send:
            t.bootstrap()
            self.assertEqual(send.call_args.args[0]["code"],{"cmd":"tabs","method":"create","active":False,"url":SITE+"#codex-gemini"})
        self.launch.assert_not_called()

    def test_manual_and_tabs_only_never_launch(self):
        self.cfg["launch"]["startup"]="manual"
        with patch.object(self.t,"_ensure") as check:
            self.t.bootstrap()
            check.assert_not_called()
        self.cfg["launch"]["startup"]="tab"
        with patch.object(local_bridge,"time",Clock()),patch.object(self.t,"_ensure",return_value=OFF):
            with self.assertRaisesRegex(local_bridge.BridgeError,"extension_offline"):
                self.t.bootstrap()
        self.launch.assert_not_called()

    def test_multiple_browsers_and_stale_identity_stop(self):
        with patch.object(self.t,"_ensure",return_value=dict(READY,sockets=2)):
            with self.assertRaisesRegex(local_bridge.BridgeError,"choose_browser"):
                self.t.bootstrap()
        self.cfg["account"]="different"
        with self.assertRaisesRegex(local_bridge.BridgeError,"restart_required"):
            self.t.bootstrap()
        self.launch.assert_not_called()

    def test_slot_and_origin_are_strict(self):
        self.assertTrue(launcher.is_app("https://gemini.google.com/u/3/app/test-123","3"))
        for bad in [SITE, "https://gemini.google.com/u/31/app","https://gemini.google.com.evil.invalid/u/3/app",
                    "http://gemini.google.com/u/3/app","https://n@gemini.google.com/u/3/app"]:
            self.assertFalse(launcher.is_app(bad,"3"))
        with self.assertRaises(launcher.LaunchError):launcher.landing(dict(slot="1?evil"))
        b=s.Browser()
        with patch.object(s,"CFG",dict(self.cfg,launch=dict(AUTO,slot="3",startup="manual"))), \
             patch.object(b,"request",return_value=[["1",{"url":SITE}],["2",{"url":"https://gemini.google.com/u/3/app"}]]), \
             patch.object(b,"page",return_value={"matched":True,"start":"/u/3/app"}) as probe:
            self.assertEqual(b.anchor(),("2","/u/3/app"))
            probe.assert_called_once_with("2","probe")

    def test_mac_paths_for_both_cpu_families_and_space_in_profile(self):
        path=self.home/"Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        with patch.object(sys,"platform","darwin"),patch.object(launcher,"detect",return_value=("chrome",path)):
            plan=launcher.command(self.home/"Desktop With Spaces",AUTO)
            self.assertIn(str(path.parents[2]),plan)
            self.assertIn("--user-data-dir="+str(self.home/"Desktop With Spaces/browser-chrome"),plan)
            self.assertIn("-n",plan)
            self.assertEqual(plan[-1],SITE+"#codex-gemini")
            shared=launcher.command(self.home,dict(AUTO,profile="existing"),True)
            self.assertNotIn("-n",shared)
            self.assertNotIn("--args",shared)
        self.assertTrue(any("Microsoft Edge.app" in str(x) for x in launcher.candidates("edge","darwin")))
        self.assertTrue(any("Google Chrome.app" in str(x) for x in launcher.candidates("chrome","darwin")))

    def test_known_paths_only_and_no_inherited_credentials(self):
        self.assertFalse(launcher.candidates("unsupported","linux"))
        with self.assertRaises(launcher.LaunchError):
            launcher.detect("--unknown")
        with patch.dict(os.environ,{"BROWSER_CONTROL_EXTENSION_TOKEN":"fake","SOME_API_KEY":"fake","NODE_OPTIONS":"unsafe","CODEX_THREAD_ID":"test"}):
            self.assertFalse({"BROWSER_CONTROL_EXTENSION_TOKEN","SOME_API_KEY","NODE_OPTIONS","CODEX_THREAD_ID"} & launcher.browser_env().keys())
        for option in [dict(AUTO,browser="chrome --unsafe"),dict(AUTO,profile="../home"),
                       dict(AUTO,startup="yes"),dict(AUTO,slot="other"),dict(AUTO,focus="always")]:
            with self.assertRaises(launcher.LaunchError):launcher.validate(option,"gemini")

    def test_auto_remembers_only_the_verified_browser_family(self):
        launcher.remember(self.home,'edge')
        self.assertEqual(launcher.preferred(self.home),'edge')
        launcher.remember(self.home,'untrusted')
        self.assertEqual(launcher.preferred(self.home),'edge')
        launcher.remember(self.home,'chrome')
        self.assertEqual((self.home/'last-browser').read_text(),'chrome')
        with patch.object(self.t,'_ensure',return_value=dict(READY,browserFamily="edge")):
            with self.assertRaisesRegex(local_bridge.BridgeError,"wrong_browser"):
                self.t.bootstrap()
        self.launch.assert_not_called()

    def test_mac_memory_units_and_cache(self):
        with patch.object(capacity,"_mac_reading",(0,None)),patch.object(sys,"platform","darwin"), \
             patch.object(subprocess,"check_output",return_value=b"Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:  123.\nPages inactive:  456.\n") as read:
            self.assertEqual(capacity.available_bytes(),579*16384)
            self.assertEqual(capacity.available_bytes(),579*16384)
            read.assert_called_once()


class Safari(unittest.TestCase):
    def setUp(self):
        self.ctx=contextlib.ExitStack()
        self.addCleanup(self.ctx.close)
        home=Path(self.ctx.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.cfg=dict(transport="safari",account=FP,launch=SAFARI.copy())
        self.ctx.enter_context(patch.object(local_bridge,"HOME",home))
        self.ctx.enter_context(patch.object(local_bridge,"config",return_value=self.cfg))
        self.osa=self.ctx.enter_context(patch.object(safari,"invoke"))
        self.ctx.enter_context(patch.object(safari,"_OWNED",set()))
        self.t=safari.SafariTransport(FP,SAFARI)
    def dispatch(self,cmd,ident=5):
        return self.t.request({"cmd":"execute_js","sessionId":str(ident),"code":cmd})
    def test_only_controlled_tabs_receive_actions(self):
        for cmd in [{"cmd":"cdp"},{"cmd":"tabs","method":"remove"},{"cmd":"tabs","method":"activate"},
                    {"cmd":"gemini","params":{"op":"send","fingerprint":FP}},{"cmd":"gemini","params":{"op":"probe","fingerprint":"stale"}},
                    {"cmd":"tabs","method":"create","active":False,"url":"https://example.org/app"}]:
            with self.assertRaises(local_bridge.BridgeError):self.dispatch(cmd)
        self.osa.assert_not_called()
        self.osa.return_value=True
        tab=self.dispatch({"cmd":"tabs","method":"create","url":SITE,"active":False})["data"]["id"]
        self.assertIn(tab,safari._OWNED)
        self.dispatch({"cmd":"gemini","params":{"op":"send","fingerprint":FP}},tab)
        self.assertEqual(self.osa.call_args.args[0]["action"],"page")
        self.dispatch({"cmd":"tabs","method":"remove"},tab)
        self.assertNotIn(tab,safari._OWNED)
    def test_auto_opens_only_once_and_no_wrong_origin(self):
        self.osa.side_effect=[[],[],True,[{"url":SITE}]]
        self.t.bootstrap()
        self.assertEqual([c.args[0]["action"] for c in self.osa.call_args_list],["list","list","anchor","list"])
        self.osa.return_value=[]
        self.cfg["account"]="new"
        with self.assertRaisesRegex(local_bridge.BridgeError,"restart_required"):self.t.bootstrap()
    def test_auto_recovers_browser_when_closed(self):
        self.osa.side_effect=[local_bridge.BridgeError('safari_offline'),local_bridge.BridgeError('safari_offline'),[{"url":SITE}]]
        with patch.object(launcher,"launch") as open_app:
            self.t.bootstrap()
            open_app.assert_called_once()
        self.assertEqual(self.t.started,"browser")
    def test_child_receives_only_stdin_payload_and_sanitized_error(self):
        target=self.osa
        self.ctx.close()
        with patch.object(sys,'platform','darwin'),patch.object(subprocess,'run',
              return_value=subprocess.CompletedProcess([],1,b'',b'private test text -1743')) as run:
            with self.assertRaisesRegex(local_bridge.BridgeError,"^safari_automation_denied$"):
                safari.invoke({"value":"private test text"})
            self.assertNotIn('private test text',str(run.call_args.args))
            self.assertIn(b'private test text',run.call_args.kwargs['input'])
            self.assertNotIn('BROWSER_CONTROL_EXTENSION_TOKEN',run.call_args.kwargs['env'])
        target.assert_not_called()


class Install(unittest.TestCase):
    def setUp(self):
        self.tree=tempfile.TemporaryDirectory()
        self.addCleanup(self.tree.cleanup)
        self.home=Path(self.tree.name).resolve()/"Test User 测试"
        self.base=self.home/".gemini-web-bridge"
    def invoke(self,cmd,*args):
        with contextlib.redirect_stdout(io.StringIO()):
            setup['main']([cmd,"--home",str(self.home),*args])
    def test_safari_support_without_node_extension_or_extra_mcp(self):
        with patch.object(sys,"platform","darwin"),patch('runtime.node_path',side_effect=AssertionError):
            self.invoke("install","--browser","safari","--dry-run")
            self.assertFalse(self.home.exists())
            self.invoke("install","--transport","safari")
            cfg=json.loads((self.base/'settings.json').read_bytes())
            self.assertEqual(cfg['launch']['profile'],'existing')
            self.assertEqual(cfg['launch']['focus'],'never')
            self.assertFalse((self.base/'extension').exists())
            self.assertFalse((self.base/'runtime/codex-browser-control-mcp').exists())
            self.assertTrue((self.base/'runtime/gemini/safari.js').is_file())
            mcp=tomllib.loads((self.home/'.codex/config.toml').read_text('utf8'))['mcp_servers']
            self.assertEqual(list(mcp),['gemini_web'])
            self.assertEqual(list(json.loads((self.home/'.gemini/config/mcp_config.json').read_bytes())['mcpServers']),['gemini_web'])
            self.invoke("install")
            self.invoke("uninstall")
    def test_incompatible_options_fail_before_configuration(self):
        with patch.object(sys,'platform','win32'),self.assertRaises(Problem):
            self.invoke('install','--browser','safari')
        with patch.object(sys,'platform','darwin'):
            for args in [('--profile','dedicated'),('--port','0'),('--focus','fallback'),('--browser','chrome')]:
                with self.assertRaises(Problem):self.invoke('install','--transport','safari',*args)
        self.assertFalse((self.base/'settings.json').exists())
    def test_preserve_binding_pairing_profile_and_unmanaged_data(self):
        self.invoke('install','--browser','edge','--startup','auto','--profile','dedicated','--focus','never','--account-slot','2','--port','0')
        with patch.object(sys,"stdin",io.StringIO("test@example.invalid\n")):
            self.invoke("bind","--account-stdin")
        cfg=(self.base/"settings.json").read_bytes()
        key=(self.base/'extension/connection.json').read_bytes()
        user=self.base/'browser-edge'/'user-data'
        user.parent.mkdir()
        user.write_bytes(b'fixture')
        self.invoke('install')
        self.assertEqual((self.base/'settings.json').read_bytes(),cfg)
        self.assertEqual((self.base/'extension/connection.json').read_bytes(),key)
        self.invoke('uninstall')
        self.assertEqual(user.read_bytes(),b'fixture')


class Feedback(unittest.TestCase):
    def test_opt_in_only_and_no_credentials(self):
        events=[]
        with feedback.channel(0,events.append):
            feedback.sample("a","queued",{})
            feedback.sample("a","queued",{})
            feedback.sample("a","running",{"phase":"uploading","files":[{"name":"private.pdf"}]})
            feedback.sample("a","running",{"phase":"waiting","live":{"stage":"generating","chars":5,"preview":"first"}})
            feedback.sample("a","done",{})
        self.assertEqual([ev["params"]["progress"] for ev in events],[1,2,3,4])
        self.assertIn('first',events[2]['params']['message'])
        self.assertNotIn('private.pdf',str(events))
        for token in [None,False,{},[],float('inf')]:
            with feedback.channel(token,events.append):feedback.sample("x","queued",{})
        self.assertEqual(len(events),4)
    def test_mcp_responds_to_request_progress_token_only(self):
        events=[]
        def call(*_):
            feedback.sample("test","running",{"phase":"waiting"})
            return {"state":"running"}
        req={"id":12,"method":"tools/call","params":{"name":"gemini_result"}}
        with patch.object(s,'call',call):
            s.rpc(req,events.append)
            self.assertFalse(events)
            req["params"]["_meta"]={"progressToken":"sample"}
            resp=s.rpc(req,events.append)
        self.assertEqual(events[0]["params"]["progressToken"],"sample")
        self.assertFalse(resp["result"]["isError"])
    def test_no_preview_for_zero_limit_or_finished_response(self):
        import sqlite3
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.row_factory=sqlite3.Row
            db.execute('CREATE TABLE queue (id,owner,seq,state,error,info)')
            db.execute('INSERT INTO queue VALUES (?,?,1,"running",NULL,?)',
                       ("e"*40,"me",json.dumps({"phase":"waiting","live":{"stage":"generating","preview":"pending"}})))
            self.assertNotIn("pending",str(s.report(db,"e"*40,launch=False,limit=0,owner="me")))
            self.assertIn("pending",str(s.report(db,"e"*40,launch=False,owner="me")))
            db.execute("UPDATE queue SET state='failed'")
            self.assertNotIn("pending",str(s.report(db,"e"*40,launch=False,owner="me")))


if __name__=="__main__":
    unittest.main()
