# 部署细节与验证

## 组件和范围

| 目录 | 用途 |
| --- | --- |
| `gemini/` | Gemini Web MCP 1.4.1 的独立适配，包含页面操作、任务队列、续聊核对、SVG 校验和可选飞书交付源码 |
| `codex-browser-control-mcp/` | Codex Browser Control 0.7.0 的源码快照，包含通用扩展、服务端、独立脚本与测试 |
| `extension/` | 专用扩展、状态弹窗和托管安装的浏览器配对逻辑 |
| `scripts/`、`setup.py` | 安装文件清单、客户端合并、账号绑定、诊断和卸载 |
| `skills/gemini-web/` | Codex 和 Antigravity 共用的原文转达规则 |

原本地部署使用 Browser Control 的 CDP 通道。在本项目选择 `--transport browser-control` 可以得到这条通道，并在客户端单独使用完整浏览器 MCP。默认专用扩展通过同一个 Node 传输服务调用固定页面函数。独立版使用每次安装生成的本机配对信息、独立端口和本人绑定的 Google 账号。没有携带原部署的任何账号白名单、飞书实例、浏览器会话或个人数据。

## 文件与依赖

- 默认安装位置是当前用户的 `~/.gemini-web-bridge`。`runtime/` 保存运行代码，`extension/` 保存当前选中的可加载扩展，`settings.json` 保存本机设置，`install.json` 保存托管文件的摘要和安装器写入的配置片段。`install.lock` 用于排除并发安装。
- Codex 使用 `$CODEX_HOME/config.toml` 或 `~/.codex/config.toml`。Antigravity 使用 `~/.gemini/config/mcp_config.json` 中的 `mcpServers`。两者共用 `~/.agents/skills/gemini-web/SKILL.md`。使用自定义配置目录、托管版客户端或 SDK 时，请先核实其加载位置。优先级更高的同名 Skill 可能覆盖本项目。
- 以 `--home 绝对路径` 定向到隔离用户目录时，不会使用当前 `CODEX_HOME`。每条命令使用相同的 `--home`。请把测试目录放在仓库外。
- 每台机器仅使用一个浏览器配置。浏览器必须由本人加载扩展并登录。工具通过 127.0.0.1 和随机配对信息连接，默认尝试 18796，冲突时另选可用端口。`--port 0` 强制分配空闲端口。不要将端口代理到外网。
- 运行 Python 使用 `-I -B -X utf8`。基础功能只用 Python 与 Node 内置模块。完整模式可选的 Playwright 后端需要在**已安装**的 `~/.gemini-web-bridge/runtime/codex-browser-control-mcp` 中运行 `npm ci --ignore-scripts --no-audit --no-fund`。仅在确实需要该后端时使用。`generic_simphtml` 对应的旧 HTML 简化辅助功能还需要 BeautifulSoup4。网页问答和通用扩展不依赖它们。
- 浏览器访问需要结合客户端的工具审批和工作区权限。完整模式拥有全部网站访问权限，请仔细审核任务。托管安装由客户端按需启动 Node，不注册开机服务、计划任务或系统环境变量。独立模式的维护脚本只供单独运行 Browser Control 时参考，不要对托管实例执行重启脚本。
- `gemini/deliver.py` 是原飞书私聊前台发送 SVG 的可选集成源码，依赖飞桥的活动会话、Lark CLI 和可选的 sharp 预览。它不注册为工具，不随常规安装启用。带有 `CODEX_FEISHU_INSTANCE_NAME` 的环境默认被拒绝。仅由自行管理飞桥的用户在核对实例后修改 `settings.json` 中的 `feishu_instances`，独立客户端保持空列表。

## 会话、任务和隐私

- 新任务默认新建会话。按绑定账号、客户端、工作目录和可用的 `CODEX_THREAD_ID` 隔离本地历史。未提供线程标识时，同一客户端同一工作目录内的多个会话共享本地索引。需要进一步隔离时，可为启动环境设置不同的 `GEMINI_WEB_CONTEXT`。原飞桥适配按获准的实例、聊天与活动会话定位。
- 续聊使用本地保存的会话 ID 和末轮 ID 核对网页。其他设备已继续聊天时可能触发 `history_changed`。同一账号的任务共用本地队列，最多同时处理五个任务，同一会话依次执行。为减少载入等待，最近会话可短暂保留约五分钟，空白待用页约十五分钟。设置进程环境变量 `GEMINI_WEB_KEEP_WARM=0` 可关闭保温。
- `gemini_submit` 使用唯一的 `request_id` 去重。`gemini_result` 用 `job_id` 查询，长内容使用 `next_offset` 继续读取。`limit=0` 仅取结果信息和文件路径。`gemini_cancel` 只取消排队任务。网页校验失败或点击结果无法确认时先查看当前任务，禁止重复点击。
- 本组件接收一段经用户授权的非敏感文本。沿用原网页 MCP 的 80,000 字符校验和常见凭据格式拦截。它们属于该组件的本地校验。不得把它们当作 Gemini 官方额度或输入上限。页面模型控件、验证码、配额和网页升级会影响可用性。
- `data/` 下的 SQLite 数据库含会话标识、队列和运行信息。排队或执行时需要原文，完成后清空相应提示词字段。本地输出文件可能含敏感内容，Google 网页也可能保存历史。未加密的本机文件依赖操作系统账户保护。不要把配对目录放入云同步盘，不要上传 `connection.json`、`bridge-token.local.js`、客户端配置或浏览器配置目录。

## 测试

在根目录运行。下列命令无需登录 Google，单元测试不会向 Gemini 发出请求。

```powershell
python -I -B -X utf8 gemini/test_server.py
node gemini/test_page.js
python -I -B -X utf8 tests/test_install.py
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
node codex-browser-control-mcp/scripts/e2e-browser-test.mjs
```

`tests/browser.mjs` 在 Chrome for Testing 中加载真实扩展并通过 stdio 使用生成的配置。测试浏览器阻断外部域名解析，并以本地 HTML 提供模拟的 Gemini 网页与账号。无界面浏览器的前后台状态由测试页面模拟。测试覆盖账号匹配和不匹配、首次提交、重复提交、文件保存、续聊、历史和卸载。测试用的隔离目录路径会打印到终端。该测试不能证明 Google 正式网页当前的界面结构、账号权限、模型或配额。最后一项独立浏览器测试需要可用的 Chrome 或 Edge。

发布时核对源码清单、提交号和下载归档。仅使用带发布标记的干净项目或源码压缩包。
