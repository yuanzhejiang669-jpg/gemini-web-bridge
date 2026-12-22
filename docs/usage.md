# 使用示例与八个 MCP 工具

先由本人绑定账号、加载 Chrome/Edge 扩展或允许 Safari 自动化，并在选定的配置里登录。用 `gemini_status` 检查 `ready`。请勿把登录凭据或个人配对信息写入对话。

| 工具 | 什么时候用 | 结果 |
| --- | --- | --- |
| `gemini_status` | 检查浏览器连接 | 账号匹配、当前网页选项、资源估算、队列与暂停原因 |
| `gemini_capabilities` | 想知道当前页面有哪些选择 | 已读取的模型名、思考等级和工具。没有识别到的内容不推断 |
| `gemini_submit` | 新建任务或续聊 | 任务编号、是否已发送、附件状态，或短时间内完成的结果 |
| `gemini_result` | 按编号轮询原任务 | 当前进度、计划、结果、来源链接和本地文件路径 |
| `gemini_confirm_research` | 用户同意已展示的计划 | 核对计划后继续研究，不再发送原问题 |
| `gemini_history` | 查看历史会话 | 默认返回当前上下文的本地记录，可显式选择已加载的网页侧栏 |
| `gemini_select_conversation` | 用户选定网页侧栏中的会话 | 核对绑定账号、会话和末轮后关联到本地上下文 |
| `gemini_cancel` | 放弃排队任务或待确认计划 | 取消本地未开始的工作。已提交到网页的内容不会被撤回 |

## 启动与实时反馈

`gemini_status` 返回版本、通道、启动配置、连接状态和账号是否匹配。若查到 `opened=browser`，说明此次尝试启动浏览器。若为 `tab`，说明补开了定位页。确认 `ready=true` 及 `account_match=true` 后才可处理已获授权的网页任务。自动启动仍依赖首次完成安装、登录和权限确认。

MCP 客户端可在 `tools/call` 的 `params._meta.progressToken` 中传递当前请求的进度标识。在提交或查询的等待期间，服务发出按序递增的 `notifications/progress`。反馈包括排队、准备、上传、核对、生成、重新连接和完成。进度数字是事件序号，网页没有提供完成百分比。客户端是否展示取决于自身支持。

```json
{
  "jsonrpc":"2.0","id":1,"method":"tools/call",
  "params":{
    "name":"gemini_submit",
    "_meta":{"progressToken":"request-001"},
    "arguments":{"prompt":"解释潮汐","request_id":"example-tide-001","wait_seconds":25,"stream":true}
  }
}
```

- 只有明确需要普通文字答复的滚动预览时才加 `stream=true`。可见末段最多显示 1600 个 UTF-16 代码单元。预览会被网页修订，不能代替第一份完整结果。最终答复独立保存，预览长度不限制原文。
- 仅查询状态时使用 `gemini_result`。客户端未支持通知时同样可轮询，在 `running` 期间查看 `metrics.phase` 及可选 `live.stage`、`live.chars` 和 `live.preview`。查询参数 `limit=0` 会省略结果正文和返回字段中的预览。即时提交 `wait_seconds=0` 后，进度由后续查询接收。
- CLI 为 `server.py --call gemini_submit --follow --progress` 或 `server.py --call gemini_result --follow --progress`。标准输入为工具参数对象，标准错误逐行输出事件，标准输出只返回最后一次查询的 JSON。等待期间不要再次提交原任务。

## 发送原件

可以对 Agent 说「用 Gemini 网页对比我指定的两份论文，保留原文并列出主要差异」。以下为工具参数的结构示例，路径需要换成本人明确选定的本地文件。任务原文由使用者给出。

```json
{
  "request_id": "paper-review-001",
  "prompt": "对比这两份论文，保留原文并列出主要差异。",
  "files": ["C:/Research/论文甲.pdf", "C:/Research/论文乙.pdf"],
  "files_authorized": true,
  "wait_seconds": 0
}
```

- `files_authorized` 由 Agent 在用户已明确要求将这些文件交给 Google 时设置。本机可访问的文件不会自动获得外发授权。不要自动附加项目、隐藏配置、历史文件或浏览器数据。
- 只接受单个本地文件的绝对路径，拒绝网络路径、目录、链接和已知的私密文件。排队期间原件应保持不变。文件名和内容按原件传递，本机完整路径不会拼接到提示词中。
- 浏览器接收分块并验证摘要，使用原件创建网页 File，核对上传预览和完成状态。`name` 表示完整文件名匹配，`pdf_stem_and_type` 表示 PDF 主名和类型分别匹配，`image_preview` 表示网页只有图片预览且数量匹配。`receipt_count=0` 表示提问回显区域没有可识别的附件计数。无法由此判断模型是否读取全部内容。
- 文件数、类型、单文件大小、存储和滚动额度仍由网页决定。不能确认某一项时不会只发文字，也不会自行压缩、摘要、解析或拆分成多条提问。[Google 文件帮助](https://support.google.com/gemini/answer/14903178?hl=zh-Hans)

## 核对和导出 PDF

一次选择 5 份本人授权的 PDF 后，可以让 Agent 把任务原话与 5 个原件放在同一条提问里。假设其中一份叫「分析.v2.PDF」，网页可能分别显示「分析.v2」和「PDF」。桥接程序会核对两项，并将每个预览与一个原件配对。遇到缺件、错名或未完成上传时，先停在发送前。

1. 查看 `files` 和 `metrics.attachment_evidence`。5 个文件均为 `submitted_with_prompt`，同时 `metrics.receipt_count` 为 5，说明网页回显了这 5 个附件。这些信息无法证明模型逐页阅读了全部文件。
2. 核对提问时，程序会跳过读屏器使用的重复标题，保留正文的分行。窗口最小化时，网页可能延迟处理点击。遇到 `unconfirmed_check_tab`，请恢复原窗口核对该轮提问，避免再点一次发送。
3. 如果网页生成了带「导出」菜单的报告卡，在原卡选择「导出 → PDF」。浏览器询问下载方式时选择「保存」。MCP 保存的回复文字和网页导出的 PDF 是两个文件，当前版本不保证自动完成报告卡导出或系统下载确认。

## 模型和任务选项

`gemini_capabilities` 在新的后台页检查可见控件。`models` 和 `thinking` 反映当时页面可识别到的选项。`file_input` 只表示是否检测到文件控件，不是文件支持名单。网页有时只有打开工具后才会显示对应选项。

```json
{"request_id":"model-check-01","prompt":"请解释这个概念。","model":"current","thinking":"highest"}
```

`model` 可传实际菜单名称。`thinking` 可传具体等级或 `highest`。只有在菜单里的等级能够唯一排序、选择并核实时才采用最高等级。未选择时沿用当前设置，续聊会尝试沿用该会话已核验的选择。指定值不可用会返回错误。`mode` 的历史取值是兼容别名，不会给提示词添加指令，实际网页任务通过 `task` 区分。

## 生图、原图和改图

```json
{"task":"image","quality":"highest","prompt":"画一幅雨后的江岸。","request_id":"picture-001"}
```

```json
{"task":"edit_image","conversation":"continue","quality":"highest","prompt":"只把天空改成傍晚。","request_id":"picture-002"}
```

使用本人指定的本地图片进行编辑时，请附上 `files` 与 `files_authorized`。不带文件的编辑仅可接续已核验有图片产物的会话。若有多个话题，使用上次返回的 `conversation_id`，避免误选。

`quality` 接受 `current`、`highest` 或明确的网页画质标签。控制项不存在时，`highest` 会如实记录 `quality=site_default` 和 `quality_control=false`。指定具体标签却无法核对时停止。图片需要网页提供可识别的完整尺寸下载操作。下载后按照原始字节保存，返回 `images` 数组，每项含路径、格式、宽、高、文件大小和 SHA-256。不会将缩略图、截图或放大重绘结果当成原图。当前识别 PNG、JPEG、WebP 和 GIF。跨域限制、网页下载实现或新格式可能阻止核验。[Google 图片下载说明](https://support.google.com/gemini/answer/14286560?hl=en)

## 深度研究

```json
{"task":"deep_research","request_id":"study-001","prompt":"调研近三年城市步行环境的研究进展。"}
```

当 `state` 为 `awaiting_confirmation` 时，先完整展示 `plan`。本人确认后传回原来的 `job_id` 和 `plan_id`。

```json
{"job_id":"原任务编号","plan_id":"刚才展示的计划摘要标识","confirmed":true}
```

只有用户事先明确允许按网页计划直接开始研究，才能在初次请求中传 `research_autostart=true`。计划发生变化后停止，避免对未经确认的内容启动研究。网页没有提供可辨认的报告时不将计划或进度提示当报告。完成后将可读取的报告保存到本地，并单独提供正文中可以提取的 `sources` 链接。报告功能受 Google 账号与网页布局影响。[Google Deep Research 帮助](https://support.google.com/gemini/answer/15719111?hl=zh-Hans)

## 续聊和异常

- 新问题默认独立。`conversation="continue"` 接着最近核验过的话题，若有任务进行中应使用明确的会话 ID。`gemini_history` 的 `source="web"` 仅在本人明确要求时读取已加载的侧栏，不遍历整个账号。将选中的 `conversation_id` 和 `confirmed=true` 交给 `gemini_select_conversation`。只能选择当前绑定账号可见、且未被其他本地上下文占用的会话。飞书环境仅提供本地上下文历史。
- 每项独立任务使用不同的 `request_id`，重复请求使用原标识和相同参数。收到 `job_id` 后优先用 `gemini_result` 查询。`wait_seconds` 每次最多等待 35 秒，轮询可用 30 秒。`offset` 和 `next_offset` 用于读取长结果，`limit=0` 只取状态和文件信息。
- `queued` 表示排队，`running` 表示正在处理，`resuming` 表示已确认并等待恢复。`done` 表示已取回并保存，`failed` 表示需要检查错误，`cancelled` 表示本地取消。网页生成的拒答属于网页回复，不承诺它能满足任务。
- `delivery=not_sent` 表示问题未发出，文件可能已上传。`unknown` 表示未能核实是否已发送。`web_acknowledged` 表示网页显示对应用户轮次。`echo=exact` 表示取得的回显与问题相同，`echo=rendered` 表示回显有排版差异。超时或状态未知时先核实原任务，禁止自动换编号重试。
