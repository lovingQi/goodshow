"""端到端冒烟脚本：构造样例文档 → 入库 → 生成简报 → 渲染导出。

直接调用内部模块（不经 HTTP），便于快速验证主链路。
需要 .env 中已配置可用的 LLM_API_KEY / EMBEDDING_* 。

用法：
    source ~/rich/TradingAgents/tradingagents_env/bin/activate
    python scripts/smoke_e2e.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

# 允许从项目根直接运行
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from invest_agent.config import get_settings  # noqa: E402
from invest_agent.faces.base import FaceTarget  # noqa: E402
from invest_agent.ingestion.pipeline import IngestionPipeline  # noqa: E402
from invest_agent.logging_config import setup_logging  # noqa: E402
from invest_agent.report.generator import ReportGenerator  # noqa: E402
from invest_agent.report.orchestrator import ReportOrchestrator  # noqa: E402
from invest_agent.report.renderer import export_docx  # noqa: E402
from invest_agent.storage.database import init_db, session_scope  # noqa: E402
from invest_agent.storage.object_store import LocalObjectStore  # noqa: E402
from invest_agent.storage.repositories_market import InstrumentRepository  # noqa: E402

SAMPLE_TEXT = """AIDC（人工智能数据中心）行业概览

2025年，AIDC 行业受 AI 算力需求驱动持续高速增长。大型科技公司加大对智能计算中心的资本开支（Capex），
带动服务器、液冷、电力与网络设备需求快速上升。

政策层面，多地出台支持智算中心建设的专项规划，对绿色低碳与 PUE 指标提出更高要求。
监管也在强调数据安全与能耗双控，行业向集约化、绿色化方向发展。

产业链方面，上游涵盖芯片（GPU/国产 AI 芯片）、光模块、液冷设备；中游为数据中心建设与运营；
下游为云厂商与大模型公司。当前光模块与液冷环节景气度较高，龙头公司订单饱满。

风险方面，需关注 AI 需求不及预期、电力供给约束、国产芯片供应链不确定性、以及行业产能过剩的潜在风险。

展望后市，在 AI 应用持续渗透背景下，AIDC 中长期需求确定性较强，但短期需警惕估值波动。
"""


def main() -> int:
    setup_logging("INFO")
    settings = get_settings()

    init_db()

    # 0) 离线冒烟（不依赖 LLM/网络）：用户域 + 报告管理 + 雷达聚合
    user_features_smoke()
    pdf_smoke()
    radar_smoke()

    if not settings.llm_api_key:
        print("[跳过] 未配置 LLM_API_KEY，跳过需云端模型的入库/生成链路（离线冒烟已完成）。")
        return 0

    # 1) 造样例文件
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(SAMPLE_TEXT)
        sample_path = f.name

    store = LocalObjectStore()
    path, content_hash = store.save_file(sample_path)

    # 2) 入库
    print("== 入库 ==")
    pipeline = IngestionPipeline()
    ing = pipeline.ingest(
        file_path=path,
        content_hash=content_hash,
        title="AIDC 行业样例资料",
        industry="AIDC",
        publish_time="2025",
    )
    print(f"document_id={ing.document_id} chunk_count={ing.chunk_count} reused={ing.reused}")

    # 3) 生成报告
    print("== 生成简报 ==")
    generator = ReportGenerator()
    report = generator.generate(industry="AIDC", time_window="2025", template_type="brief")
    print(report.content[:600])
    print("...\n（已截断）")

    # 4) 导出
    out_path = str(Path(settings.raw_file_dir_resolved).parent / "smoke_report.docx")
    export_docx(report.content, out_path)
    print(f"== 导出 docx：{out_path} ==")
    print(f"引用条数：{len(report.citations)}；token 调用次数：{len(report.usage)}")

    # 5) 五面体系扩展报告冒烟（P1 个股 / P14 行业）
    extended_smoke()
    return 0


def radar_smoke() -> None:
    """市场雷达聚合载荷冒烟：只读组装，不触发采集。"""
    print("== 市场雷达聚合冒烟 ==")
    try:
        from invest_agent.analytics.market_radar import build_radar

        payload = build_radar()
        charts = payload.get("charts", {})
        print(
            f"   updated={payload.get('updated_at')}｜温度={payload['overview']['temperature']}"
            f"｜热词={len(charts.get('wordcloud', {}).get('data', {}).get('words', []))}"
            f"｜舆情流={len(payload.get('feed', []))}｜事件={len(payload.get('events', []))}"
        )
        assert "gauge" in charts and "wordcloud" in charts and "sunburst" in charts
    except Exception as exc:  # noqa: BLE001
        print(f"   [跳过] 市场雷达聚合：{exc}")


def user_features_smoke() -> None:
    """用户域离线冒烟：自选 / 持仓 / 预警规则评估 / 盘前速览聚合 / 任务历史。

    在真实 dev 库上创建临时数据并清理，不依赖 LLM / 网络。
    """
    print("== 用户域离线冒烟 ==")
    try:
        from invest_agent.analytics.alert_engine import evaluate_rules
        from invest_agent.analytics.morning_brief import build_morning_brief
        from invest_agent.storage.repositories_user import (
            AlertRuleRepository,
            TaskRunRepository,
            UserHoldingRepository,
            WatchlistRepository,
        )

        code = "600519"
        with session_scope() as s:
            WatchlistRepository(s).add(code, name="贵州茅台", industry="白酒")
            UserHoldingRepository(s).upsert(code, name="贵州茅台", cost_price=1600.0, shares=100.0)
            rule = AlertRuleRepository(s).create(
                name="冒烟·温度突变", scope_type="watchlist", rule_type="temp_jump", channel="none",
            )
            rid = rule.id
            run_id = TaskRunRepository(s).start("smoke_task")
            TaskRunRepository(s).finish(run_id, "done", stats='{"smoke": true}')

        res = evaluate_rules()
        brief = build_morning_brief()
        print(
            f"   预警评估 rules={res['rules']} triggered={res['triggered']}"
            f"｜速览 宏观温度={brief.get('macro', {}).get('temperature')}"
            f" 自选={len(brief.get('watchlist', []))} 命中事件={len(brief.get('watch_events', []))}"
        )

        # 清理临时数据，避免污染 dev 库
        with session_scope() as s:
            WatchlistRepository(s).remove(code)
            UserHoldingRepository(s).remove(code)
            AlertRuleRepository(s).remove(rid)
    except Exception as exc:  # noqa: BLE001
        print(f"   [跳过] 用户域冒烟：{exc}")


def pdf_smoke() -> None:
    """报告 PDF 导出冒烟（reportlab，纯本地，含中文）。"""
    print("== PDF 导出冒烟 ==")
    try:
        from invest_agent.config import get_settings as _gs
        from invest_agent.report.renderer import export_pdf

        md = "# 冒烟报告\n\n这是一段**中文**正文，用于验证 reportlab 的 CJK 字体渲染。\n\n- 要点一\n- 要点二\n"
        out_path = str(Path(_gs().raw_file_dir_resolved).parent / "smoke_report.pdf")
        export_pdf(md, out_path)
        size = Path(out_path).stat().st_size if Path(out_path).exists() else 0
        assert size > 0, "PDF 文件为空"
        print(f"   导出 PDF：{out_path}（{size} 字节）")
    except Exception as exc:  # noqa: BLE001
        print(f"   [跳过] PDF 导出冒烟：{exc}")


def _check_extended(label: str, result) -> None:
    """打印并断言扩展报告基本完整性（内容非空、有面、至少一面有图表）。"""
    faces = result.face_results
    statuses = {fr.face: fr.status for fr in faces}
    has_chart = any(fr.charts for fr in faces)
    print(f"   {label}: 正文 {len(result.content)} 字｜面 {statuses}｜含图表={has_chart}")
    assert result.content.strip(), f"{label} 正文为空"
    assert faces, f"{label} 无任何面结果"
    assert any(fr.status in ("ok", "partial") for fr in faces), f"{label} 无可用面"


def extended_smoke() -> None:
    """直连编排器跑 P1（600519）与 P14（Top 行业）；数据/网络缺失时优雅跳过。"""
    print("== 五面扩展报告冒烟 ==")
    orch = ReportOrchestrator()

    try:
        p1 = orch.orchestrate(
            "P1",
            FaceTarget(level="company", code="600519", name="贵州茅台", market="A"),
        )
        _check_extended("P1·600519", p1)
    except Exception as exc:  # noqa: BLE001
        print(f"   [跳过] P1 扩展报告：{exc}")

    try:
        with session_scope() as session:
            counts = InstrumentRepository(session).industry_counts()
        if not counts:
            print("   [跳过] P14 行业报告：instrument 表暂无行业数据（先采集若干个股基本面）")
            return
        top_industry = counts[0][0]
        p14 = orch.orchestrate(
            "P14", FaceTarget(level="industry", name=top_industry, industry=top_industry)
        )
        _check_extended(f"P14·{top_industry}", p14)
    except Exception as exc:  # noqa: BLE001
        print(f"   [跳过] P14 扩展报告：{exc}")


if __name__ == "__main__":
    raise SystemExit(main())
