"""Open only the fixed Gemini landing page. Never copy a profile or close a browser."""
import contextlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import threading
import tempfile
import time
from urllib.parse import urlsplit

SITE = "https://gemini.google.com"
_LOCK = threading.Lock()


class LaunchError(Exception):
    pass


def validate(options, transport):
    if options is None:
        return
    if not isinstance(options, dict) or set(options) != {"browser", "startup", "profile", "slot", "focus"}:
        raise LaunchError("invalid_launch_config")
    safari = transport == "safari"
    if (options["browser"] not in (("safari",) if safari else ("auto", "edge", "chrome"))
            or options["startup"] not in ("auto", "tab", "manual")
            or options["profile"] not in (("existing",) if safari else ("existing", "dedicated"))
            or options["focus"] not in (("never",) if safari else ("never", "fallback"))
            or not isinstance(options["slot"], str) or not re.fullmatch(r"[0-9]*", options["slot"])):
        raise LaunchError("invalid_launch_config")


def start_path(options):
    slot = (options or {}).get("slot", "")
    if not isinstance(slot, str) or not re.fullmatch(r"[0-9]*", slot):
        raise LaunchError("invalid_launch_config")
    return ("/u/" + slot if slot else "") + "/app"


def landing(options):
    return SITE + start_path(options) + "#codex-gemini"


def is_app(url, slot=""):
    if not isinstance(url, str):
        return False
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    prefix = "/u/" + slot + "/" if slot else r"/(?:u/[0-9]+/)?"
    return (u.scheme == "https" and u.netloc == "gemini.google.com" and
            re.fullmatch(prefix + r"app(?:/[\w-]+)?/?", u.path) is not None)


def candidates(name, platform=None):
    platform = platform or sys.platform
    if platform == "darwin":
        if name == "safari":
            return [Path("/Applications/Safari.app/Contents/MacOS/Safari")]
        app = "Google Chrome" if name == "chrome" else "Microsoft Edge"
        return [d / (app + ".app") / "Contents" / "MacOS" / app
                for d in (Path("/Applications"), Path.home() / "Applications")]
    if name not in ("chrome","edge"):
        return []
    if platform == "win32":
        rel = "Google/Chrome/Application/chrome.exe" if name == "chrome" else "Microsoft/Edge/Application/msedge.exe"
        env = browser_env()
        return [Path(env[k]) / rel for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
                if env.get(k) and Path(env[k]).is_absolute()]
    bins = ("google-chrome", "google-chrome-stable", "chromium") if name == "chrome" else ("microsoft-edge", "microsoft-edge-stable")
    return [Path("/usr/bin") / n for n in bins]


def detect(requested, platform=None):
    platform = platform or sys.platform
    order = ("edge", "chrome") if platform == "win32" else ("chrome", "edge")
    if requested not in ("auto", "edge", "chrome", "safari"):
        raise LaunchError("invalid_launch_config")
    for name in (order if requested == "auto" else (requested,)):
        for path in candidates(name, platform):
            if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
                return name, path
    raise LaunchError("browser_not_found")


def preferred(home):
    path = home / "last-browser"
    try:
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= 10:
            name = path.read_text("ascii")
            if name in ("chrome","edge"):
                return name
    except (OSError,UnicodeError):
        pass
    return "auto"


def remember(home, name):
    # Remember only a browser family, never tab URLs or profile credentials.
    if name not in ("chrome","edge") or name==preferred(home):
        return
    path = home / "last-browser"
    try:
        if path.is_symlink() or (path.exists() and preferred(home)=="auto"):
            return
        with tempfile.NamedTemporaryFile(dir=home,prefix=".browser-choice-",delete=False) as temp:
            temp.write(name.encode("ascii"))
        try:
            os.replace(temp.name,path)
        finally:
            Path(temp.name).unlink(missing_ok=True)
    except OSError:
        pass  # An unwritable preference may not fail a successful read.


def command(home, options, foreground=False):
    requested = options["browser"]
    name, exe = detect(preferred(home) if requested=="auto" else requested)
    url = landing(options)
    if name == "safari":
        return ["/usr/bin/open", *([] if foreground else ["-g"]), "-b", "com.apple.Safari", url]
    args = []
    if options["profile"] == "dedicated":
        profile = home / ("browser-" + name)
        if profile.is_symlink() or profile.resolve().parent != home.resolve():
            raise LaunchError("unsafe_profile")
        if profile.exists() and (not profile.is_dir() or
                getattr(profile.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024)):
            raise LaunchError("unsafe_profile")
        args += ["--user-data-dir=" + str(profile), "--no-first-run", "--no-default-browser-check"]
    if not foreground:
        args.append("--start-minimized")
    if sys.platform == "darwin":
        # The isolated profile must not be redirected into the normal running app.
        bundle = exe.parents[2]
        if options["profile"] == "existing":
            return ["/usr/bin/open", *([] if foreground else ["-g"]), "-a", str(bundle), url]
        return ["/usr/bin/open", *([] if foreground else ["-gj"]), "-n", "-a", str(bundle), "--args", *args, url]
    return [str(exe), *args, url]


def browser_env():
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "PATH","HOME","USER","LOGNAME","TMPDIR","TMP","TEMP","WINDIR","SYSTEMROOT","SYSTEMDRIVE",
        "PROGRAMDATA","PROGRAMFILES","PROGRAMFILES(X86)","LOCALAPPDATA","APPDATA","USERPROFILE",
        "DISPLAY","WAYLAND_DISPLAY","XDG_RUNTIME_DIR","DBUS_SESSION_BUS_ADDRESS","LANG","LC_ALL"}}
    # The Feishu desktop isolates its own app data. Passing that directory on
    # would start a different Edge/Chrome profile without the paired extension.
    if sys.platform == "win32" and os.environ.get("CODEX_FEISHU_INSTANCE_NAME"):
        profile = Path(env.get("USERPROFILE", ""))
        native = profile / "AppData" / "Local"
        isolated = native / "CodexFeishuBridgeDesktop" / "runtime-localappdata"
        if profile.is_absolute() and Path(env.get("LOCALAPPDATA", "")) == isolated and native.is_dir():
            env["LOCALAPPDATA"] = str(native)
    return env


def launch(home, options, foreground=False):
    args = command(home, options, foreground)
    env = browser_env()
    kwargs = {}
    if sys.platform == "win32" and not foreground:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 7  # SW_SHOWMINNOACTIVE
        kwargs["startupinfo"] = si
    try:
        p = subprocess.Popen(args, cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, env=env, **kwargs)
        if sys.platform == "darwin" and p.wait(timeout=10):
            raise LaunchError("browser_launch_failed")
    except (OSError, subprocess.SubprocessError):
        raise LaunchError("browser_launch_failed") from None


@contextlib.contextmanager
def gate(home):
    """Serialize only cold starts across clients. Reload state after obtaining this lock."""
    path = home / "launch.lock"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise LaunchError("unsafe_profile")
    with _LOCK, path.open("a+b") as handle:
        if os.fstat(handle.fileno()).st_nlink != 1 or path.is_symlink():
            raise LaunchError("unsafe_profile")
        end = time.monotonic() + 22
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise LaunchError("browser_starting") from None
                time.sleep(.12)
        yield handle


def resolved(handle):
    # Once the new page is confirmed, closing it intentionally must not block the next request.
    handle.seek(0)
    handle.truncate()
    handle.flush()


def claim(handle, options, what):
    """Avoid new windows on simultaneous starts, a login redirect or an unloaded extension."""
    handle.seek(0)
    try:
        last = json.loads(handle.read(512))
        if (last.get("action") == what and last.get("target") == options
                and 0 <= time.time() - last["time"] < 20):
            return False
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    handle.seek(0)
    handle.truncate()
    handle.write(json.dumps(dict(time=time.time(), target=options, action=what)).encode())
    handle.flush()
    return True
