import os

import pymysql
from pymysql.constants import CLIENT
from dotenv import load_dotenv

load_dotenv()  # 读取 .env（LLM.py 里也调用了一次，重复加载没有副作用）

# 数据库配置统一从 .env 读取，不要写死在代码里
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "shop"),
    "charset": "utf8mb4",
    "connect_timeout": 5,   # 5 秒连不上就报错，避免程序无限卡住
    "read_timeout": 10,
    "write_timeout": 10,
    # UPDATE 的 rowcount 默认是 "changed rows"：把地址改成一样的会返回 0，
    # 看起来像"订单不存在"。打开 FOUND_ROWS 后返回 "matched rows"，语义更符合预期。
    "client_flag": CLIENT.FOUND_ROWS,
}


def get_order(order_id):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        # DictCursor：结果按列名取值（row["status"]），表结构调顺序也不受影响
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute("SELECT * FROM orders WHERE order_id = %s", (order_id,))
            return cursor.fetchone()
    finally:
        # 不管查询成功还是报错，都保证关闭连接，否则连接会越攒越多
        conn.close()


def get_user(user_id):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
            return cursor.fetchone()
    finally:
        conn.close()


def create_user(user_id, password_hash):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO users (user_id, password_hash) VALUES (%s, %s)",
                (user_id, password_hash),
            )
            conn.commit()
            return True
    except pymysql.err.IntegrityError:
        # 并发注册同一个账号：主键冲突不是 500，交给上层返回 409
        conn.rollback()
        return False
    finally:
        conn.close()


def _写审计(cursor, order_id, user_id, action, old_value, new_value, request_id=None):
    cursor.execute(
        "INSERT INTO order_audit "
        "(order_id, user_id, action, old_value, new_value, request_id) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (order_id, user_id, action, old_value, new_value, request_id),
    )


# 注意：凡是"改别人数据"的语句，WHERE 里必须同时带上 user_id
# —— 只凭 order_id 更新，等于谁拿到订单号都能改别人的单。
def update_order(order_id, new_address, user_id, request_id=None):
    """改地址：事务内先锁行、校验归属，再更新并写审计。

    返回 matched rows:
    - 0:订单不存在或不是你的
    - 1:订单是你的(地址相同也算成功，不会误报"没找到")
    """
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(
                "SELECT address, user_id FROM orders WHERE order_id = %s FOR UPDATE",
                (order_id,),
            )
            row = cursor.fetchone()
            if not row or row.get("user_id") != user_id:
                conn.rollback()
                return 0

            旧地址 = row.get("address")
            if 旧地址 == new_address:
                conn.rollback()
                return 1

            cursor.execute(
                "UPDATE orders SET address = %s WHERE order_id = %s AND user_id = %s",
                (new_address, order_id, user_id),
            )
            count = cursor.rowcount
            if count:
                _写审计(cursor, order_id, user_id, "change_address", 旧地址, new_address, request_id)
            conn.commit()
            return count
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def update_order_status(order_id, new_status, user_id, request_id=None):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(
                "SELECT status, user_id FROM orders WHERE order_id = %s FOR UPDATE",
                (order_id,),
            )
            row = cursor.fetchone()
            if not row or row.get("user_id") != user_id:
                conn.rollback()
                return 0

            旧状态 = row.get("status")
            if 旧状态 == new_status:
                conn.rollback()
                return 1

            cursor.execute(
                "UPDATE orders SET status = %s WHERE order_id = %s AND user_id = %s",
                (new_status, order_id, user_id),
            )
            count = cursor.rowcount
            if count:
                _写审计(cursor, order_id, user_id, "update_order_status", 旧状态, new_status, request_id)
            conn.commit()
            return count
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def create_ticket(question, user_id=None):
    """工单记下是谁提的，人工客服才知道该找谁核实。"""
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO tickets (content, user_id) VALUES (%s, %s)",
                (question, user_id),
            )
            conn.commit()
            return True
    finally:
        conn.close()


def get_coupons(user_id):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute("SELECT * FROM coupons WHERE user_id=%s", (user_id,))
            return cursor.fetchall()
    finally:
        conn.close()


def create_refund(order_id, user_id, amount=None, reason=None, request_id=None):
    """创建退款单；同一 (user, order, refund) 只会有一张（幂等）。

    返回 {"id", "status", "created"}:created=False 表示这次是重复提交。
    """
    key = f"{user_id}:{order_id}:refund"
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(
                "SELECT id, status FROM refunds WHERE idempotency_key = %s",
                (key,),
            )
            existing = cursor.fetchone()
            if existing:
                conn.rollback()
                return {"id": existing["id"], "status": existing["status"], "created": False}

            cursor.execute(
                "INSERT INTO refunds "
                "(order_id, user_id, amount, reason, status, idempotency_key) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (order_id, user_id, amount, reason, "申请中", key),
            )
            refund_id = cursor.lastrowid
            _写审计(
                cursor, order_id, user_id, "apply_refund",
                None, f"refund:{refund_id}", request_id,
            )
            conn.commit()
            return {"id": refund_id, "status": "申请中", "created": True}
    except pymysql.err.IntegrityError:
        # 并发重复提交：另一个请求先插入了，回滚后把已有单查出来
        conn.rollback()
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(
                "SELECT id, status FROM refunds WHERE idempotency_key = %s",
                (key,),
            )
            existing = cursor.fetchone()
            if existing:
                return {"id": existing["id"], "status": existing["status"], "created": False}
        raise
    finally:
        conn.close()


def get_refund(order_id, user_id):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(
                "SELECT * FROM refunds WHERE order_id = %s AND user_id = %s "
                "ORDER BY id DESC LIMIT 1",
                (order_id, user_id),
            )
            return cursor.fetchone()
    finally:
        conn.close()


def _查询列表(sql, user_id, limit=50):
    """工作台用的只读列表查询；所有列表都按 user_id 过滤。"""
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(sql, (user_id, int(limit)))
            return cursor.fetchall()
    finally:
        conn.close()


def list_orders(user_id, limit=50):
    return _查询列表(
        "SELECT * FROM orders WHERE user_id = %s ORDER BY order_id DESC LIMIT %s",
        user_id, limit,
    )


def list_tickets(user_id, limit=50):
    return _查询列表(
        "SELECT * FROM tickets WHERE user_id = %s ORDER BY id DESC LIMIT %s",
        user_id, limit,
    )


def list_refunds(user_id, limit=50):
    return _查询列表(
        "SELECT * FROM refunds WHERE user_id = %s ORDER BY id DESC LIMIT %s",
        user_id, limit,
    )


def list_audit(user_id, limit=50):
    return _查询列表(
        "SELECT * FROM order_audit WHERE user_id = %s ORDER BY id DESC LIMIT %s",
        user_id, limit,
    )


# 测试代码放在 __main__ 里：只有直接运行 python db.py 才会执行；
# 其他模块 import db 时不会触发数据库连接
if __name__ == "__main__":
    result = get_order("kx666")
    print(result)
