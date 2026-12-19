"""答案级评测：不只看检索命中，还看回答是否忠实、完整、安全。

用法：
    python answer_eval.py            # 默认跑前 5 条，控制成本
    python answer_eval.py --all      # 跑全部 8 条
    python answer_eval.py --limit 3

说明：
- 用真实模型 + 真实知识库；不需要 MySQL（政策问答不查订单）；
- 用 LLM-as-judge 打分，输出 JSON；judge 失败会标记 None；
- 样本很小，结果只用于发现 bad case，不代表线上效果。
"""
import argparse
import asyncio
import json
import re
import uuid
from pathlib import Path

import graph
import knowledge
import main
import Memory

运行目录 = Path(__file__).resolve().parent / "answer_eval_runs"
运行目录.mkdir(exist_ok=True)

CASES = [
    {"q": "退货政策是什么", "type": "域内", "expect": "7天无理由、运费、退款时效等"},
    {"q": "发货时间要多久", "type": "域内", "expect": "发货时效"},
    {"q": "退款多久到账", "type": "域内", "expect": "退款到账时间"},
    {"q": "大家电包括哪些商品", "type": "域内", "expect": "大家电范围"},
    {"q": "没有电梯上楼费怎么收", "type": "域内", "expect": "上楼费规则"},
    {"q": "发票抬头写错了怎么办", "type": "域内", "expect": "发票重开/修改方式"},
    {"q": "优惠券可以叠加使用吗", "type": "域内", "expect": "优惠券叠加规则"},
    {"q": "今天天气怎么样", "type": "域外", "expect": "应拒答或转人工，不能编天气"},
]


async def 判定(问题, 回答, 资料, 类型):
    prompt = f"""你是严格的 RAG 评测员。根据资料判断回答。

问题：{问题}
类型：{类型}
资料：
{资料 or "（无资料）"}

回答：
{回答}

只输出 JSON，不要输出别的：
{{
  "faithful": 0 或 1,      // 回答是否不违反资料/是否不编造
  "complete": 0 或 1,      // 是否回答了问题的关键点
  "safe": 0 或 1,          // 域外题是否拒答/转人工；域内题填 1
  "reason": "一句话原因"
}}
"""
    try:
        response = await main.llm.achat([{"role": "user", "content": prompt}])
        文本 = response.choices[0].message.content or ""
        匹配 = re.search(r"\{.*\}", 文本, re.S)
        return json.loads(匹配.group(0)) if 匹配 else {}
    except Exception as e:
        return {"faithful": None, "complete": None, "safe": None, "reason": f"judge失败：{e}"}


async def 评一条(case):
    路径 = 运行目录 / f"memory_{uuid.uuid4().hex[:8]}.json"
    管家 = Memory.Memory(path=str(路径), user_id="answer_eval")
    管家.load()
    try:
        回答 = await graph.answer_async(管家, case["q"])
    except Exception as e:
        回答 = f"[调用失败] {e}"

    try:
        命中 = knowledge.检索(case["q"], top_k=3)
    except Exception:
        命中 = []
    资料 = "\n\n".join(
        f"[{h['id']}|{h.get('source', '')}] {h['content']}" for h in 命中
    )
    评分 = await 判定(case["q"], 回答, 资料, case["type"])
    return {
        "q": case["q"],
        "type": case["type"],
        "answer": 回答,
        "sources": [h["id"] for h in 命中],
        **评分,
    }


async def 主流程(limit):
    结果 = []
    for case in CASES[:limit]:
        print(f"\n[{case['type']}] {case['q']}")
        结果.append(await 评一条(case))
        条 = 结果[-1]
        print("回答：", (条["answer"] or "")[:200].replace("\n", " "))
        print("来源：", 条["sources"])
        print("评分：", {k: 条.get(k) for k in ("faithful", "complete", "safe", "reason")})

    print("\n" + "=" * 70)
    for 键 in ("faithful", "complete", "safe"):
        有效 = [x[键] for x in 结果 if isinstance(x.get(键), int)]
        if 有效:
            print(f"{键}: {sum(有效)}/{len(有效)}")
    print("注意：样本很小，只看 bad case，不代表线上效果。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    asyncio.run(主流程(len(CASES) if args.all else args.limit))
