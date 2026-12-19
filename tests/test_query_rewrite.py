from query_rewrite import 改写


def test_把指代词补成订单号():
    历史 = [
        {"role": "user", "content": "订单 kx888 到哪了"},
        {"role": "assistant", "content": "您的订单 kx888 已签收"},
    ]
    assert 改写("那这个能改地址吗", 历史) == "订单 kx888 能改地址吗"


def test_已经带订单号不改():
    历史 = [{"role": "user", "content": "订单 kx888 到哪了"}]
    assert 改写("订单 kx888 能退吗", 历史) == "订单 kx888 能退吗"


def test_没有历史不改():
    assert 改写("那这个能退吗", []) == "那这个能退吗"


def test_没有指代词不改():
    历史 = [{"role": "user", "content": "订单 kx888 到哪了"}]
    assert 改写("退款多久到账", 历史) == "退款多久到账"
