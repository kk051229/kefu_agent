"""pytest 的公共配置。

目标：**干净 clone 也能离线跑测试**。
所以这里在 import 任何业务模块之前：
1. 填上假的 API key（不会真的联网）；
2. 把 Chroma / 向量缓存指到 tests/.test_data（不污染项目根目录）；
3. 把 embedding 换成确定性假向量（不花 API 额度、不依赖网络）。
"""
import logging
import os
import uuid
from pathlib import Path

import pytest

os.environ.setdefault("DEEPSEEK_API_KEY", "test-key")
os.environ.setdefault("SILICONFLOW_API_KEY", "test-key")
os.environ.setdefault("JWT_SECRET", "test-secret")

测试数据目录 = Path(__file__).resolve().parent / ".test_data"
测试数据目录.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("CHROMA_DIR", str(测试数据目录 / "chroma"))
os.environ.setdefault("VECTORS_FILE", str(测试数据目录 / "vectors.json"))
os.environ.setdefault("TRACE_FILE", str(测试数据目录 / "traces.jsonl"))

import embedding  # noqa: E402  （必须在设置环境变量之后）


def _假embed(self, text):
    return [0.1] * embedding.向量维度


def _假embed_many(self, texts):
    return [[0.1] * embedding.向量维度 for _ in texts]


embedding.EmbeddingModel.embed = _假embed
embedding.EmbeddingModel.embed_many = _假embed_many

# 测试里会故意制造"模型报错""工具报错"，日志会把整屏刷满，
# 这里统一掐掉；真出问题时把这一行注释掉就能看到完整堆栈。
logging.disable(logging.CRITICAL)


@pytest.fixture
def tmp_path():
    """把 tmp_path 指到项目内的 .test_data，避开某些环境对系统临时目录的限制。"""
    目录 = 测试数据目录 / "tmp" / uuid.uuid4().hex
    目录.mkdir(parents=True, exist_ok=True)
    return 目录
