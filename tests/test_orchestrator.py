"""报告编排器辅助逻辑测试（无 DB / 无 LLM）：面解析与摘要/指标/引用聚合。"""
from __future__ import annotations

from invest_agent.faces.base import FaceResult
from invest_agent.report.orchestrator import ReportOrchestrator
from invest_agent.report.template_registry import get_blueprint


def _orch() -> ReportOrchestrator:
    # 跳过 __init__，避免构造 LLMRouter / Retriever（不需要外部依赖）。
    return ReportOrchestrator.__new__(ReportOrchestrator)


def test_resolve_faces_subset_and_override():
    orch = _orch()
    bp = get_blueprint("P1")
    faces = orch.resolve_faces(bp)
    assert faces, "P1 至少应解析出若干已实现的面"
    assert set(faces) <= set(bp.faces)              # 仅声明集合的子集
    assert faces == [f for f in bp.faces if f in faces]  # 保持声明顺序
    assert "fundamental" in faces
    assert orch.resolve_faces(bp, ["sentiment", "__nope__"]) == ["sentiment"]  # override + 跳过未实现


def test_faces_digest():
    frs = [
        FaceResult(face="fundamental", title="基本面", status="ok", summary="S1",
                   metrics={"snapshot": {"roe": {"label": "ROE", "display": "20%"}}}),
        FaceResult(face="event", title="题材面", status="empty", summary="无事件"),
    ]
    digest = ReportOrchestrator._faces_digest(frs)
    assert "## 基本面" in digest and "## 题材面" in digest
    assert "ROE=20%" in digest                # 基本面 snapshot 指标进入摘要
    assert "（empty）无事件" in digest          # 非 ok 状态带状态标注


def test_metrics_brief_per_face():
    sent = FaceResult(face="sentiment", title="情绪面", status="ok",
                      metrics={"temperature": 57, "pos_count": 3, "neg_count": 1,
                               "neu_count": 2, "sample_size": 6})
    assert "温度=57" in ReportOrchestrator._metrics_brief(sent)
    evt = FaceResult(face="event", title="题材面", status="ok", metrics={"count": 9})
    assert "事件机会9个" in ReportOrchestrator._metrics_brief(evt)


def test_aggregate_references_indexing():
    frs = [
        FaceResult(face="fundamental", title="基本面",
                   references=[{"title": "R1", "publish_time": "2026"}]),
        FaceResult(face="event", title="题材面", references=[{"title": "R2"}]),
    ]
    refs = ReportOrchestrator._aggregate_references(frs)
    assert [r["index"] for r in refs] == [1, 2]
    assert refs[0]["face"] == "fundamental" and refs[1]["title"] == "R2"
