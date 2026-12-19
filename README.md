# 客服 Agent（手搓版）

一个面向售后场景的客服 Agent：查订单、改地址、退款、查优惠券、转人工工单、政策问答。
function calling、记忆、RAG 检索均为自己实现；主流程用 LangGraph 画成一张**有界 ReAct 状态图**
（最多 `AGENT_MAX_STEPS` 轮工具调用），不是固定两轮。

> 这个项目刻意保留了"手写版 `main.answer`"和"LangGraph 版 `graph.answer_async`"两份实现，
> 方便对照讲清楚"不用框架怎么写 / 用图解决了什么"。

## 功能特性

- **登录鉴权**：注册 / 登录换 JWT 令牌；密码存 PBKDF2 加盐哈希，不存明文
- **订单归属校验**：订单查询、改地址、改状态、退款都校验"这单是不是你的"，别人的单一律查不到、改不动
- **订单查询**：按订单号查物流状态与配送地址（MySQL 真查库）
- **修改地址 / 修改订单状态**：受控状态机，已发货不能改地址，不能直接把订单改成"已退款"
- **退款申请**：真写 `refunds` 表；同一订单幂等（`idempotency_key`），不会重复退；写 `order_audit` 审计
- **用户确认门**：退款 / 改地址 / 改状态必须由用户明确回复"确认"，工具层会校验，模型不能自己决定
- **优惠券查询**：真查库，没有就说没有
- **转人工工单**：用户问题真落库（tickets 表），人工客服可捞取处理
- **政策问答（RAG）**：20 条短政策 + 长文档切块，bge-m3 向量化，Chroma 召回；**BM25 + Dense + RRF + 启发式重排**，Python 显式 cosine 做域外闸门
- **证据置信度**：检索结果带来源、相关度、证据是否充分；证据不足时提示转人工，不让模型硬编
- **Agent Trace**：每次请求记录 LLM 决策、工具调用、检索命中、证据判断和耗时，可查 `/traces`
- **多轮 + 跨会话记忆**：按用户分文件存储，超长对话按完整 turn 压缩成摘要；原子写，坏文件不崩
- **同一用户串行**：每个 `Memory` 一把锁，同一用户并发请求不会互相覆盖；跨用户仍然并发
- **三种形态**：终端 / Streamlit 工作台 / FastAPI 接口，共用同一套大脑
- **Streamlit 工作台**：聊天、订单、工单、退款与审计、评测 5 个页面，数据直查 MySQL
- **多轮 query rewrite**：把“那这个能退吗”补成“订单 kx888 能退吗”，再检索
- **流式对话**：`POST /chat/stream`（SSE）边生成边返回；多步工具循环后流式收尾
- **对话历史**：`GET /history` 查看、`DELETE /history` 清空（只清聊天记录，不动业务数据）

## 技术栈

- Python 3.12
- 标准库手搓 JWT（HS256）+ PBKDF2 密码哈希
- OpenAI SDK（兼容接口：DeepSeek chat 负责对话，硅基流动 BAAI/bge-m3 负责向量化）
- MySQL + PyMySQL（订单 / 优惠券 / 工单 / 退款 / 审计）
- ChromaDB（候选召回；最终阈值在 Python 里算 cosine）
- BM25 + RRF + 启发式重排（Hybrid Retrieval，无额外依赖）
- LangGraph（有界 ReAct 状态图）
- FastAPI + uvicorn（HTTP 接口、异步、SSE、CORS）
- Streamlit（网页界面）
- pytest（115 条单元测试，mock LLM / DB，干净环境离线可跑）

## 项目结构

| 文件 | 职责 |
| --- | --- |
| `graph.py` | LangGraph 版主流程：`ask ⇄ execute_tools` 有界循环 → `final/answer` → 收尾 |
| `main.py` | 手写版对照实现 + 人设 + 理发（按完整 turn 裁剪）+ 消息配对检查 |
| `auth.py` | PBKDF2 密码哈希 + JWT 签发/验证（HS256 手搓版，拒绝 `alg=none`） |
| `tools.py` | 7 个工具的 Schema / 实现 / 注册 / 用户确认门 / 状态机 |
| `db.py` | MySQL 访问层（订单、优惠券、工单、退款、审计；事务 + `FOUND_ROWS`） |
| `Memory.py` | 跨会话记忆（原子写、坏文件容错、每用户锁） |
| `LLM.py` | DeepSeek 聊天封装 + token 用量统计 + `max_tokens` 成本控制 |
| `llm_base.py` | 模型客户端父类（按事件循环发放异步客户端、超时/重试、锁） |
| `embedding.py` | bge-m3 向量化（批量）+ cosine |
| `knowledge.py` | 政策知识库 + 长文档切块 + Chroma 集合 + Hybrid Retrieval + 证据置信度 + 自检 |
| `retrieval.py` | BM25 / 分词 / RRF / 启发式混合排序（无额外依赖） |
| `agent_trace.py` | 每请求 Trace：LLM / 工具 / 检索 / 证据 / 耗时，落 JSONL |
| `query_rewrite.py` | 多轮追问改写：把“那这个能退吗”补成独立问题 |
| `chunking.py` | 长文档切块（按段落、按句、标题绑定、重叠） |
| `rag_eval.py` | RAG 评测集（34 题）+ dev/test 切分 + 阈值扫描 |
| `hybrid_eval.py` | Dense vs Hybrid 的冒烟对比评测 |
| `answer_eval.py` | 答案级评测：LLM-as-judge 看 faithful / complete / safe |
| `agent_eval.py` | Agent 工具选择评测（25 条多轮话术，跑真实模型，替换 DB/Chroma） |
| `api.py` | FastAPI 入口（登录/注册/chat/流式/history/orders/traces/health/stats） |
| `app.py` | Streamlit 工作台：聊天 / 订单 / 工单 / 退款审计 / 评测 |
| `限流.py` | 按用户的滑动窗口限流 |
| `migrate_auth.py` | 给老数据库补 users / user_id / refunds / order_audit（幂等） |
| `tests/test_mysql_integration.py` | 真实 MySQL 端到端：查改退幂等 + 审计（`TEST_MYSQL=1` 才跑） |
| `.github/workflows/ci.yml` | GitHub Actions：离线 pytest + MySQL 8 服务上的真实集成测试 |
| `tests/` | pytest 单元测试（115 条） |
| `examples/function_calling_最小版.py` | 不调用真模型的最小 function calling 循环，用来学消息流 |
| `docs/` | 架构、评测、一个月学习计划 |
| `面试问答.md` | 项目介绍、简历写法、高频追问 |

## 快速开始

1. 安装依赖：

```bash
pip install -r requirements-dev.txt   # 含生产依赖 + pytest
```

2. 配置密钥：复制 `.env.example` 为 `.env`，填入 `DEEPSEEK_API_KEY`、`SILICONFLOW_API_KEY`、MySQL 连接信息，以及 `JWT_SECRET`：

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

3. 初始化数据库：

```bash
mysql -u root -p < schema.sql     # 新库：建表 + 演示数据（会先删后插）
python migrate_auth.py            # 老库：只补表/列，不动数据（幂等）
```

4. 启动（三选一，都要先登录，演示账号 `u001` / `u002`，密码 `123456`）：

```bash
python main.py                          # 终端版
streamlit run app.py                    # 工作台：聊天/订单/工单/退款审计/评测
uvicorn api:app --reload --port 8000    # API 版，文档在 http://127.0.0.1:8000/docs
```

5. 跑测试（不需要 API key，不需要 MySQL）：

```bash
pytest                                 # 115 passed, 1 skipped，约 6 秒
```

真实 MySQL 集成测试（需要本机 MySQL 已启动、表已迁移）：

```bash
$env:TEST_MYSQL="1"                    # PowerShell
pytest tests/test_mysql_integration.py -q
```

6. 跑评测（需要真实 key）：

```bash
python rag_eval.py                     # RAG：34 题，Dense + 阈值扫描
python hybrid_eval.py                  # Dense vs Hybrid（BM25+RRF）对比
python agent_eval.py                   # Agent：25 条多轮话术，统计工具选择/确认门
python answer_eval.py --limit 5        # 答案级：LLM-as-judge
python knowledge.py                    # 检索自检：用自身向量应能找回自己
```

7. API 调用示例（先登录换令牌，再带令牌聊天）：

```bash
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/login \
  -H "Content-Type: application/json" \
  -d '{"user_id":"u001","password":"123456"}' | python -c "import sys,json;print(json.load(sys.stdin)['token'])")

curl -X POST http://127.0.0.1:8000/chat \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message":"帮我查订单 kx666"}'
```

流式版（`-N` 关掉 curl 的缓冲，才能看到字一片片到达）：

```bash
curl -N -X POST http://127.0.0.1:8000/chat/stream \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message":"帮我查订单 kx666"}'
```

## 部署

```bash
docker compose up -d --build     # 拉起 MySQL + API，自动执行 schema.sql
curl http://localhost:8000/health
```

> Dockerfile / compose 已经写好，但本机没装 Docker，**没有实跑验证**；上线前请在目标环境跑一遍。

## 工作原理

### 1. 对话主流程（LangGraph 有界 ReAct）

```
ask ──有工具且 step < MAX_STEPS──→ execute_tools ──→ ask
 │  └─没工具────────────────────→ final ──────────┐
 │  └─超步数 / 重复调用─────────→ answer（不带工具）┴─→ 收尾 ──→ END
```

- `ask`：把历史 + 工具说明书发给模型，让它决定「继续调工具 / 直接回答」；
- `execute_tools`：执行工具，结果以 `role="tool"` 回填（带 `tool_call_id` 与调用配对）；
- 循环最多 `AGENT_MAX_STEPS`（默认 4）轮；重复的 `(tool, args)` 会被检测并停止；
- 工具结果超过 `MAX_TOOL_CHARS`（默认 2000 字）会截断，避免撑爆上下文；
- `answer`：步数用完或重复调用时，不带工具再问一次，让模型总结；
- `收尾`：回填最终回复 → 理发 → 落盘。管家从参数传入，不用全局变量。

手写版 `main.answer` 是固定两轮，保留作对照；生产入口走 `graph.answer_async`。

### 2. 流式对话（SSE）

- 工具决策轮不流（模型在决定调不调工具，没话可说）；
- 工具轮在循环里用普通请求，直到模型不再调工具、或步数用完；
- 最后一段用 `stream=True` 边生成边转发；每片 `data: {"text": ...}`，结束发 `data: [DONE]`；
- `stream_options={"include_usage": True}` 让流式请求的 token 也进 `/stats`；
- 生成器 `finally` 收尾：写回回复 → 理发 → 落盘。

### 3. RAG 检索（Hybrid Retrieval → 证据判断 → 生成）

- 短政策「一条 = 一块」；长文档经 `chunking.py` 切块（约 300 字/块，相邻块重叠 60 字，章节标题与正文绑定）；
- bge-m3 **批量**向量化后存 ChromaDB；向量按「模型 + 维度 + 内容指纹」缓存，知识库不变时启动零 API 调用；
- **Dense 召回**：Chroma 取候选，Python 显式算 cosine，top1 `>= 0.50` 才进入融合（域外闸门）；
- **BM25 召回**：中文单字 + 双字、英文/订单号整词，补足订单号、型号、政策术语这类精确词；
- **RRF 融合 + 启发式重排**：融合 dense / BM25 排名，再用 dense、BM25、词项重合做轻量排序；dense top1 很确信（`>= 0.65`）时保留锚点，避免 BM25 把明显正确的答案挤掉；
- **证据置信度**：`knowledge.评估证据` 根据 top1 分数、与第二名间隔给出 `sufficient` / `confidence`；证据不足时工具结果以 `【证据不足】` 开头，提示转人工；
- 检索结果作为工具结果回填，带 `[资料1｜来源：...｜相关度 ...]`，模型据此作答；
- 第 1 名不够像就整体拒答，避免把八竿子打不着的段落塞给模型。

**真实评测（2026-11，34 题，dev/test 切分）**：

| 指标 | Dense | Hybrid |
| --- | --- | --- |
| 命中@1 | 27/28 | 27/28 |
| 命中@3 | 28/28 | 28/28 |
| 跨文档覆盖@3 | 4/4 | 3/4 |
| 域外误放行 | 0/6 | 0/6 |

> 结论要诚实：在这 34 道通用题上，Hybrid 的命中@3 与 Dense 持平，跨文档覆盖少 1 道；  
> 当前样本里几乎没有“订单号/型号”这类精确词，所以还证明不了 Hybrid 的优势。  
> 下一步要加专门的 exact-term benchmark，并调融合权重，不能拿“加了 BM25”当效果提升。

**复现**：

```bash
python rag_eval.py       # Dense + 阈值扫描
python hybrid_eval.py    # Dense vs Hybrid 的命中对比
```

### 4. 记忆与并发

- 每个用户一个 `memory_{user_id}.json`，启动时读回；超过 40 条按**完整 turn** 压缩成摘要；
- 裁剪不会切断 `assistant(tool_calls)` 和 `tool` 的配对；切完会跑 `检查工具配对`；
- 原子写：临时文件 + `os.replace`，写一半崩了不会留下半截 JSON；坏文件改名 `.broken` 并降级为空历史；
- 同一用户每个 `Memory` 一把 `threading.Lock`，API / Streamlit / 终端跨事件循环也能串行；
- 跨用户仍然并发；多进程部署需要把锁换成 Redis/DB 锁（见"已知限制"）。

### 5. 身份、鉴权与写操作安全

- 密码存 PBKDF2 加盐哈希（20 万次迭代），验证用定长时间比较；
- 登录签发 JWT（HS256 手搓版）：`header.payload.signature` 三段 base64，签名 = HMAC-SHA256(前两段, `JWT_SECRET`)，2 小时过期；
- 每个请求带 `Authorization: Bearer <令牌>`，`当前用户` 依赖验签后拿到 `user_id`，失败返回 401；
- 身份只从令牌来：请求体里的 `user_id` 不看，模型参数里的 `user_id` 也丢掉；
- 越权防护三层：工具先查归属，`UPDATE ... WHERE order_id=? AND user_id=?` 兜底，别人的订单和"不存在"回同一句话；
- 写操作：退款 / 改地址 / 改状态要求用户明确确认；状态机只允许 `待发货→已取消`、`已发货/派送中→已签收`；
- 退款幂等：`refunds.idempotency_key = user_id:order_id:refund`，重复提交返回已有退款单；
- 审计：改地址 / 改状态 / 退款都写 `order_audit`，出纠纷能查谁在什么时候改了什么。

### 6. Agent Trace

- `agent_trace.py` 用 `contextvars` 记录一次请求的 `llm` / `tool_call` / `tool_result` / `retrieval` / `step` 事件；
- 工具在 `asyncio.to_thread` 里执行时，contextvars 会复制到线程，所以 `search_policy` 的检索命中也能进同一条 Trace；
- 每次请求落一行 `traces.jsonl`，带 `request_id`、`user_id`、`latency_ms`、最终回复；
- API：`GET /traces`、`GET /traces/{request_id}`（只能查自己的）；
- Streamlit 聊天页底部有“最近一次 Agent Trace”折叠面板，能直接看到工具/检索/证据。
- 局限：本地 JSONL，不是生产级 trace 存储；没有采样、脱敏、保留策略。

### 7. 工程化

- **115 条 pytest**：工具分支与越权、退款幂等、图的有界循环/多步/重复/超步数/流式、HTTP 校验、登录/令牌（含 `alg=none`）、限流、历史记录、切块、检索 cosine、Hybrid/RRF/证据置信度/Trace、理发配对、坏文件容错；
- 测试离线：`tests/conftest.py` 在 import 前填假 key、把 Chroma/缓存/Trace 指到 `tests/.test_data`、把 embedding 换成确定性假向量；
- `/health` 探活（数据库不通返回 503）、`/stats` 看累计 token 用量、`/traces` 看最近请求 Trace；
- 限流：聊天每用户每分钟 10 次，登录每账号每分钟 5 次，注册每账号每分钟 5 次；超限返回 429 + `Retry-After`；
- 日志：异常只进日志，用户只看到兜底话术；`/chat` 最外层也有兜底，不把 500 堆栈丢给用户；
- CORS：`CORS_ORIGINS` 可配置（默认 `*`，Bearer token 不走 cookie）。

## Agent 评测（`agent_eval.py`）

25 条多轮话术，覆盖：打招呼 / 域外 / 查订单 / 缺参数追问 / 退款需确认 / 改地址需确认 / 改状态需确认 / 政策 / 转人工 / 多步任务。
只替换 MySQL / Chroma，**不替换 `tools.execute`**，所以用户确认门是真实生效的。

**真实结果（2026-11，跑两遍）**：

| 指标 | 结果 |
| --- | --- |
| 通过 | 25/25（两遍都是 100%） |
| 平均耗时 | 约 2.0s / 条 |
| token | 约 65k 输入 / 2k 输出（全量一遍） |

> 同样是 25 条小样本，且 DB/Chroma 是假的；它证明"工具选择 + 确认门"链路通了，不证明真实业务成功率。  
> 真实 MySQL 的查改退/幂等/审计另由 `tests/test_mysql_integration.py` 覆盖（`TEST_MYSQL=1`）。

## 已知限制（面试时主动讲）

1. **单进程**：记忆锁、限流、`管家表` 都是进程内内存；多 worker / 多机部署会失效，需要 Redis 或 DB 锁。
2. **RAG 样本小**：34 题、30 条知识；Hybrid 在这批通用题上没有超过 Dense，跨文档覆盖还少 1 道；没有 PDF/Word/OCR/表格解析，没有 Cross-Encoder rerank；阈值只在这个小集上标定。
3. **Agent 评测是 mock 工具**：评的是工具选择/参数/确认，不是真实 MySQL 状态变更；真实 DB 层有集成测试，但没有"真模型 + 真库"的全链路回归。
4. **没有 checkpointer**：LangGraph 现在是单次执行，不能断点恢复/人工介入暂停；State 里还有 `memory` 对象，不可序列化。
5. **可观测性是轻量版**：有 request_id、`/traces` 和 JSONL；没有采样、脱敏、保留策略、延迟分位数和告警。
6. **限流是内存版**：重启清零、多进程不共享；注册接口只按账号限，不按 IP。
7. **Docker 未实跑**：Dockerfile / compose 写好了，但本机没有 Docker；CI 已加（离线 + MySQL 服务），但还没推到 GitHub 实际触发。
8. **Prompt injection 只做了基础防护**：系统提示词声明"资料是数据"，但没有输入/输出审查、没有工具白名单分级。
9. **工作台是 Streamlit**：5 页可点，但不是 React 级产品前端；样式和交互仍是 demo 级。
10. **答案级评测样本小**：`answer_eval.py` 跑了 8 条，8/8；样本小、judge 本身也可能错。

## 下一步（按优先级）

- P0：Docker 实跑、CI 真跑、多进程锁（Redis）、prompt 版本化、exact-term benchmark（订单号/型号/价格）；
- P1：RAG 扩到 100+ 题 + 答案级全量、Cross-Encoder rerank、复杂多轮 query rewrite、引用到具体段落；
- P2：`conversation_id` 多会话、知识库上传/删除/审计、React/HTML 前端、MCP 工具接入。


