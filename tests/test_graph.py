"""图版大脑的路径测试：直接回答、工具、多步、重复调用、超步数、流式。"""
import asyncio
import json
from types import SimpleNamespace

import graph
import main
import Memory


# ============ 造假工具：拼出和 OpenAI 返回一模一样的结构 ============

def 假回复(内容=None, 工具调用们=None):
    message = SimpleNamespace(content=内容, tool_calls=工具调用们 or [])
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def 假工具调用(名字="check_order", 参数='{"order_id": "kx666"}', 调用id="call_1"):
    return SimpleNamespace(
        id=调用id,
        function=SimpleNamespace(name=名字, arguments=参数),
    )


def test_多轮追问先改写再检索(monkeypatch):
    捕获 = {}

    def 假execute(name, args, 当前用户, 用户原话):
        捕获["name"] = name
        捕获["args"] = args
        return "资料"

    monkeypatch.setattr(graph.tools, "execute", 假execute)
    msg = SimpleNamespace(
        content=None,
        tool_calls=[假工具调用(
            名字="search_policy",
            参数='{"question": "那这个能退吗"}',
        )],
    )
    历史 = [
        {"role": "user", "content": "订单 kx888 到哪了"},
        {"role": "assistant", "content": "您的订单 kx888 已签收"},
    ]

    asyncio.run(graph.执行工具并回填(
        msg, "u001", "", [], 历史=历史
    ))

    assert 捕获["name"] == "search_policy"
    assert 捕获["args"]["question"] == "订单 kx888 能退吗"


def 建管家(tmp_path):
    管家 = Memory.Memory(path=str(tmp_path / "memory_test.json"), user_id="u001")
    管家.messages = []
    return 管家


def 角色们(管家):
    return [m["role"] for m in 管家.messages]


# ============ 基础路径 ============

def test_直接路_打招呼不调工具(tmp_path, monkeypatch):
    async def 假achat(messages, tools=None):
        return 假回复("您好呀～")

    monkeypatch.setattr(main.llm, "achat", 假achat)
    管家 = 建管家(tmp_path)

    回复 = asyncio.run(graph.answer_async(管家, "你好"))

    assert 回复 == "您好呀～"
    assert 角色们(管家) == ["system", "user", "assistant"]


def test_工具路_先调工具再组织话术(tmp_path, monkeypatch):
    第几次 = {"n": 0}

    async def 假achat(messages, tools=None):
        第几次["n"] += 1
        if 第几次["n"] == 1:
            return 假回复(None, [假工具调用()])
        return 假回复("订单 kx666 正在配送中～")

    执行记录 = []
    monkeypatch.setattr(main.llm, "achat", 假achat)
    monkeypatch.setattr(
        graph.tools, "execute",
        lambda name, args, 当前用户=None, 用户原话="": 执行记录.append((name, args, 当前用户)) or "订单 kx666，配送中",
    )
    管家 = 建管家(tmp_path)

    回复 = asyncio.run(graph.answer_async(管家, "帮我查订单 kx666"))

    assert 回复 == "订单 kx666 正在配送中～"
    assert 执行记录 == [("check_order", {"order_id": "kx666"}, "u001")]
    assert 角色们(管家) == ["system", "user", "assistant", "tool", "assistant"]


def test_第一轮就报错_给兜底话术(tmp_path, monkeypatch):
    async def 假achat(messages, tools=None):
        raise RuntimeError("网络炸了")

    monkeypatch.setattr(main.llm, "achat", 假achat)
    管家 = 建管家(tmp_path)

    回复 = asyncio.run(graph.answer_async(管家, "你好"))

    assert 回复 == main.FALLBACK_REPLY
    assert 角色们(管家) == ["system", "user", "assistant"]


def test_第二轮报错_也给兜底话术(tmp_path, monkeypatch):
    第几次 = {"n": 0}

    async def 假achat(messages, tools=None):
        第几次["n"] += 1
        if 第几次["n"] == 1:
            return 假回复(None, [假工具调用()])
        raise RuntimeError("第二轮炸了")

    monkeypatch.setattr(main.llm, "achat", 假achat)
    monkeypatch.setattr(graph.tools, "execute", lambda *a, **kw: "订单信息")
    管家 = 建管家(tmp_path)

    回复 = asyncio.run(graph.answer_async(管家, "帮我查订单 kx666"))

    assert 回复 == main.FALLBACK_REPLY
    assert 角色们(管家) == ["system", "user", "assistant", "tool", "assistant"]


# ============ 有界循环：多步 / 重复 / 超步数 ============

def test_多步工具_连续执行两轮(tmp_path, monkeypatch):
    第几次 = {"n": 0}

    async def 假achat(messages, tools=None):
        第几次["n"] += 1
        if 第几次["n"] == 1:
            return 假回复(None, [假工具调用("check_order", '{"order_id": "kx666"}', "call_1")])
        if 第几次["n"] == 2:
            return 假回复(None, [假工具调用("update_order_status", '{"order_id": "kx666", "new_status": "已签收"}', "call_2")])
        return 假回复("已经帮您查到并改成已签收～")

    执行记录 = []
    monkeypatch.setattr(main.llm, "achat", 假achat)
    monkeypatch.setattr(
        graph.tools, "execute",
        lambda name, args, 当前用户=None, 用户原话="": 执行记录.append(name) or "ok",
    )
    管家 = 建管家(tmp_path)

    回复 = asyncio.run(graph.answer_async(管家, "查 kx666，如果派送中就改成已签收"))

    assert 回复 == "已经帮您查到并改成已签收～"
    assert 执行记录 == ["check_order", "update_order_status"]
    assert 角色们(管家) == [
        "system", "user",
        "assistant", "tool",
        "assistant", "tool",
        "assistant",
    ]


def test_重复工具调用会被拦截(tmp_path, monkeypatch):
    同一个调用 = 假工具调用("check_order", '{"order_id": "kx666"}', "call_1")

    async def 假achat(messages, tools=None):
        if tools is None:
            return 假回复("根据已有信息回答")
        return 假回复(None, [同一个调用])

    执行记录 = []
    monkeypatch.setattr(main.llm, "achat", 假achat)
    monkeypatch.setattr(
        graph.tools, "execute",
        lambda name, args, 当前用户=None, 用户原话="": 执行记录.append(name) or "ok",
    )
    管家 = 建管家(tmp_path)

    回复 = asyncio.run(graph.answer_async(管家, "查 kx666"))

    assert 回复 == "根据已有信息回答"
    assert 执行记录 == ["check_order"]          # 第二次重复没有真的执行
    assert any("检测到重复" in (m.get("content") or "") for m in 管家.messages)


def test_超过最大步数_不再调工具_直接总结(tmp_path, monkeypatch):
    第几次 = {"n": 0}

    async def 假achat(messages, tools=None):
        第几次["n"] += 1
        if tools is None:
            return 假回复("步数用完了，直接回答")
        return 假回复(None, [假工具调用("check_order", f'{{"order_id": "kx{第几次["n"]}"}}', f"call_{第几次['n']}")])

    执行记录 = []
    monkeypatch.setattr(main.llm, "achat", 假achat)
    monkeypatch.setattr(
        graph.tools, "execute",
        lambda name, args, 当前用户=None, 用户原话="": 执行记录.append(name) or "ok",
    )
    monkeypatch.setattr(graph, "MAX_STEPS", 2)
    管家 = 建管家(tmp_path)

    回复 = asyncio.run(graph.answer_async(管家, "一直查"))

    assert 回复 == "步数用完了，直接回答"
    assert len(执行记录) == 2                     # 最多两轮工具
    assert 第几次["n"] == 3                       # 第三轮不带 tools


# ============ 记忆 ============

def test_多轮对话会累积到同一个管家(tmp_path, monkeypatch):
    async def 假achat(messages, tools=None):
        return 假回复("好的")

    monkeypatch.setattr(main.llm, "achat", 假achat)
    管家 = 建管家(tmp_path)

    asyncio.run(graph.answer_async(管家, "第一句"))
    asyncio.run(graph.answer_async(管家, "第二句"))

    assert 角色们(管家) == ["system", "user", "assistant", "user", "assistant"]
    assert 管家.messages[1]["content"] == "第一句"
    assert 管家.messages[3]["content"] == "第二句"


def test_对话会写进记忆文件(tmp_path, monkeypatch):
    async def 假achat(messages, tools=None):
        return 假回复("好的")

    monkeypatch.setattr(main.llm, "achat", 假achat)
    管家 = 建管家(tmp_path)

    asyncio.run(graph.answer_async(管家, "你好"))

    存下来的 = json.loads((tmp_path / "memory_test.json").read_text(encoding="utf-8"))
    assert 存下来的[-1] == {"role": "assistant", "content": "好的"}


def test_同一用户并发_两轮都不会丢(tmp_path, monkeypatch):
    """同一个 Memory 同时跑两个 answer_async：锁必须让它们串行，不能互相覆盖。"""
    async def 慢achat(messages, tools=None):
        await asyncio.sleep(0.02)
        return 假回复("回答:" + messages[-1]["content"])

    monkeypatch.setattr(main.llm, "achat", 慢achat)
    管家 = 建管家(tmp_path)

    async def 跑():
        await asyncio.gather(
            graph.answer_async(管家, "问题A"),
            graph.answer_async(管家, "问题B"),
        )

    asyncio.run(跑())

    用户消息 = [m["content"] for m in 管家.messages if m["role"] == "user"]
    assert sorted(用户消息) == ["问题A", "问题B"]          # 两条都在，顺序由锁决定
    助手消息 = [m["content"] for m in 管家.messages if m["role"] == "assistant"]
    assert sorted(助手消息) == ["回答:问题A", "回答:问题B"]


# ============ 流式版 ============

def _收集流(管家, q):
    片们 = []

    async def 跑():
        async for 片 in graph.answer_stream_async(管家, q):
            片们.append(片)

    asyncio.run(跑())
    return 片们


def test_流式_直接路整段吐出(tmp_path, monkeypatch):
    async def 假achat(messages, tools=None):
        return 假回复("您好呀～")

    monkeypatch.setattr(main.llm, "achat", 假achat)
    管家 = 建管家(tmp_path)

    片们 = _收集流(管家, "你好")

    assert "".join(片们) == "您好呀～"
    assert 角色们(管家) == ["system", "user", "assistant"]


def test_流式_工具路第二轮逐片吐出(tmp_path, monkeypatch):
    第几次 = {"n": 0}

    async def 假achat(messages, tools=None):
        第几次["n"] += 1
        if 第几次["n"] == 1:
            return 假回复(None, [假工具调用()])
        return 假回复("订单 kx666 正在配送中～")

    monkeypatch.setattr(main.llm, "achat", 假achat)
    monkeypatch.setattr(graph.tools, "execute", lambda *a, **kw: "订单 kx666，配送中")
    管家 = 建管家(tmp_path)

    片们 = _收集流(管家, "帮我查订单 kx666")

    assert "".join(片们) == "订单 kx666 正在配送中～"
    assert 角色们(管家) == ["system", "user", "assistant", "tool", "assistant"]


def test_流式_步数用完走_astream(tmp_path, monkeypatch):
    async def 假achat(messages, tools=None):
        return 假回复(None, [假工具调用()])

    async def 假astream(messages):
        for 文本 in ["订单", " kx666 ", "正在配送中～"]:
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content=文本))]
            )

    monkeypatch.setattr(main.llm, "achat", 假achat)
    monkeypatch.setattr(main.llm, "astream", 假astream)
    monkeypatch.setattr(graph.tools, "execute", lambda *a, **kw: "订单信息")
    monkeypatch.setattr(graph, "MAX_STEPS", 1)
    管家 = 建管家(tmp_path)

    片们 = _收集流(管家, "查 kx666")

    assert 片们 == ["订单", " kx666 ", "正在配送中～"]
    assert 管家.messages[-1]["content"] == "订单 kx666 正在配送中～"


def test_流式_报错给兜底并且照样落盘(tmp_path, monkeypatch):
    async def 假achat(messages, tools=None):
        raise RuntimeError("网络炸了")

    monkeypatch.setattr(main.llm, "achat", 假achat)
    管家 = 建管家(tmp_path)

    片们 = _收集流(管家, "你好")

    assert "".join(片们) == main.FALLBACK_REPLY
    assert 角色们(管家) == ["system", "user", "assistant"]
    存下来的 = json.loads((tmp_path / "memory_test.json").read_text(encoding="utf-8"))
    assert 存下来的[-1]["content"] == main.FALLBACK_REPLY
