"""RAG 评测脚本：每次改动检索逻辑后跑一遍，看效果是变好还是变坏。

用法：python rag_eval.py

重要：分数是**显式 cosine 相似度**（越大越像），不是 Chroma 的 distance。
检索逻辑在 knowledge.检索向量 里，阈值语义和线上完全一致。

指标：
- 命中@1：检索第一条就是标准答案
- 命中@3：前三条里有标准答案
- 覆盖@3：跨文档题要求的标准文档全部出现在前三条
- 阈值扫描：不同 cosine 阈值下，域内通过率 vs 域外误放行率
"""
import knowledge

K = 3
# cosine 阈值候选（越大越严）
阈值列表 = [0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65]

# 每题：问题、标准命中文档 id（跨文档题有多个）、类型
QUESTIONS = [
    # ---- 域内：直接问法 ----
    {"q": "退货政策是什么", "expect": ["p0"], "type": "直接"},
    {"q": "发货时间要多久", "expect": ["p1"], "type": "直接"},
    {"q": "运费怎么算", "expect": ["p2"], "type": "直接"},
    {"q": "怎么开发票", "expect": ["p3"], "type": "直接"},
    {"q": "客服工作时间是几点", "expect": ["p4"], "type": "直接"},
    {"q": "支持哪些支付方式", "expect": ["p11"], "type": "直接"},
    {"q": "优惠券可以叠加使用吗", "expect": ["p12"], "type": "直接"},

    # ---- 域内：换说法（口语化、错别字、代词）----
    {"q": "东西不想要了能退不", "expect": ["p0"], "type": "换说法"},
    {"q": "衣服破了能退吗", "expect": ["p6", "p0"], "type": "换说法"},
    {"q": "拍下多久能发货", "expect": ["p1"], "type": "换说法"},
    {"q": "满多少钱包邮", "expect": ["p2"], "type": "换说法"},
    {"q": "发票抬头写错了咋整", "expect": ["p14"], "type": "换说法"},
    {"q": "水果烂了怎么赔", "expect": ["p16"], "type": "换说法"},
    {"q": "尺码买大了能换吗", "expect": ["p17"], "type": "换说法"},
    {"q": "降价了能退差价吗", "expect": ["p19"], "type": "换说法"},
    {"q": "想取消订单怎么办", "expect": ["p8"], "type": "换说法"},
    {"q": "包裹显示签收但没收到", "expect": ["p10"], "type": "换说法"},
    {"q": "退款多久到账", "expect": ["p7"], "type": "换说法"},

    # ---- 域内：跨文档（答案需要两条知识）----
    {"q": "预售商品退款多久到账", "expect": ["p15", "p7"], "type": "跨文档"},
    {"q": "质量问题换货的运费谁承担", "expect": ["p6", "p17"], "type": "跨文档"},

    # ---- 域内：长文档切块（《大家电配送安装规范》，id 是 d0_序号）----
    {"q": "大家电包括哪些商品", "expect": ["d0_0"], "type": "长文档"},
    {"q": "没有电梯上楼费怎么收", "expect": ["d0_2"], "type": "长文档"},
    {"q": "安装空调的支架要另外付钱吗", "expect": ["d0_4"], "type": "长文档"},
    {"q": "大件退货没有原包装怎么办", "expect": ["d0_6"], "type": "长文档"},
    {"q": "大件家电保修多久", "expect": ["d0_7"], "type": "长文档"},
    {"q": "旧冰箱你们会上门拆走吗", "expect": ["d0_3"], "type": "长文档"},
    {"q": "电视送货上门要先验机再签收吗", "expect": ["d0_5"], "type": "长文档"},
    {"q": "大件商品配送超时怎么投诉", "expect": ["d0_1", "d0_9"], "type": "跨文档"},

    # ---- 域外：知识库没有，应该被阈值拦下 ----
    {"q": "今天天气怎么样", "expect": [], "type": "域外"},
    {"q": "你叫什么名字", "expect": [], "type": "域外"},
    {"q": "帮我写一首关于月亮的诗", "expect": [], "type": "域外"},
    {"q": "推荐一部好看的电影", "expect": [], "type": "域外"},
    {"q": "明天股票会涨吗", "expect": [], "type": "域外"},
    {"q": "帮我翻译一句英文", "expect": [], "type": "域外"},
]


def _分片(序号):
    """小样本的 dev/test 切分：每 4 题留 1 题做 test。

    34 题很少，这个切分只能做"烟雾测试"，不能当成严谨的泛化证明；
    面试时要主动承认这一点，下一步是扩到 100+ 题。
    """
    return "test" if 序号 % 4 == 0 else "dev"


def _向量化(问题们):
    """优先批量；批量接口失败时退回逐条，保证评测脚本能跑完。"""
    try:
        return knowledge.embedder.embed_many(问题们)
    except Exception:
        return [knowledge.embedder.embed(q) for q in 问题们]


def 跑评测():
    问题们 = [item["q"] for item in QUESTIONS]
    向量们 = _向量化(问题们)

    结果 = []
    for i, (item, vec) in enumerate(zip(QUESTIONS, 向量们)):
        hits = knowledge.检索向量(vec, top_k=K, 阈值=-1)   # 不过滤，拿到完整 top-k
        结果.append({
            **item,
            "split": _分片(i),
            "ids": [h["id"] for h in hits],
            "scores": [h["score"] for h in hits],
        })

    域内 = [x for x in 结果 if x["type"] != "域外"]
    域外 = [x for x in 结果 if x["type"] == "域外"]

    print("=" * 92)
    print("逐题结果（分数 = 显式 cosine，越大越像）")
    print("=" * 92)
    for x in 结果:
        if x["type"] == "域外":
            标记 = "（域外，应拦下）"
        elif x["ids"] and x["ids"][0] in x["expect"]:
            标记 = "✅"
        else:
            标记 = f"❌ 期望 {','.join(x['expect'])}"
        top3 = "  ".join(
            f"{i}:{s:.3f}" for i, s in zip(x["ids"], x["scores"])
        )
        print(f"[{x['split']}|{x['type']}] {x['q']}")
        print(f"    {top3}   {标记}")

    命中1 = sum(1 for x in 域内 if x["ids"] and x["ids"][0] in x["expect"])
    命中3 = sum(1 for x in 域内 if any(i in x["expect"] for i in x["ids"]))
    跨文档 = [x for x in 域内 if len(x["expect"]) > 1]
    覆盖3 = sum(1 for x in 跨文档 if all(e in x["ids"] for e in x["expect"]))

    print("\n" + "=" * 92)
    print("汇总")
    print("=" * 92)
    print(f"域内题目: {len(域内)} 道")
    print(f"命中@1: {命中1}/{len(域内)}    命中@3: {命中3}/{len(域内)}")
    print(f"跨文档覆盖@3: {覆盖3}/{len(跨文档)}")

    域内分数 = [x["scores"][0] for x in 域内 if x["scores"]]
    域外分数 = [x["scores"][0] for x in 域外 if x["scores"]]
    print(
        f"域内 top1 cosine: min {min(域内分数):.3f} / "
        f"平均 {sum(域内分数) / len(域内分数):.3f} / max {max(域内分数):.3f}"
    )
    print(
        f"域外 top1 cosine: min {min(域外分数):.3f} / "
        f"平均 {sum(域外分数) / len(域外分数):.3f} / max {max(域外分数):.3f}"
    )

    print("\n" + "=" * 92)
    print("阈值扫描（top1 cosine >= 阈值 才放行）")
    print("=" * 92)
    print(f"{'阈值':<8}{'dev域内通过':<14}{'dev域外误放':<14}{'test域内通过':<14}{'test域外误放':<14}")
    for t in 阈值列表:
        dev_in = [x for x in 域内 if x["split"] == "dev" and x["scores"]]
        dev_out = [x for x in 域外 if x["split"] == "dev" and x["scores"]]
        test_in = [x for x in 域内 if x["split"] == "test" and x["scores"]]
        test_out = [x for x in 域外 if x["split"] == "test" and x["scores"]]

        def 通过率(rows):
            return sum(1 for x in rows if x["scores"][0] >= t) / len(rows) if rows else 0

        print(
            f"{t:<10.2f}{通过率(dev_in):<16.0%}{通过率(dev_out):<16.0%}"
            f"{通过率(test_in):<16.0%}{通过率(test_out):<16.0%}"
        )

    # 阈值不是"越高越好"：太高会误杀域内，太低会放行域外。
    # 先看 dev 上域内最低 / 域外最高之间的间隔，再选离间隔中点最近的候选。
    dev_in_scores = [x["scores"][0] for x in 域内 if x["split"] == "dev" and x["scores"]]
    dev_out_scores = [x["scores"][0] for x in 域外 if x["split"] == "dev" and x["scores"]]
    if dev_in_scores and dev_out_scores:
        间隔低 = max(dev_out_scores)
        间隔高 = min(dev_in_scores)
        中点 = (间隔低 + 间隔高) / 2
        print(
            f"\ndev 间隔：域外最高 {间隔低:.3f} / 域内最低 {间隔高:.3f} / "
            f"间隔 {间隔高 - 间隔低:.3f} / 中点 {中点:.3f}"
        )
        候选 = []
        for t in sorted(阈值列表):
            域内通过 = sum(1 for x in dev_in_scores if x >= t) / len(dev_in_scores)
            域外误放 = sum(1 for x in dev_out_scores if x >= t) / len(dev_out_scores)
            if 域内通过 >= 0.90 and 域外误放 <= 0.05:
                候选.append(t)
        推荐 = min(候选, key=lambda t: abs(t - 中点)) if 候选 else None
        print(
            f"推荐阈值（dev 域内>=90%、dev 域外<=5%，取离中点最近）："
            f"{推荐 if 推荐 is not None else '没有满足条件的阈值，需要扩数据/换模型'}"
        )
    else:
        print("\n样本不足，无法给出推荐阈值")

    print("注意：34 题样本很小，这个数字只能证明链路通了，不能证明线上效果。")


if __name__ == "__main__":
    跑评测()
