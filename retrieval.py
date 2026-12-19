"""轻量 Hybrid Retrieval：BM25 + Dense + RRF + 启发式重排。

不引入新依赖：
- 中文用「单字 + 相邻双字」分词，英文/订单号用正则；
- BM25 自己实现；
- RRF 用排名倒数融合；
- 最后用 RRF、dense cosine、BM25、词项重合做启发式重排。
"""
import math
import re
from collections import Counter


def 分词(text):
    """中文单字 + 双字，英文/数字整词。

    例："退货政策 kx666" → ["kx666", "退", "货", "政", "策", "退货", "货政", "政策"]
    单字保证召回，双字保证“退货”“政策”这种词不被拆散。
    """
    text = (text or "").lower()
    结果 = re.findall(r"[a-z0-9]+", text)
    汉字 = re.findall(r"[\u4e00-\u9fff]", text)
    结果.extend(汉字)
    结果.extend(汉字[i] + 汉字[i + 1] for i in range(len(汉字) - 1))
    return 结果


class BM25:
    """经典 BM25，够 30 条知识库用，不追求大规模性能。"""

    def __init__(self, docs, k1=1.5, b=0.75):
        self.k1 = k1
        self.b = b
        self.文档词频 = [Counter(分词(d)) for d in docs]
        self.文档长度 = [sum(c.values()) for c in self.文档词频]
        self.平均长度 = sum(self.文档长度) / max(1, len(self.文档长度))
        self.文档数 = len(docs)

        df = Counter()
        for 词频 in self.文档词频:
            for term in 词频:
                df[term] += 1
        self.idf = {
            term: math.log(1 + (self.文档数 - n + 0.5) / (n + 0.5))
            for term, n in df.items()
        }

    def 分数(self, query_tokens):
        """返回和文档顺序对齐的 BM25 分数列表。"""
        scores = []
        for 词频, 长度 in zip(self.文档词频, self.文档长度):
            s = 0.0
            for term in query_tokens:
                tf = 词频.get(term, 0)
                if tf == 0:
                    continue
                idf = self.idf.get(term, 0.0)
                s += idf * tf * (self.k1 + 1) / (
                    tf + self.k1 * (1 - self.b + self.b * 长度 / max(1e-9, self.平均长度))
                )
            scores.append(s)
        return scores


def RRF(rankings, k=60):
    """Reciprocal Rank Fusion：多个排名列表融合成一个分数。"""
    分数 = Counter()
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            分数[doc_id] += 1.0 / (k + rank)
    return dict(分数)


def 混合排序(query, dense_hits, bm25_scores, items_by_id, top_k=3):
    """把 dense 排名和 BM25 排名融合，再做一个轻量重排。

    - dense_hits: [{id, content, source, score}]，score 是 cosine
    - bm25_scores: {id: bm25 分数}
    - items_by_id: {id: {content, source}}
    """
    if not dense_hits:
        return []

    dense_rank = [h["id"] for h in sorted(dense_hits, key=lambda h: h["score"], reverse=True)]
    bm25_rank = [
        doc_id for doc_id, _ in sorted(
            bm25_scores.items(), key=lambda kv: kv[1], reverse=True
        )
    ]
    rrf = RRF([dense_rank, bm25_rank])
    max_rrf = max(rrf.values()) if rrf else 1.0
    max_bm25 = max(bm25_scores.values()) if bm25_scores else 1.0

    query_tokens = set(分词(query))
    dense_by_id = {h["id"]: h for h in dense_hits}

    候选 = []
    for doc_id in set(dense_rank) | set(bm25_rank):
        item = items_by_id.get(doc_id)
        if not item:
            continue
        dense_score = max(0.0, dense_by_id.get(doc_id, {}).get("score", 0.0))
        bm25_score = bm25_scores.get(doc_id, 0.0)
        item_tokens = set(分词(item["content"]))
        overlap = len(query_tokens & item_tokens) / max(1, len(query_tokens))

        final = (
            0.45 * (rrf.get(doc_id, 0.0) / max(1e-9, max_rrf))
            + 0.30 * dense_score
            + 0.15 * (bm25_score / max(1e-9, max_bm25))
            + 0.10 * overlap
        )
        候选.append({
            "id": doc_id,
            "content": item["content"],
            "source": item.get("source", "政策库"),
            "score": final,
            "dense_score": dense_score,
            "bm25": bm25_score,
            "rrf": rrf.get(doc_id, 0.0),
        })

    候选.sort(key=lambda h: h["score"], reverse=True)

    # 锚点：dense top1 很确信（>=0.65）时，不让 BM25 把它挤下去。
    # dense 分数低时才让混合排序充分发力。
    if dense_hits and dense_hits[0]["score"] >= 0.65 and 候选:
        top_id = dense_hits[0]["id"]
        top = next((h for h in 候选 if h["id"] == top_id), None)
        if top is not None and 候选[0]["id"] != top_id:
            候选.remove(top)
            候选.insert(0, top)

    return 候选[:top_k]
