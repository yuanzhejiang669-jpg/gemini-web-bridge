"""Exercise the actual Python Safari transport through the isolated WebKit fixture."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gemini"))


def exchange(command, timeout=18):
    print(json.dumps(command), flush=True)
    reply = json.loads(input())
    if reply.get("error"):
        from local_bridge import BridgeError
        raise BridgeError(reply["error"])
    return reply["data"]


def exercise(home):
    for key in list(os.environ):
        if key.startswith(("CODEX_", "GEMINI_WEB_", "BROWSER_CONTROL_")):
            del os.environ[key]
    os.environ.update(GEMINI_WEB_HOME=str(home), GEMINI_WEB_KEEP_WARM="0")
    cfg = {"app": "gemini-web-bridge", "schema": 1, "transport":"safari",
           "account": hashlib.sha256(b"person@example.invalid").hexdigest(),
           "launch":{"browser":"safari","profile":"existing","focus":"never","slot":"","startup":"tab"}}
    (home/"settings.json").write_text(json.dumps(cfg), encoding="utf8")
    import safari
    import server as s

    def query(prompt, expected="done", **kwargs):
        task = dict(prompt=prompt, request_id=hashlib.sha256(prompt.encode()).hexdigest(), **kwargs)
        jid = s.call("gemini_submit",task)["job_id"]
        s.drain()
        result = s.call("gemini_result",{"job_id":jid})
        assert result["state"] == expected, (prompt[:18],result.get("error"),result["metrics"].get("failed_at"))
        assert s.call("gemini_submit",task)["job_id"] == jid
        return result

    # Both process boundaries are replaced with in-memory test calls. Never launch Safari.
    with patch.object(safari, "invoke", exchange), patch.object(s, "start_worker", lambda: None):
        ready=s.call("gemini_status",{})
        assert ready["ready"] and ready["transport"]=="safari" and not ready["focus_fallback"], ready.get("reason")
        options=s.call("gemini_capabilities",{})
        assert len(options["models"])==2 and len(options["thinking"])==3
        first=query("原文 \" \u2028 中文 +#? 🪷")
        assert first["delivery"]=="web_acknowledged" and "中文" in first["text"]
        follow=query("继续核对",conversation="continue")
        assert follow["conversation_id"]==first["conversation_id"]
        inputs=[]
        for i,name in enumerate(["文档一.pdf","有空格 的研究.pdf","记录.2.pdf","修订.PDF","附件.pdf"]):
            pdf=home/name
            pdf.write_bytes(b"fixture-bytes"*25000+bytes([i]))
            inputs.append(str(pdf))
        files=query("上传",files=inputs,files_authorized=True)
        assert len(files["files"])==5 and all(f["state"]=="submitted_with_prompt" for f in files["files"])
        assert files["metrics"]["attachment_evidence"]==["pdf_stem_and_type"]*5
        assert files["metrics"]["echo"]=="exact" and files["metrics"]["receipt_count"]==5
        photo=query("生成",task="image",quality="highest")
        assert photo["images"][0]["width"]==79
        research=query("研究主题",task="deep_research",expected="awaiting_confirmation")
        s.call("gemini_confirm_research",dict(job_id=research["job_id"],plan_id=research["plan_id"],confirmed=True))
        s.drain()
        done=s.call("gemini_result",{"job_id":research["job_id"]})
        assert done["state"]=="done" and "报告" in done["text"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="gw-webkit-") as tmp:
        exercise(Path(tmp))
