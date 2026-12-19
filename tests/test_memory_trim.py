"""记忆相关的回归测试：理发不切断工具配对、坏文件不崩、原子写。"""
import json
from types import SimpleNamespace

import main
import Memory


def _假摘要(文本="用户想查订单，已经处理"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=文本))]
    )


def test_检查工具配对_正常():
    messages = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
        {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "type": "function",
                            "function": {"name": "check_order", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "ok"},
        {"role": "assistant", "content": "a"},
    ]
    assert main.检查工具配对(messages)


def test_检查工具配对_孤立tool为False():
    messages = [
        {"role": "system", "content": "s"},
        {"role": "tool", "tool_call_id": "c1", "content": "ok"},
    ]
    assert not main.检查工具配对(messages)


def test_理发_不切断工具配对(monkeypatch):
    monkeypatch.setattr(main.llm, "chat", lambda messages, tools=None: _假摘要())

    messages = [
        {"role": "system", "content": "人设"},
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "u2"},
        {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "type": "function",
                            "function": {"name": "check_order", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "订单信息"},
    ]
    # 补到 43 条，强制触发理发
    while len(messages) < 43:
        messages.append({"role": "user" if len(messages) % 2 else "assistant",
                         "content": f"m{len(messages)}"})

    main.理发(messages)

    assert len(messages) <= main.MAX_MESSAGES
    assert main.检查工具配对(messages)
    assert messages[0]["content"] == "人设"
    assert messages[1]["content"].startswith("之前的对话摘要：")


def test_理发_摘要失败不改历史(monkeypatch):
    def 炸了(messages, tools=None):
        raise RuntimeError("摘要接口挂了")

    monkeypatch.setattr(main.llm, "chat", 炸了)

    messages = [{"role": "system", "content": "人设"}]
    for i in range(50):
        messages.append({"role": "user", "content": f"u{i}"})
        messages.append({"role": "assistant", "content": f"a{i}"})

    原样 = [dict(m) for m in messages]
    main.理发(messages)

    assert messages == 原样          # 摘要失败时保持原样，不能删一半


def test_Memory_坏文件不崩(tmp_path):
    路径 = tmp_path / "bad.json"
    路径.write_text("{这不是 JSON", encoding="utf-8")

    管家 = Memory.Memory(path=str(路径), user_id="u001")
    管家.load()

    assert 管家.messages == []
    assert (tmp_path / "bad.json.broken").exists()


def test_Memory_原子写能读回(tmp_path):
    路径 = tmp_path / "m.json"
    管家 = Memory.Memory(path=str(路径), user_id="u001")
    管家.messages = [{"role": "user", "content": "你好"}]

    管家.persist()
    另个 = Memory.Memory(path=str(路径), user_id="u001")
    另个.load()

    assert 另个.messages == [{"role": "user", "content": "你好"}]
    assert json.loads(路径.read_text(encoding="utf-8"))[0]["content"] == "你好"
