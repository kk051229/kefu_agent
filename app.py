"""客服工作台：聊天 / 订单 / 工单 / 退款审计 / 评测。

仍然是 Streamlit，但不再只有一个聊天框：
- 聊天页保留流式回答和 Trace；
- 订单、工单、退款、审计页直接查真实 MySQL；
- 评测页展示当前项目的固定评测数字。
"""
import asyncio
import queue
import threading

import streamlit as st

import auth
import db
import graph
import knowledge
import agent_trace as trace
import 限流
import Memory

st.set_page_config(page_title="客服工作台", page_icon="🎧", layout="wide")

页面列表 = ["聊天", "订单", "工单", "退款与审计", "评测"]


def 流式回答(管家, q):
    """把异步大脑桥接成同步生成器——st.write_stream 只认同步的。"""
    队列 = queue.Queue()
    结束 = object()

    def 后台跑():
        async def 收集():
            async for 片 in graph.answer_stream_async(管家, q):
                队列.put(片)

        try:
            asyncio.run(收集())
        except Exception as e:
            队列.put(f"\n[出错了：{e}]")
        finally:
            队列.put(结束)

    线程 = threading.Thread(target=后台跑, daemon=True)
    线程.start()
    while True:
        片 = 队列.get()
        if 片 is 结束:
            break
        yield 片


def 页面_聊天(user_id, 管家):
    st.subheader("聊天")
    st.caption("查订单、退款、改地址、政策问答、转人工；写操作会先要求确认。")

    for msg in 管家.messages:
        if msg["role"] in ("user", "assistant"):
            st.chat_message(msg["role"]).write(msg["content"])

    待发 = st.session_state.pop("pending_prompt", None)
    q = 待发 or st.chat_input("有什么可以帮您？")
    if q:
        st.chat_message("user").write(q)
        with st.chat_message("assistant"):
            st.write_stream(流式回答(管家, q))

    with st.expander("最近一次 Agent Trace（工具 / 检索 / 证据）"):
        rows = trace.最近(user_id, 1)
        if rows:
            t = rows[0]
            st.caption(
                f"request_id={t.get('request_id')} · "
                f"{t.get('latency_ms', 0)}ms · {t.get('started_at', '')}"
            )
            st.json(t)
        else:
            st.caption("还没有 trace；聊一句后再看。")


def _跳去聊天(提示词):
    st.session_state.pending_prompt = 提示词
    st.session_state.page = "聊天"
    st.rerun()


def 页面_订单(user_id):
    st.subheader("我的订单")
    try:
        rows = db.list_orders(user_id)
    except Exception as e:
        st.error(f"订单查询失败：{e}")
        return

    if not rows:
        st.info("还没有订单。")
        return

    st.dataframe(rows, width="stretch", hide_index=True)
    单号 = st.selectbox("选择订单查看详情", [r["order_id"] for r in rows])
    当前 = next(r for r in rows if r["order_id"] == 单号)
    st.write(当前)

    c1, c2 = st.columns(2)
    with c1:
        if st.button("在聊天里查这个订单", width="stretch"):
            _跳去聊天(f"帮我查订单 {单号}")
    with c2:
        if st.button("在聊天里申请退款", width="stretch"):
            _跳去聊天(f"我要退款 {单号}")


def 页面_工单(user_id):
    st.subheader("人工工单")
    try:
        rows = db.list_tickets(user_id)
    except Exception as e:
        st.error(f"工单查询失败：{e}")
        return

    if not rows:
        st.info("还没有工单。")
    else:
        st.dataframe(rows, width="stretch", hide_index=True)

    if st.button("在聊天里转人工"):
        _跳去聊天("我要转人工")


def 页面_退款审计(user_id):
    st.subheader("退款与审计")
    try:
        退款 = db.list_refunds(user_id)
        审计 = db.list_audit(user_id)
    except Exception as e:
        st.error(f"查询失败：{e}")
        return

    st.markdown("**退款单**")
    if 退款:
        st.dataframe(退款, width="stretch", hide_index=True)
    else:
        st.info("还没有退款单。")

    st.markdown("**订单审计**")
    if 审计:
        st.dataframe(审计, width="stretch", hide_index=True)
    else:
        st.info("还没有审计记录。")


def 页面_评测(user_id):
    st.subheader("评测与状态")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("pytest", "115+", "离线可跑")
    c2.metric("RAG 命中@3", "28/28", "34 题")
    c3.metric("Agent", "25/25", "25 条多轮")
    try:
        c4.metric("知识库", knowledge.collection.count(), "条")
    except Exception:
        c4.metric("知识库", "-", "查询失败")

    st.markdown(
        """
        - RAG：`python rag_eval.py` / `python hybrid_eval.py`
        - Agent：`python agent_eval.py`
        - 答案级：`python answer_eval.py`
        - 代码：`pytest`
        - Trace：`traces.jsonl`，也可通过 `GET /traces` 查询
        """
    )
    st.caption(f"当前用户：{user_id}；最近 trace：{len(trace.最近(user_id, 100))} 条")
    st.info("样本很小，数字只用于发现 bad case，不代表线上效果。")


# ============ 登录 ============
if "user_id" not in st.session_state:
    st.session_state.user_id = None
if "page" not in st.session_state:
    st.session_state.page = "聊天"
if "memories" not in st.session_state:
    st.session_state.memories = {}

st.title("客服工作台")

if st.session_state.user_id is None:
    st.subheader("请先登录")
    with st.form("登录"):
        user_id = st.text_input("用户编号", value="u001")
        password = st.text_input("密码", type="password")
        提交 = st.form_submit_button("登录")

    if 提交:
        键 = "streamlit-login:" + user_id.strip()
        if not 限流.允许(键, 上限=5):
            st.error(f"尝试太频繁，请 {限流.建议等待秒数(键)} 秒后再试")
        else:
            try:
                auth.登录(user_id.strip(), password)
            except auth.登录失败 as e:
                st.error(str(e))
            else:
                st.session_state.user_id = user_id.strip()
                st.session_state.page = "聊天"
                st.rerun()

    st.caption("演示账号：u001 / u002，密码 123456（新账号用 POST /register 注册）")
    st.stop()

user_id = st.session_state.user_id

with st.sidebar:
    st.markdown("## 🎧 客服 Agent")
    st.caption(f"已登录：**{user_id}**")
    当前页 = st.radio("功能", 页面列表, index=页面列表.index(st.session_state.page))
    st.session_state.page = 当前页
    st.divider()
    if st.button("退出登录", width="stretch"):
        st.session_state.user_id = None
        st.session_state.memories = {}
        st.session_state.page = "聊天"
        st.session_state.pending_prompt = None
        st.rerun()

if user_id not in st.session_state.memories:
    管家 = Memory.Memory(path=f"memory_{user_id}.json", user_id=user_id)
    管家.load()
    st.session_state.memories[user_id] = 管家
管家 = st.session_state.memories[user_id]

if 当前页 == "聊天":
    页面_聊天(user_id, 管家)
elif 当前页 == "订单":
    页面_订单(user_id)
elif 当前页 == "工单":
    页面_工单(user_id)
elif 当前页 == "退款与审计":
    页面_退款审计(user_id)
else:
    页面_评测(user_id)

