"""最小 function calling 循环：用“假模型”演示消息流，不花 API 钱。

先运行：
    python examples/function_calling_最小版.py

看懂消息怎么一进一出，再去写真的模型调用。
"""

import json
import re

# ============ 1. 工具说明书：给模型看的 JSON Schema ============
TOOLS = [
    {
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
    }
]


# ============ 2. 工具真身：真正干活的 Python 函数 ============
def check_order(order_id):
    订单 = {
        "kx666": "派送中，配送到北京朝阳区",
        "kx888": "已签收，配送到广州天河区",
    }
    return 订单.get(order_id, f"没有找到订单 {order_id}")


def execute_tool(name, args):
    """工具登记簿：模型只给名字和参数，这里负责真正调用。"""
    if name == "check_order":
        return check_order(**args)
    return f"未知工具：{name}"


# ============ 3. 假模型：模拟“模型返回 tool_calls” ============
def fake_llm(messages):
    """真实模型会看完整历史；这里用规则模拟，方便观察消息流。"""
    最后一条 = messages[-1]

    # 如果上一条是工具结果，说明工具已经跑完了，直接组织最终回答
    if 最后一条["role"] == "tool":
        return {
            "role": "assistant",
            "content": f"查询结果：{最后一条['content']}",
        }

    用户话 = 最后一条["content"]
    单号 = re.search(r"kx\d+", 用户话)
    if 单号 and ("查" in 用户话 or "订单" in 用户话):
        return {
            "role": "assistant",
            "content": None,          # 模型决定调工具时，正文可以为空
            "tool_calls": [
                {
                    "id": "call_1",   # 这次调用的身份证，后面 tool 消息要回填
                    "type": "function",
                    "function": {
                        "name": "check_order",
                        "arguments": json.dumps(
                            {"order_id": 单号.group(0)}, ensure_ascii=False
                        ),
                    },
                }
            ],
        }

    return {"role": "assistant", "content": "你好，我是客服小助手。"}


# ============ 4. 循环：问模型 → 调工具 → 再问模型 ============
def run(用户话, max_steps=4):
    messages = [
        {"role": "system", "content": "你是客服；需要查订单时调用工具。"},
        {"role": "user", "content": 用户话},
    ]

    for step in range(1, max_steps + 1):
        assistant = fake_llm(messages)
        messages.append(assistant)          # 模型说了什么，先存进历史

        tool_calls = assistant.get("tool_calls")
        if not tool_calls:
            print(f"最终回答：{assistant['content']}")
            break

        for tc in tool_calls:
            name = tc["function"]["name"]
            args = json.loads(tc["function"]["arguments"])   # 注意：是字符串
            print(f"第 {step} 轮：模型要调 {name}({args})")

            result = execute_tool(name, args)
            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],    # 必须和上面 assistant 的 id 配对
                "content": str(result),
            })
    else:
        print("步数用完，转人工")

    print("\n完整消息序列：")
    for m in messages:
        print(m)
    print("-" * 60)


if __name__ == "__main__":
    run("帮我查订单 kx666")
    run("你好")
