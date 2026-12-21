# Gemini Web Bridge

让 **Codex 和 Antigravity（反重力）** 在本机调用你已登录的 Gemini 网页。你在客户端提出任务，MCP 把指定的原文交给 Gemini，再把第一份回复或文件带回本机。

这是日常使用的 Gemini Web MCP 1.4.1 和 Codex Browser Control 0.7.0 的独立分发版。仓库内含两个 MCP 的源码、浏览器扩展、配套 Skill、安装器和测试。无需飞书、Bot、其他 GitHub 项目或 Gemini API Key。每台电脑单独配对，使用自己的 Google 账号。

## 把这段发给你的 Agent

> 请阅读 https://github.com/yuanzhejiang669-jpg/gemini-web-bridge 的 README 和 AGENTS.md，在我的电脑上为 Codex 和 Antigravity 安装 Gemini 网页模式。先检查 Python、Node.js 和已有配置，预览后安装。保留其他 MCP 和 Skill。告诉我需要加载的扩展目录，让我自己在本机绑定邮箱、登录 Gemini。然后运行 doctor --live 验证，不要提交问题。未完成的步骤请具体说明。

如果还要像原部署一样在两个客户端中使用独立的通用浏览器工具，把「Gemini 网页模式」改成「完整 Browser Control 模式，我同意使用具有全部网站访问权限的扩展」。两个选项都在此仓库。

| 选择 | 客户端可见的 MCP | 浏览器权限 |
| --- | --- | --- |
| Gemini 网页模式（默认） | `gemini_web`，内置 Browser Control 传输服务 | 限定 `gemini.google.com`，执行随扩展打包的固定页面函数 |
| 完整 Browser Control 模式 | `gemini_web` 和 `codex_browser_control` | 原通用扩展可访问所有网站、标签页、Cookie 和调试器。仅在可信个人环境按需启用 |

**两种模式都要加载一次扩展。每台电脑只选一种模式，只在一个浏览器配置中加载。** 默认模式可完成 Gemini 网页问答、续聊、文本和 SVG 取回。通用浏览器自动化需要完整模式。各模式的必需文件都在这里。

## Windows 快速安装

1. [下载 ZIP](https://github.com/yuanzhejiang669-jpg/gemini-web-bridge/archive/refs/heads/main.zip) 并完整解压，在包含 `setup.py` 的目录打开 PowerShell。也可用 Git 克隆。准备好 Edge 或 Chrome、[Python 3.11 以上](https://www.python.org/downloads/windows/) 和 [Node.js 22 以上](https://nodejs.org/en/download)。常规网页模式无需运行 npm 或 pip。
2. 使用下面的命令预览，选择一个安装方式。依赖已齐时可以双击 `install.cmd` 安装默认模式。缺依赖时可明确选择 `.\install.ps1 -InstallMissing` 由 Windows 包管理器补装，按提示确认。安装器不会关闭或重启客户端。

```powershell
# 检查默认模式将修改哪些文件
.\install.ps1 -DryRun

# 选项一，只用 Gemini 网页
.\install.ps1

# 选项二，同时启用通用浏览器 MCP。选择此项时跳过上面那条安装命令
.\install.ps1 -Transport browser-control -DryRun
.\install.ps1 -Transport browser-control
```

3. 双击 **`bind.cmd`**，在本机终端输入 Gemini 中显示的 Google 邮箱。不要在聊天中提供邮箱、密码、验证码或 Cookie。绑定只保存规范化邮箱的 SHA-256 摘要，并在每次网页操作前核对。邮箱摘要依然是个人信息，请勿分享安装目录。
4. 打开 `edge://extensions` 或 `chrome://extensions`，开启「开发人员模式」，点击「加载解压缩的扩展」，选择安装器打印的 **扩展目录**。可复制下方路径到选择框。仓库里的源码目录缺少这台电脑的配对信息。

```text
%USERPROFILE%\.gemini-web-bridge\extension
```

5. 用同一浏览器打开 [Gemini 定位页](https://gemini.google.com/app#codex-gemini)，登录绑定的账号并保留这个标签页。多账号时打开对应的 `/u/数字/app#codex-gemini`，仅保留一个定位页。重新打开 Codex 和 Antigravity。
6. 双击 `doctor.cmd` 或执行 `.\install.ps1 -Action doctor -Live`。看到「网页已连接，账号匹配」后，在目标客户端输入「只调用 gemini_status 检查是否就绪，不发问题」。应返回 `ready: true`。离线检查通过只代表安装和 MCP 启动正常。

### PowerShell 脚本无法运行时

无需修改执行策略。依赖装好后在解压目录逐条运行。Windows 上也可以把 `python` 换成 `py -3`。

```powershell
python -I -B -X utf8 setup.py install --dry-run
python -I -B -X utf8 setup.py install
python -I -B -X utf8 setup.py bind
# 本人完成步骤 4、5 后验证
python -I -B -X utf8 setup.py doctor --live
```

完整模式在两条 `install` 命令后都加 `--transport browser-control`。仅装一个客户端时用 `--clients codex` 或 `--clients antigravity`。默认给两个客户端注册。已安装后再选另一个客户端会追加注册。非 Windows 用户可用 `python3` 执行相同命令，当前测试平台是 Windows。

## 使用示例

| 在客户端对 Agent 说 | 预期行为 |
| --- | --- |
| 用 Gemini 网页问「为什么黄昏的云是橙色的？」 | 在后台打开新会话，只提交引号里的问题，取回第一份回复 |
| 接着刚才的 Gemini 话题问「那阴天呢？」 | 用 `continue` 接续最近核对过的会话，校验上一轮 ID |
| 看一下这个工作区最近用过的 Gemini 对话 | 从本机索引读取历史，不向 Gemini 发问题 |
| 让 Gemini 分别回答这三个独立问题 | 每个问题单独排队，最多同时处理五项，同一网页会话串行 |

默认新话题。需要续聊时请明确说出来。网页可能短暂切到前台以确认发送，随后尝试恢复原标签页。请勿编辑正在由工具处理的后台草稿。

## 常见问题

| 现象或状态 | 处理方法 |
| --- | --- |
| `account_not_bound` | 在个人终端执行 `bind.cmd`。切换账号前先结束任务，再执行 `python setup.py bind --change-account` 并重启客户端 |
| `extension_offline` / `open_gemini` | 确认加载了安装目录中的扩展，打开定位页，单击扩展图标，再运行 `doctor --live`。服务按需启动，空闲时断开正常 |
| `login` / `account` / `verification` | 在目标浏览器中核对账号并由本人完成登录或验证。检查网页能否显示当前账号邮箱 |
| `choose_browser` / `pin_changed` | 仅让一个浏览器配置启用此扩展，保留一个定位页 |
| `bridge_auth` / `port_in_use` | 检查扩展目录。端口冲突时重跑 `python setup.py install --port 0`，重新加载扩展、重启客户端 |
| `bridge_tab` / `mode_loading` / `page_timeout` | 确认网页正常加载，检查账号、语言和模型选择器。网页改版可能需要更新适配器 |
| `unconfirmed_check_tab` / `uncertain` | 先查原任务和网页，防止重复提交。重试保留原 `request_id` |
| 配置冲突 | 原配置会保留。确认冲突项的用途，必要时仅安装另一个客户端。请勿直接覆盖整个配置文件 |
| 客户端里看不到工具 | 在客户端核对实际 MCP 配置路径和工作区信任状态。重新加载 MCP 或重启。自定义启动器可能使用独立配置 |

## 更新、卸载与数据

- 下载新版解压后重跑 `install`，保留配对信息、原有客户端和安装模式。浏览器扩展需要点「重新加载」。升级前结束当前任务。
- 切换模式时，先在浏览器中移除旧扩展，再在原项目目录执行 `python setup.py uninstall`，重新选择安装模式并绑定。`uninstall --dry-run` 可预览。安装器仅移除自己登记且未被改写的文件和配置项。
- 运行目录为 `~/.gemini-web-bridge/`。任务队列、会话对应关系、回复文件在 `data/` 中。卸载会保留这些个人数据、空目录、安装锁和额外安装的依赖。已发送内容仍受 Google 账号和网页历史设置管理。
- 仅分发本仓库的公开链接。不要分享运行目录、浏览器配置、任务数据库或截图里的登录信息。

## 能力范围

网页桥支持**用户授权的纯文本任务**以及网页回复的 Markdown、纯文本、单个代码块和经过校验的静态 SVG。网页富文本转 Markdown 可能改变排版。没有开放通用文件上传、读取全部 Gemini 历史或自动生成图片下载。实际模型、额度和验证流程由登录的网页决定。不会自动改写任务、切换模型重试或绕过验证。网页结构变化可能影响识别。

[部署细节与验证方法](docs/deployment.md) · [给 Agent 的安装说明](AGENTS.md) · [配套 Skill](skills/gemini-web/SKILL.md) · [Browser Control 独立组件](codex-browser-control-mcp/README.md)

配置参考：[Codex MCP](https://developers.openai.com/codex/mcp/)、[Codex Skills](https://developers.openai.com/codex/skills/)、[Antigravity MCP](https://antigravity.google/docs/mcp/)、[Antigravity 自定义配置](https://antigravity.google/docs/customization-discovery/)、[Chrome 扩展加载](https://developer.chrome.com/docs/extensions/get-started/tutorial/hello-world)。
