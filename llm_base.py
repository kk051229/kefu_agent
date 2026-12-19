import asyncio
import os
import threading

from openai import OpenAI, AsyncOpenAI
from dotenv import load_dotenv

load_dotenv()

# 单次请求的超时和重试：网络抖动/429 时 SDK 自己退避重试两次，别让用户干等
请求超时秒数 = float(os.getenv("LLM_TIMEOUT", "30"))
重试次数 = int(os.getenv("LLM_MAX_RETRIES", "2"))


class 模型客户端:
    """所有大模型客户端的父类：负责查钥匙、造 OpenAI 传话员。

    子类只需要 super().__init__(...) 填三个参数：
    key名(.env 里的钥匙名)、门牌号(base_url)、报错文案。
    """

    def __init__(self, key名, 门牌号, 报错文案):
        api_key = os.getenv(key名)
        if not api_key:
            raise RuntimeError(报错文案)
        self.client = OpenAI(
            api_key=api_key,
            base_url=门牌号,
            timeout=请求超时秒数,
            max_retries=重试次数,
        )
        # 异步客户端不能提前造死：它的连接池绑在"当前这个事件循环"上，
        # 换一个 loop（比如 asyncio.run 每次都新建）旧客户端就会报 Event loop is closed。
        # 所以按需发放，每个 loop 配一个；创建过程加锁，避免多线程互相覆盖。
        self._钥匙 = api_key
        self._门牌号 = 门牌号
        self._async_client = None
        self._async_loop = None
        self._旧客户端们 = []          # 留着引用：它们的 loop 已经关了，被回收时去关连接会报错
        self._锁 = threading.Lock()

    def 取异步客户端(self):
        with self._锁:
            loop = asyncio.get_running_loop()
            if self._async_loop is not loop:
                if self._async_client is not None:
                    self._旧客户端们.append(self._async_client)
                    # 终端/Streamlit 每轮 asyncio.run 都会建新 loop；
                    # 旧 client 不能无限攒，超过上限就丢掉引用（进程退出前不会再使用）。
                    if len(self._旧客户端们) > 16:
                        self._旧客户端们.pop(0)
                self._async_client = AsyncOpenAI(
                    api_key=self._钥匙,
                    base_url=self._门牌号,
                    timeout=请求超时秒数,
                    max_retries=重试次数,
                )
                self._async_loop = loop
            return self._async_client

    async def 关闭(self):
        """进程/测试收尾时调用：把当前和旧客户端都关掉。"""
        with self._锁:
            客户端们 = [self._async_client] + self._旧客户端们
            self._async_client = None
            self._async_loop = None
            self._旧客户端们 = []
        for c in 客户端们:
            if c is None:
                continue
            try:
                await c.close()
            except Exception:
                pass
