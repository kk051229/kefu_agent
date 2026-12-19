"""政策知识库 + 向量检索。

一个重要的设计决定：**相似度在 Python 里显式计算 cosine，不依赖 Chroma 返回的 distance。**

原因：Chroma 不同版本/不同建库方式可能用 l2 或 cosine。这个项目的旧 `chroma_data`
就是 l2 建出来的，代码却按 cosine 写阈值；一旦换机器重建索引，距离尺度会变，
0.95 的拒答阈值会静默失效。自己算 cosine 以后，阈值不再依赖向量库的实现。
"""
import hashlib
import json
import os
from pathlib import Path

import chromadb

import chunking
import embedding
import retrieval

根目录 = Path(__file__).resolve().parent
向量缓存文件 = Path(os.getenv("VECTORS_FILE", str(根目录 / "vectors.json")))
chroma目录 = Path(os.getenv("CHROMA_DIR", str(根目录 / "chroma_data")))
集合名 = os.getenv("COLLECTION_NAME", "policies")

# 兜底阈值：先用 0.50，最终以 rag_eval.py 在 dev 集上的结果为准。
余弦阈值 = float(os.getenv("RAG_COSINE_THRESHOLD", "0.50"))

embedder = embedding.EmbeddingModel()


def 内容指纹(text):
    """给一段文字算 SHA256 指纹：内容改一个字符，指纹就完全不同。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# 知识库：公司的政策文档（20 条短政策）
# keywords 是 v0 关键词检索时代留下的，现在靠向量检索用不到，留作后续混合检索
KNOWLEDGE = [
    {
        "content": "退货政策：本店支持 7 天无理由退货。商品需保持完好、不影响二次销售。买家自行承担退货运费；如因商品质量问题退货，运费由本店承担。申请退货请提供订单号，退款将在收到退货后 3 个工作日内原路退回。",
        "keywords": ["退货", "退款", "七天", "无理由", "质量问题"],
    },
    {
        "content": "发货时间：现货商品付款后 48 小时内发货，预售商品以页面标注时间为准。法定节假日发货顺延。发货后可在订单详情中查看物流单号。",
        "keywords": ["发货", "多久", "什么时候发", "物流", "单号"],
    },
    {
        "content": "运费标准：全场满 99 元包邮，不满 99 元收取 8 元运费。偏远地区（新疆、西藏、青海等）运费 15 元，不参与包邮。",
        "keywords": ["运费", "包邮", "邮费", "快递费", "偏远"],
    },
    {
        "content": "发票：本店支持开具电子发票，下单时在订单备注中填写发票抬头即可。发票将在确认收货后 7 个工作日内发送到您的邮箱。",
        "keywords": ["发票", "开票", "报销", "抬头"],
    },
    {
        "content": "客服工作时间：在线客服服务时间为每天 9:00~21:00。非工作时间请留言，客服会在次日第一时间回复。",
        "keywords": ["客服", "工作时间", "几点", "人工"],
    },
    {
        "content": "退换货例外：定制商品、生鲜食品、已拆封的贴身用品（如内衣、袜子）、激活后的数码产品不支持 7 天无理由退货。如商品存在质量问题，仍可按质量问题流程处理。",
        "keywords": ["定制", "生鲜", "贴身", "拆封", "例外"],
    },
    {
        "content": "质量问题处理：收到商品发现破损、错发、漏发或存在质量缺陷，请在签收后 48 小时内联系客服并提供照片或视频。核实后可选择免费补发、换货或退款，相关运费由本店承担。",
        "keywords": ["破损", "错发", "漏发", "质量", "补发", "照片"],
    },
    {
        "content": "退款到账时间：退款审核通过后原路退回。支付宝、微信一般 1~3 个工作日到账；银行卡 3~7 个工作日到账。具体以支付渠道为准，超时未到账请联系客服查询。",
        "keywords": ["退款", "到账", "几天", "银行卡", "支付宝", "微信"],
    },
    {
        "content": "订单取消：未发货订单可在订单详情页直接取消，款项原路退回；已发货订单无法直接取消，可拒收包裹，包裹退回后自动退款。",
        "keywords": ["取消", "订单", "拒收", "未发货"],
    },
    {
        "content": "修改收货地址：订单未发货前可联系客服修改地址；已发货订单无法修改，请联系快递员协商转寄，转寄费用由买家承担。",
        "keywords": ["修改地址", "收货地址", "转寄", "发货"],
    },
    {
        "content": "物流异常：物流信息超过 48 小时未更新，或包裹显示签收但未收到，请联系客服核实。确认丢件后，本店将免费补发或全额退款。",
        "keywords": ["物流", "异常", "丢件", "没收到", "未更新"],
    },
    {
        "content": "支付方式：支持微信支付、支付宝、银行卡（储蓄卡、信用卡）。暂不支持货到付款和海外信用卡。",
        "keywords": ["支付", "付款", "微信", "支付宝", "银行卡", "货到付款"],
    },
    {
        "content": "优惠券规则：优惠券有使用门槛和有效期，单笔订单限用一张，不与其它优惠券叠加。退款时优惠券按原规则退回，已过期的不补发。",
        "keywords": ["优惠券", "满减", "叠加", "有效期", "门槛"],
    },
    {
        "content": "会员积分：消费 1 元累计 1 积分，100 积分可抵 1 元。积分有效期为 12 个月，过期自动清零。退货后对应积分将扣回。",
        "keywords": ["积分", "会员", "抵扣", "清零"],
    },
    {
        "content": "发票换开：电子发票开具后如需修改抬头或换开，请在开票后 30 天内联系客服，提供订单号和正确抬头。跨月换开需先红冲原发票。",
        "keywords": ["发票", "换开", "抬头", "红冲", "修改"],
    },
    {
        "content": "预售规则：预售商品需支付定金锁定库存，尾款在页面标注时间内支付，逾期未付视为放弃，定金不退。预售商品发货时间以商品页标注为准。",
        "keywords": ["预售", "定金", "尾款", "发货"],
    },
    {
        "content": "生鲜售后：生鲜商品请当面验货，发现变质、缺斤少两请在签收后 24 小时内拍照联系客服。核实后按坏果比例赔付或全额退款。",
        "keywords": ["生鲜", "水果", "坏了", "变质", "赔付", "验货"],
    },
    {
        "content": "换货流程：尺码不合适、颜色不喜欢等非质量问题，可在签收后 7 天内申请换货，商品需保持完好，换货运费由买家承担；质量问题换货运费由本店承担。",
        "keywords": ["换货", "尺码", "颜色", "大小"],
    },
    {
        "content": "投诉与人工服务：对客服处理结果不满意，可要求转接人工客服，或在订单详情页提交投诉工单。投诉将在 24 小时内由专人回电处理。",
        "keywords": ["投诉", "人工", "转人工", "工单"],
    },
    {
        "content": "价格保护：商品签收后 7 天内，如同一商品在本店降价，可申请退差价。需提供订单号和降价截图，每个订单限申请一次。",
        "keywords": ["价保", "降价", "差价", "价格保护"],
    },
]


# ============ 长文档：切块后和小条目一起入库 ============
# 短政策天然就是"一条 = 一块"；长文档必须先切块，否则整篇一个向量会被平均掉。
文档块们 = chunking.加载文档(str(根目录 / "docs"))

# 统一成"条目"：每条都必须有 id、content、source
# 短条目沿用 p0~p19（评测集认这些 id），文档块用 d0_0、d0_1……（d=文档，0=第几个文件）
for i, item in enumerate(KNOWLEDGE):
    item["id"] = f"p{i}"
    item["source"] = "政策库"
for item in 文档块们:
    item.setdefault("source", "长文档")

条目们 = KNOWLEDGE + 文档块们

# 混合检索：Dense 负责语义，BM25 负责订单号/型号/政策术语这种精确词
条目索引 = {item["id"]: item for item in 条目们}
bm25索引 = retrieval.BM25([item["content"] for item in 条目们])


def 读取缓存():
    """读向量缓存。

    支持两种旧格式：
    - list：按位置对齐的旧版，迁移成内容哈希；
    - 扁平 dict：只有 hash -> vector；
    新格式：{"model": ..., "dim": ..., "vectors": {...}}。
    模型/维度对不上时直接丢弃缓存，宁可多调一次 API，也不能拿错维度的向量。
    """
    if not 向量缓存文件.exists():
        return {}
    try:
        with open(向量缓存文件, "r", encoding="utf-8") as f:
            数据 = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}

    if isinstance(数据, list):
        return {
            内容指纹(item["content"]): vec
            for item, vec in zip(KNOWLEDGE, 数据)
        }
    if isinstance(数据, dict) and "vectors" in 数据:
        if 数据.get("model") not in (None, embedding.模型名):
            return {}
        if 数据.get("dim") not in (None, embedding.向量维度):
            return {}
        return 数据["vectors"]
    if isinstance(数据, dict):
        return 数据
    return {}


def 写缓存(缓存):
    """原子写缓存，避免写一半把 vectors.json 弄坏。"""
    向量缓存文件.parent.mkdir(parents=True, exist_ok=True)
    临时 = 向量缓存文件.with_suffix(".json.tmp")
    with open(临时, "w", encoding="utf-8") as f:
        json.dump(
            {
                "model": embedding.模型名,
                "dim": embedding.向量维度,
                "vectors": 缓存,
            },
            f,
            ensure_ascii=False,
        )
    os.replace(临时, 向量缓存文件)


缓存 = 读取缓存()
缓存有更新 = False
缺失 = [item for item in 条目们 if 内容指纹(item["content"]) not in 缓存]

if 缺失:
    # 批量 embedding：一次请求，启动时不用打 30 次 API
    新向量 = embedder.embed_many([item["content"] for item in 缺失])
    for item, vec in zip(缺失, 新向量):
        指纹 = 内容指纹(item["content"])
        缓存[指纹] = vec
        缓存有更新 = True

for item in 条目们:
    item["vector"] = 缓存[内容指纹(item["content"])]

if 缓存有更新:
    写缓存(缓存)


# ============ Chroma：只负责候选召回，不负责最终阈值 ============
chroma目录.mkdir(parents=True, exist_ok=True)
client = chromadb.PersistentClient(path=str(chroma目录))
collection = client.get_or_create_collection(
    name=集合名,
    # 新库会按 cosine 建；旧库可能已经是 l2，下面的检索会自己算 cosine，所以不受影响。
    metadata={"hnsw:space": "cosine"},
)

collection.upsert(
    ids=[item["id"] for item in 条目们],
    documents=[item["content"] for item in 条目们],
    embeddings=[item["vector"] for item in 条目们],
    metadatas=[{"source": item.get("source", "政策库")} for item in 条目们],
)

# 文档改短了、块变少了 → 旧 id 还赖在库里，必须清掉，否则会检索出不存在的"幽灵段落"
旧ids = set(collection.get()["ids"])
新ids = {item["id"] for item in 条目们}
过期ids = 旧ids - 新ids
if 过期ids:
    collection.delete(ids=list(过期ids))


def 检索向量(query_vec, top_k=3, 阈值=None):
    """返回按 cosine 分数降序、且分数 >= 阈值的命中。

    先召回 top_k，再在 Python 里算 cosine。这样不管 Chroma 用 l2 还是 cosine，
    阈值语义都一样。
    """
    阈值 = 余弦阈值 if 阈值 is None else 阈值
    result = collection.query(
        query_embeddings=[query_vec],
        n_results=top_k,
        include=["documents", "embeddings", "metadatas", "distances"],
    )

    docs = (result.get("documents") or [[]])[0]
    embs = (result.get("embeddings") or [[]])[0]
    metas = (result.get("metadatas") or [[]])[0] or [{} for _ in docs]
    ids = (result.get("ids") or [[]])[0]

    命中 = []
    for id_, doc, emb, meta in zip(ids, docs, embs, metas):
        if doc is None or emb is None:
            continue
        分数 = embedding.cosine(query_vec, emb)
        命中.append({
            "id": id_,
            "content": doc,
            "source": (meta or {}).get("source", "政策库"),
            "score": 分数,
        })

    命中.sort(key=lambda h: h["score"], reverse=True)
    return [h for h in 命中 if h["score"] >= 阈值]


def 混合检索向量(问题, q_vec, top_k=3, 阈值=None):
    """BM25 + Dense + RRF + 启发式重排（传入已算好的 query 向量）。

    先用 dense top1 的 cosine 做域外闸门（保持原来的拒答语义）；
    再让 BM25 把订单号、型号、政策术语这类精确词捞回来；
    最后用 RRF、dense、BM25、词项重合做轻量重排。
    """
    if not 条目们:
        return []
    阈值 = 余弦阈值 if 阈值 is None else 阈值

    候选数 = min(max(top_k * 4, 10), len(条目们))
    result = collection.query(
        query_embeddings=[q_vec],
        n_results=候选数,
        include=["documents", "embeddings", "metadatas", "distances"],
    )

    docs = (result.get("documents") or [[]])[0]
    embs = (result.get("embeddings") or [[]])[0]
    metas = (result.get("metadatas") or [[]])[0] or [{} for _ in docs]
    ids = (result.get("ids") or [[]])[0]

    dense_hits = []
    for id_, doc, emb, meta in zip(ids, docs, embs, metas):
        if doc is None or emb is None:
            continue
        dense_hits.append({
            "id": id_,
            "content": doc,
            "source": (meta or {}).get("source", "政策库"),
            "score": embedding.cosine(q_vec, emb),
        })
    dense_hits.sort(key=lambda h: h["score"], reverse=True)

    # 域外闸门：最像的 dense 都不够像，直接拒答
    if not dense_hits or dense_hits[0]["score"] < 阈值:
        return []

    bm25_scores = {
        item["id"]: score
        for item, score in zip(条目们, bm25索引.分数(retrieval.分词(问题)))
    }
    return retrieval.混合排序(
        问题, dense_hits, bm25_scores, 条目索引, top_k=top_k
    )


def 混合检索(问题, top_k=3, 阈值=None):
    return 混合检索向量(问题, embedder.embed(问题), top_k=top_k, 阈值=阈值)


def 检索(问题, top_k=3, 阈值=None):
    return 混合检索(问题, top_k=top_k, 阈值=阈值)


def 评估证据(命中, 阈值=None):
    """给 RAG 命中打一个“证据是否充分”的启发式判断。

    不是 LLM-as-a-judge，是确定性规则：
    - top1 dense 必须过阈值；
    - top1 要么本身够高（>= 0.56），要么比第二名有明显优势（>= 0.03）；
    - confidence 由 top1 超过阈值的程度 + 与第二名的间隔组成。
    """
    阈值 = 余弦阈值 if 阈值 is None else 阈值
    if not 命中:
        return {"sufficient": False, "confidence": 0.0, "reason": "没有命中任何资料"}

    top = 命中[0]
    top_score = float(top.get("dense_score", top.get("score", 0.0)))
    second_score = 0.0
    if len(命中) > 1:
        second_score = float(命中[1].get("dense_score", 命中[1].get("score", 0.0)))
    margin = max(0.0, top_score - second_score)

    confidence = min(1.0, 0.8 * top_score + 0.2 * min(margin, 0.2) / 0.2)
    sufficient = top_score >= 阈值 and (top_score >= 0.56 or margin >= 0.03)

    if sufficient:
        reason = "最相关资料相关度足够，且与第二名有区分度"
    elif top_score < 阈值:
        reason = "最相关资料低于拒答阈值"
    else:
        reason = "最相关资料与第二名太接近，证据不够集中"
    return {
        "sufficient": sufficient,
        "confidence": round(confidence, 3),
        "reason": reason,
    }


def 自检():
    """启动自检：用第一条知识自己的向量，应该能找回它自己，且 cosine 接近 1。

    这不是业务逻辑，是防止"向量库/维度/模型"悄悄换掉之后，检索静默变坏。
    """
    if not 条目们:
        return True
    first = 条目们[0]
    命中 = 检索向量(first["vector"], top_k=1, 阈值=-1)
    if not 命中:
        raise RuntimeError("检索自检失败：用自身向量没有召回任何结果")
    if 命中[0]["id"] != first["id"]:
        raise RuntimeError(
            f"检索自检失败：期望 {first['id']}，实际 {命中[0]['id']}"
        )
    if 命中[0]["score"] < 0.99:
        raise RuntimeError(f"检索自检失败：自身 cosine 只有 {命中[0]['score']:.4f}")
    return True


if __name__ == "__main__":
    print(f"知识库条数：{collection.count()}，余弦阈值：{余弦阈值}")
    print("自检：", "通过" if 自检() else "失败")
