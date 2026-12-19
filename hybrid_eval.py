"""Hybrid Retrieval 冒烟评测：对比 Dense 与 BM25+Dense+RRF 的命中@3。

用法：python hybrid_eval.py
复用 rag_eval.py 的 34 道题；阈值仍用 0.50 的 dense 闸门。
"""
import knowledge
from rag_eval import QUESTIONS

K = 3


def 跑评测():
    问题们 = [item["q"] for item in QUESTIONS]
    try:
        向量们 = knowledge.embedder.embed_many(问题们)
    except Exception:
        向量们 = [knowledge.embedder.embed(q) for q in 问题们]

    结果 = []
    for item, vec in zip(QUESTIONS, 向量们):
        dense_hits = knowledge.检索向量(vec, top_k=K, 阈值=-1)
        hybrid_hits = knowledge.混合检索向量(item["q"], vec, top_k=K)
        结果.append({
            **item,
            "dense_ids": [h["id"] for h in dense_hits],
            "hybrid_ids": [h["id"] for h in hybrid_hits],
            "hybrid_scores": [round(h["score"], 3) for h in hybrid_hits],
        })

    域内 = [x for x in 结果 if x["type"] != "域外"]
    域外 = [x for x in 结果 if x["type"] == "域外"]

    print("=" * 92)
    print("Hybrid Retrieval 冒烟评测（dense 闸门 0.50）")
    print("=" * 92)
    for x in 结果:
        status = "✅" if x["type"] == "域外" and not x["hybrid_ids"] else ""
        if x["type"] != "域外" and x["hybrid_ids"] and x["hybrid_ids"][0] in x["expect"]:
            status = "✅"
        print(f"[{x['type']}] {x['q']}")
        print(f"  dense : {x['dense_ids']}")
        print(f"  hybrid: {x['hybrid_ids']} {x['hybrid_scores']} {status}")

    dense_hit1 = sum(1 for x in 域内 if x["dense_ids"] and x["dense_ids"][0] in x["expect"])
    dense_hit3 = sum(1 for x in 域内 if any(i in x["expect"] for i in x["dense_ids"]))
    hybrid_hit1 = sum(1 for x in 域内 if x["hybrid_ids"] and x["hybrid_ids"][0] in x["expect"])
    hybrid_hit3 = sum(1 for x in 域内 if any(i in x["expect"] for i in x["hybrid_ids"]))
    跨文档 = [x for x in 域内 if len(x["expect"]) > 1]
    hybrid_cover = sum(1 for x in 跨文档 if all(e in x["hybrid_ids"] for e in x["expect"]))
    域外误放 = sum(1 for x in 域外 if x["hybrid_ids"])

    print("\n" + "=" * 92)
    print("汇总")
    print("=" * 92)
    print(f"域内 {len(域内)} 题")
    print(f"Dense  命中@1 {dense_hit1}/{len(域内)}  命中@3 {dense_hit3}/{len(域内)}")
    print(f"Hybrid 命中@1 {hybrid_hit1}/{len(域内)}  命中@3 {hybrid_hit3}/{len(域内)}")
    print(f"Hybrid 跨文档覆盖@3 {hybrid_cover}/{len(跨文档)}")
    print(f"域外误放行 {域外误放}/{len(域外)}")
    print("注意：34 题样本很小，只用于冒烟对比，不代表线上效果。")


if __name__ == "__main__":
    跑评测()
