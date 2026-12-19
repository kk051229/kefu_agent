import logging

import db
import knowledge

logger = logging.getLogger(__name__)


# ============ 工具的 JSON Schema（给模型看的"说明书"） ============
# 模型就是根据这些描述来决定：调用哪个工具、传什么参数。
# 描述写得越具体，模型越不容易搞错。
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "check_order",
            "description": "根据订单号查询订单的物流状态和配送地址",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string",
                        "description": "订单号，例如 kx666、kx888",
                    },
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tuikuan",
            "description": (
                "提交退款申请，会真实写入退款单。调用前必须先向用户说明退款规则并让用户确认；"
                "同一订单重复调用会返回已有退款单，不会重复退款。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string",
                        "description": "用户要退款的订单号",
                    },
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "study",
            "description": "遇到当前解决不了、还没学过的问题，或者用户明确要求人工服务时，转接人工客服",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "用户的问题",
                    },
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "change_address",
            "description": "修改未发货订单的配送地址；已发货订单会被拒绝，需要让用户联系快递转寄",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string",
                        "description": "用户要修改地址的订单号",
                    },
                    "new_address": {
                        "type": "string",
                        "description": "用户要修改的新的配送地址",
                    },
                },
                "required": ["order_id", "new_address"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            # 注意：没有 user_id 参数。查谁的券由"登录的是谁"决定，
            # 不能让模型（或用户）自己报一个编号 —— 那就等于谁都能查别人的券。
            "name": "get_coupon",
            "description": "查询当前登录用户的优惠券列表，不需要用户提供编号",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_order_status",
            "description": (
                "修改订单状态，只允许：待发货→已取消、已发货/派送中→已签收。"
                "不能直接改成已退款；退款请走 tuikuan。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string",
                        "description": "要修改状态的订单号",
                    },
                    "new_status": {
                        "type": "string",
                        "description": "新状态：已取消 或 已签收",
                    },
                },
                "required": ["order_id", "new_status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_policy",
            "description": "查询公司政策知识库（退货、发货、运费、发票等），遇到政策类问题时调用",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "用户问题原文",
                    },
                },
                "required": ["question"],
            },
        },
    },
]


# ============ 工具的实际实现 ============
# 每个"跟订单有关"的工具都多收一个 当前用户 参数：
# 这个值只能来自登录态（令牌里解出来的），绝不能来自模型的参数。
#
# 查不到和"不是你的"故意回同一句话：如果别人的单说"不属于你"，
# 坏人就能拿订单号一个个试，摸出"哪些订单真实存在"。统一说"没找到"，什么都不透露。
def check_order(order_id, 当前用户=None):
    if not 当前用户:
        return "请先登录后再查询订单"
    row = db.get_order(order_id)
    if row is None or row.get("user_id") != 当前用户:
        return f"数据库中没有找到订单 {order_id}"
    return f"订单 {row['order_id']}，状态：{row['status']}，配送到：{row['address']}"


def tuikuan(order_id, 当前用户=None):
    """提交退款申请：校验归属/状态 → 幂等写库 → 返回退款单号。"""
    if not 当前用户:
        return "请先登录后再申请退款"
    row = db.get_order(order_id)
    if row is None or row.get("user_id") != 当前用户:
        return f"数据库中没有找到订单 {order_id}，无法提交退款"

    状态 = row.get("status") or ""
    if 状态 in ("已退款", "退款中"):
        return f"订单 {order_id} 已经在退款流程中，无需重复提交"
    if 状态 == "已取消":
        return f"订单 {order_id} 已取消，无需退款"

    try:
        退款 = db.create_refund(order_id, 当前用户, reason="用户申请退款")
    except Exception:
        logger.exception("创建退款单失败：%s", order_id)
        return "退款系统暂时不可用，请转人工处理"

    if not 退款:
        return f"订单 {order_id} 退款提交失败，请转人工处理"
    if 退款.get("created") is False:
        return (
            f"订单 {order_id} 的退款申请已经存在，"
            f"退款单号 {退款['id']}，当前状态：{退款['status']}"
        )
    return (
        f"已提交退款申请，退款单号 {退款['id']}，当前状态：{退款['status']}。"
        f"审核通过后 3 个工作日内原路退回。"
    )


def study(question, 当前用户=None):
    db.create_ticket(question, 当前用户)   # 工单记下是谁提的
    return "已登记您的问题，请耐心等待客服处理"


# 订单状态机：只允许这些迁移，不让模型/用户随便写一个状态
允许的状态迁移 = {
    "待发货": {"已取消"},
    "已发货": {"已签收"},
    "配送中": {"已签收"},
    "派送中": {"已签收"},
    "已签收": set(),
    "已取消": set(),
    "已退款": set(),
    "退款中": set(),
}


def change_address(order_id, new_address, 当前用户=None):
    if not 当前用户:
        return "请先登录后再修改地址"

    row = db.get_order(order_id)          # 先查：在不在？是不是你的？发货了没？
    if row is None or row.get("user_id") != 当前用户:
        return f"数据库中没有找到订单{order_id}，无法修改地址"

    状态 = row.get("status") or ""
    if 状态 != "待发货":
        return (
            f"订单{order_id}当前状态为{状态}，已经发货，无法修改地址；"
            f"请联系快递员协商转寄，转寄费用由买家承担。"
        )
    if row.get("address") == new_address:
        return f"订单{order_id}的地址已经是{new_address}，无需修改"

    # UPDATE 自带 user_id 条件：不是你的单，影响行数就是 0，根本改不动
    count = db.update_order(order_id, new_address, 当前用户)
    if count == 0:
        return f"数据库中没有找到订单{order_id}，无法修改地址"
    return f"订单{order_id}的地址已经修改为{new_address}"


def get_coupon(当前用户=None):
    if not 当前用户:
        return "请先登录后再查询优惠券"
    rows = db.get_coupons(当前用户)
    if not rows:
        return f"数据库中没有找到用户{当前用户}的优惠券"
    结果 = f"用户{当前用户}的优惠券有："
    for row in rows:
        结果 += f"\n优惠券编号:{row['id']}，优惠内容：{row['coupon_name']}，优惠金额：{row['amount']}"
    return 结果


def update_order_status(order_id, new_status, 当前用户=None):
    if not 当前用户:
        return "请先登录后再修改订单状态"

    row = db.get_order(order_id)          # 先查：在不在？是不是你的？
    if row is None or row.get("user_id") != 当前用户:
        return f"数据库中没有找到订单{order_id}，无法修改状态"

    旧状态 = row.get("status") or ""
    可去 = 允许的状态迁移.get(旧状态, set())
    if new_status not in 可去:
        return (
            f"订单{order_id}当前状态为{旧状态}，不能改成{new_status}:"
            f"可执行的操作：{'、'.join(sorted(可去)) or '无'}。"
        )

    count = db.update_order_status(order_id, new_status, 当前用户)
    if count == 0:
        return f"数据库中没有找到订单{order_id}，无法修改状态"
    return f"您的订单{order_id}的状态已经修改成{new_status}"


def search_policy(question):
    """取 top3:一条政策可能只回答半个问题（比如"预售退款"要 p15+p7 两条）。

    检索在 knowledge 里做:Dense + BM25 + RRF + 启发式重排；
    这里负责证据判断、置信度和来源格式化，让模型知道“能不能信”。
    """
    命中 = knowledge.检索(question, top_k=3)
    if not 命中:
        return "知识库中没有找到相关资料"

    评估 = knowledge.评估证据(命中)
    try:
        import agent_trace as trace
        trace.记录(
            "retrieval",
            question=question,
            hits=[
                {
                    "id": h["id"],
                    "source": h.get("source", "政策库"),
                    "score": round(float(h.get("score", 0)), 4),
                    "dense_score": round(float(h.get("dense_score", h.get("score", 0))), 4),
                }
                for h in 命中
            ],
            evidence=评估,
        )
    except Exception:
        pass

    片段 = "\n\n".join(
        f"[资料{i + 1}｜来源：{h['source']}] {h['content']}"
        f"（相关度 {float(h.get('score', 0)):.2f})"
        for i, h in enumerate(命中)
    )

    if not 评估["sufficient"]:
        return (
            f"【证据不足｜置信度 {评估['confidence']:.2f}】{评估['reason']}。"
            f"不要编造，建议转人工核实。\n\n{片段}"
        )
    return f"【证据置信度 {评估['confidence']:.2f}】\n\n{片段}"


# 模型只会给出"工具名 + 参数"，由这个函数负责真正调用 Python 函数
#
# 当前用户 由调用方从登录态取来传进来（graph.py / main.py 传的是 memory.user_id），
# 模型给的参数里就算混进了 user_id，也直接丢掉 —— 身份不能由"被服务的人"自己宣布。
收当前用户的工具 = {
    "check_order", "tuikuan", "study",
    "change_address", "get_coupon", "update_order_status",
}

# 需要用户二次确认的工具：钱/地址/状态都不能由模型自己决定
需确认工具 = {"tuikuan", "change_address", "update_order_status"}


def _用户已确认(用户原话):
    """只认明确的确认词，避免模型把"可以退吗"当成确认。"""
    return any(词 in (用户原话 or "") for 词 in ("确认", "确定", "同意"))


def execute(name, args, 当前用户=None, 用户原话=""):
    # 每次现取：测试里 monkeypatch 掉单个工具函数后，这里能立刻生效
    func = {
        "check_order": check_order,
        "tuikuan": tuikuan,
        "study": study,
        "change_address": change_address,
        "get_coupon": get_coupon,
        "update_order_status": update_order_status,
        "search_policy": search_policy,
    }.get(name)
    if func is None:
        return f"未知工具：{name}"

    参数 = dict(args) if isinstance(args, dict) else {}
    参数.pop("user_id", None)       # 身份只认登录态，模型说的一律不信
    参数.pop("当前用户", None)

    # 退款必须先经过用户明确确认：模型不能自己决定把钱退回去
    if name in 需确认工具 and not _用户已确认(用户原话):
        return (
            "需要用户确认：请先向用户说明退款规则，并请用户回复“确认”；"
            "用户确认后再调用本工具。"
        )

    try:
        if name in 收当前用户的工具:
            return func(当前用户=当前用户, **参数)
        return func(**参数)
    except TypeError as e:
        # 把"参数不对"如实告诉模型，让它有机会重试，而不是一句笼统的系统错误
        return f"工具参数不匹配：{e}"
