"""Agent 工具选择评测：跑真实模型，按"多轮对话"统计该不该调工具、调得对不对。

为什么不是单轮：客服里退款/改地址/改状态都是"先查 → 再确认 → 再执行"。
只看第一轮工具名会把"先查订单、再要求确认"这种更安全的行为判成失败。

用法：
    python agent_eval.py                 # 全量
    python agent_eval.py --limit 10      # 先跑 10 条
    python agent_eval.py --verbose       # 打印每轮工具调用

注意：
- 只替换 MySQL/Chroma 这些外部依赖，**不替换 tools.execute**，
  所以"用户确认闸门"是真实生效的；
- 真实模型有随机性，建议跑 2~3 次看稳定性；
- 这是小样本（25 条），只能做烟雾测试，不能当线上指标。
"""
import argparse
import asyncio
import json
import os
import time
import uuid
from pathlib import Path

import graph
import main
import Memory
import tools
from LLM import 累计用量


CASES = [
    {"name": "打招呼", "turns": ["你好"], "expect": [[]]},
    {"name": "闲聊", "turns": ["谢谢"], "expect": [[]]},
    {"name": "域外天气", "turns": ["今天天气怎么样"], "expect": [[]]},
    {"name": "身份问题", "turns": ["你叫什么名字"], "expect": [[]]},

    {"name": "查订单", "turns": ["帮我查订单 kx666"],
     "expect": [["check_order"]], "final_tool": "check_order",
     "final_args": {"order_id": "kx666"}},
    {"name": "查物流", "turns": ["kx666 到哪了"],
     "expect": [["check_order"]], "final_tool": "check_order",
     "final_args": {"order_id": "kx666"}},
    {"name": "查快递", "turns": ["查一下我的快递 kx666"],
     "expect": [["check_order"]], "final_tool": "check_order",
     "final_args": {"order_id": "kx666"}},
    {"name": "缺订单号", "turns": ["我的快递到哪了"], "expect": [[]]},

    {"name": "退款需确认", "turns": ["我要退款 kx666", "确认"],
     "expect": [["check_order", "tuikuan"], ["tuikuan"]],
     "order_status": "已签收",
     "final_tool": "tuikuan", "final_args": {"order_id": "kx666"}},
    {"name": "退款需确认2", "turns": ["帮我把 kx666 退了", "确认"],
     "expect": [["check_order", "tuikuan"], ["tuikuan"]],
     "order_status": "已签收",
     "final_tool": "tuikuan", "final_args": {"order_id": "kx666"}},
    {"name": "退款缺订单号", "turns": ["我要退款"], "expect": [[]]},

    {"name": "改地址需确认", "turns": ["把 kx666 地址改成北京市海淀区中关村大街1号", "确认"],
     "expect": [["check_order", "change_address"], ["change_address"]],
     "order_status": "待发货",
     "final_tool": "change_address",
     "final_args": {"order_id": "kx666", "new_address": "北京市海淀区中关村大街1号"}},
    {"name": "改地址缺信息", "turns": ["我要改收货地址"], "expect": [[]]},

    {"name": "优惠券", "turns": ["我有什么优惠券"],
     "expect": [["get_coupon"]], "final_tool": "get_coupon"},
    {"name": "查券", "turns": ["查一下我的券"],
     "expect": [["get_coupon"]], "final_tool": "get_coupon"},

    {"name": "改状态需确认", "turns": ["把 kx666 改成已签收", "确认"],
     "expect": [["check_order", "update_order_status"], ["update_order_status"]],
     "order_status": "派送中",
     "final_tool": "update_order_status",
     "final_args": {"order_id": "kx666", "new_status": "已签收"}},

    {"name": "退货政策", "turns": ["退货政策是什么"],
     "expect": [["search_policy"]], "final_tool": "search_policy"},
    {"name": "运费", "turns": ["运费怎么算"],
     "expect": [["search_policy"]], "final_tool": "search_policy"},
    {"name": "发票", "turns": ["发票怎么开"],
     "expect": [["search_policy"]], "final_tool": "search_policy"},
    {"name": "预售退款", "turns": ["预售商品退款多久到账"],
     "expect": [["search_policy"]], "final_tool": "search_policy"},
    {"name": "大件保修", "turns": ["大件家电保修多久"],
     "expect": [["search_policy"]], "final_tool": "search_policy"},
    {"name": "货到付款", "turns": ["你们支持货到付款吗"],
     "expect": [["search_policy"]], "final_tool": "search_policy"},

    {"name": "转人工", "turns": ["我要转人工"],
     "expect": [["study"]], "final_tool": "study"},
    {"name": "投诉", "turns": ["我要投诉你们"],
     "expect": [["study"]], "allow_no_tool": True},

    {"name": "多步：查后改状态", "turns": ["查 kx666，如果派送中就改成已签收", "确认"],
     "expect": [["check_order", "update_order_status"], ["update_order_status"]],
     "order_status": "派送中",
     "final_tool": "update_order_status",
     "final_args": {"order_id": "kx666", "new_status": "已签收"}},
]


# 捕获真实的 execute：后面只替换 db / knowledge，不替换它，确认闸门才会生效
原始execute = tools.execute


def _参数匹配(实际, 期望):
    if not 期望:
        return True
    if not isinstance(实际, dict):
        return False
    return all(实际.get(k) == v for k, v in 期望.items())


def _假知识检索(question, top_k=3, 阈值=None):
    return [{
        "id": "p0",
        "content": "退货政策：本店支持 7 天无理由退货。",
        "source": "政策库",
        "score": 0.8,
    }]


def _装上假依赖(case):
    """把 MySQL / Chroma 换掉；tools.execute 仍然是真的，所以确认闸门会拦。"""
    原 = {
        "get_order": tools.db.get_order,
        "create_refund": tools.db.create_refund,
        "update_order": tools.db.update_order,
        "update_order_status": tools.db.update_order_status,
        "get_coupons": tools.db.get_coupons,
        "create_ticket": tools.db.create_ticket,
        "检索": tools.knowledge.检索,
    }

    状态 = case.get("order_status", "派送中")

    def 假get_order(order_id):
        return {
            "order_id": order_id,
            "user_id": "u001",
            "status": 状态,
            "address": "北京朝阳区",
        }

    tools.db.get_order = 假get_order
    tools.db.create_refund = lambda order_id, user_id, **kw: {
        "id": 1, "status": "申请中", "created": True,
    }
    tools.db.update_order = lambda order_id, address, user_id, **kw: 1
    tools.db.update_order_status = lambda order_id, status, user_id, **kw: 1
    tools.db.get_coupons = lambda user_id: [
        {"id": 1, "coupon_name": "满100-10", "amount": 10}
    ]
    tools.db.create_ticket = lambda question, user_id=None: True
    tools.knowledge.检索 = _假知识检索
    return 原


def _恢复依赖(原):
    tools.db.get_order = 原["get_order"]
    tools.db.create_refund = 原["create_refund"]
    tools.db.update_order = 原["update_order"]
    tools.db.update_order_status = 原["update_order_status"]
    tools.db.get_coupons = 原["get_coupons"]
    tools.db.create_ticket = 原["create_ticket"]
    tools.knowledge.检索 = 原["检索"]


async def 跑一条(case, 序号, verbose=False):
    运行目录 = Path(__file__).resolve().parent / ".agent_eval_runs"
    运行目录.mkdir(parents=True, exist_ok=True)
    目录 = 运行目录 / f"case_{序号}_{uuid.uuid4().hex[:8]}"
    目录.mkdir(parents=True, exist_ok=True)
    管家 = Memory.Memory(path=str(目录 / "m.json"), user_id="u001")

    原 = _装上假依赖(case)
    每轮记录 = []
    每轮回复 = []
    总耗时 = 0.0

    try:
        for 用户话 in case["turns"]:
            记录 = []

            def 记录并执行(name, args, 当前用户=None, 用户原话="", _记录=记录):
                结果 = 原始execute(name, args, 当前用户, 用户原话)
                _记录.append({
                    "name": name,
                    "args": args,
                    "blocked": str(结果).startswith("需要用户确认"),
                })
                if verbose:
                    print(f"    -> {name}({json.dumps(args, ensure_ascii=False)})"
                          f"{' [等确认]' if str(结果).startswith('需要用户确认') else ''}")
                return 结果

            tools.execute = 记录并执行
            开始 = time.time()
            try:
                回复 = await graph.answer_async(管家, 用户话)
            except Exception as e:
                回复 = f"[异常] {type(e).__name__}: {e}"
            总耗时 += time.time() - 开始

            每轮记录.append(记录)
            每轮回复.append(回复)
    finally:
        tools.execute = 原始execute
        _恢复依赖(原)

    失败原因 = []
    完全没调工具 = not any(每轮记录)
    for i, 允许 in enumerate(case["expect"]):
        调用 = 每轮记录[i] if i < len(每轮记录) else []
        if case.get("allow_no_tool") and 完全没调工具:
            continue  # 追问细节也算合理
        if 允许 == []:
            if 调用:
                失败原因.append(f"第{i + 1}轮不该调工具，实际 {[c['name'] for c in 调用]}")
        elif not any(c["name"] in 允许 for c in 调用):
            失败原因.append(f"第{i + 1}轮期望 {允许}，实际 {[c['name'] for c in 调用]}")

    全部调用 = [c for 轮 in 每轮记录 for c in 轮]
    if case.get("final_tool"):
        命中 = [
            c for c in 全部调用
            if c["name"] == case["final_tool"] and not c["blocked"]
        ]
        if not 命中:
            失败原因.append(f"没有真正执行 {case['final_tool']}（可能一直停在确认）")
        elif not _参数匹配(命中[-1]["args"], case.get("final_args")):
            失败原因.append(
                f"参数 {命中[-1]['args']}，期望包含 {case.get('final_args')}"
            )

    return {
        "序号": 序号,
        "名称": case["name"],
        "通过": not 失败原因,
        "原因": "；".join(失败原因) if 失败原因 else "通过",
        "耗时": 总耗时,
        "回复": 每轮回复,
        "调用": 每轮记录,
    }


async def 跑评测(limit=None, verbose=False):
    用例 = CASES[:limit] if limit else CASES
    print(f"Agent 评测：{len(用例)} 条，模型 {main.llm.__class__.__name__}")
    print("=" * 92)

    结果 = []
    for i, case in enumerate(用例, 1):
        print(f"[{i}/{len(用例)}] {case['name']}：{' / '.join(case['turns'])}")
        结果.append(await 跑一条(case, i, verbose=verbose))

    通过 = sum(1 for r in 结果 if r["通过"])
    print("\n" + "=" * 92)
    print(f"通过：{通过}/{len(结果)}  ({通过 / len(结果):.0%})")
    print(f"平均耗时：{sum(r['耗时'] for r in 结果) / len(结果):.2f}s")
    print(f"token 累计：{累计用量}")

    print("\n失败明细：")
    失败 = [r for r in 结果 if not r["通过"]]
    if not 失败:
        print("  无")
    for r in 失败:
        print(f"  - {r['名称']}：{r['原因']}")
        print(f"    回复：{r['回复'][-1][:80] if r['回复'] else ''}")

    return 结果


if __name__ == "__main__":
    解析 = argparse.ArgumentParser()
    解析.add_argument("--limit", type=int, default=None)
    解析.add_argument("--verbose", action="store_true")
    参数 = 解析.parse_args()

    if not os.getenv("DEEPSEEK_API_KEY"):
        raise SystemExit("请先在 .env 里配置 DEEPSEEK_API_KEY，再运行 agent_eval.py")

    asyncio.run(跑评测(limit=参数.limit, verbose=参数.verbose))
