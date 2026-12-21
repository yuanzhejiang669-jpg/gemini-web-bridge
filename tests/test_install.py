"""Installer tests run entirely inside disposable, redirected homes."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
setup = runpy.run_path(str(ROOT / 'setup.py'))
import storage
from storage import Problem
sys.path.insert(0, str(ROOT/'gemini'))
import local_bridge


class SetupCase(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory(prefix="gw-test-")
        self.addCleanup(tree.cleanup)
        self.home = Path(tree.name) / "用户 A"
        self.base = self.home / ".gemini-web-bridge"
        self.codex = self.home / ".codex/config.toml"
        self.ag = self.home / ".gemini/config/mcp_config.json"
        self.skill = self.home / setup['SKILL']

    def invoke(self, action="install", *options):
        with contextlib.redirect_stdout(io.StringIO()) as capture:
            setup["main"]([action,"--home",str(self.home),*options])
        return capture.getvalue()

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def fingerprint(self):
        return {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.home.rglob("*") if p.is_file()}

    def configs(self):
        return (tomllib.loads(self.codex.read_text(encoding="utf-8-sig"))["mcp_servers"],
                json.loads(self.ag.read_text(encoding="utf-8-sig"))["mcpServers"])

    def test_preview_does_not_create_home(self):
        with patch.dict(os.environ, {"CODEX_HOME":str(self.home/"foreign")}):
            self.invoke("install","--dry-run","--port","0")
        self.assertFalse(self.home.exists())

    def test_preserves_configs_and_is_idempotent(self):
        toml = '# 测试\r\nmodel = "example"\r\n[mcp_servers.existing]\r\ncommand = "local"'.encode()
        crud = b'\xef\xbb\xbf{"else":{"mcpServers":"{}"},"mcpServers" : { "other" : {"args":["one"]}}}\r\n'
        for mode in ("gemini","browser-control"):
            with self.subTest(mode=mode):
                self.write(self.codex,toml)
                self.write(self.ag,crud)
                self.invoke("install","--transport",mode,"--port","0")
                old=self.fingerprint()
                self.invoke("install")
                self.assertEqual(self.fingerprint(),old)
                self.invoke("doctor")
                self.assertEqual(self.fingerprint(),old)
                codex,ag=self.configs()
                self.assertIn('existing',codex)
                self.assertIn('other',ag)
                self.assertEqual(codex["gemini_web"]["env"]["GEMINI_WEB_CLIENT"],"codex")
                self.assertEqual(ag["gemini_web"]["env"]["GEMINI_WEB_CLIENT"],"antigravity")
                self.assertEqual("codex_browser_control" in ag,mode=="browser-control")
                self.invoke("uninstall","--dry-run")
                self.assertEqual(self.fingerprint(),old)
                self.invoke("uninstall")
                self.assertEqual(self.codex.read_bytes(),toml)
                self.assertEqual(self.ag.read_bytes(),crud)
                self.assertFalse(self.skill.exists())
                self.assertFalse((self.base/"extension/connection.json").exists())
                self.invoke("uninstall")

    def test_new_config_uninstalls_cleanly_and_keeps_data(self):
        self.invoke("install","--transport","browser-control","--port","0")
        note=self.base/"data/results/retain.md"
        self.write(note,b'my data')
        self.invoke("uninstall")
        self.assertFalse(self.ag.exists() or self.codex.exists())
        self.assertEqual(note.read_bytes(),b'my data')

    def test_adding_client_keeps_first_and_excludes_real_home(self):
        with patch.dict(os.environ, {'CODEX_HOME':str(self.home/'wrong')}):
            self.invoke('install','--clients','antigravity','--port','0')
            self.assertFalse(self.codex.exists())
            self.invoke('install','--clients','codex')
            self.assertTrue(self.codex.is_file() and self.ag.is_file())
            self.assertFalse((self.home/'wrong').exists())

    def test_foreign_config_refused_before_registration(self):
        self.write(self.ag,b'{"mcpServers":{"gemini_web":{"command":"another"}}}')
        with self.assertRaises(Problem):self.invoke()
        self.assertFalse(self.codex.exists() or self.skill.exists())
        self.assertFalse((self.base/'extension').exists())
        self.assertIn(b'another',self.ag.read_bytes())

    def test_invalid_formats_and_duplicate_keys(self):
        for raw in [b"{", b'{"k":1,"k":2}', b'{"mcpServers":null}', b'{"other":NaN}',b'{"mcpServers":{"gemini_web":null}}']:
            self.write(self.ag,raw)
            with self.assertRaises(Problem):self.invoke()
            self.assertEqual(raw,self.ag.read_bytes())
        self.write(self.ag,b'{}')
        for raw in [b'not toml',b'[mcp_servers.gemini_web]\ncommand="other"',b'mcp_servers=42']:
            self.write(self.codex,raw)
            with self.assertRaises(Problem):self.invoke()
            self.assertEqual(raw,self.codex.read_bytes())

    def test_preserve_changes_to_unrelated_entries(self):
        self.invoke("install","--port","0")
        body=json.loads(self.ag.read_bytes())
        body["new"]=[2]
        body["mcpServers"]["other"]={"command":"new"}
        self.write(self.ag,json.dumps(body).encode())
        self.write(self.codex,self.codex.read_bytes()+b'[mcp_servers.other]\ncommand="new"\n')
        self.invoke('uninstall')
        self.assertEqual(json.loads(self.ag.read_bytes()),{"new":[2],"mcpServers":{"other":{"command":"new"}}})
        self.assertIn('other',tomllib.loads(self.codex.read_text())['mcp_servers'])

    def test_uninstall_refuses_edited_owned_config(self):
        self.invoke()
        d=json.loads(self.ag.read_bytes())
        d["mcpServers"]["gemini_web"]["command"]="custom"
        self.write(self.ag,json.dumps(d).encode())
        before=self.fingerprint()
        with self.assertRaises(Problem): self.invoke("uninstall")
        self.assertEqual(self.fingerprint(),before)

    def test_refuse_skill_collision(self):
        self.write(self.skill,b'custom')
        with self.assertRaises(Problem): self.invoke()
        self.assertEqual(self.skill.read_bytes(),b'custom')
        self.assertFalse(self.codex.exists())

    def test_refuse_runtime_edits(self):
        self.invoke()
        asset=self.base/'extension/background.js'
        self.write(asset,b'local edits')
        for action in ('install','doctor','uninstall'):
            with self.assertRaises(Problem): self.invoke(action)
        self.assertEqual(asset.read_bytes(),b'local edits')

    def test_rollback_write_failure(self):
        self.write(self.ag,b'{"other":5}')
        self.write(self.codex,b'# personal')
        original=storage.replace
        def fail_after_config(path, data):
            if path == self.ag:raise OSError("injected")
            original(path,data)
        with patch.object(storage, "replace", fail_after_config), self.assertRaises(OSError):
            self.invoke()
        self.assertEqual(self.codex.read_bytes(),b'# personal')
        self.assertEqual(self.ag.read_bytes(),b'{"other":5}')
        self.assertFalse(self.skill.exists())
        self.assertFalse((self.base/'extension/connection.json').exists())

    def test_busy_port(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1',0))
            s.listen()
            with self.assertRaises(Problem):
                self.invoke("install","--port",str(s.getsockname()[1]))
        self.assertFalse(self.codex.exists())

    def test_unbound_account_and_binding(self):
        self.invoke('install','--port','0')
        env={**os.environ, "GEMINI_WEB_HOME":str(self.base)}
        env.pop("CODEX_FEISHU_INSTANCE_NAME",None)
        command=[sys.executable,"-I","-B","-X","utf8",str(self.base/"runtime/gemini/server.py"),"--check"]
        result=subprocess.run(command, env=env, capture_output=True,timeout=10)
        self.assertEqual(json.loads(result.stdout)['reason'],'account_not_bound')
        address="Fixture+account@Example.invalid"
        with patch.object(sys,"stdin",io.StringIO(address+'\n')):
            output=self.invoke("bind","--account-stdin")
        self.assertNotIn(address,output)
        self.assertNotIn(address.lower(),(self.base/"settings.json").read_text().lower())
        with patch.object(sys,"stdin",io.StringIO('other@example.invalid\n')), self.assertRaises(Problem):
            self.invoke("bind","--account-stdin")
        with patch.object(sys,"stdin",io.StringIO('other@example.invalid\n')):
            self.invoke("bind","--account-stdin","--change-account")
        env['CODEX_FEISHU_INSTANCE_NAME']='unlisted'
        result=subprocess.run(command,env=env,capture_output=True,timeout=10)
        self.assertEqual(json.loads(result.stdout)['reason'],'bot_not_enabled')

    def test_pairing_is_private_and_default_manifest_scoped(self):
        output=self.invoke("install","--port","0")
        pair=json.loads((self.base/"extension/connection.json").read_bytes())
        for p in [self.codex,self.ag,self.skill,self.base/"install.json",self.base/"settings.json"]:
            self.assertNotIn(pair['token'].encode(),p.read_bytes())
        self.assertNotIn(pair['token'],output)
        manifest=json.loads((self.base/"extension/manifest.json").read_bytes())
        self.assertEqual(manifest['host_permissions'],['https://gemini.google.com/*'])
        self.assertFalse(set(manifest['permissions']) & {'cookies','tabs','debugger'})
        self.assertNotIn('web_accessible_resources', manifest)

    def test_pairing_per_install_and_no_silent_expansion(self):
        self.invoke('install','--port','0')
        path=self.base/'extension/connection.json'
        initial=json.loads(path.read_bytes())
        with self.assertRaises(Problem): self.invoke('install','--transport','browser-control')
        self.invoke('uninstall')
        self.invoke('install','--port','0')
        self.assertNotEqual(initial['token'],json.loads(path.read_bytes())['token'])

    def test_stale_account_fails_before_any_transport_call(self):
        with patch.object(local_bridge,'config',return_value={'account':'new','transport':'gemini'}):
            with self.assertRaisesRegex(local_bridge.BridgeError,'restart_required'):
                local_bridge.Transport('old','gemini').request({'cmd':'execute_js'})

    def test_scope_isolated_across_client_account_and_thread(self):
        with patch.dict(os.environ, {"GEMINI_WEB_HOME":str(self.base),"CODEX_FEISHU_INSTANCE_NAME":"",
                                     "GEMINI_WEB_CONTEXT":"","CODEX_THREAD_ID":"thread-1",
                                     "GEMINI_WEB_CLIENT":"codex"}):
            import server
            with patch.object(server,'OWNER',''),patch.object(server,'ACCOUNT','test1'):
                first=server.scope()
                self.assertEqual(server.scope(),first)
                os.environ['GEMINI_WEB_CLIENT']='antigravity'
                second=server.scope()
                os.environ['CODEX_THREAD_ID']='thread-2'
                third=server.scope()
                server.ACCOUNT='test2'
                self.assertEqual(len({first,second,third,server.scope()}),4)

if __name__=="__main__":
    unittest.main()
