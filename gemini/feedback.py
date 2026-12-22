"""MCP progress for the current call only. No callbacks outlive a request."""
import contextlib
import contextvars
import json
import math
import sys

_sink = contextvars.ContextVar("gemini_progress", default=None)
_PHASES = {
    "queued":"正在排队", "running":"正在连接网页", "resuming":"正在恢复任务",
    "preparing":"正在准备问题", "transferring":"正在传输原件", "uploading":"正在上传附件",
    "composer_verified":"已核对附件", "dispatching":"正在确认网页提交", "waiting":"正在等待回复",
    "generating":"正在生成", "settling":"正在核对回复", "downloading_original":"正在下载原图",
    "waiting_for_full_size":"正在等待原图", "preparing_plan":"正在准备研究计划",
    "starting_research":"正在开始研究", "researching":"正在研究", "opening_report":"正在打开报告",
    "approved":"已确认计划", "awaiting_confirmation":"等待本人确认计划", "saving":"正在保存",
    "reconnecting":"正在重新连接原会话", "done":"已完成", "failed":"任务未完成", "cancelled":"已取消",
}


@contextlib.contextmanager
def channel(token, emit):
    valid = type(token) in (str, int) or (type(token) is float and math.isfinite(token))
    previous = None
    counter = 0
    def push(job, state, info):
        nonlocal counter, previous
        live = info.get("live") or {}
        step = (live.get("stage") or info.get("phase") or state) if state == "running" else state
        message = _PHASES.get(step, "正在处理")
        if step in ("transferring", "uploading", "composer_verified"):
            files = info.get("files") or []
            if files:
                done = sum(f.get("state") not in ("queued","transferring") for f in files)
                message += f"（{done}/{len(files)}）" if step == "transferring" else f"（{len(files)}）"
        if step == "generating" and "chars" in live:
            message += f"（已显示 {live['chars']} 字符）"
            if live.get("preview"):
                message += "\n未完成的网页预览，内容可能变化\n" + live["preview"]
        if previous == (job, message):
            return
        previous = job, message
        counter += 1
        emit({"jsonrpc":"2.0", "method":"notifications/progress",
              "params":{"progressToken":token, "progress":counter, "message":message}})
    reset = _sink.set(push if valid and emit else None)
    try:
        yield
    finally:
        _sink.reset(reset)


def sample(job, state, info):
    emit = _sink.get()
    if emit:
        emit(job, state, info)


def stdout(event):
    print(json.dumps(event,ensure_ascii=False),flush=True)


def stderr(event):
    print(json.dumps(event,ensure_ascii=False),file=sys.stderr,flush=True)
