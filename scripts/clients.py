"""Non-destructive MCP registration for Codex and Antigravity."""
import codecs
import json
import os
from pathlib import Path
import tomllib
from storage import Problem, json_bytes, require, strict_object

NAME = "gemini_web"
START = "# >>> gemini-web-bridge (managed)"
END = "# <<< gemini-web-bridge (managed)"


def config_paths(home, custom):
    codex = home / ".codex"
    if not custom and os.getenv("CODEX_HOME"):
        codex = Path(os.environ["CODEX_HOME"]).expanduser().absolute()
    return {"codex": codex / "config.toml",
            "antigravity": home / ".gemini/config/mcp_config.json"}


def server(client, base, python, name=NAME):
    entry = "server.py" if name == NAME else "browser_control.py"
    return {"command": str(python),
            "args": ["-I", "-B", "-X", "utf8", str(base / "runtime/gemini" / entry)],
            "env": {"GEMINI_WEB_HOME": str(base), "GEMINI_WEB_CLIENT": client}}


def load_toml(value, path):
    try:
        data = tomllib.loads(value)
        require(isinstance(data.get("mcp_servers", {}), dict), f"格式不兼容 {path}")
        return data
    except ValueError:
        raise Problem(f"无法合并 TOML，请先检查 {path}。") from None


def toml_edit(raw, path, old, new, name):
    start = START + " " + name
    end = END + " " + name
    original = (raw or b"").decode("utf-8-sig")
    bom = codecs.BOM_UTF8 if (raw or b"").startswith(codecs.BOM_UTF8) else b""
    newline = "\r\n" if "\r\n" in original else "\n"
    data = load_toml(original, path)
    current = data.get("mcp_servers", {}).get(name)
    conflict = f"{path} 存在未托管的 {name} 或已被修改，请先核实。"
    require(current == (old or {}).get("entry"), conflict)
    text = original
    if old:
        block = old["block"]
        require(original.count(block) == 1 and original.count(start) == original.count(end) == 1, conflict)
        left, right = original.split(block)
        if left and right and not left.endswith("\n") and not right.startswith(("\n", "\r")):
            left += newline
        text = left + right
        # No foreign settings may disappear when removing a managed block.
        verify = data["mcp_servers"].pop(name)
        require(verify == old["entry"], conflict)
        if not data["mcp_servers"] and not load_toml(text, path).get("mcp_servers") == {}:
            data.pop("mcp_servers")
        require(data == load_toml(text, path), conflict)
    require(start not in text and end not in text, conflict)
    without = load_toml(text, path)
    require(name not in without.get("mcp_servers", {}), conflict)
    record = None
    if new:
        def literal(value):
            return json.dumps(value, ensure_ascii=False)
        env = ", ".join(f"{k} = {literal(v)}" for k, v in new["env"].items())
        block = newline.join([start, f"[mcp_servers.{name}]",
                              "command = " + literal(new["command"]), "args = " + literal(new["args"]),
                              "env = { " + env + " }", end, ""])
        if text and not text.endswith("\n"):
            block = newline + block
        text += block
        record = {"entry": new, "block": block, "created": old["created"] if old else raw is None}
        target = load_toml(text, path)
        require(target["mcp_servers"].pop(name) == new, f"TOML 配置核对失败 {path}")
        if not target["mcp_servers"] and "mcp_servers" not in without:
            del target["mcp_servers"]
        require(target == without, f"TOML 核对失败 {path}")
    result = bom + text.encode("utf8")
    if old and old["created"] and not result:
        result = None
    return result, record


def key_begin(text, key):
    # Walk just the root object's keys without reformatting unrelated settings.
    decoder = json.JSONDecoder()
    index = text.index("{") + 1
    while True:
        while text[index] in " \t\r\n,":
            index += 1
        name, index = decoder.raw_decode(text, index)
        index = text.index(":", index) + 1
        while text[index].isspace():
            index += 1
        if name == key:
            return index
        _, index = decoder.raw_decode(text, index)


def json_edit(raw, path, old, new, key):
    data = strict_object(raw, path) if raw is not None else {}
    servers = data.get("mcpServers", {})
    require(isinstance(servers, dict), f"mcpServers 格式不兼容 {path}")
    msg = f"{path} 有同名配置或托管项被修改，请先核实。"
    require((old and servers.get(key) == old["entry"]) or (not old and key not in servers), msg)
    preexisting = old["preexisting"] if old else "mcpServers" in data
    created = old["created"] if old else raw is None
    bom = codecs.BOM_UTF8 if (raw or b"").startswith(codecs.BOM_UTF8) else b""
    text = (raw or b"{}\n").decode("utf-8-sig")
    if old and old.get("snippet") and text.count(old["snippet"]) == 1:
        candidate = text.replace(old["snippet"], "", 1)
        try:
            check = strict_object(candidate.encode("utf8"), path)
        except Problem:
            check = None
    else:
        check = None
    if old:
        del servers[key]
        if not servers and not preexisting:
            data.pop("mcpServers")
        # If the user has reformatted JSON, preserve all current unrelated fields.
        text = candidate if check == data else json_bytes(data).decode("utf8")
    if not new:
        return (None if created and not data else bom + text.encode("utf8")), None
    newline = "\r\n" if "\r\n" in text else "\n"
    if "mcpServers" in data:
        obj = servers
        pos = key_begin(text, "mcpServers") + 1
        name, value, prefix = key, new, "    "
    else:
        obj = data
        pos = text.index("{") + 1
        name, value, prefix = "mcpServers", {key: new}, "  "
    formatted = json.dumps(value, ensure_ascii=False, indent=2).replace("\n", newline + prefix)
    snippet = newline + prefix + json.dumps(name) + ": " + formatted + ("," if obj else newline)
    out = bom + (text[:pos] + snippet + text[pos:]).encode("utf8")
    data.setdefault("mcpServers", {})[key] = new
    require(strict_object(out, path) == data, f"JSON 核对失败 {path}")
    return out, {"created": created, "preexisting": preexisting, "snippet": snippet, "entry": new}


def edit(client, raw, path, old, new, name=NAME):
    if old:
        require(old["path"] == str(path), f"客户端路径已改变，请核对 {path}")
    result, record = (toml_edit if client == "codex" else json_edit)(raw, path, old, new, name)
    if record:
        record["path"] = str(path)
    return result, record
