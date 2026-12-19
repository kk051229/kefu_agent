"""检索层单测：相似度在 Python 里算 cosine，不依赖 Chroma 的 distance。"""
import knowledge


def _假查询(docs, embs, ids=None, metas=None, distances=None):
    return {
        "ids": [ids or [f"p{i}" for i in range(len(docs))]],
        "documents": [docs],
        "embeddings": [embs],
        "metadatas": [metas or [{"source": "政策库"} for _ in docs]],
        "distances": [distances or [0.0 for _ in docs]],
    }


def test_检索按cosine排序并过滤(monkeypatch):
    # 查询向量 [1, 0]；三条资料的 cosine 分别是 1.0、0.0、0.6
    monkeypatch.setattr(
        knowledge.collection, "query",
        lambda **kw: _假查询(
            ["完全相关", "完全无关", "有点相关"],
            [[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]],
            ids=["p0", "p1", "p2"],
        ),
    )

    命中 = knowledge.检索向量([1.0, 0.0], top_k=3, 阈值=0.5)

    assert [h["id"] for h in 命中] == ["p0", "p2"]
    assert 命中[0]["score"] > 命中[1]["score"] > 0.5


def test_检索低于阈值返回空(monkeypatch):
    monkeypatch.setattr(
        knowledge.collection, "query",
        lambda **kw: _假查询(["无关"], [[0.0, 1.0]], ids=["p1"]),
    )

    assert knowledge.检索向量([1.0, 0.0], top_k=3, 阈值=0.5) == []


def test_检索带来源(monkeypatch):
    monkeypatch.setattr(
        knowledge.collection, "query",
        lambda **kw: _假查询(
            ["退货政策"], [[1.0, 0.0]], ids=["p0"],
            metas=[{"source": "政策库"}],
        ),
    )

    命中 = knowledge.检索向量([1.0, 0.0], top_k=1, 阈值=0.5)
    assert 命中[0]["source"] == "政策库"


def test_cosine_零向量不炸():
    assert knowledge.embedding.cosine([0.0, 0.0], [1.0, 0.0]) == 0.0
