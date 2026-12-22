# Gemini Web Bridge 2.1.1

让 **Codex 和 Antigravity（反重力）** 在本机调用你已登录的 Gemini 网页。你在客户端提出任务，MCP 把指定的原文交给 Gemini，再把第一份回复或文件带回本机。

**[下载最新正式版](https://github.com/yuanzhejiang669-jpg/gemini-web-bridge/releases/latest)** · [Mac 安装](#mac-安装) · [使用与进度](docs/usage.md) · [部署细节](docs/deployment.md)

2.1 支持按需启动 Chrome 或 Edge、补开 Gemini 页、独立浏览器配置、MCP 实时进度和可选正文预览。Mac 可用双击安装入口，另提供实验性的 Safari 通道。保留原件上传、动态选模、图片生成与修改、深度研究、网页会话选择和资源调度。

仓库内含两个 MCP 的源码、浏览器扩展、配套 Skill、安装器和测试。无需飞书、Bot、其他 GitHub 项目或 Gemini API Key。每台电脑单独配对，使用自己的 Google 账号。

**2.1.1 更新**　Gemini 将文件主名和 PDF 类型分开显示时，桥接程序会逐件核对。页面同时提供读屏标题和正文时，使用正文核对提问，避免把同一句话读两遍。Windows 飞书桌面版按需启动浏览器时会正确使用已配对的用户配置。[查看五份 PDF 的核验和导出方法](docs/usage.md#核对和导出-pdf)

**从旧版更新**　先结束未完成的任务，解压新版，在新版目录运行 `python setup.py install --dry-run`，核对后运行 `python setup.py install`。安装器保留原有配对、账号和安装模式。Chrome 或 Edge 用户点扩展的「重新加载」。然后重新打开客户端并运行 `python setup.py doctor --live`。如果旧版由其他程序安装，遇到同名配置请先确认来源。不要覆盖原配置。

## 把这段发给你的 Agent

> 请使用此仓库最新正式版，先核对 setup.py 中的版本，再阅读包内 README 和 AGENTS.md。在我的电脑上为 Codex 和 Antigravity 安装 Gemini 网页模式。先检查 Python、Node.js 和已有配置，预览后安装。保留其他 MCP 和 Skill。我用 Windows 或 Mac。优先选择 Chrome 或 Edge，按需启动浏览器和网页。告诉我需要加载的扩展目录，让我本人在本机绑定邮箱、登录 Gemini。然后运行 doctor --live 验证，不要提交问题。未完成的步骤请具体说明。

如果还要像原部署一样在两个客户端中使用独立的通用浏览器工具，把「Gemini 网页模式」改成「完整 Browser Control 模式，我同意使用具有全部网站访问权限的扩展」。两个选项都在此仓库。

| 选择 | 客户端可见的 MCP | 浏览器权限 |
| --- | --- | --- |
| Gemini 网页模式（默认） | `gemini_web`，内置 Browser Control 传输服务 | 限定 `gemini.google.com`，执行随扩展打包的固定页面函数 |
| 完整 Browser Control 模式 | `gemini_web` 和 `codex_browser_control` | 原通用扩展可访问所有网站、标签页、Cookie 和调试器。仅在可信个人环境按需启用 |
| Safari 模式（Mac 实验性） | 仅 `gemini_web`，通过 Apple Events 操作 Safari | 需要本人允许自动化与来自 Apple 事件的 JavaScript，无需 Chrome 扩展 |

**每台电脑选一种模式。** Chrome 和 Edge 的专用与完整模式都需在一个选定配置中加载一次扩展。两者共用 Gemini 网页功能。只调用 Gemini 时推荐专用模式。

## Mac 安装

1. 完整解压正式版。准备 [Python 3.11+](https://www.python.org/downloads/macos/)。Chrome、Edge 模式还需 [Node.js 22+](https://nodejs.org/en/download) 和所选浏览器。安装器会查找 Apple Silicon 和 Intel 常用的安装路径。
2. 双击 `install.command`，按提示选择浏览器和权限，检查预览后再确认。回车默认选独立配置，优先 Chrome。也可以在已确认来源的项目目录运行 `bash install.command`。无需更改系统安全策略。
3. 本人在终端绑定邮箱。Chrome 或 Edge 会打开所选配置，Finder 显示扩展目录。进入 `chrome://extensions` 或 `edge://extensions`，启用开发者模式，加载选中的 `extension` 文件夹，在这个配置里登录 Gemini。独立配置不会复制日常浏览器的登录信息。
4. 回到终端按回车验证。重开 Codex 和 Antigravity，再调用 `gemini_status`。已有的浏览器配对或账号绑定会保留。

**使用 Safari 时**，在安装器里选 5，或运行 `python3 setup.py install --transport safari`。请在 Safari 的「设置 → 高级」显示网页开发者功能，并在开发者设置中允许「来自 Apple 事件的 JavaScript」。首次运行时，macOS 可能要求终端、Codex 或 Antigravity 分别取得自动化权限。此开关影响所有获得相应权限的本机调用方，请只授权可信程序。脚本只对 Gemini 页面调用网页逻辑，只在它创建的后台标签中输入任务。需要浏览器级隔离时选 Chrome 或 Edge 专用模式。[Apple 开发者设置](https://developer.apple.com/documentation/safari-developer-tools/developer-settings)

Safari 通道使用系统 `osascript`，无需 Node、Xcode 或浏览器扩展。推荐先在已登录的普通 Safari 窗口里验证，避免同时打开多个账号。已用真实 WebKit 引擎和模拟 Apple 事件接口做离线验证，尚需在真实 Mac 验证系统授权、窗口行为和实际站点。


## Windows 快速安装

1. 完整解压收到的安装包，在包含 `setup.py` 的目录打开 PowerShell。也可从[项目仓库](https://github.com/yuanzhejiang669-jpg/gemini-web-bridge)获取源码，请先确认版本。准备好 Edge 或 Chrome、[Python 3.11 以上](https://www.python.org/downloads/windows/) 和 [Node.js 22 以上](https://nodejs.org/en/download)。常规网页模式无需运行 npm 或 pip。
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

5. 首次用同一浏览器打开 [Gemini 定位页](https://gemini.google.com/app#codex-gemini)，登录绑定的账号。多账号时可指定 `--account-slot 1`，或在对应的 `/u/数字/app#codex-gemini` 页面仅保留一个定位页。重新打开 Codex 和 Antigravity。后续调用可自动补开入口。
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

完整模式在两条 `install` 命令后都加 `--transport browser-control`。仅装一个客户端时用 `--clients codex` 或 `--clients antigravity`。默认给两个客户端注册。已安装后再选另一个客户端会追加注册。Mac 上可用 `python3` 执行相同命令。

## 浏览器与后台运行

运行 `install` 可重复更新启动选项，未指定的选项会保留。切换后重载 MCP。网页模式下第一次加载扩展、绑定邮箱、登录和网站验证都由本人完成。

| 需求 | 安装参数 |
| --- | --- |
| 自动复用已配对浏览器，关闭后按需启动 | `--startup auto`，普通安装默认 |
| 仅在已运行的浏览器中补开入口 | `--startup tab` |
| 浏览器和定位页都由本人打开 | `--startup manual`，指定 `--home` 隔离安装时默认 |
| 指定 Chrome、Edge，或自动选择 | `--browser chrome`、`--browser edge`、`--browser auto` |
| 日常配置、独立配置 | `--profile existing`、`--profile dedicated`。Safari 只用现有窗口 |
| 禁止发送时临时切到任务页 | `--focus never`。Chromium 默认 `fallback`，Safari 固定 `never` |

例如，在 Windows 上使用独立 Chrome 配置并严格保持后台，可以运行以下命令。Mac 把 `python` 换成 `python3`。

```sh
python setup.py install --browser chrome --profile dedicated --startup auto --focus never --dry-run
python setup.py install --browser chrome --profile dedicated --startup auto --focus never
python setup.py open
```

`open` 用于首次配置或重新登录，会请求显示所选浏览器。日常使用时无需常开终端。连接成功后可最小化，网页有时会限制后台交互。严格后台模式下未确认送达时会停止，避免重发。切换浏览器或配置前，先在旧配置中停用此扩展，再在新配置里加载已安装的扩展。

## 使用示例

| 在客户端对 Agent 说 | 预期行为 |
| --- | --- |
| 用 Gemini 网页问「为什么黄昏的云是橙色的？」 | 在后台打开新会话，只提交引号里的问题，取回第一份回复 |
| 接着刚才的 Gemini 话题问「那阴天呢？」 | 用 `continue` 接续最近核对过的会话，校验上一轮 ID |
| 看一下这个工作区最近用过的 Gemini 对话 | 从本机索引读取历史，不向 Gemini 发问题 |
| 把我选中的三篇 PDF 原件交给 Gemini 比对实验方法 | 逐个核对文件，等网页显示完整的附件集合后才发问题。仍需网页实际支持这些文件 |
| 先看看我的网页提供哪些模型和思考等级 | 在独立后台页读取选择菜单，不提交任何提示词 |
| 用 Gemini 网页生成一张高清示意图，下载原图 | 核对图片工具和可见画质选项，读取完整尺寸下载结果，记录文件、实际像素和字节数 |
| 继续修改刚才那张图，把右侧留白增加一点 | 续接已确认有图片结果的会话。修改其他图片时也可按授权上传原件 |
| 用 Gemini Deep Research 调研这个课题，先让我看计划 | 等网页展示研究计划，由本人确认对应计划后再开始，完成后保存报告正文和可读取的来源链接 |
| 找到 Gemini 网页侧栏里的上周那个话题 | 电脑端按需读取已加载的侧栏列表，选定后核对原会话和末轮。默认历史仍为本地记录 |
| 让 Gemini 分别回答这十二个独立问题 | 独立使用后台标签页，依据资源和网页反馈排队。同一会话始终按顺序发送 |

默认新话题。需要续聊时请明确说出来。网页可能短暂切到前台以确认发送，随后尝试恢复原标签页。请勿编辑正在由工具处理的后台草稿。

### 怎么判断文件和任务是否真正提交

- `not_sent` 表示尚未发送问题。上传文件是单独的网页操作，在点击发送之前 Google 可能已收到部分附件。
- `unknown` 表示点击结果还不能核实。先查原任务和网页，避免重复提交。
- `web_acknowledged` 表示网页里已经出现对应的提问。文件清单会另列输入框的核对证据。只有模型回答后才能进一步判断它读懂了什么。
- `awaiting_confirmation` 表示当前返回的是研究计划。需要确认原计划或放弃本次任务，先不要将计划当成完成的报告。

详见 [八个 MCP 工具和请求示例](docs/usage.md)。

## 常见问题

| 现象或状态 | 处理方法 |
| --- | --- |
| `account_not_bound` | 在个人终端执行 `bind.cmd`。切换账号前先结束任务，再执行 `python setup.py bind --change-account` 并重启客户端 |
| `extension_offline` / `open_gemini` | 确认加载了安装目录中的扩展，打开定位页，单击扩展图标，再运行 `doctor --live`。服务按需启动，空闲时断开正常 |
| `browser_not_found` / `wrong_browser` | 检查浏览器安装位置和已加载扩展的配置。用 `install --browser chrome` 或 `install --browser edge` 改选，随后重载客户端 |
| `reload_extension` | 在扩展管理页重新加载升级后的扩展 |
| `safari_automation_denied` / `safari_javascript_denied` | 检查当前调用方的 macOS 自动化权限和 Safari 开发者设置 |
| `safari_offline` / `safari_window` / `safari_timeout` | 打开普通 Safari 窗口，核对原任务再检查连接。不要自动重发 |
| `login` / `account` / `verification` | 在目标浏览器中核对账号并由本人完成登录或验证。检查网页能否显示当前账号邮箱 |
| `choose_browser` / `pin_changed` | 仅让一个浏览器配置启用此扩展，保留一个定位页 |
| `bridge_auth` / `port_in_use` | 检查扩展目录。端口冲突时重跑 `python setup.py install --port 0`，重新加载扩展、重启客户端 |
| `bridge_tab` / `mode_loading` / `page_timeout` | 确认网页正常加载，检查账号、语言和模型选择器。网页改版可能需要更新适配器 |
| `unconfirmed_check_tab` / `uncertain` | 先用 `gemini_result` 核对原任务。若窗口最小化，恢复该窗口检查原提问，勿重复点击发送 |
| `file_authorization_required` / `private_file` | 只明确指定本次授权给 Google 的文件，避开凭据、密钥、链接和个人配置目录 |
| `upload_not_visible` / `attachment_unverified` / `upload_rejected` | 检查网页上传提示、文件名、大小、格式与账号额度。不要退回纯文本悄悄提交 |
| `attachment_receipt_mismatch` | 问题已回显，但回显附件数量有差异。请检查原网页，无需重发 |
| `original_unavailable` / `original_download_unverified` | 网页没有可验证的完整尺寸下载，或浏览器未能读取原始字节。可在原会话人工核实，工具不交付缩略图 |
| `research_plan_changed` / `research_start_uncertain` | 计划或按钮状态有变化。核对网页，避免重复启动研究 |
| 配置冲突 | 原配置会保留。确认冲突项的用途，必要时仅安装另一个客户端。请勿直接覆盖整个配置文件 |
| 客户端里看不到工具 | 在客户端核对实际 MCP 配置路径和工作区信任状态。重新加载 MCP 或重启。自定义启动器可能使用独立配置 |

## 更新、卸载与数据

- 下载新版解压后重跑 `install`，保留配对信息、原有客户端和安装模式。使用扩展的模式需要点「重新加载」。升级前结束当前任务。
- 切换模式时，先在浏览器中移除旧扩展，再在原项目目录执行 `python setup.py uninstall`，重新选择安装模式并绑定。`uninstall --dry-run` 可预览。安装器仅移除自己登记且未被改写的文件和配置项。
- 运行目录为 `~/.gemini-web-bridge/`。任务队列、会话对应关系、回复文件在 `data/` 中。独立配置位于 `browser-chrome/` 或 `browser-edge/`，含登录状态，卸载时会保留。卸载会保留这些个人数据、空目录、安装锁和额外安装的依赖。已发送内容仍受 Google 账号和网页历史设置管理。
- 仅分发本仓库的公开链接。不要分享运行目录、浏览器配置、任务数据库或截图里的登录信息。

## 能力范围

MCP 支持经授权的任务原文与本地文件原件，网页返回的文本、Markdown、代码、静态 SVG、研究报告和可核验的完整尺寸图片会留在本机。未对提示词设置固定字数上限。网页编辑器如果改变原文，提交前会停止。用户消息的显示格式、缩进、字体和 Markdown 排版可能与网页渲染不同。

文件格式、数量、生成质量、验证码、模型和额度依赖登录的 Google 账号及网页。没有对应控件时会说明限制。附件功能验证的是原件传输和网页回执，不能保证模型逐个解析所有内容。研究报告按能读取的网页正文和来源保存，图表或跨域嵌入内容可能无法完整导出。

本版已用独立 Chrome 验证两种扩展模式，并通过 WebKit 离线页面测试 Safari 适配代码。实机平台为 Windows。正式网页可能因账号、地区和灰度更新而不同。详见 [验证范围](docs/deployment.md)。

[部署细节与验证方法](docs/deployment.md) · [给 Agent 的安装说明](AGENTS.md) · [配套 Skill](skills/gemini-web/SKILL.md) · [Browser Control 独立组件](codex-browser-control-mcp/README.md)

配置参考：[Codex MCP](https://developers.openai.com/codex/mcp/)、[Codex Skills](https://developers.openai.com/codex/skills/)、[Antigravity MCP](https://antigravity.google/docs/mcp/)、[Antigravity 自定义配置](https://antigravity.google/docs/customization-discovery/)、[Chrome 扩展加载](https://developer.chrome.com/docs/extensions/get-started/tutorial/hello-world)。
