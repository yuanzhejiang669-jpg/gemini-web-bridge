# 部署细节与验证

## 组件和范围

| 目录 | 用途 |
| --- | --- |
| `gemini/` | Gemini Web MCP 2.1，包含浏览器启动、Safari 通道、进度通知、网页交互、分块传输、任务调度、续聊核对、原图与静态 SVG 验证和可选飞书交付源码 |
| `codex-browser-control-mcp/` | Codex Browser Control 0.7.0 的源码快照，包含通用扩展、服务端、独立脚本与测试 |
| `install.command` | Mac 交互式安装和升级入口。也可运行 `bash install.command install --dry-run` |
| `extension/` | 专用扩展、状态弹窗和托管安装的浏览器配对逻辑 |
| `scripts/`、`setup.py` | 安装文件清单、客户端合并、账号绑定、诊断和卸载 |
| `skills/gemini-web/` | Codex 和 Antigravity 共用的原文转达规则 |

原本地部署使用 Browser Control 的 CDP 通道。在本项目选择 `--transport browser-control` 可以得到这条通道，并在客户端单独使用完整浏览器 MCP。默认专用扩展通过同一个 Node 传输服务调用固定页面函数。独立版使用每次安装生成的本机配对信息、独立端口和本人绑定的 Google 账号。没有携带原部署的任何账号白名单、飞书实例、浏览器会话或个人数据。

## 文件与依赖

- 默认安装位置是当前用户的 `~/.gemini-web-bridge`。`runtime/` 保存运行代码，`extension/` 保存当前选中的可加载扩展，`settings.json` 保存本机设置，`install.json` 保存托管文件的摘要和安装器写入的配置片段。`install.lock` 用于排除并发安装。
- Codex 使用 `$CODEX_HOME/config.toml` 或 `~/.codex/config.toml`。Antigravity 使用 `~/.gemini/config/mcp_config.json` 中的 `mcpServers`。两者共用 `~/.agents/skills/gemini-web/SKILL.md`。使用自定义配置目录、托管版客户端或 SDK 时，请先核实其加载位置。优先级更高的同名 Skill 可能覆盖本项目。
- 以 `--home 绝对路径` 定向到隔离用户目录时，不会使用当前 `CODEX_HOME`。每条命令使用相同的 `--home`。请把测试目录放在仓库外。
- Chromium 模式下，每台机器仅使用一个配对浏览器配置。首次由本人加载扩展并登录。工具通过 127.0.0.1 和随机配对信息连接，默认尝试 18796，冲突时另选可用端口。`--port 0` 强制分配空闲端口。不要将端口代理到外网。
- macOS 的 Safari 模式只安装 Python 运行代码、固定页面脚本、JXA（JavaScript for Automation）适配器、Skill 和客户端配置。无需扩展、Node.js 或本机监听端口。
- 运行 Python 使用 `-I -B -X utf8`。基础功能只用 Python 与 Node 内置模块。完整模式可选的 Playwright 后端需要在**已安装**的 `~/.gemini-web-bridge/runtime/codex-browser-control-mcp` 中运行 `npm ci --ignore-scripts --no-audit --no-fund`。仅在确实需要该后端时使用。`generic_simphtml` 对应的旧 HTML 简化辅助功能还需要 BeautifulSoup4。网页问答和通用扩展不依赖它们。
- 浏览器访问需要结合客户端的工具审批和工作区权限。完整模式拥有全部网站访问权限，请仔细审核任务。托管安装由客户端按需启动 Node，不注册开机服务、计划任务或系统环境变量。独立模式的维护脚本只供单独运行 Browser Control 时参考，不要对托管实例执行重启脚本。
- `gemini/deliver.py` 是原飞书私聊前台发送 SVG 的可选集成源码，依赖飞桥的活动会话、Lark CLI 和可选的 sharp 预览。它不注册为工具，不随常规安装启用。带有 `CODEX_FEISHU_INSTANCE_NAME` 的环境默认被拒绝。仅由自行管理飞桥的用户在核对实例后修改 `settings.json` 中的 `feishu_instances`，独立客户端保持空列表。

## 启动、恢复和 Mac 支持

- `setup.py install` 保存 `--browser auto|chrome|edge`、`--profile existing|dedicated`、`--startup auto|tab|manual`、`--focus never|fallback` 和可选 `--account-slot 1`。再次安装未指定的字段沿用原值。取消指定账号页序号可用 `--account-slot=`。序号只用于选择页面，账号摘要仍要匹配。
- 日常入口优先复用已配对、已登录的浏览器。自动模式只把上次通过账号检查的浏览器种类写到 `last-browser`。没有记录时，Mac 优先 Chrome，Windows 优先 Edge。用户指定的浏览器与已识别的连接不同、多个扩展同时接入或账号不符时停止。自动识别面向正式版 Chrome 和 Edge。
- `--startup auto` 在需要网页时启动所选浏览器并打开定位页，缺页时优先通过现有连接创建非活动标签。独立目录为 `~/.gemini-web-bridge/browser-chrome` 或 `browser-edge`。启动过程不复制 Cookie，不启用远程调试端口。旧页面未激活扩展且浏览器已休眠时，可能需要打开扩展弹窗唤醒。系统可能显示启动窗口，网页可能要求本人操作。无需定时任务或开机服务。
- `--startup tab` 只在现有连接或 Safari 窗口中补页。手动模式不自动打开浏览器或入口页。任务页始终按需创建。在测试 `--home` 中默认手动。使用 `setup.py open` 可显式打开配置供本人登录。升级前请先收尾正在运行的任务。
- Windows 飞书桌面版会给子进程传入隔离的应用数据目录。仅当存在飞书实例标识、目录正好匹配其默认隔离位置，且用户的本地应用数据目录存在时，启动器才用该用户目录查找并启动浏览器。不会改写飞书、系统环境变量或自定义目录。独立安装仍须在所选浏览器完成配对。
- 浏览器或网页中断时，已取得会话和轮次标识的任务可尝试重新连接原回复。恢复使用只读校验。未确认发送、丢失授权、原对话已变更或原回复不可核实时停止并保留状态。自动恢复不会重发问题。
- Safari 选择 `--transport safari`，使用现有窗口和严格后台。首次在 Safari 的开发者设置允许来自 Apple 事件的 JavaScript，在系统隐私设置允许调用应用控制 Safari。不同终端或客户端可能分别申请权限。脚本经 `/usr/bin/osascript` 从标准输入接收参数。它枚举窗口定位 Gemini，仅向匹配页面执行固定页面逻辑。任务标签由进程内标识和网页状态共同确认。旧标签、被切换的页面或已有人编辑的草稿不会被用于提交新任务。
- 不要向不可信应用开放自动化权限。无需 Safari 时可关闭相应授权。Safari 后台节流、系统策略和网页布局变化都可能影响操作。Mac 版仍需在目标机执行 `python3 setup.py doctor --live`，并检查 `gemini_status` 和 `gemini_capabilities`。未经本人授权不试发问题。

## 会话、任务和隐私

- 新任务默认新建会话。按绑定账号、客户端、工作目录和可用的 `CODEX_THREAD_ID` 隔离本地历史。未提供线程标识时，同一客户端同一工作目录内的多个会话共享本地索引。需要进一步隔离时，可为启动环境设置不同的 `GEMINI_WEB_CONTEXT`。原飞桥适配按获准的实例、聊天与活动会话定位。
- 续聊使用本地保存的会话 ID 和末轮 ID 核对网页。其他设备已继续聊天时可能触发 `history_changed`。同一账号的任务共用本地队列，同一网页会话依次执行。待确认计划会保留原会话。经明确选择的已加载网页会话可以绑定到当前桌面上下文，已属于其他上下文的会话不会直接接管。
- 自适应调度按可见 CPU 数与内存估算当前可启动的工作数。每个逻辑处理器按两路估算，内存模型为预留 1 GiB、每个新标签页约 512 MiB，至少保留一个工作位置。它是本地负载估计，不代表 Google 的并发额度。`GEMINI_WEB_MAX_PARALLEL` 可选正整数，用于在资源有限的设备上进一步调低上限。遇到网站限额、验证、登录或连接异常时暂缓启动新任务。已发送和结果不明的任务不自动重发。
- 最近会话可保留约五分钟，空白待用页约十五分钟。`GEMINI_WEB_KEEP_WARM=0` 可关闭保温。默认尽可能后台处理，点击后等待仍未确认时才尝试短暂切换标签页，并在用户没有切走时恢复。要禁止此行为可设置 `GEMINI_WEB_FOCUS_FALLBACK=0`。后台被浏览器节流时可能需要本人检查原页面。上述环境变量需传给 MCP 进程，修改后重启客户端生效。

- `stream=true` 时，普通文字回复会在当前任务状态中短暂保存可见末段。内容可能随网页生成而变化，完成、失败或待确认时清除，最终以落盘结果为准。进度可能出现在客户端日志，涉及隐私时请保持默认关闭正文预览。
- `gemini_submit` 使用唯一的 `request_id` 去重。`gemini_result` 用 `job_id` 查询，长内容使用 `next_offset` 继续读取。`limit=0` 仅取结果信息和文件路径。`gemini_cancel` 只取消排队任务。网页校验失败或点击结果无法确认时先查看当前任务，禁止重复点击。
- 提示词没有固定的 8 万字符上限。空白输入、无法编码的字符、已知凭据形式和文件外发授权仍单独检查。长文本和文件通过经本机配对的通道分块传输，分块只是协议处理。网页不接受的输入不会静默截断，编辑器核对允许换行编码的差异，不折叠代码缩进、空格或制表符。请留意 Gemini 本身的额度、上传限制和网页结构变化。
- 文件在入队时计算摘要，执行时再次核对身份与字节。内容以浏览器原生 File 送入网页上传控件，或通过浏览器的文件粘贴事件交给编辑器，随后核对上传芯片和可见进度。核对不完整时停止提交。图片预览不一定有完整文件名，报告会区分文件名和预览证据。网页可能先收到部分文件，再拒绝其他文件。任务状态必须与 `delivery` 分开解读。
- 可选飞书集成只允许已配置的实例、当前私聊及同一活动会话。上传文件需位于活动工作区下的 `.codex-feishu-attachments/日期/消息ID/文件`。使用先前消息的文件时还需通过本机 Lark CLI 核实消息归属。无法核实时拒绝外发。网页侧栏查询与跨话题选择仅限桌面上下文。
- `gemini_confirm_research` 核对任务、账号、计划和原会话标识后，仅点击一次。常规生成等待最长 30 分钟，研究等待最长 2 小时。只读恢复不重新提交原问题。网页交互结果不确定时请本人确认原页面。
- 原图只从当前回复的完整尺寸控件取得。支持可读的原始下载链接和生成下载链接的页面按钮。无法访问的跨域资源、特殊下载流程、未能识别的格式不回退到截图。静态 SVG 继续使用单独的校验器。工具参数和返回状态见 [使用说明](usage.md)。

- `data/` 下的 SQLite 数据库含会话标识、队列和运行信息。等待上传时还含本机绝对路径，运行后清除队列中的原始路径，保留文件名和回执信息。排队或执行时需要原文，完成后清空相应提示词字段。本地输出文件可能含敏感内容，Google 网页也可能保存历史。未加密的本机文件依赖操作系统账户保护。不要把配对目录放入云同步盘，不要上传 `connection.json`、`bridge-token.local.js`、客户端配置或浏览器配置目录。

## 测试

在根目录运行。下列命令无需登录 Google，单元测试不会向 Gemini 发出请求。

```powershell
python -I -B -X utf8 gemini/test_server.py
node gemini/test_page.js
python -I -B -X utf8 tests/test_install.py
python -I -B -X utf8 tests/test_upgrade.py
python -I -B -X utf8 tests/test_platform.py
node --check gemini/safari.js
node codex-browser-control-mcp/scripts/runtime-tests.mjs
node codex-browser-control-mcp/scripts/bridge-tests.mjs
node codex-browser-control-mcp/scripts/protocol-smoke-test.mjs
node codex-browser-control-mcp/scripts/security-check.mjs
```

以下为开发者选做的真实浏览器验证。它需要独立的测试浏览器。下载开发依赖前请自行核对软件来源。测试在系统临时目录创建隔离的安装目录和新浏览器配置，不使用自己的浏览器登录状态。

```powershell
npm.cmd ci --ignore-scripts --no-audit --no-fund --prefix codex-browser-control-mcp
node codex-browser-control-mcp/node_modules/playwright-core/cli.js install chromium --no-shell
node tests/browser.mjs gemini
node tests/browser.mjs browser-control
node codex-browser-control-mcp/node_modules/playwright-core/cli.js install webkit
node tests/webkit.mjs
node codex-browser-control-mcp/scripts/e2e-browser-test.mjs
```

`tests/browser.mjs` 在 Chrome for Testing 中加载真实扩展并通过 stdio 使用生成的配置。测试浏览器阻断外部域名解析，并以本地 HTML 提供模拟的 Gemini 网页与账号。无界面浏览器的前后台状态由测试页面模拟。测试覆盖账号核对、首次和重复提交、动态选模、长文本、十份混合附件的逐字节验证、五份 PDF 的分离标签与多行提问回显核对、部分失败、原图与预览区分、连续改图、计划确认、重启和关闭标签页后的恢复、来源提取、网页历史和卸载。测试附件为模拟数据，用来验证字节传输，不代表 Google 能解析每一种文件。测试用的隔离目录路径会打印到终端。该测试不能证明 Google 正式网页当前的界面结构、账号权限、模型或配额。最后一项独立浏览器测试需要可用的 Chrome 或 Edge。

`tests/webkit.mjs` 在真实 WebKit 中使用隔离页面，模拟 Safari 的窗口、标签与 Apple 事件调用，验证 5 份 PDF 的上传证据和回显数量。在 Python 服务和 JXA 页面分发之间传递真实命令，验收自动开页、账号、选模、续聊、文件、原图和研究确认。此测试不访问个人 Safari，不验证 macOS 隐私弹窗、AppleScript 字典和真实 Safari 的前后台切换。Mac 可额外用 `bash -n install.command` 检查入口语法。

发布时核对源码清单、提交号、Mac 脚本的执行位和下载归档。仅使用带发布标记的干净项目或源码压缩包。
