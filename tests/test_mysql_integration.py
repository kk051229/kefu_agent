"""真实 MySQL 集成测试：只有显式开启时才跑，避免 CI/无库环境误连。

运行：
    $env:TEST_MYSQL="1"
    pytest tests/test_mysql_integration.py -q
"""
import os
import uuid

import pymysql
import pytest

import db

pytestmark = pytest.mark.skipif(
    os.getenv("TEST_MYSQL") != "1",
    reason="需要真实 MySQL；设置 TEST_MYSQL=1 才跑",
)


@pytest.fixture
def 测试订单():
    单号 = "itest_" + uuid.uuid4().hex[:8]
    conn = pymysql.connect(**db.DB_CONFIG)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO orders (order_id, user_id, status, address) "
                "VALUES (%s, %s, %s, %s)",
                (单号, "u001", "待发货", "集成测试地址"),
            )
        conn.commit()
    finally:
        conn.close()

    yield 单号

    conn = pymysql.connect(**db.DB_CONFIG)
    try:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM refunds WHERE order_id = %s", (单号,))
            cursor.execute("DELETE FROM order_audit WHERE order_id = %s", (单号,))
            cursor.execute("DELETE FROM orders WHERE order_id = %s", (单号,))
        conn.commit()
    finally:
        conn.close()


def _审计数(单号):
    conn = pymysql.connect(**db.DB_CONFIG)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM order_audit WHERE order_id = %s", (单号,)
            )
            return cursor.fetchone()[0]
    finally:
        conn.close()


def test_真实MySQL_查改退审计全链路(测试订单):
    单号 = 测试订单

    row = db.get_order(单号)
    assert row and row["user_id"] == "u001"
    assert row["status"] == "待发货"
    assert any(x["order_id"] == 单号 for x in db.list_orders("u001"))

    assert db.update_order(单号, "新地址 88 号", "u001") == 1
    assert db.get_order(单号)["address"] == "新地址 88 号"

    assert db.update_order_status(单号, "已取消", "u001") == 1
    assert db.get_order(单号)["status"] == "已取消"

    第一次 = db.create_refund(单号, "u001", amount=10, reason="集成测试")
    第二次 = db.create_refund(单号, "u001", amount=10, reason="集成测试")
    assert 第一次["created"] is True
    assert 第二次["created"] is False
    assert 第二次["id"] == 第一次["id"]
    assert db.get_refund(单号, "u001")["id"] == 第一次["id"]
    assert any(x["id"] == 第一次["id"] for x in db.list_refunds("u001"))
    assert any(x["action"] == "change_address" for x in db.list_audit("u001"))

    # 改地址 + 改状态 + 退款，三条审计
    assert _审计数(单号) >= 3
