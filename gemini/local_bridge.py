"""Per-user transport for the bundled Codex Browser Control server."""
import atexit
import hmac
import secrets
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
import launcher

HOME = Path(os.environ.get("GEMINI_WEB_HOME") or Path.home() / ".gemini-web-bridge").resolve()
ROOT = Path(__file__).resolve().parents[1]
_LOCK = threading.Lock()
_proc = None


class BridgeError(Exception):
    """Constant codes only. Never surface the request, account or pairing token."""


def config():
    try:
        cfg = json.loads((HOME / "settings.json").read_text("utf-8-sig"))
        if cfg.get("app") != "gemini-web-bridge" or cfg.get("schema") != 1:
            raise ValueError()
        if not re.fullmatch(r"[0-9a-f]{64}|", cfg["account"]):
            raise ValueError()
        bots = cfg.get("feishu_instances", [])
        if not isinstance(bots, list) or not all(re.fullmatch(r"[\w-]{1,100}", p) for p in bots):
            raise ValueError()
        if cfg.get("transport") not in ("gemini", "browser-control", "safari"):
            raise ValueError()
        if cfg["transport"] == "safari" and not cfg.get("launch"):
            raise ValueError()
        launcher.validate(cfg.get("launch"), cfg["transport"])
        return cfg
    except FileNotFoundError:
        return {"account": "", "transport": "gemini", "missing": True}
    except (ValueError, OSError, KeyError, AttributeError, TypeError, launcher.LaunchError):
        return {"account": "", "transport": "gemini", "invalid": True}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise BridgeError("bridge_redirect")


def connection():
    try:
        entry = json.loads((HOME / "extension" / "connection.json").read_text("utf-8"))
        if type(entry["port"]) is not int or not 1024 <= entry["port"] <= 65535:
            raise ValueError()
        if not re.fullmatch(r"[0-9a-f]{64}", entry["token"]):
            raise ValueError()
        return entry
    except (ValueError, OSError, KeyError, TypeError):
        raise BridgeError("pairing_missing") from None


def _stop():
    global _proc
    child, _proc = _proc, None
    if not child:
        return
    try:
        child.stdin.close()
        child.wait(timeout=3)
    except (subprocess.TimeoutExpired, OSError):
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=3)


atexit.register(_stop)


class Transport:
    def __init__(self, account, kind):
        self.account = account
        self.kind = kind
        self.started = ""
        self.family = ""
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.link = None

    def _request(self, body, timeout=14):
        req = urllib.request.Request(
            "http://127.0.0.1:%d/link" % self.link["port"],
            json.dumps(body, ensure_ascii=False).encode(),
            {"Content-Type": "application/json", "x-codex-browser-token": self.link["token"]},
        )
        try:
            with self.http.open(req, timeout=timeout) as res:
                data = json.load(res)["r"]
        except urllib.error.HTTPError as exc:
            raise BridgeError("bridge_auth" if exc.code in (401, 403) else "bridge_http") from None
        except (ValueError, KeyError, TypeError):
            raise BridgeError("bridge_format") from None
        except OSError:
            raise BridgeError("bridge_offline") from None
        if isinstance(data, dict) and data.get("error"):
            raise BridgeError("bridge_tab")
        return data

    def _health(self):
        try:
            nonce = secrets.token_hex(32)
            url = "http://127.0.0.1:%d/gemini-proof/%s" % (self.link["port"], nonce)
            with self.http.open(url, timeout=1.5) as res:
                proof = json.loads(res.read(1024))["proof"]
            expected = hmac.digest(self.link["token"].encode(), ("http:" + nonce).encode(), "sha256").hex()
            if not isinstance(proof, str) or not hmac.compare_digest(proof, expected):
                raise BridgeError("bridge_auth")
            info = self._request({"cmd": "get_health"}, 1.5)
        except (KeyError, ValueError, TypeError, urllib.error.HTTPError):
            raise BridgeError("port_in_use") from None
        except OSError:
            return None
        except BridgeError as exc:
            if str(exc) == "bridge_offline":
                return None
            raise
        if not isinstance(info, dict) or not info.get("geminiTransport"):
            raise BridgeError("port_in_use")
        return info

    def _ensure(self, node):
        global _proc
        with _LOCK:
            info = self._health()
            if info:
                return info
            script = ROOT / "codex-browser-control-mcp" / "src" / "server.mjs"
            if not Path(node).is_absolute() or not Path(node).is_file() or not script.is_file():
                raise BridgeError("runtime_missing")
            if _proc is None or _proc.poll() is not None:
                _stop()
                env = {k: v for k, v in os.environ.items() if k.upper() in {
                    "SYSTEMROOT", "WINDIR", "USERPROFILE", "HOME", "TEMP", "TMP", "PATH"}}
                env.update(GEMINI_WEB_TRANSPORT="1", BROWSER_CONTROL_EXTENSION_HOST="127.0.0.1",
                           BROWSER_CONTROL_EXTENSION_REQUIRE_TOKEN="1",
                           BROWSER_CONTROL_EXTENSION_PORT=str(self.link["port"]),
                           BROWSER_CONTROL_EXTENSION_TOKEN=self.link["token"])
                try:
                    _proc = subprocess.Popen([node, str(script)], cwd=ROOT, env=env,
                                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except OSError:
                    raise BridgeError("runtime_missing") from None
            end = time.monotonic() + 6
            while time.monotonic() < end:
                time.sleep(.1)
                info = self._health()
                if info:
                    return info
            raise BridgeError("bridge_offline")

    def bootstrap(self):
        """Start a missing browser or open one anchor, only before read-only discovery."""
        cfg = config()
        if not self.account or self.account != cfg["account"] or self.kind != cfg["transport"]:
            raise BridgeError("restart_required")
        opts = cfg.get("launch", {})
        if opts.get("startup") not in ("tab","auto"):
            return
        if self.link is None:
            self.link = connection()

        def connected():
            report = self._ensure(cfg.get("node", ""))
            if report.get("sockets", 0) > 1:
                raise BridgeError("choose_browser")
            family = report.get("browserFamily")
            if family in ("edge","chrome"):
                if opts["browser"] not in ("auto",family):
                    raise BridgeError("wrong_browser")
                self.family = family
            return report

        def found(h):
            return h.get("sockets") == 1 and any(
                launcher.is_app(s.get("url"), opts["slot"]) for s in h.get("sessions", []))

        def observe(h, seconds, predicate):
            deadline = time.monotonic() + seconds
            while not predicate(h) and time.monotonic() < deadline:
                time.sleep(.16)
                h = connected()
            return h

        try:
            health = connected()
            if found(health):
                return
            with launcher.gate(HOME) as handle:
                health = connected()
                if found(health):
                    return
                if not health.get("sockets"):
                    # Allow an already-running browser's worker to reconnect first.
                    health = observe(health, 8 if opts["startup"]=="tab" else 2.3, lambda h:h.get("sockets"))
                if found(health):
                    return
                # A fresh extension announces its tab list immediately after pairing.
                if health.get("sockets") and not health.get("sessions"):
                    health = observe(health, .4, lambda h:h.get("sessions"))
                if found(health):
                    return
                if health.get("anchorSupported"):
                    if launcher.claim(handle, opts, "anchor"):
                        response = self._request({"cmd":"gemini_anchor","slot":opts["slot"]}, 8)
                        if not isinstance(response, dict) or type(response.get("opened")) is not bool:
                            raise BridgeError("reload_extension")
                        self.started = "tab" if response["opened"] else "connected"
                elif self.kind == "browser-control" and health.get("sockets") and health.get("sessions"):
                    # Existing full extension, already authenticated. Only route tabs.create.
                    route = next((s["id"] for s in health["sessions"] if s.get("type")=="ext_ws"), None)
                    if not route:
                        raise BridgeError("open_gemini")
                    if launcher.claim(handle, opts, "anchor"):
                        self._request({"cmd":"execute_js","sessionId":str(route),"timeout":6,
                                       "code":{"cmd":"tabs","method":"create","active":False,
                                               "url":launcher.landing(opts)}}, 8)
                        self.started = "tab"
                else:
                    if opts["startup"] == "tab":
                        raise BridgeError("extension_offline" if not health.get("sockets") else "reload_extension")
                    if launcher.claim(handle, opts, "launch"):
                        launcher.launch(HOME, opts)
                        self.started = "browser"
                health = observe(health, 12, found)
                if not health.get("sockets"):
                    raise BridgeError("extension_offline")
                if not found(health):
                    raise BridgeError("open_gemini")
                launcher.resolved(handle)
                self.started = self.started or "connected"
        except launcher.LaunchError as exc:
            raise BridgeError(str(exc)) from None
        except OSError:
            raise BridgeError("browser_start_failed") from None

    def request(self, body):
        # The active identity and the installed transport must still match after a rebind.
        cfg = config()
        if not self.account or self.account != cfg["account"] or self.kind != cfg["transport"]:
            raise BridgeError("restart_required")
        first = self.link is None
        if first:
            self.link = connection()
        if first or body.get("cmd") == "find_session":
            health = self._ensure(cfg.get("node", ""))
            deadline = time.monotonic() + 8
            while (not health.get("sockets") or not health.get("sessions")) and time.monotonic() < deadline:
                time.sleep(.2)
                health = self._health() or {}
            if not health.get("sockets"):
                raise BridgeError("extension_offline")
            if health["sockets"] > 1:
                raise BridgeError("choose_browser")
        # A future read can restore transport. An ambiguous action is never replayed.
        try:
            return self._request(body)
        except BridgeError as exc:
            if str(exc) in {"bridge_offline", "bridge_auth", "bridge_http"}:
                self.link = None
            raise
