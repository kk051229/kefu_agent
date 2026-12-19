"""单文件 function calling 面试版。

运行：
    python function_calling_面试版.py

面试时只需要默写三段：
    1. TOOLS          工具说明书
    2. assistant_dict 把模型消息转成历史 dict
    3. run            问模型 → 执行工具 → 回填 → 再问

FakeLLM 用来离线演示；RealLLM 是真实 DeepSeek 适配器。
"""

import json
import os
from types import SimpleNamespace

# ============ 1. 工具说明书（给模型看） ============
TOOLS = [{
    "type": "function",
    "function": {
        "name": "check_order",
        "description": "根据订单号查询订单状态和配送地址",
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "订单号，例如 kx666",
                }
            },
            "required": ["order_id"],
        },
    },
}]

MAX_STEPS = 4
MAX_TOOL_CHARS = 2000


# ============ 2. 工具真身 + 登记簿 ============
def check_order(order_id):
    订单 = {
        "kx666": "派送中，配送到北京朝阳区",
        "kx888": "已签收，配送到广州天河区",
    }
    return 订单.get(order_id, f"没有找到订单 {order_id}")


def execute(name, args):
    if name == "check_order":
        return check_order(**args)
    raise ValueError(f"未知工具：{name}")


# ============ 3. 模型消息 → 历史 dict ============
def assistant_dict(msg):
    """SDK 的 message 对象不能直接塞回 messages，要转成 dict。"""
    d = {"role": "assistant", "content": msg.content}
    if msg.tool_calls:
        d["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in msg.tool_calls
        ]
    return d


# ============ 4. 核心循环（面试重点） ============
def run(llm, user_text, max_steps=MAX_STEPS):
    messages = [
        {"role": "system", "content": "你是客服；需要查订单时调用工具。"},
        {"role": "user", "content": user_text},
    ]
    seen = set()          # 同一轮里重复调用检测

    for step in range(1, max_steps + 1):
        try:
            msg = llm.chat(messages, tools=TOOLS)
        except Exception as e:
            return f"模型调用失败，请稍后再试：{e}"

        messages.append(assistant_dict(msg))

        # 没有工具调用 → 模型已经给出最终回答
        if not msg.tool_calls:
            return msg.content or "抱歉，我没理解，请再说一遍"

        stop = False
        for tc in msg.tool_calls:
            name = tc.function.name
            raw_args = tc.function.arguments or "{}"
            signature = (name, raw_args)

            if signature in seen:
                result = "检测到重复调用，请直接根据已有信息回答"
                stop = True
            else:
                seen.add(signature)
                try:
                    args = json.loads(raw_args)
                    if not isinstance(args, dict):
                        raise ValueError("工具参数必须是 JSON 对象")
                    result = execute(name, args)
                except Exception as e:
                    result = f"工具执行失败：{e}"

            text = str(result)
            if len(text) > MAX_TOOL_CHARS:
                text = text[:MAX_TOOL_CHARS] + "...[已截断]"

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,   # 必须和 assistant 的 id 配对
                "content": text,
            })

        if stop:
            return "检测到重复调用，已停止；请转人工"

    return "达到最大步数，转人工"


# ============ 5. 离线假模型：不花 API 钱 ============
def _msg(content=None, tool_calls=None):
    return SimpleNamespace(content=content, tool_calls=tool_calls or [])


def _call(name="check_order", arguments='{"order_id":"kx666"}', call_id="call_1"):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


class FakeLLM:
    """模拟模型：第一轮返回 tool_calls，第二轮根据 tool 结果收尾。"""

    def __init__(self, mode="ok"):
        self.mode = mode
        self.n = 0

    def chat(self, messages, tools=None):
        self.n += 1

        if self.mode == "always":
            # 每次参数都不同，专门测试 max_steps
            return _msg(tool_calls=[_call(
                arguments=json.dumps({"order_id": f"kx{self.n}"})
            )])

        if self.mode == "duplicate":
            # 每次都是同一个调用，专门测试重复检测
            return _msg(tool_calls=[_call()])

        if messages[-1]["role"] == "tool":
            return _msg(f"查询结果：{messages[-1]['content']}")

        if self.mode == "badjson":
            return _msg(tool_calls=[_call(arguments="{bad")])

        if self.mode == "unknown":
            return _msg(tool_calls=[_call(name="no_such_tool")])

        if "kx" in messages[-1]["content"]:
            return _msg(tool_calls=[_call()])

        return _msg("你好，我是客服小助手。")


# ============ 6. 真实 DeepSeek 适配器（可选） ============
class RealLLM:
    """把 SDK 的 response 拆成 message，保持和 FakeLLM 同一个契约。"""

    def __init__(self, model="deepseek-chat"):
        from openai import OpenAI

        self.client = OpenAI(
            api_key=os.environ["DEEPSEEK_API_KEY"],
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        )
        self.model = model

    def chat(self, messages, tools=None):
        kwargs = {"model": self.model, "messages": messages}
        if tools:
            kwargs["tools"] = tools
        response = self.client.chat.completions.create(**kwargs)
        return response.choices[0].message


if __name__ == "__main__":
    print("1 正常：", run(FakeLLM(), "帮我查订单 kx666"))
    print("2 打招呼：", run(FakeLLM(), "你好"))
    print("3 坏 JSON：", run(FakeLLM("badjson"), "查订单 kx666"))
    print("4 未知工具：", run(FakeLLM("unknown"), "查订单 kx666"))
    print("5 重复调用：", run(FakeLLM("duplicate"), "查订单 kx666"))
    print("6 超步数：", run(FakeLLM("always"), "查订单 kx666"))

    # 有 key 时取消注释，跑真实模型：
    # print("真实模型：", run(RealLLM(), "帮我查订单 kx666"))
