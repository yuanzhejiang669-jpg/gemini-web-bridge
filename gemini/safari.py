"""Dedicated macOS Safari transport. Only the bundled Gemini page operations are exposed."""
import json
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

import launcher
import local_bridge
from local_bridge import BridgeError

_HERE = Path(__file__).resolve().parent
_RUN = secrets.token_hex(16)
_LOCK = threading.RLock()
_OWNED = set()
_ALLOWED = frozenset("""
    probe inspect reusable abandon reattach loaded configure prepare send accepted
    close_ok park poll capabilities web_history observe_tab disposable stage_begin
    stage_end stage_chunk stage_clear upload upload_status image_chunk start_research
""".split())


def invoke(command, timeout=18):
    if sys.platform != "darwin":
        raise BridgeError("safari_macos_only")
    try:
        proc = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", str(_HERE / "safari.js")],
            input=json.dumps(command, ensure_ascii=True).encode("ascii"), capture_output=True, timeout=timeout,
            env={"PATH":"/usr/bin:/bin", "HOME":str(Path.home()), "LANG":"en_US.UTF-8"})
        if proc.returncode:
            raise BridgeError("safari_automation_denied" if b"-1743" in proc.stderr else "safari_automation_failed")
        response = json.loads(proc.stdout)
        if not isinstance(response, dict):
            raise ValueError()
        if response.get("error"):
            code = response["error"]
            if code not in ("safari_automation_denied","safari_javascript_denied","safari_automation_failed",
                            "safari_offline","bridge_tab","safari_timeout","safari_window","tab_changed"):
                code = "bridge_tab"
            raise BridgeError(code)
        return response["data"]
    except subprocess.TimeoutExpired:
        raise BridgeError("safari_timeout") from None
    except (OSError, ValueError, KeyError, TypeError):
        raise BridgeError("safari_automation_failed") from None


class SafariTransport:
    def __init__(self, account, options):
        self.account = account
        self.options = options
        self.started = ""
        self.source = (_HERE / "page.js").read_text("utf8")

    def _call(self, action, **fields):
        cfg = local_bridge.config()
        if not self.account or cfg["account"] != self.account or cfg["transport"] != "safari" or cfg.get("launch") != self.options:
            raise BridgeError("restart_required")
        with _LOCK:
            return invoke(dict(action=action, runId=_RUN, owned=sorted(_OWNED), **fields))

    def _visible(self):
        return self._call("list")

    def bootstrap(self):
        if self.options.get("startup") not in ("tab","auto"):
            return
        def found(tabs):
            return any(launcher.is_app(tab["url"], self.options["slot"]) for tab in tabs)
        def scan():
            try:
                return self._visible()
            except BridgeError as exc:
                if str(exc) not in ("safari_offline","safari_window"):
                    raise
                return None
        try:
            if found(scan() or []):
                return
            with launcher.gate(local_bridge.HOME) as lock:
                tabs = scan()
                if found(tabs or []):
                    return
                if tabs is None and self.options["startup"]=="tab":
                    raise BridgeError("safari_offline")
                if launcher.claim(lock, self.options, "safari"):
                    if tabs is None:
                        launcher.launch(local_bridge.HOME, self.options)
                        self.started = "browser"
                    else:
                        self._call("anchor", url=launcher.landing(self.options))
                        self.started = "tab"
                end = time.monotonic() + 12
                while time.monotonic() < end:
                    if found(scan() or []):
                        launcher.resolved(lock)
                        self.started = self.started or "connected"
                        return
                    time.sleep(.3)
                raise BridgeError("open_gemini")
        except launcher.LaunchError as exc:
            raise BridgeError(str(exc)) from None
        except OSError:
            raise BridgeError("safari_automation_failed") from None

    def request(self, body):
        cmd = body.get("cmd")
        if cmd == "find_session":
            return [[str(t["id"]), {"url":t["url"]}] for t in self._visible()
                    if launcher.is_app(t["url"], self.options["slot"])]
        if cmd != "execute_js" or not str(body.get("sessionId","")).isdigit():
            raise BridgeError("bridge_format")
        command = body.get("code")
        if not isinstance(command, dict):
            raise BridgeError("bridge_format")
        target = command.get("tabId", int(body["sessionId"]))
        if type(target) is not int or not 0 < target < 2**53:
            raise BridgeError("bridge_tab")
        if command.get("cmd") == "tabs":
            method = command.get("method")
            if method == "list":
                return {"data":self._visible()}
            if method == "create":
                url = command.get("url", "")
                if (command.get("active") is not False or not launcher.is_app(url, self.options["slot"])
                        or not re.fullmatch(r"https://gemini\.google\.com/(?:u/[0-9]+/)?app(?:/[\w-]+)?", url)):
                    raise BridgeError("bridge_tab")
                with _LOCK:
                    ident = 2**52 + secrets.randbits(51)
                    self._call("create", parent=int(body["sessionId"]), id=ident, url=url)
                    _OWNED.add(ident)
                return {"data":{"id":ident}}
            if method == "remove" and target in _OWNED:
                with _LOCK:
                    self._call("remove", id=target)
                    _OWNED.discard(target)
                return {"data":{"removed":True}}
            raise BridgeError("bridge_tab")
        if command.get("cmd") != "gemini":
            raise BridgeError("bridge_format")
        args = command.get("params", {})
        if (not isinstance(args,dict) or args.get("op") not in _ALLOWED
                or args.get("fingerprint") != self.account
                or (args.get("op") not in ("probe","inspect") and target not in _OWNED)):
            raise BridgeError("bridge_tab")
        return {"data":self._call("page", id=target, params=args, source=self.source,
                                  receipt=secrets.token_hex(16))}
