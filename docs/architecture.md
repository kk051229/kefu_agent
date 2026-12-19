# 架构说明

## 1. 目标与边界

*  
所有写操作可审计、可确认、可幂等；模型负责理解与话术，代码负责规则与安全。

**不是**：开放式自主 Agent。客服场景里"模型自己决定退多少钱/改什么状态"是风险，不是卖点。
所以默认走**有界 ReAct**：最多 4 轮工具，重复调用会停，写操作要用户确认。

## 2. 组件图

```mermaid
flowchart TD
    U[用户] --> E1[终端 main.py]
    U --> E2[Streamlit app.py]
    U --> E3[FastAPI api.py]
    E1 --> G[graph.py 有界 ReAct]
    E2 --> G
    E3 -->|JWT 验签| G
    G --> L[LLM.py DeepSeek]
    G --> T[tools.py 7 个工具]
    T --> DB[(MySQL: orders/users/coupons/tickets/refunds/order_audit)]
    T --> K[knowledge.py RAG]
    K --> R[retrieval.py BM25 + RRF]
    R --> C[(Chroma 候选召回)]
    R --> EM[embedding.py bge-m3]
    G --> QW[query_rewrite.py 多轮追问改写]
    QW --> T
    G --> M[Memory.py 每用户记忆 + 锁]
    M --> F[(memory_*.json 原子写)]
    G -.-> TR[agent_trace.py /traces]
    T -.-> TR
    TR --> TF[(traces.jsonl)]
    A[auth.py PBKDF2 + JWT] --> DB
    RATE[限流.py 滑动窗口]
```

## 3. 一次工具调用的时序

```mermaid
sequenceDiagram
    participant C as 客户端
    participant A as api.py
    participant G as graph.py
    participant L as DeepSeek
    participant T as tools.py
    participant D as MySQL

    C->>A: POST /chat + Bearer token
    A->>A: 验签 → user_id；限流
    A->>G: answer_async(memory, q)
    G->>G: 拿 Memory 锁；追加 user 消息
    G->>L: chat(messages, tools)
    L-->>G: tool_calls(check_order, kx666)
    G->>T: execute("check_order", {...}, user_id, 用户原话)
    T->>D: SELECT * FROM orders WHERE order_id=...
    D-->>T: row（含 user_id）
    T-->>G: 订单状态/地址（或"没找到"）
    G->>L: chat(messages + assistant/tool)
    L-->>G: 最终话术
    G->>G: 理发 → 原子落盘 → 释放锁
    G-->>A: reply
    A-->>C: {"reply": ...}
```

## 4. 写操作的安全链

以退款为例：

```
用户说"我要退款 kx666"
  → 模型调用 tuikuan(kx666)
  → tools.execute 检查用户原话是否含"确认"：没有 → 返回"需要用户确认"，不写库
  → 模型请用户确认
用户说"确认"
  → 模型再次调用 tuikuan(kx666)
  → execute 放行 → tuikuan 查订单归属/状态
  → db.create_refund：idempotency_key = user:order:refund
       ├─ 已存在 → 返回已有退款单（不重复）
       └─ 不存在 → INSERT refunds + INSERT order_audit（同一事务）
  → 返回退款单号/状态
```

**分工**：

| 层 | 负责 |
| --- | --- |
| Prompt | 语气、格式、什么时候该问确认 |
| Graph | 多步循环、最大步数、重复调用、错误兜底 |
| tools.py | 工具参数、业务规则（状态机/归属/确认门）、结果格式化 |
| db.py | 事务、行锁、`WHERE user_id`、幂等键、审计 |
| auth/api | 身份只从 JWT 来、401/403/404/429、CORS |

## 5. 关键决策与取舍

| 决策 | 为什么 | 代价/下一步 |
| --- | --- | --- |
| 有界 ReAct，而不是无限循环 | 客服要可预测、可审计、控成本 | 复杂任务最多 4 步；可调 `AGENT_MAX_STEPS` |
| 写操作确认门 | 模型不能自己决定退款/改地址/改状态 | 多一轮交互；确认词只认"确认/确定/同意" |
| 同一用户 `threading.Lock` | API/Streamlit/终端可能在不同事件循环 | 单进程有效；多 worker 要 Redis/DB 锁 |
| 显式 cosine，不依赖 Chroma distance | 旧库 l2 / 新库 cosine 会让阈值漂 | 多一次向量点积；阈值需在 dev 集标定 |
| Hybrid：BM25 + Dense + RRF | 纯向量对订单号/型号/政策术语不稳 | 34 题上还没超过 Dense；要加 exact-term 基准调权重 |
| 证据置信度用确定性规则 | 可测试、可解释、不额外烧 token | 不是 LLM judge；阈值/权重需要更多样本标定 |
| Trace 用 contextvars + JSONL | 不引入新服务，工具线程里也能记录 | 本地文件；没有采样/脱敏/保留策略 |
| query rewrite 先用规则 | 多轮“这个/那个”不补全，embedding 检索不到 | 复杂指代还要接 LLM；规则只能补最近订单号 |
| 工作台先用 Streamlit 5 页 | 快速把聊天/订单/工单/退款/评测串起来 | 不是 React 产品前端；样式和交互仍是 demo 级 |
| 退款幂等键 + 审计 | 防重复退款、出纠纷可查 | `refunds`/`order_audit` 需要迁移 |
| 记忆 JSON 原子写 | 写一半崩了不能丢历史 | 单机文件；多 worker 要换存储 |
| 测试离线（假 embedding） | 干净 clone 也能 `pytest` | 测不到真实召回；真实评测另跑 `rag_eval.py` |
| 保留手写版 + 图版 | 面试能对照讲"框架管了什么" | 两份逻辑要同步；手写版已修身份传递 |

## 6. 失败模式（面试可讲）

| 故障 | 现在的行为 | 下一步 |
| --- | --- | --- |
| LLM 第一轮报错 | 返回兜底话术，历史留 assistant 兜底 | 重试/降级模型 |
| 工具参数不是 JSON | 回填"参数不合法"，让模型重试 | 更细的 Pydantic 校验 |
| 工具重复调用 | 检测签名，停止并让模型总结 | 按工具类型设置不同重试策略 |
| 超最大步数 | 不带工具做最终回答 | 转人工/工单 |
| 同一用户并发 | 锁串行，后到最多等 30s | 超时返回 429 + 排队 |
| 记忆文件损坏 | 改名 `.broken`，空历史启动 | 告警 + 备份 |
| 退款表不存在 | 工具报错，用户看到"转人工" | 启动时检查迁移版本 |
| 向量模型换了 | 缓存 key 带模型/维度，自动重算 | 重建 Chroma + 重跑评测 |
| RAG 阈值漂移 | 启动 `knowledge.自检()` 可查 | CI 里跑评测 + 断言 |
