# 一个月学习计划：把客服 Agent 变成能投递的"主项目"

> 前提：每天 2–3 小时，每周 6 天，留 1 天缓冲。
> 目标不是"再写 5000 行功能"，而是三件事：
> 1. 项目**可信**（数字能复现、失败能讲清）；
> 2. 核心代码**能手敲**（function calling / RAG / JWT / 限流 / 记忆）；
> 3. 面试**能讲第二层**（每个设计说得出取舍和下一步）。

---

## 0. 先定边界：这个月不做什么

- 不做"多智能体协作"：这个项目没有真实场景，硬加会变成 demo 堆砌。
- 不做"从零训练大模型"：一个月不够，且 agent 实习的核心不是训练。
- 不刷 10 个新框架：LangGraph、FastAPI、Chroma 已经够用；把底层原理讲清比多学一个框架值钱。
- 不追求"功能数量"：面试官只问 3–5 个点，但会往下挖三层。

---

## 0.1 当前进度与计划调整（2026-11）

- Python 考试已结束；项目 Day 1 已完成：`pytest` 115 条、`rag_eval.py`、`agent_eval.py`、架构图。
- 你准备手写 function calling：**这是 Week 1 Day 2，优先做**；先手写，再读 `graph.py` 对照。
- 代码里已经加了 **Hybrid Retrieval（BM25+Dense+RRF）、证据置信度、Trace**，测试 115 条；
  Week 2 的重点从"从零实现"改成"**理解 + 评测 + 调参 + 讲清负结果**"。
- 你的目标是 **AI 全栈**：Week 3 增加"前端工作台"（FastAPI + Jinja/HTML/JS 或 React），
  不再只做 Streamlit 单页。
- 时间不够时的优先级：
  **手写 function calling > 理解 Hybrid/证据/Trace > 前端工作台骨架 > 部署/CI**。
- 2026-11-22 进度：真实 MySQL 集成测试 1 条通过；Streamlit 工作台 5 页；
  query rewrite 规则版；answer_eval 3 条冒烟；CI 已加；Docker 因本机未安装仍未实跑。

---

## 1. 四周路线图

### Week 1：跑通 + 手敲核心（把"AI 写的"变成"我的"）

| Day | 任务（2–3h） | 产出/验收 |
| --- | --- | --- |
| 1 | 跑通项目：`pytest` 115 条、`rag_eval.py`、`hybrid_eval.py`、`agent_eval.py`；读 `docs/architecture.md`；手画架构图 | 能不看代码画出"入口 → 图 → 工具 → DB/RAG/Trace → 记忆" |
| 2 | 从空白写 function calling 循环（含 max steps、坏 JSON、未知工具、重复调用） | 25 分钟内写出 30–40 行；4 条测试通过 |
| 3 | 从空白写 chunk + 检索 + cosine + 阈值；跑 `rag_eval.py` | 能解释"为什么自己算 cosine，不用 Chroma distance" |
| 4 | 从空白写 JWT 签发/验证 + PBKDF2；补篡改/过期/`alg=none` 测试 | 能解释多 worker 没配 `JWT_SECRET` 会怎样 |
| 5 | 复现同用户并发丢历史；加 per-user 锁 + 原子写；`asyncio.gather` 测试 | 能画"两个请求交错"的时间线 |
| 6 | 重写理发：按完整 turn 裁、保护 tool 配对、摘要失败不改历史 | 一条"不产生孤立 tool"的回归测试 |
| 7 | 模拟面试 1（20 题）；录 2 分钟 demo；把答不上的记下来 | 一份"我不会的 10 个点"清单 |

### Week 2：RAG 深度 + Agent 评测（理解新加的 Hybrid/证据/Trace）

| Day | 任务 | 产出/验收 |
| --- | --- | --- |
| 8 | Hybrid Retrieval：读懂 `retrieval.py` 的 BM25/分词/RRF/混合排序；补 exact-term benchmark（订单号/型号/满减/时间） | 10 条 exact-term 用例；Dense vs Hybrid 命中对比 |
| 9 | 证据置信度：`knowledge.评估证据` 的 sufficient/confidence 规则；补 5 条证据不足用例 | 能解释为什么“证据不足”要转人工 |
| 10 | Trace：`/traces` + Streamlit 面板；补 3 条 trace 断言 | 能看到一次请求的 LLM/工具/检索/证据 |
| 11 | 多轮 query 改写：把“那这个能退吗”补成独立问题（最近 2 轮） | 10 条 follow-up 测试；前后命中率对比 |
| 12 | RAG 数据集 34 → 60–100 题；重新标阈值；dev/test 分开 | 更新 `docs/evaluation.md` 的真实数字 |
| 13 | Agent 评测扩到 40 条；加轨迹指标（步数、无效调用、token/任务） | `agent_eval.py` 输出更完整的表 |
| 14 | prompt 版本化 + 超时/退避；模拟面试 2 | 改 prompt 能跑回归；3 条简历 bullet |

### Week 3：工程化 + 前端工作台（AI 全栈的关键一步）

| Day | 任务 | 产出/验收 |
| --- | --- | --- |
| 15 | 真实 MySQL 集成测试：退款/审计/幂等/并发（本地 MySQL 或 Docker） | 至少 6 条集成测试；迁移脚本跑两遍幂等 |
| 16 | 连接池 + 事务 + 压测 50 并发；记录 p50/p95/错误率 | 一份压测结果；知道瓶颈在哪 |
| 17 | 前端工作台骨架：FastAPI 提供 API + Jinja/HTML/CSS/JS（或 React）；登录 + 聊天页 | 浏览器能登录、发消息、看回复 |
| 18 | 工作台页面：订单 / 工单 / 退款审计 / Trace / 评测 | 4–5 个可点页面，不只是一个聊天框 |
| 19 | 知识库治理：上传/删除/审计 + 页面；只允许白名单格式 | 文档可管理；审计有记录 |
| 20 | Docker + CI + 部署：MySQL + API + 前端；`/health` 探活 | 一条命令起服务；CI 跑 pytest |
| 21 | 模拟面试 3；代码 review：删死代码、统一命名、补注释 | 一份 review checklist |

### Week 4：面试表达 + 可选差异化

| Day | 任务 | 产出/验收 |
| --- | --- | --- |
| 22 | 简历重写：4 条 bullet，每条"问题 → 动作 → 数字" | 一页简历；每个数字能复现 |
| 23 | 录 2 分钟 demo：登录 → 查订单 → 退款确认 → 政策 → 转人工 → 流式 | 视频能直接发给 HR |
| 24 | 30 道高频题：每题写 3 句答案 + 1 个追问 | 录音回听，去掉"背课文"感 |
| 25 | 限时手敲：function calling / RAG / JWT / 限流（各 25 分钟） | 4 个独立小文件 + 测试 |
| 26 | 系统设计 mock：1 万 QPS、10 万文档、多租户、模型挂了 | 能画架构图 + 说瓶颈 |
| 27 | 可选：多模态 MVP spike（见第 5 节） | 能 demo 一张售后图片 → 工单 |
| 28 | 可选：LoRA 只读原理 / 有 GPU 再做最小实验 | 能诚实说"了解但没实操" |
| 29 | 模拟面试 4（完整 45 分钟）；修最后 3 个弱项 | 一份最终问答卡 |
| 30 | 缓冲：投递、复盘、清理仓库 | 项目可分享、key 已轮换 |

---

## 2. 每天怎么分配时间

- 30 min：读官方文档/源码（只读当天要用的部分，不要从头读到尾）。
- 90 min：写代码/改项目（必须跑测试或评测）。
- 30 min：写 200 字"今天解决了什么、怎么验证、还有什么坑"。
- 30 min：口头复述（录音/对镜子），用"现象 → 假设 → 定位 → 修复 → 防回归"讲。

**规则**：每天必须有一个 artifact（测试、文档、评测数字、录音），否则不算完成。

---

## 3. 必须能白板手写（10 项）

| # | 内容 | 验收标准 |
| --- | --- | --- |
| 1 | Function calling 循环 | 无 tool_calls 返回；有则解析 JSON、执行、回填 `assistant(tool_calls)` + `tool`；最多 4 步；坏 JSON/未知工具/空 choices 不崩 |
| 2 | 工具 schema + registry + execute | 从零加一个工具，模型能调；模型多给的 `user_id` 被丢掉；参数错给可读错误 |
| 3 | 切块 | 300/60、按段落/句子、标题绑定、空输入、超长句硬切；5 条测试 |
| 4 | 检索 + cosine + 阈值 | embed → top-k → 自己算 cosine → 阈值拒答 → 带来源；空结果不崩 |
| 5 | JWT | base64url 去 padding、HMAC-SHA256、exp、篡改/过期/`alg=none` |
| 6 | PBKDF2 | 随机盐、20 万次、`compare_digest`、坏哈希返回 False |
| 7 | 滑动窗口限流 | 10 次放行、第 11 次拒、60 秒后恢复、`Retry-After` |
| 8 | 记忆裁剪 + 原子写 | 按完整 turn 裁；不切断 tool 配对；摘要失败不改历史；`os.replace` |
| 9 | FastAPI 鉴权 + SSE | `Depends` 验令牌；401/422/429；`data: {...}\n\n` + `[DONE]` |
| 10 | pytest mock | 假 LLM 返回 tool_calls 再返回文本；假 DB；图四条路径；不联网 |

**判断标准**：不是默写项目，而是"给空文件，25 分钟写出更小但行为一致的版本"。

---

## 4. 必须能讲清、但不用背语法（8 项）

- LangGraph 的 State / Reducer / 条件边 / checkpointer；能画"为什么图能表达循环"。
- `async/await`、事件循环、`asyncio.to_thread`、异步生成器、取消/`GeneratorExit`。
- SSE vs WebSocket、代理缓冲、心跳、断线重连。
- cosine / dot / L2、归一化、HNSW/ANN、recall。
- JWT 三段结构、HMAC、`alg` 混淆、过期/吊销/刷新。
- MySQL 索引、事务、隔离级别、rowcount、连接池、迁移。
- Docker 分层、healthcheck、`depends_on`、非 root、多 worker。
- Prompt injection（直接/间接）、guardrails、评测指标。

**看懂/会改就行**：Streamlit UI、Chroma 内部 HNSW、OpenAI SDK 内部、Pydantic/FastAPI 样板、Dockerfile/compose 样板、SQL DDL、日志/终端输入、`rag_eval` 报表格式。

---

## 5. 微调和多模态：要不要做？

### 5.1 先看岗位

| JD 关键词 | 优先级 | 建议 |
| --- | --- | --- |
| Agent / LLM 应用 / RAG / 工具调用 | P0 | **不做微调**；把 loop、eval、RAG、可靠性做深 |
| 模型训练 / 对齐 / 推理优化 | P1 | 做一个 **小** LoRA 实验，但要有数据构造和评测 |
| 多模态 Agent / 视觉问答 | P1 | 做一个 **小** 多模态售后 spike（图片 → 描述 → 工单） |
| 纯后端 / 平台 | P2 | 多模态和微调都不是重点；DB/并发/可观测性更重要 |

### 5.2 我的建议

**这个月不要碰微调。** 原因：

- 你没有 GPU 友好的训练环境，QLoRA 也要 1–2 天环境 + 数据 + 评测；
- 500 条工具调用数据做 LoRA，很难打赢 prompt + function calling；
- 面试官问"你的 LoRA 数据和 baseline 怎么设计"，答不上来会减分；
- 绝大多数 agent 实习 JD 要的是"会用模型 + 会评测 + 会工程"，不是"会训练"。

**如果一定要一个"亮眼"的差异化，优先做多模态售后**，因为它和客服场景天然契合：

- 用户拍一张破损/错发/发票照片；
- VLM 提取"破损位置、数量、订单号、发票抬头"；
- 走现有 `study`/`tuikuan` 工具建工单/退款；
- 有 10 张图的评测集（能否正确提取 + 是否该转人工）。

**最小多模态 MVP（2–3 天，Week 4 可选）**：

1. `POST /chat/image`（multipart：image + message）或前端上传；
2. 图片存本地/对象存储，限大小/类型；
3. 调一个 OpenAI 兼容的 VLM（如 Qwen2.5-VL / GLM-4V，SiliconFlow 上找）；
4. prompt：只提取结构化字段（是否破损/数量/订单号/发票抬头），不直接下结论；
5. 把结构化结果拼进用户消息，交给现有 agent；
6. 工具 `create_ticket` 带上图片 URL；
7. 10 张图的评测：字段准确率、是否误判、延迟、成本；
8. 隐私：图片保留期限、访问控制、日志不打 URL。

**最小 LoRA 实验（只在 JD 明确要训练时做，5–7 天）**：

- 数据：500–1000 条 `(用户话术, 期望 tool_calls JSON)`；
- 模型：Qwen2.5-1.5B/7B + QLoRA；
- baseline：同一个 prompt + function calling；
- 指标：JSON 合法率、工具名准确率、参数 exact match、延迟、显存；
- 结论要诚实：如果没打赢 baseline，就讲"我知道为什么"。

### 5.3 如果没做，面试怎么答

> "微调我了解 LoRA/QLoRA 的基本原理，但没实操；这个项目走的是 API + RAG + 工具调用路线。
> 如果岗位需要，我可以先做一个最小实验：500 条工具调用数据、Qwen2.5-1.5B、QLoRA，
> 用 JSON 合法率和工具名/参数准确率对比 prompt baseline。"

这比硬编"我做过微调"安全得多。

---

## 6. 每周自测（能答出来才算过）

**Week 1**
1. 画一遍"用户一句话 → 工具结果 → 最终回复"的消息序列，标出 `tool_call_id`。
2. 为什么理发不能按条数删？画一个会被切断的例子。
3. 同一用户两个请求同时进来，锁加在哪一层？多 worker 为什么不够？
4. JWT 内容谁都能看，为什么能防伪造？`alg=none` 怎么防？
5. 干净 clone 为什么能离线跑测试？conftest 做了什么？

**Week 2**
6. 0.50 阈值怎么来的？cosine 和 L2 的区别？为什么不用 Chroma distance？
7. 34 题调参又报指标，算过拟合吗？你怎么切 dev/test？
8. "那这个能退吗"怎么检索？query 改写怎么做？
9. Agent 评测为什么不能只看第一轮工具名？
10. 退款/改地址的确认门放在 prompt 还是代码？为什么？

**Week 3**
11. 退款幂等键怎么设计？重复提交返回什么？
12. `UPDATE` 相同值 rowcount=0 会怎样？`FOUND_ROWS` 解决什么？
13. 连接池/事务/行锁分别解决什么问题？
14. 多 worker 部署，记忆/限流/JWT 各会出什么问题？
15. RAG 文档里藏了恶意指令，怎么防？

**Week 4**
16. 如果流量涨 100 倍，哪里先崩？怎么改？
17. 如果知识库 10 万篇，检索/索引/启动怎么改？
18. 如果 DeepSeek 挂了，怎么降级？
19. 如果重做，架构怎么改？先做什么？
20. 你最大的技术难点是什么？讲一个你亲手定位的 bug。

---

## 7. 交付物 checklist

- [ ] `README.md`：真实数字、架构图、已知限制、下一步；
- [ ] `docs/architecture.md`：组件图 + 时序图 + 取舍；
- [ ] `docs/evaluation.md`：RAG + Agent 评测方法/结果/局限；
- [ ] `pytest` 115 条离线全绿；
- [ ] `rag_eval.py` / `hybrid_eval.py` / `agent_eval.py` 可复现；
- [ ] `/traces` 能看到一次请求的 LLM/工具/检索/证据；
- [ ] 2 分钟 demo 视频；
- [ ] 一页简历（4 条 bullet，数字可复现）；
- [ ] 30 道高频题 + 5 条追问链；
- [ ] 清理 `.env` / `memory_*.json` / `chroma_data` / `.venv`；如分享过，轮换 key；
- [ ] 项目能 `git clone` 后按 README 跑起来（至少测试和评测）。

---

## 8. 如果只有 3 天 / 1 周

**3 天**：Day 2（function calling 手敲）+ Day 3（RAG cosine/评测）+ Day 5（并发锁）。
**1 周**：Week 1 全做 + Day 8（query 改写）+ Day 22（简历）+ Day 23（demo）。

---

## 9. 最后：怎么判断自己准备好了

不是"功能都写完了"，而是：

- 你能在白板上画出架构，并说出每个箭头的失败模式；
- 你能解释项目里每一个数字是怎么来的，不能复现的就不写；
- 你能当场改一个工具/加一个测试/调一个阈值；
- 你能诚实说"这块我没做，但我知道它会怎么坏、怎么验证"。

做到这四条，这个项目就足够你投 agent 实习了。

