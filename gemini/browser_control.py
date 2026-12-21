"""Optional stdio entry point for the complete Codex Browser Control MCP."""
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_bridge


def main():
    cfg = local_bridge.config()
    if cfg["transport"] != "browser-control":
        return 1
    try:
        pair = local_bridge.connection()
        # A live port must belong to this exact installation before proxying to it.
        checker = local_bridge.Transport(cfg["account"], cfg["transport"])
        checker.link = pair
        checker._health()
    except local_bridge.BridgeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    script = local_bridge.ROOT / "codex-browser-control-mcp/src/server.mjs"
    env = {key: value for key, value in os.environ.items() if key.upper() in {
        "SYSTEMROOT", "WINDIR", "USERPROFILE", "HOME", "TEMP", "TMP", "PATH",
        "LOCALAPPDATA", "APPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA",
        "BROWSER_CONTROL_BROWSER_PATH", "BROWSER_CONTROL_ALLOWED_BROWSER_PATHS"}}
    env.update(GEMINI_WEB_TRANSPORT="1", GEMINI_WEB_BROWSER_MCP="1",
               BROWSER_CONTROL_EXTENSION_REQUIRE_TOKEN="1", BROWSER_CONTROL_EXTENSION_HOST="127.0.0.1",
               BROWSER_CONTROL_EXTENSION_PORT=str(pair["port"]), BROWSER_CONTROL_EXTENSION_TOKEN=pair["token"])
    return subprocess.call([cfg["node"], str(script)], env=env)


if __name__ == "__main__":
    sys.exit(main())
