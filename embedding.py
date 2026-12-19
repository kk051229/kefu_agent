import numpy as np

from llm_base import 模型客户端

# 缓存 key 里要带上模型标识：换模型/换维度时，旧向量不能继续用
模型名 = "BAAI/bge-m3"
向量维度 = 1024


class EmbeddingModel(模型客户端):
    """硅基流动的 embedding 模型封装（bge-m3，1024 维，归一化向量）。"""

    def __init__(self):
        super().__init__(
            "SILICONFLOW_API_KEY",
            "https://api.siliconflow.cn/v1",
            "没有找到 SILICONFLOW_API_KEY,请在 .env 文件中配置",
        )

    def embed(self, text):
        """把一段文字翻译成向量（1024 个数字）。"""
        return self.embed_many([text])[0]

    def embed_many(self, texts):
        """批量向量化：一次请求处理多条，启动时不用打 30 次 API。

        SiliconFlow 的返回顺序不保证和输入一致，所以按 index 排回去。
        """
        texts = list(texts)
        if not texts:
            return []
        response = self.client.embeddings.create(
            model=模型名,
            input=texts,
            timeout=60,
        )
        data = sorted(response.data, key=lambda d: getattr(d, "index", 0))
        return [d.embedding for d in data]


def cosine(a, b):
    """量两个向量的夹角：返回 -1 到 1，越接近 1 越像。

    自己算 cosine，而不是依赖向量库返回的 distance：
    不同版本的 Chroma 可能用 l2 / cosine，阈值会跟着漂。
    """
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    分母 = np.linalg.norm(a) * np.linalg.norm(b)
    if 分母 == 0:
        return 0.0
    return float(np.dot(a, b) / 分母)


if __name__ == "__main__":
    model = EmbeddingModel()
    v = model.embed("退货政策")
    print("向量长度:", len(v))
    print("前 5 个数字:", v[:5])
