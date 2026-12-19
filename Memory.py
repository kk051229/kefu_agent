"""每个用户一个记忆文件：原子写、坏文件不崩、每用户一把锁。

为什么要原子写：直接 open(path, "w") 写到一半崩了，文件就是半截 JSON,
下次启动 json.load 直接抛异常，用户的历史全丢。先写临时文件，再 os.replace,
要么是旧版本，要么是新版本，不会出现半截。

为什么锁放在这里：同一个用户的两个请求会共用同一个 Memory 对象，
必须串行地「读历史 → 调模型 → 写历史」，否则 A 的回答会被 B 覆盖。
"""
import json
import os
import tempfile
import threading


class 记忆忙(Exception):
    """同一个用户上一条消息还没处理完:API 层见到它返回 429。"""


class Memory:
    def __init__(self, path="memory.json", user_id=None):
        self.path = path
        self.user_id = user_id
        self.messages = []
        # 用 threading.Lock 而不是 asyncio.Lock：
        # API、Streamlit、终端可能在不同事件循环/线程里跑，threading.Lock 跨循环也能用。
        self.lock = threading.Lock()

    def __str__(self):
        return f"管家({self.path},{len(self.messages)} 条消息)"

    def persist(self):
        """原子写：临时文件 + os.replace:失败不会破坏旧文件。"""
        目录 = os.path.dirname(os.path.abspath(self.path)) or "."
        os.makedirs(目录, exist_ok=True)
        fd, 临时 = tempfile.mkstemp(dir=目录, prefix=".memory_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.messages, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(临时, self.path)
        finally:
            if os.path.exists(临时):
                try:
                    os.remove(临时)
                except OSError:
                    pass

    def load(self):
        """读盘；文件坏了就当空历史，并改名留证，别让服务起不来。"""
        if not os.path.exists(self.path):
            self.messages = []
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                数据 = json.load(f)
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            self.messages = []
            try:
                os.replace(self.path, self.path + ".broken")
            except OSError:
                pass
            return
        if not isinstance(数据, list):
            self.messages = []
            return
        # 只保留长得像消息的字典，脏数据直接丢掉
        self.messages = [
            m for m in 数据
            if isinstance(m, dict) and isinstance(m.get("role"), str)
        ]


# 测试代码放 __main__ 里：只有直接运行 python Memory.py 才执行
if __name__ == "__main__":
    管家 = Memory(path="memory_u001.json")
    print(管家)
