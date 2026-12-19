"""轻量 Agent Trace：记录一次请求的决策、工具、检索和证据。

为什么用 contextvars：
- graph 在 async 任务里跑；tools.search_policy 可能被 asyncio.to_thread 扔进线程；
- contextvars 会随 asyncio.to_thread 复制到线程里，所以工具里也能拿到当前 trace。
"""
import contextvars
import json
import os
import threading
import time
import uuid
from pathlib import Path

路径 = Path(os.getenv("TRACE_FILE", str(Path(__file__).resolve().parent / "traces.jsonl")))
_当前 = contextvars.ContextVar("trace", default=None)
_写锁 = threading.Lock()


def 开始(user_id, question):
    trace = {
        "request_id": uuid.uuid4().hex[:12],
        "user_id": user_id,
        "question": question,
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "start": time.time(),
        "events": [],
    }
    _当前.set(trace)
    return trace


def 记录(event, **data):
    """记录一条事件；没有 trace 上下文时静默跳过（测试/脚本直接调工具时）。"""
    trace = _当前.get()
    if not trace:
        return
    trace["events"].append({
        "t": round(time.time() - trace["start"], 3),
        "event": event,
        **data,
    })


def 结束(trace, reply):
    if not trace:
        return
    trace["reply"] = "" if reply is None else str(reply)[:800]
    trace["latency_ms"] = round((time.time() - trace["start"]) * 1000, 1)
    trace.pop("start", None)
    _当前.set(None)

    try:
        路径.parent.mkdir(parents=True, exist_ok=True)
        with _写锁:
            with open(路径, "a", encoding="utf-8") as f:
                f.write(json.dumps(trace, ensure_ascii=False, default=str) + "\n")
    except OSError:
        # trace 写失败不能影响用户回复
        pass


def 最近(user_id=None, limit=20):
    """最近的 trace，最新的在前。"""
    if not 路径.exists():
        return []
    limit = max(1, min(int(limit), 100))
    rows = []
    try:
        with open(路径, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if user_id and item.get("user_id") != user_id:
                    continue
                rows.append(item)
    except OSError:
        return []
    return rows[-limit:][::-1]


def 按id(request_id):
    for item in 最近(None, 200):
        if item.get("request_id") == request_id:
            return item
    return None


def 清空():
    try:
        if 路径.exists():
            路径.unlink()
    except OSError:
        pass
