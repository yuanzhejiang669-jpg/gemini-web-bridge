#!/bin/bash
# Finder has a minimal PATH. Support Apple Silicon, Intel and the Python.org installer.
set -euo pipefail
cd -P -- "$(dirname -- "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:$PATH"
python=''
for candidate in python3 python3.14 python3.13 python3.12 python3.11; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -I -B -c 'import sys;sys.exit(sys.version_info < (3,11))' 2>/dev/null; then
    python="$(command -v "$candidate")"
    break
  fi
done
if [[ -z "$python" ]]; then
  echo "需要 Python 3.11 或更高版本。请从 https://www.python.org/downloads/macos/ 安装后重新打开此文件。" >&2
  exit 1
fi
bridge() { "$python" -I -B -X utf8 "$PWD/setup.py" "$@"; }
if [[ $# -gt 0 ]]; then
  bridge "$@"
  exit 0
fi
if [[ "$(uname -s)" != Darwin || ! -t 0 ]]; then
  echo "交互安装需要在 Mac 终端运行。命令行预览可使用 bash install.command install --dry-run。" >&2
  exit 1
fi
printf '\nGemini Web Bridge 2.1  ·  Codex + Antigravity\n'
base="$HOME/.gemini-web-bridge"
install=(install)
if [[ ! -e "$base/install.json" ]]; then
  echo "1  Chrome 独立配置（推荐）    2  Edge 独立配置"
  echo "3  Chrome 日常配置           4  Edge 日常配置"
  echo "5  Safari 当前窗口（实验性，需要 Apple 事件权限）"
  read -r -p '选择浏览器。回车自动选择独立配置，优先 Chrome，其次 Edge  ' choice
  case "$choice" in
    '') install+=(--browser auto --profile dedicated) ;;
    1) install+=(--browser chrome --profile dedicated) ;;
    2) install+=(--browser edge --profile dedicated) ;;
    3) install+=(--browser chrome) ;;
    4) install+=(--browser edge) ;;
    5) install+=(--transport safari) ;;
    *) echo "已取消"; exit 1 ;;
  esac
  if [[ "$choice" != 5 ]]; then
    echo "默认只控制 Gemini 网页。完整模式还会提供通用浏览器工具，可访问所有网站、Cookie 和调试器。"
    read -r -p '若确实需要完整权限，请输入 FULL。回车保留默认  ' consent
    if [[ "$consent" == FULL ]]; then install+=(--transport browser-control); fi
  fi
else
  echo "检测到原安装，将保留已选模式、浏览器、账号和客户端。"
fi
bridge "${install[@]}" --dry-run
read -r -p '确认安装以上内容？[y/N] ' consent
case "$consent" in y|Y) ;; *) echo "已取消"; exit 0 ;; esac
bridge "${install[@]}"
bridge doctor
if ! "$python" -I -B -c 'import json,sys;sys.exit(not bool(json.load(open(sys.argv[1]))["account"]))' "$base/settings.json"; then
  bridge bind
fi
if [[ -f "$base/extension/manifest.json" ]]; then
  echo "请在随后打开的配置里进入 chrome://extensions 或 edge://extensions，打开开发者模式，加载 Finder 显示的 extension 目录。升级时点扩展的重新加载。"
  /usr/bin/open -R "$base/extension"
else
  echo "Safari 模式需要在 Safari 高级设置启用网页开发者功能，然后在开发者设置允许来自 Apple 事件的 JavaScript。仅在信任本机调用方时开启。"
fi
bridge open
read -r -p '在选定浏览器登录绑定账号，完成上面操作后按回车，只检查连接  ' ignored
bridge doctor --live
echo "设置完成。请重开客户端，或重载其 MCP 配置。"
