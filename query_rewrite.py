"""多轮追问改写：把“那这个能退吗”补成“订单 kx888 能退吗”。

先做确定性规则，不额外烧 LLM：
- 从最近对话里找订单号；
- 问题里有“这个/那个/它/这单/那单”时，替换成“订单 kx...”。
复杂指代再交给 LLM，这是下一步。
"""
import re

订单号正则 = re.compile(r"kx\d+", re.I)
指代词正则 = re.compile(r"^(那|那么)?(这个|那个|这单|那单|它)")


def _最近订单号(历史):
    for msg in reversed(历史 or []):
        内容 = str(msg.get("content") or "")
        命中 = 订单号正则.findall(内容)
        if 命中:
            return 命中[-1]
    return None


def 改写(问题, 历史):
    """返回独立可检索的问题；改不了就原样返回。"""
    问题 = (问题 or "").strip()
    if not 问题:
        return 问题

    # 已经带订单号，不用改写
    if 订单号正则.search(问题):
        return 问题

    订单号 = _最近订单号(历史)
    if not 订单号:
        return 问题

    if 指代词正则.search(问题):
        return 指代词正则.sub(f"订单 {订单号} ", 问题, count=1).strip()
    return 问题
