"""LangGraph 版客服大脑：有界 ReAct 循环（最多 MAX_STEPS 轮工具）。

图结构：
    ask ──有工具且没超步数──→ execute_tools ──→ ask
     │  └─没工具──────────→ final ───────────┐
     │  └─超步数/重复调用──→ answer（不带工具）┴─→ 收尾 ──→ END

和旧版（固定两轮）的区别：
1. 支持多步任务：查订单 → 看状态 → 改地址/退款，可以在一次对话里连续调工具；
2. 有停止条件：最多 MAX_STEPS 轮，重复调用同一个工具会被检测并停止；
3. 工具结果会截断，避免一次返回把上下文撑爆；
4. 记忆仍然从参数传入，并且整轮用同一个 Memory 锁串行，避免同一用户并发覆盖。
"""
import asyncio
import json
import operator
import os
from typing import Annotated, TypedDict

from langgraph.graph import END, StateGraph

import Memory
import main
import query_rewrite
import tools
import agent_trace as trace

MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "4"))
MAX_TOOL_CHARS = int(os.getenv("MAX_TOOL_CHARS", "2000"))


class State(TypedDict, total=False):
    """图上流转的状态（就是一个字典，每个节点都能读、能改）。"""
    messages: Annotated[list, operator.add]   # 追加：节点返回的新消息接到历史后面
    memory: object                            # 这个用户专属的管家（参数传进来，不是全局）
    msg: object                               # 当前这轮模型的原始返回
    reply: str                                # 最终要说给用户的话
    step: int                                 # 已经执行过几轮工具
    tool_history: Annotated[list, operator.add]  # 调用过的工具签名，用于重复检测
    stop: bool                                # 检测到重复调用，提前收尾


# ============ 小工具函数 ============

def _最新用户原话(messages):
    for m in reversed(messages):
        if m.get("role") == "user" and m.get("content"):
            return m["content"]
    return ""


def _调用签名(tc):
    return f"{tc.function.name}:{tc.function.arguments or ''}"


async def _最终回答(messages):
    """不带工具再问一次，让模型把工具结果组织成最终话术。"""
    try:
        final = await main.llm.achat(messages)
    except Exception:
        main.logger.exception("最终回答失败")
        return main.FALLBACK_REPLY
    choices = getattr(final, "choices", None)
    if not choices:
        return main.FALLBACK_REPLY
    return choices[0].message.content or main.FALLBACK_REPLY


# ============ 节点 ============

async def 节点_思考(state):
    """带工具问模型，让它决定：继续调工具，还是直接回答。"""
    if not main.检查工具配对(state["messages"]):
        main.logger.error("消息序列里存在孤立的 tool 消息，停止调用模型")
        return {"reply": main.FALLBACK_REPLY}

    try:
        response = await main.llm.achat(state["messages"], tools=tools.TOOLS)
    except Exception:
        main.logger.exception("LLM 调用失败")
        trace.记录("llm_error", step=state.get("step", 0))
        return {"reply": main.FALLBACK_REPLY}

    choices = getattr(response, "choices", None)
    if not choices:
        trace.记录("llm_empty", step=state.get("step", 0))
        return {"reply": main.FALLBACK_REPLY}
    msg = choices[0].message
    trace.记录(
        "llm",
        step=state.get("step", 0),
        tool_calls=[tc.function.name for tc in (msg.tool_calls or [])],
        reply_preview=(msg.content or "")[:160],
    )
    return {"msg": msg}


def 判断走哪(state):
    """条件边：返回下一站的名字。"""
    if state.get("reply"):                       # 模型调用失败，直接收尾
        return "收尾"

    msg = state.get("msg")
    if msg is None:
        return "收尾"

    if state.get("stop"):                        # 重复调用，别再让模型调工具
        return "answer"

    if getattr(msg, "tool_calls", None):
        if state.get("step", 0) >= MAX_STEPS:
            return "answer"                      # 步数用完：不带工具做最终回答
        return "execute_tools"

    return "final"


def 工具后走哪(state):
    """工具执行完之后：还能继续就回 ask，否则直接去 answer。

    先判断步数，避免"已经到上限还多问一次模型、再要它总结"的浪费。
    """
    if state.get("stop"):
        return "answer"
    if state.get("step", 0) >= MAX_STEPS:
        return "answer"
    return "ask"


async def 执行工具并回填(msg, 当前用户, 用户原话="", 已见调用=None, 历史=None):
    """把模型喊的工具逐个执行，返回 (要追加的消息, 新签名, 是否重复)。

    每个 tool_call 都必须有一条 role="tool" 的消息配对，否则下一次调 API 会 400。
    返回两条牌子：
    - assistant：模型喊了什么（带 tool_calls，后面要原样存进历史）
    - tool：工具答了什么（带 tool_call_id，和上面的调用配对）
    """
    已见 = set(已见调用 or [])
    新增消息 = [{
        "role": "assistant",
        "content": msg.content,
        "tool_calls": [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in msg.tool_calls
        ],
    }]

    新签名 = []
    stop = False

    for tc in msg.tool_calls:
        name = tc.function.name
        签名 = _调用签名(tc)
        新签名.append(签名)
        trace.记录("tool_call", name=name, signature=签名, duplicate=签名 in 已见)

        if 签名 in 已见:
            result = "检测到重复的工具调用，已停止；请根据已有信息直接回答用户。"
            stop = True
        else:
            try:
                args = json.loads(tc.function.arguments or "{}")
                if not isinstance(args, dict):
                    raise ValueError("参数必须是 JSON 对象")
            except Exception:
                result = "工具参数不是合法 JSON 对象，请重新调用并给出合法参数"
            else:
                # 多轮追问“那这个能退吗”先补成独立问题，再交给检索工具
                if name == "search_policy":
                    原问题 = str(args.get("question", ""))
                    新问题 = query_rewrite.改写(原问题, 历史 or [])
                    if 新问题 != 原问题:
                        args["question"] = 新问题
                        trace.记录(
                            "query_rewrite",
                            original=原问题,
                            rewritten=新问题,
                        )

                try:
                    result = await asyncio.to_thread(
                        tools.execute, name, args, 当前用户, 用户原话
                    )
                except Exception:
                    main.logger.exception("工具 %s 执行失败", name)
                    result = "工具执行失败，请转人工处理"

        文本 = "" if result is None else str(result)
        if len(文本) > MAX_TOOL_CHARS:
            文本 = 文本[:MAX_TOOL_CHARS] + f"...[已截断，原长 {len(文本)}]"

        trace.记录(
            "tool_result",
            name=name,
            blocked=文本.startswith("需要用户确认"),
            result_preview=文本[:400],
        )

        新增消息.append({
            "role": "tool",
            "tool_call_id": tc.id,
            "content": 文本,
        })

    return 新增消息, 新签名, stop


async def 节点_执行工具(state):
    """图里的工具节点：身份从管家拿（登录态），不从模型参数拿。"""
    当前用户 = getattr(state["memory"], "user_id", None)
    原话 = _最新用户原话(state["messages"])
    新增, 签名们, stop = await 执行工具并回填(
        state["msg"], 当前用户, 原话, state.get("tool_history") or [],
        历史=state["messages"],
    )
    trace.记录("step", step=state.get("step", 0) + 1, stop=stop)
    return {
        "messages": 新增,
        "step": state.get("step", 0) + 1,
        "tool_history": 签名们,
        "stop": stop,
    }


async def 节点_第二轮(state):
    """步数用完 / 重复调用：不带工具再问一次，做最终回答。"""
    return {"reply": await _最终回答(state["messages"])}


def 节点_最终(state):
    """没喊工具（打招呼、闲聊，或循环里直接给出答案）：这就是最终回复。"""
    msg = state.get("msg")
    内容 = getattr(msg, "content", None) if msg is not None else None
    return {"reply": 内容 or main.FALLBACK_REPLY}


def 节点_收尾(state):
    """把最终回复写回历史。理发和落盘在整张图跑完后统一做（见 answer_async）。"""
    return {
        "messages": [{
            "role": "assistant",
            "content": state.get("reply") or main.FALLBACK_REPLY,
        }]
    }


# ============ 画图 ============
builder = StateGraph(State)
builder.add_node("ask", 节点_思考)
builder.add_node("execute_tools", 节点_执行工具)
builder.add_node("answer", 节点_第二轮)
builder.add_node("final", 节点_最终)
builder.add_node("收尾", 节点_收尾)

builder.set_entry_point("ask")
builder.add_conditional_edges(
    "ask",
    判断走哪,
    {
        "execute_tools": "execute_tools",
        "final": "final",
        "answer": "answer",
        "收尾": "收尾",
    },
)
# 关键：工具执行完回到 ask，形成有界循环，而不是固定两轮
builder.add_conditional_edges(
    "execute_tools",
    工具后走哪,
    {"ask": "ask", "answer": "answer"},
)
builder.add_edge("final", "收尾")
builder.add_edge("answer", "收尾")
builder.add_edge("收尾", END)

app = builder.compile()


# ============ 对外接口 ============

async def _拿锁(memory, timeout=30):
    """跨事件循环/线程拿同一把用户锁；拿不到就告诉调用方稍后再试。"""
    if not hasattr(memory, "lock"):
        return
    ok = await asyncio.to_thread(memory.lock.acquire, True, timeout)
    if not ok:
        raise Memory.记忆忙("当前会话正在处理另一条消息，请稍后再试")


def _放锁(memory):
    if hasattr(memory, "lock"):
        try:
            memory.lock.release()
        except RuntimeError:
            pass


@main.计时器异步
async def answer_async(memory, q):
    """非流式入口：整轮串行（锁）→ 图 → 理发 → 原子落盘。"""
    await _拿锁(memory)
    本次trace = trace.开始(memory.user_id, q)
    reply = main.FALLBACK_REPLY
    try:
        messages = memory.messages
        main.确保人设(messages)
        messages.append({"role": "user", "content": q})

        try:
            结果 = await app.ainvoke({
                "messages": list(messages),      # 传副本进图，图的 reducer 会生成新列表
                "memory": memory,
                "step": 0,
                "tool_history": [],
            })
            新消息 = 结果.get("messages") or messages
            reply = 结果.get("reply") or main.FALLBACK_REPLY
        except Exception:
            main.logger.exception("图执行失败")
            新消息 = messages + [{"role": "assistant", "content": main.FALLBACK_REPLY}]
            reply = main.FALLBACK_REPLY

        # 图里流转完的完整历史（含本轮问答）搬回管家，再理发、落盘
        memory.messages[:] = 新消息
        try:
            await main.理发_async(memory.messages)
        except Exception:
            main.logger.exception("理发失败，跳过摘要")
        try:
            await asyncio.to_thread(memory.persist)
        except Exception:
            main.logger.exception("记忆落盘失败")
        return reply
    finally:
        trace.结束(本次trace, reply)
        _放锁(memory)


def answer(memory, q):
    """同步入口（终端 / Streamlit 用）：把异步图包一层。"""
    return asyncio.run(answer_async(memory, q))


# ============ 流式版：一边生成一边交卷 ============

async def answer_stream_async(memory, q):
    """流式版大脑：多步工具循环，最后一段边生成边 yield。

    第一轮（决定调不调工具）不能流，因为模型这时候没话可说；
    工具轮在循环里用普通请求，等模型不再调工具、或步数用完，再流式输出最终话术。
    """
    try:
        await _拿锁(memory, timeout=10)
    except Memory.记忆忙:
        yield "当前会话正在处理另一条消息，请稍后再试~"
        return

    reply = main.FALLBACK_REPLY
    本次trace = trace.开始(memory.user_id, q)
    try:
        messages = memory.messages
        main.确保人设(messages)
        messages.append({"role": "user", "content": q})

        for step in range(MAX_STEPS):
            try:
                response = await main.llm.achat(messages, tools=tools.TOOLS)
            except Exception:
                main.logger.exception("流式 LLM 调用失败")
                trace.记录("llm_error", step=step)
                reply = main.FALLBACK_REPLY
                yield reply
                break

            choices = getattr(response, "choices", None)
            if not choices:
                trace.记录("llm_empty", step=step)
                reply = main.FALLBACK_REPLY
                yield reply
                break

            msg = choices[0].message
            trace.记录(
                "llm",
                step=step,
                tool_calls=[tc.function.name for tc in (msg.tool_calls or [])],
                reply_preview=(msg.content or "")[:160],
            )
            if not getattr(msg, "tool_calls", None):
                # 模型直接给出答案（可能是第一轮打招呼，也可能是多步之后收尾）
                reply = msg.content or main.FALLBACK_REPLY
                yield reply
                break

            新增, 签名们, stop = await 执行工具并回填(
                msg, memory.user_id, q, 历史=messages
            )
            messages.extend(新增)

            if stop:
                reply = await _最终回答(messages)
                yield reply
                break
        else:
            # 步数用完：不带工具做最终流式回答
            片们 = []
            try:
                async for chunk in main.llm.astream(messages):
                    if not chunk.choices:              # 最后一片可能只带 usage，没有内容
                        continue
                    小片 = chunk.choices[0].delta.content
                    if 小片:
                        片们.append(小片)
                        yield 小片
            except Exception:
                main.logger.exception("流式收尾失败")
            reply = "".join(片们) or main.FALLBACK_REPLY
            if not 片们:
                yield reply
    except Exception:
        main.logger.exception("流式回答失败")
        reply = main.FALLBACK_REPLY
        yield reply
    finally:
        # 不管用户看到多少，历史都要收尾：写回回复 → 理发 → 落盘
        messages.append({"role": "assistant", "content": reply})
        try:
            await main.理发_async(messages)
        except Exception:
            main.logger.exception("理发失败，跳过摘要")
        try:
            await asyncio.to_thread(memory.persist)
        except Exception:
            main.logger.exception("记忆落盘失败")
        trace.结束(本次trace, reply)
        _放锁(memory)


if __name__ == "__main__":
    import Memory as _Memory

    管家 = _Memory.Memory(path="memory_graph_test.json")
    管家.load()
    print("图版客服：输入 exit 退出")
    while True:
        try:
            问题 = input("您：")
        except (KeyboardInterrupt, EOFError):
            break
        if not 问题.strip() or 问题.strip().lower() == "exit":
            break
        print("客服：", answer(管家, 问题))
