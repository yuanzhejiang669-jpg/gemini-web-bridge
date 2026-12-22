"""Explicit source allow-list. Per-install secrets never come from the checkout."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
from storage import Problem, json_bytes, read, require, strict_object

ROOT = Path(__file__).resolve().parents[1]
BC = "codex-browser-control-mcp"
COMMON = ("gemini/server.py", "gemini/page.js", "gemini/local_bridge.py", "gemini/assets.py",
          "gemini/capacity.py", "gemini/launcher.py", "gemini/feedback.py")
SAFARI = COMMON + ("gemini/safari.py", "gemini/safari.js")
PUBLIC = COMMON + (BC + "/src/server.mjs", BC + "/src/snapshot-cache.mjs", BC + "/src/workflow.mjs", BC + "/LICENSE")
OPTIONAL = ("gemini/browser_control.py", BC + "/package.json", BC + "/package-lock.json",
            BC + "/vendor/generic_simphtml_bridge.py", BC + "/vendor/generic_simphtml.py")
FOCUSED = ("manifest.json", "background.js", "popup.html", "popup.js")
FULL = FOCUSED + ("content.js", "config.js")
KNOWN = {"runtime/" + name for name in PUBLIC + OPTIONAL + SAFARI} | {"extension/" + name for name in FULL} | {
    "extension/bridge-token.local.js", "extension/page-entry.js", "extension/connection.json", "extension/pairing.js"}


def node_path():
    exe = shutil.which("node")
    require(exe, "请安装 Node.js 22 或更高版本并重新打开终端。")
    exe = Path(exe).resolve()
    require(os.name != "nt" or exe.suffix.lower() == ".exe", "需要真正的 node.exe。")
    result = subprocess.run([str(exe), "--version"], capture_output=True, timeout=10,
                            env={k:v for k,v in os.environ.items() if k.upper() not in ("NODE_OPTIONS","NODE_PATH")})
    match = re.match(rb"v(\d+)\.", result.stdout)
    require(result.returncode == 0 and match and int(match[1]) >= 22, "需要 Node.js 22 或更高版本。")
    return str(exe)


def port_number(preferred):
    port = 18796 if preferred is None else preferred
    require(port == 0 or 1024 <= port <= 65535, "端口需为 1024 至 65535，或 0 自动分配。")
    with socket.socket() as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            require(preferred is None, "端口已被占用，请指定其他端口或使用 --port 0。")
            sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def pairing(base, previous, requested):
    path = base / "extension" / "connection.json"
    if previous:
        raw = read(path)
        require(raw, "本机配对文件缺失，请先核实已有安装。")
        pair = strict_object(raw, path)
        require(type(pair.get("port")) is int and 1024 <= pair["port"] <= 65535 and
                re.fullmatch("[a-f0-9]{64}", str(pair.get("token", ""))), "配对信息无效。")
        if requested is not None and requested != pair["port"]:
            pair["port"] = port_number(requested)
        return pair
    return {"port": port_number(requested), "token": secrets.token_hex(32)}


def sources(transport, pair):
    if transport == "safari":
        return {"runtime/" + name: (ROOT / name).read_bytes() for name in SAFARI}
    full = transport == "browser-control"
    files = {}
    for name in PUBLIC + (OPTIONAL if full else ()):
        files["runtime/" + name] = (ROOT / name).read_bytes()
    directory = ROOT / (BC + "/extension/codex_browser_bridge" if full else "extension")
    for name in FULL if full else FOCUSED:
        files["extension/" + name] = (directory / name).read_bytes()
    files["extension/connection.json"] = json_bytes(pair)
    files["extension/pairing.js"] = (ROOT / "extension/pairing.js").read_bytes()
    if full:
        files["extension/bridge-token.local.js"] = (
            "importScripts('pairing.js');\n"
            "globalThis.CODEX_BROWSER_BRIDGE_PORT = %d;\n" % pair["port"] +
            "globalThis.CODEX_BROWSER_BRIDGE_TOKEN = " + json.dumps(pair["token"]) + ";\n").encode()
        for file in ["extension/manifest.json", "extension/popup.html", "extension/popup.js"]:
            files[file] = files[file].replace(b"18795", str(pair["port"]).encode())
    else:
        files["extension/page-entry.js"] = b"const geminiPage = (\n" + files["runtime/gemini/page.js"] + b"\n);\n"
    require(set(files).issubset(KNOWN), "安装清单校验失败。")
    return files
