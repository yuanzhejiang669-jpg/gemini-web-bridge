"""Local installer and health check for Gemini Web Bridge. Run with Python 3.11+."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if sys.version_info < (3, 11):
    sys.exit("Python 3.11+ required.")
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
from storage import Changes, Problem, digest, install_lock, json_bytes, read, require, strict_object
import clients
import runtime
sys.path.insert(0, str(ROOT / "gemini"))
import launcher

APP = "gemini-web-bridge"
SKILL = Path(".agents/skills/gemini-web/SKILL.md")
VERSION = "2.1.0"
TOOLS = {"gemini_submit", "gemini_result", "gemini_status", "gemini_cancel", "gemini_history",
         "gemini_capabilities", "gemini_select_conversation", "gemini_confirm_research"}


def state(base):
    index = base / "install.json"
    raw = read(index)
    if raw is None:
        return None, None
    data = strict_object(raw, index)
    require(data.get("app") == APP and data.get("schema") == 1 and
            data.get("transport") in {"gemini", "browser-control", "safari"} and
            isinstance(data.get("files"), dict) and set(data["files"]) <= runtime.KNOWN and
            isinstance(data.get("clients"), dict) and set(data["clients"]) <= {"codex","antigravity"},
            f"无法确认安装记录的所有权 {index}")
    return raw, data


def settings(base, info):
    path = base / "settings.json"
    raw = read(path)
    if not info:
        require(raw is None, f"已有其他配置 {path}")
        return None, {"app": APP, "schema": 1, "account": "", "feishu_instances": []}
    require(raw, f"缺少配置 {path}")
    data = strict_object(raw, path)
    require(data.get("app") == APP and data.get("schema") == 1 and
            re.fullmatch("[a-f0-9]{64}|", data.get("account", "!")) and
            data.get("transport") == info["transport"] and isinstance(data.get("node"), str) and
            isinstance(data.get("feishu_instances"), list) and
            all(re.fullmatch(r"[\w-]{1,100}", p) for p in data["feishu_instances"]),
            f"配置有误，请检查 {path}")
    try:
        launcher.validate(data.get("launch"), data["transport"])
    except launcher.LaunchError:
        raise Problem("浏览器启动配置异常。") from None
    return raw, data


def configure(args, cfg, transport):
    safari = transport == "safari"
    if safari:
        require(sys.platform == "darwin", "Safari 模式需要 macOS。")
        require(args.port is None, "Safari 使用本机 Apple Events，无需端口。")
    previous = cfg.get("launch", {})
    # Redirected test homes never auto-start a user's actual browser by default.
    opts = {"browser":"safari" if safari else "auto", "profile":"existing",
            "slot":"", "startup":"manual" if args.home else "auto", "focus":"never" if safari else "fallback",
            **previous}
    for key in opts:
        value = getattr(args,key)
        if value is not None:
            opts[key] = value
    try:
        launcher.validate(opts,transport)
    except launcher.LaunchError:
        raise Problem("请检查浏览器、账号序号和模式。Safari 只支持原浏览器和后台操作。") from None
    cfg.update(transport=transport, node="" if safari else runtime.node_path(), launch=opts)
    try:
        browser, _ = launcher.detect(opts["browser"])
    except launcher.LaunchError:
        browser = "未找到，请在本机安装所选浏览器或使用已连接的扩展"
    print("浏览器", browser, "启动", opts["startup"], "配置", opts["profile"], "临时切换标签", opts["focus"])


def open_browser(base,info):
    _, cfg = settings(base,info)
    require(cfg.get("launch"), "请先运行 install 更新启动参数。")
    try:
        launcher.launch(base, cfg["launch"], foreground=True)
    except launcher.LaunchError as exc:
        raise Problem("无法启动所选浏览器 "+str(exc)) from None
    print("已请求打开 Gemini。需要时请由本人完成登录，不会自动提交问题。")


def register(plan, paths, base, info, selected, transport, remove):
    records = {}
    names = ["gemini_web"]
    if transport == "browser-control":
        names.append("codex_browser_control")
    for client in selected:
        path = paths[client]
        raw = current = read(path)
        previous = (info or {}).get("clients", {}).get(client, {})
        require(not previous or set(previous) == set(names), f"{client} 的托管记录不完整。")
        records[client] = {}
        # Remove the old set in reverse before recreating it. Nested JSON insertion
        # snippets and TOML separators are thereby reversible even with two servers.
        if previous:
            for name in reversed(names):
                current, _ = clients.edit(client, current, path, previous[name], None, name)
        if not remove:
            for name in names:
                entry = clients.server(client, base, Path(sys.executable), name)
                current, record = clients.edit(client, current, path, None, entry, name)
                records[client][name] = record
        plan.add(path, raw, current)
    return records


def apply(args, home, base, paths, before, info):
    remove = args.command == "uninstall"
    if remove and not info:
        print("没有此安装器管理的配置。")
        return
    transport = getattr(args, "transport", None) or (info or {}).get("transport", "gemini")
    if getattr(args,"browser",None) == "safari":
        require(args.transport in (None,"safari"),"Safari 使用独立模式，不能与 Chromium 扩展混用。")
        transport = "safari"
    require(not info or transport == info["transport"], "切换扩展权限前请卸载原扩展并运行 uninstall。")
    selected = list((info or {}).get("clients", {}))
    if not remove:
        requested = args.clients or (None if selected else "both")
        for client in paths:
            if requested in ("both", client) and client not in selected:
                selected.append(client)
    cfg_raw, cfg = settings(base, info)
    old_files = (info or {}).get("files", {})
    files = {}
    plan = Changes()
    if not remove:
        configure(args, cfg, transport)
        pair = None if transport == "safari" else runtime.pairing(base, info, args.port)
        files = runtime.sources(transport, pair)
        if transport == "browser-control":
            print("完整模式会额外注册 codex_browser_control，扩展可访问所有网站、标签页、Cookie 和调试器。")
    for rel in sorted(set(old_files) | set(files)):
        path = base / rel
        raw = read(path)
        require(raw is None or digest(raw) == old_files.get(rel),
                f"文件未托管或已被修改，保留现状 {path}")
        plan.add(path, raw, files.get(rel))
    skill_path = home / SKILL
    skill = read(skill_path)
    require(skill is None or digest(skill) == (info or {}).get("skill"), f"已有其他 Skill 或内容已改变 {skill_path}")
    if not remove and not info and skill_path.parent.exists():
        require(not any(skill_path.parent.iterdir()), f"Skill 目录已有内容 {skill_path.parent}")
    desired = None if remove else (ROOT / "skills/gemini-web/SKILL.md").read_bytes()
    plan.add(skill_path, skill, desired)
    records = register(plan, paths, base, info, selected, transport, remove)
    if remove:
        require(set(cfg) - {"launch"} == {"app","schema","account","node","transport","feishu_instances"},
                "settings.json 包含自定义字段，请先保留这些设置。")
    plan.add(base / "settings.json", cfg_raw, None if remove else json_bytes(cfg))
    after = None if remove else json_bytes({
        "app": APP, "schema": 1, "version": VERSION, "transport": transport,
        "skill": digest(desired), "clients": records, "files": {rel:digest(body) for rel, body in files.items()}})
    plan.add(base / "install.json", before, after)
    plan.commit(args.dry_run)
    if args.dry_run:
        print("预览完成。实际写入 0 个文件。")
    elif remove:
        print("已移除托管文件和客户端配置。保留个人数据、浏览器配置、安装锁和非托管文件。")
        if transport != "safari": print("请在浏览器中移除对应扩展。")
        print("数据目录", base / "data")
    else:
        print("安装完成" if plan.plan else "已是当前版本，无需改动。")
        print("客户端", ", ".join(selected))
        if transport == "safari":
            print("Safari 模式不需要扩展。请在 Safari 开发者设置允许来自 Apple 事件的 JavaScript。")
        else:
            print("扩展目录", base / "extension")
        if not cfg["account"]:
            print("请在本机运行 python3 setup.py bind 或 Windows 下的 bind.cmd 绑定自己的 Google 邮箱。")
        if transport != "safari":
            print("请仅在选定的浏览器配置中加载或重新加载扩展。独立配置可先运行 setup.py open。")
        print("登录",launcher.landing(cfg["launch"]))
        print("重启客户端后运行 gemini_status，或执行 python setup.py doctor --live。")


def bind(args, base, info):
    raw, cfg = settings(base, info)
    if args.account_stdin:
        address = sys.stdin.readline()
    else:
        require(sys.stdin.isatty(), "请由本人在终端运行 bind.cmd 或 python setup.py bind。")
        address = getpass.getpass("输入登录 Gemini 的 Google 邮箱（不回显，不要输入密码） ")
    address = address.strip().lower()
    require(len(address) <= 254 and re.fullmatch(r"[\w.%+-]+@[\w.-]+\.\w+", address, re.ASCII),
            "邮箱格式不正确，未做修改。")
    account = digest(address.encode())
    require(not cfg["account"] or cfg["account"] == account or args.change_account,
            "已绑定不同账号。切换前请结束正在运行的任务，再执行 bind --change-account。")
    cfg["account"] = account
    plan = Changes()
    plan.add(base / "settings.json", raw, json_bytes(cfg))
    plan.commit()
    print("已在本机绑定账号。请重启客户端后运行 gemini_status。")


def check(args, home, base, paths, info):
    _, cfg = settings(base, info)
    safari = info["transport"] == "safari"
    if safari:
        require(sys.platform=="darwin" and Path("/usr/bin/osascript").is_file(), "需要 macOS 及 osascript。")
    else:
        require(Path(cfg["node"]).is_file(), "Node.js 路径已变，请重跑 install。")
        require(subprocess.run([cfg["node"], "--version"], capture_output=True, timeout=8).returncode == 0,
                "Node.js 不能启动。")
    required = runtime.sources(info["transport"], None if safari else runtime.pairing(base, info, None))
    require(set(info["files"]) == set(required), "安装内容与当前版本不匹配，请重跑 install。")
    for rel, checksum in info["files"].items():
        raw = read(base / rel)
        require(raw and digest(raw) == checksum, f"文件已更改或缺失 {base / rel}")
        require(raw == required[rel], f"本地已安装文件与此版本不同，请先运行 install。文件 {rel}")
    skill = read(home / SKILL)
    require(skill and digest(skill) == info["skill"], "Skill 已更改或缺失。")
    for client, records in info["clients"].items():
        path = paths[client]
        raw = read(path)
        for name, record in records.items():
            clients.edit(client, raw, path, record, record["entry"], name)
            entry = record["entry"]
            require(entry == clients.server(client, base, entry["command"], name), f"{client} 启动参数异常。")
            require(Path(entry["command"]).is_file(), "Python 路径失效，请重新安装。")
    print("安装文件、Skill、客户端配置检查通过。")
    entry = next(iter(info["clients"].values()))["gemini_web"]["entry"]
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","WINDIR","USERPROFILE","LOCALAPPDATA","APPDATA","HOME","TMP","TEMP","PATH"}}
    env.update(entry["env"])
    def run(extra, body=b""):
        return subprocess.run([entry["command"], *entry["args"], *extra], capture_output=True, input=body,
                              env=env, timeout=35, cwd=base)
    request = [{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}},
               {"jsonrpc":"2.0","method":"notifications/initialized"},
               {"jsonrpc":"2.0","id":2,"method":"tools/list"}]
    response = run([], "".join(json.dumps(m) + "\n" for m in request).encode("utf8"))
    answers = [json.loads(line) for line in response.stdout.splitlines()]
    require(response.returncode == 0 and len(answers) == 2 and
            answers[0]["result"]["serverInfo"]["name"] == "gemini_web" and
            info["version"] == VERSION == answers[0]["result"]["serverInfo"]["version"] and
            {tool["name"] for tool in answers[1]["result"]["tools"]} == TOOLS, "MCP 启动或工具列表检查失败。")
    print(f"MCP 握手成功，{len(TOOLS)} 个 Gemini 工具可用。")
    print("版本", VERSION, "模式", info["transport"])
    if not safari: print("扩展目录", base / "extension")
    print("账号已绑定。" if cfg["account"] else "尚未绑定账号，请由本人运行 bind。")
    if args.live:
        result = run(["--check"])
        status = json.loads(result.stdout)
        code = status.get("reason", status.get("error","unknown"))
        require(result.returncode == 0 and status.get("ready") is True, f"网页未就绪 {code}，请查看 README 排查表。")
        print("网页已连接，账号匹配。没有提交提示词。")
    else:
        print("未连接浏览器。使用 doctor --live 测试网页。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for action in ("install", "bind", "doctor", "uninstall", "open"):
        child = sub.add_parser(action)
        child.add_argument("--home", type=Path, help="Use an isolated home including both client configs")
        if action in ("install","uninstall"):
            child.add_argument("--dry-run", action="store_true")
        if action == "install":
            child.add_argument("--clients", choices=["both","codex","antigravity"])
            child.add_argument("--transport", choices=["gemini","browser-control","safari"])
            child.add_argument("--browser", choices=["auto","chrome","edge","safari"])
            child.add_argument("--profile", choices=["existing","dedicated"])
            child.add_argument("--startup", choices=["manual","tab","auto"])
            child.add_argument("--focus", choices=["never","fallback"])
            child.add_argument("--account-slot", dest="slot", help="Optional numeric Google tab slot, empty to clear")
            child.add_argument("--port", type=int)
        if action == "bind":
            child.add_argument("--account-stdin", action="store_true", help="Read one address from local stdin")
            child.add_argument("--change-account", action="store_true")
        if action == "doctor":
            child.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    custom = args.home is not None
    home = (args.home or Path.home()).expanduser().absolute()
    # Standard macOS temporary homes may start with the /var -> /private/var alias.
    if sys.platform == "darwin":
        for alias in (Path("/var"), Path("/tmp")):
            target = Path("/private") / alias.name
            if home.is_relative_to(alias) and alias.is_symlink() and alias.resolve() == target:
                home = target / home.relative_to(alias)
                break
    base = home / ".gemini-web-bridge"
    paths = clients.config_paths(home, custom)
    require(not base.resolve().is_relative_to(ROOT) and not ROOT.is_relative_to(base.resolve()),
            "安装数据与源码需使用不同目录。")
    if args.command != "install":
        require((base / "install.json").exists() or args.command == "uninstall", "请先执行 install。")
    if args.command == "uninstall" and not (base / "install.json").exists():
        print("没有此安装器管理的配置。")
        return
    preview = getattr(args, "dry_run", False) or args.command in {"doctor","open"}
    with install_lock(base, preview):
        before, info = state(base)
        if args.command in {"install","uninstall"}:
            apply(args, home, base, paths, before, info)
        elif args.command == "open":
            open_browser(base,info)
        elif args.command == "bind":
            bind(args, base, info)
        else:
            check(args, home, base, paths, info)


if __name__ == "__main__":
    if os.name != "nt":
        os.umask(0o077)
    try:
        main()
    except Problem as exc:
        sys.exit(str(exc))
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, subprocess.SubprocessError):
        sys.exit("无法完成操作。请检查安装记录、文件权限、程序版本或进程是否占用文件。")
    except (KeyboardInterrupt, EOFError):
        sys.exit("已取消。")
