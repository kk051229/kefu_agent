"""工具层单测：不连数据库、不调模型，全部用假的替换掉。

重点覆盖：
- 身份/归属：没登录、别人的单、不泄露订单是否存在；
- 业务规则：已发货不能改地址、状态机只允许特定迁移；
- 退款：真写库（mock 掉 db.create_refund）、幂等、用户确认门；
- 检索：只测格式化，召回/阈值逻辑在 test_knowledge.py。
"""
import tools


def _订单(order_id="kx666", 主人="u001", status="待发货", address="北京朝阳区"):
    return {"order_id": order_id, "user_id": 主人, "status": status, "address": address}


# ============ check_order ============

def test_查订单_存在且是自己的(monkeypatch):
    monkeypatch.setattr(tools.db, "get_order", lambda order_id: _订单(order_id))
    结果 = tools.check_order("kx666", 当前用户="u001")
    assert "kx666" in 结果
    assert "待发货" in 结果
    assert "北京朝阳区" in 结果


def test_查订单_不存在(monkeypatch):
    monkeypatch.setattr(tools.db, "get_order", lambda order_id: None)
    assert "没有找到" in tools.check_order("kx000", 当前用户="u001")


def test_查订单_是别人的单也报没找到(monkeypatch):
    """不能让人靠试订单号摸出"哪些订单真实存在"，所以别人的单只说没找到。"""
    monkeypatch.setattr(tools.db, "get_order", lambda order_id: _订单(order_id, 主人="u002"))
    assert "没有找到" in tools.check_order("kx666", 当前用户="u001")


def test_查订单_没登录先登录(monkeypatch):
    monkeypatch.setattr(tools.db, "get_order", lambda order_id: _订单(order_id))
    assert "请先登录" in tools.check_order("kx666")


# ============ change_address ============

def test_改地址_未发货成功(monkeypatch):
    被调用 = []
    monkeypatch.setattr(tools.db, "get_order", lambda order_id: _订单(order_id))
    monkeypatch.setattr(
        tools.db, "update_order",
        lambda order_id, addr, uid: 被调用.append((order_id, addr, uid)) or 1,
    )
    结果 = tools.change_address("kx666", "新地址", 当前用户="u001")
    assert "已经修改" in 结果
    assert 被调用 == [("kx666", "新地址", "u001")]


def test_改地址_已发货被拒(monkeypatch):
    被调用 = []
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, status="配送中"),
    )
    monkeypatch.setattr(tools.db, "update_order", lambda *a: 被调用.append(a) or 1)

    结果 = tools.change_address("kx666", "新地址", 当前用户="u001")

    assert "无法修改地址" in 结果
    assert 被调用 == []          # 压根不发 UPDATE


def test_改地址_不是你的单改不动(monkeypatch):
    被调用 = []
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, 主人="u002"),
    )
    monkeypatch.setattr(tools.db, "update_order", lambda *a: 被调用.append(a) or 1)

    assert "没有找到" in tools.change_address("kx666", "新地址", 当前用户="u001")
    assert 被调用 == []


def test_改地址_地址相同不误报(monkeypatch):
    """MySQL 的 rowcount 默认是 changed rows；这里是 Python 层先比较，避免"没找到"误报。"""
    被调用 = []
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, address="北京朝阳区"),
    )
    monkeypatch.setattr(tools.db, "update_order", lambda *a: 被调用.append(a) or 1)

    结果 = tools.change_address("kx666", "北京朝阳区", 当前用户="u001")

    assert "已经是" in 结果
    assert 被调用 == []


# ============ update_order_status（状态机） ============

def test_改状态_订单不存在就不改(monkeypatch):
    """铁律：先查后改。查不到就刹车，UPDATE 一次都不能发。"""
    monkeypatch.setattr(tools.db, "get_order", lambda order_id: None)

    被调用 = []
    monkeypatch.setattr(
        tools.db, "update_order_status",
        lambda order_id, status, uid: 被调用.append((order_id, status)),
    )

    assert "没有找到" in tools.update_order_status("kx000", "已签收", 当前用户="u001")
    assert 被调用 == []


def test_改状态_是别人的单也不改(monkeypatch):
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, 主人="u002", status="配送中"),
    )
    被调用 = []
    monkeypatch.setattr(
        tools.db, "update_order_status",
        lambda order_id, status, uid: 被调用.append((order_id, status)),
    )

    assert "没有找到" in tools.update_order_status("kx666", "已签收", 当前用户="u001")
    assert 被调用 == []


def test_改状态_配送中到已签收允许(monkeypatch):
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, status="配送中"),
    )
    被调用 = []
    monkeypatch.setattr(
        tools.db, "update_order_status",
        lambda order_id, status, uid: 被调用.append((order_id, status, uid)),
    )

    assert "已经修改成已签收" in tools.update_order_status("kx666", "已签收", 当前用户="u001")
    assert 被调用 == [("kx666", "已签收", "u001")]


def test_改状态_不能直接改成已退款(monkeypatch):
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, status="配送中"),
    )
    被调用 = []
    monkeypatch.setattr(tools.db, "update_order_status", lambda *a: 被调用.append(a) or 1)

    结果 = tools.update_order_status("kx666", "已退款", 当前用户="u001")

    assert "不能改成已退款" in 结果
    assert 被调用 == []


def test_改状态_待发货可以取消(monkeypatch):
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, status="待发货"),
    )
    被调用 = []
    monkeypatch.setattr(
        tools.db, "update_order_status",
        lambda order_id, status, uid: 被调用.append((order_id, status)) or 1,
    )

    assert "已经修改成已取消" in tools.update_order_status("kx666", "已取消", 当前用户="u001")
    assert 被调用 == [("kx666", "已取消")]


# ============ 退款：真写库 + 幂等 ============

def test_退款_成功写库并返回退款单号(monkeypatch):
    写库 = []
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, status="已签收"),
    )
    monkeypatch.setattr(
        tools.db, "create_refund",
        lambda order_id, user_id, **kw: 写库.append((order_id, user_id)) or {
            "id": 7, "status": "申请中", "created": True,
        },
    )

    结果 = tools.tuikuan("kx666", 当前用户="u001")

    assert "退款单号 7" in 结果
    assert 写库 == [("kx666", "u001")]


def test_退款_重复提交返回已有单(monkeypatch):
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, status="已签收"),
    )
    monkeypatch.setattr(
        tools.db, "create_refund",
        lambda *a, **kw: {"id": 7, "status": "申请中", "created": False},
    )

    结果 = tools.tuikuan("kx666", 当前用户="u001")
    assert "已经存在" in 结果
    assert "退款单号 7" in 结果


def test_退款_别人的单不写库(monkeypatch):
    被调用 = []
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, 主人="u002", status="已签收"),
    )
    monkeypatch.setattr(tools.db, "create_refund", lambda *a, **kw: 被调用.append(a) or {})

    assert "没有找到" in tools.tuikuan("kx666", 当前用户="u001")
    assert 被调用 == []


def test_退款_已退款不重复提交(monkeypatch):
    被调用 = []
    monkeypatch.setattr(
        tools.db, "get_order",
        lambda order_id: _订单(order_id, status="已退款"),
    )
    monkeypatch.setattr(tools.db, "create_refund", lambda *a, **kw: 被调用.append(a) or {})

    assert "已经在退款流程" in tools.tuikuan("kx666", 当前用户="u001")
    assert 被调用 == []


def test_退款_工具层要求用户确认(monkeypatch):
    """模型不能自己决定退款；execute 里有一道"用户原话含确认"的闸门。"""
    被调用 = []
    monkeypatch.setattr(
        tools, "tuikuan",
        lambda order_id, 当前用户=None: 被调用.append(order_id) or "已提交",
    )

    # 用户还没说"确认"：拦住
    assert "需要用户确认" in tools.execute(
        "tuikuan", {"order_id": "kx666"}, 当前用户="u001", 用户原话="我要退款 kx666"
    )
    assert 被调用 == []

    # 用户明确确认：放行
    结果 = tools.execute(
        "tuikuan", {"order_id": "kx666"}, 当前用户="u001", 用户原话="确认退款"
    )
    assert 结果 == "已提交"
    assert 被调用 == ["kx666"]


def test_改地址_工具层也要确认(monkeypatch):
    """退款、改地址、改状态都走同一道确认闸门。"""
    被调用 = []
    monkeypatch.setattr(
        tools, "change_address",
        lambda order_id, new_address, 当前用户=None: 被调用.append(order_id) or "已修改",
    )

    assert "需要用户确认" in tools.execute(
        "change_address",
        {"order_id": "kx666", "new_address": "新地址"},
        当前用户="u001",
        用户原话="把地址改成新地址",
    )
    assert 被调用 == []

    assert tools.execute(
        "change_address",
        {"order_id": "kx666", "new_address": "新地址"},
        当前用户="u001",
        用户原话="确认修改",
    ) == "已修改"
    assert 被调用 == ["kx666"]


# ============ get_coupon ============

def test_优惠券_查的是登录用户(monkeypatch):
    查过谁 = []
    monkeypatch.setattr(
        tools.db, "get_coupons",
        lambda uid: 查过谁.append(uid) or [{"id": 1, "coupon_name": "满100-10", "amount": 10}],
    )

    结果 = tools.get_coupon(当前用户="u001")
    assert "满100-10" in 结果
    assert 查过谁 == ["u001"]


def test_优惠券_没登录先登录():
    assert "请先登录" in tools.get_coupon()


# ============ search_policy（只测格式化；召回在 test_knowledge.py） ============

def test_检索_命中带来源(monkeypatch):
    monkeypatch.setattr(
        tools.knowledge, "检索",
        lambda q, top_k=3: [
            {"id": "p0", "content": "退货政策原文", "source": "政策库", "score": 0.8},
        ],
    )
    assert "退货政策原文" in tools.search_policy("怎么退货")
    assert "来源：政策库" in tools.search_policy("怎么退货")


def test_检索_不够像就拒答(monkeypatch):
    monkeypatch.setattr(tools.knowledge, "检索", lambda q, top_k=3: [])
    assert "没有找到" in tools.search_policy("今天天气怎么样")


def test_检索_多条命中拼成资料(monkeypatch):
    monkeypatch.setattr(
        tools.knowledge, "检索",
        lambda q, top_k=3: [
            {"id": "p15", "content": "预售规则", "source": "政策库", "score": 0.8},
            {"id": "p7", "content": "退款到账", "source": "政策库", "score": 0.7},
        ],
    )
    结果 = tools.search_policy("预售商品退款多久到账")
    assert "[资料1｜来源：政策库] 预售规则" in 结果
    assert "[资料2｜来源：政策库] 退款到账" in 结果


def test_检索_证据不足时提示转人工(monkeypatch):
    monkeypatch.setattr(
        tools.knowledge, "检索",
        lambda q, top_k=3: [
            {"id": "p1", "content": "不太相关", "source": "政策库", "score": 0.52},
            {"id": "p2", "content": "更不相关", "source": "政策库", "score": 0.515},
        ],
    )
    结果 = tools.search_policy("模棱两可的问题")
    assert "证据不足" in 结果
    assert "转人工" in 结果


# ============ execute 登记簿 ============

def test_未知工具():
    assert "未知工具" in tools.execute("不存在的工具", {})


def test_execute_身份只认登录态_模型给的user_id被丢掉(monkeypatch):
    """模型参数里混进来的 user_id 必须无效——身份不能自己宣布。"""
    收到 = {}

    def 假查订单(order_id, 当前用户=None):
        收到["order_id"] = order_id
        收到["当前用户"] = 当前用户
        return "ok"

    monkeypatch.setattr(tools, "check_order", 假查订单)

    结果 = tools.execute("check_order", {"order_id": "kx666", "user_id": "u999"}, 当前用户="u001")

    assert 结果 == "ok"
    assert 收到 == {"order_id": "kx666", "当前用户": "u001"}   # u999 被丢掉了


def test_execute_参数不匹配给模型可读的错误(monkeypatch):
    def 只收一个参数的函数(order_id):
        return "ok"

    monkeypatch.setattr(tools, "check_order", 只收一个参数的函数)
    结果 = tools.execute("check_order", {"order_id": "kx666", "多给的": 1}, 当前用户="u001")
    assert "工具参数不匹配" in 结果
