"""Hybrid Retrieval / 证据置信度 / Trace 的单元测试。"""
import agent_trace as trace

import knowledge
import retrieval


def test_分词包含中文双字和订单号():
    tokens = retrieval.分词("退货政策 kx666")
    assert "退货" in tokens
    assert "政策" in tokens
    assert "kx666" in tokens


def test_bm25_相关文档得分更高():
    bm = retrieval.BM25(["退货政策说明", "发货时间说明", "发票开具说明"])
    scores = bm.分数(retrieval.分词("退货"))
    assert scores[0] > scores[1]
    assert scores[0] > scores[2]


def test_rrf_两路都靠前的排第一():
    scores = retrieval.RRF([["a", "b", "c"], ["b", "a"]])
    assert scores["b"] > scores["c"]
    assert scores["a"] > scores["c"]


def test_混合排序返回降序结果():
    items = {
        "a": {"content": "退货政策 7 天无理由", "source": "政策库"},
        "b": {"content": "发货时间 48 小时", "source": "政策库"},
    }
    dense_hits = [
        {"id": "a", "content": items["a"]["content"], "source": "政策库", "score": 0.60},
        {"id": "b", "content": items["b"]["content"], "source": "政策库", "score": 0.50},
    ]
    scores = retrieval.混合排序(
        "退货", dense_hits, {"a": 1.0, "b": 5.0}, items, top_k=2
    )
    assert len(scores) == 2
    assert scores[0]["score"] >= scores[1]["score"]


def test_混合排序_dense高置信时保持top1():
    items = {
        "a": {"content": "退货政策", "source": "政策库"},
        "b": {"content": "发货时间", "source": "政策库"},
    }
    dense_hits = [
        {"id": "a", "content": "退货政策", "source": "政策库", "score": 0.80},
        {"id": "b", "content": "发货时间", "source": "政策库", "score": 0.70},
    ]
    scores = retrieval.混合排序("退货", dense_hits, {"a": 1.0, "b": 5.0}, items, top_k=2)
    assert scores[0]["id"] == "a"   # dense 很确信时，不让 BM25 挤掉 top1


def test_证据评估_高相关且有间隔():
    hits = [
        {"score": 0.82, "dense_score": 0.82},
        {"score": 0.61, "dense_score": 0.61},
    ]
    result = knowledge.评估证据(hits, 阈值=0.50)
    assert result["sufficient"] is True
    assert 0 <= result["confidence"] <= 1


def test_证据评估_两个分数太接近():
    hits = [
        {"score": 0.52, "dense_score": 0.52},
        {"score": 0.515, "dense_score": 0.515},
    ]
    result = knowledge.评估证据(hits, 阈值=0.50)
    assert result["sufficient"] is False
    assert "接近" in result["reason"] or "阈值" in result["reason"]


def test_trace_记录与读取(tmp_path, monkeypatch):
    path = tmp_path / "traces.jsonl"
    monkeypatch.setattr(trace, "路径", path)

    t = trace.开始("u001", "帮我查订单")
    trace.记录("tool_call", name="check_order")
    trace.结束(t, "订单在派送中")

    rows = trace.最近("u001")
    assert len(rows) == 1
    assert rows[0]["question"] == "帮我查订单"
    assert rows[0]["reply"] == "订单在派送中"
    assert rows[0]["events"][0]["name"] == "check_order"
    assert trace.按id(rows[0]["request_id"])["request_id"] == rows[0]["request_id"]
