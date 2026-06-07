"""基本面 Face：见微财务数据（结构化按需取）+ 研报文本（RAG）+ LLM 叙述。

闭环：DB 无数据则即时采集 → 抽取关键指标与趋势 → 构图 → RAG 补质性 → 生成基本面小结。
"""
from __future__ import annotations

import json

from invest_agent.collectors.jianwei.models import KEY_METRICS
from invest_agent.faces.base import ChartSpec, FaceContext, FaceModule, FaceResult, FaceTarget
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    FinancialRepository,
    InstrumentRepository,
)

logger = get_logger(__name__)

_YI = 1e8  # 元 -> 亿元


class FundamentalFace(FaceModule):
    key = "fundamental"
    title = "基本面"

    def run(self, target: FaceTarget, context: FaceContext) -> FaceResult:
        if target.level == "industry":
            return self._run_industry(target, context)
        if target.level != "company":
            return FaceResult.empty(self.key, self.title, "基本面仅支持个股 / 行业粒度")
        if not target.code:
            return FaceResult.empty(self.key, self.title, "缺少标的代码")

        self._ensure_data(target.code)

        with session_scope() as session:
            inst = InstrumentRepository(session).get(target.code)
            fin = FinancialRepository(session)
            metrics, charts = self._extract(fin, target.code)
            profile = self._profile(inst)

        if not metrics:
            return FaceResult.empty(self.key, self.title, "未取得财务数据")

        references = self._retrieve(context, target)
        summary = self._summarize(context, target, profile, metrics, references)

        return FaceResult(
            face=self.key,
            title=self.title,
            status="ok",
            summary=summary,
            metrics={"profile": profile, **metrics},
            charts=charts,
            references=references,
        )

    # ---- 行业级聚合 ----
    def _run_industry(self, target: FaceTarget, context: FaceContext) -> FaceResult:
        industry = target.name or target.code
        if not industry:
            return FaceResult.empty(self.key, self.title, "缺少行业名称")

        with session_scope() as session:
            insts = InstrumentRepository(session).list_by_industry(industry)
            fin = FinancialRepository(session)
            rows: list[dict] = []
            for inst in insts:
                snap = self._latest_ratios(fin, inst.code)
                if snap is None:
                    continue
                rows.append({"code": inst.code, "name": inst.short_name or inst.name or inst.code, **snap})

        if not rows:
            return FaceResult.empty(
                self.key, self.title,
                f"「{industry}」暂无已采集成分股财务数据，请先采集该行业个股基本面后再聚合",
            )

        n = len(rows)
        agg = {
            "industry": industry,
            "constituent_count": n,
            "avg_roe": round(sum(r["roe"] for r in rows if r["roe"] is not None) / max(1, sum(1 for r in rows if r["roe"] is not None)), 2),
            "avg_gross_margin": round(sum(r["gross"] for r in rows if r["gross"] is not None) / max(1, sum(1 for r in rows if r["gross"] is not None)), 2),
            "avg_net_margin": round(sum(r["net"] for r in rows if r["net"] is not None) / max(1, sum(1 for r in rows if r["net"] is not None)), 2),
            "total_revenue_yi": round(sum(r["revenue"] for r in rows if r["revenue"]) / _YI, 2),
        }
        rows_by_rev = sorted(rows, key=lambda r: r["revenue"] or 0, reverse=True)
        top = rows_by_rev[:10]
        agg["top_constituents"] = [
            {"code": r["code"], "name": r["name"],
             "revenue_yi": round((r["revenue"] or 0) / _YI, 2),
             "roe": r["roe"], "net_margin": r["net"]}
            for r in top
        ]

        charts = [
            ChartSpec(kind="bar", title=f"{industry} 成分股营收(亿元，Top10)", data={
                "x": [r["name"] for r in top],
                "series": [{"name": "营业总收入", "data": [round((r["revenue"] or 0) / _YI, 2) for r in top]}],
            }),
            ChartSpec(kind="bar", title=f"{industry} 成分股 ROE(%) 对比", data={
                "x": [r["name"] for r in top],
                "series": [{"name": "ROE(加权)", "data": [r["roe"] for r in top]}],
            }),
        ]
        summary = self._summarize_industry(context, industry, agg)
        return FaceResult(
            face=self.key, title=self.title, status="ok",
            summary=summary, metrics=agg, charts=charts,
        )

    @staticmethod
    def _latest_ratios(fin: FinancialRepository, code: str) -> dict | None:
        """取个股最新一期关键比率与营收，用于行业横向对比。"""
        rev_series = fin.series(code, "TotOperRev")
        if not rev_series:
            return None

        def _last(acc: str):
            s = fin.series(code, acc)
            return s[-1].value if s else None

        return {
            "revenue": rev_series[-1].value,
            "roe": _last("RoeWeighted"),
            "gross": _last("GrossProfitMargin"),
            "net": _last("NetProfitMargin"),
        }

    def _summarize_industry(self, context, industry: str, agg: dict) -> str:
        top_text = "；".join(
            f"{c['name']}(营收{c['revenue_yi']}亿, ROE{c['roe']})" for c in agg["top_constituents"][:6]
        )
        prompt = (
            f"你是行业研究员。请基于以下「{industry}」行业聚合数据撰写 180-300 字的行业基本面综述："
            f"已纳入成分股 {agg['constituent_count']} 家，合计营收 {agg['total_revenue_yi']} 亿元，"
            f"行业平均 ROE {agg['avg_roe']}%、平均毛利率 {agg['avg_gross_margin']}%、平均净利率 {agg['avg_net_margin']}%。"
            f"龙头（按营收）：{top_text}。"
            f"请研判行业整体盈利能力、集中度与龙头格局，客观、不臆测、不给确定性投资建议。"
            f"注意：样本仅为已采集成分股，可能不完整，请在结论中说明该局限。"
        )
        try:
            return context.get_router().chat(messages=[{"role": "user", "content": prompt}]).strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("行业基本面 LLM 小结失败，退化为指标罗列：%s", exc)
            return (f"{industry}：成分股 {agg['constituent_count']} 家，合计营收 {agg['total_revenue_yi']} 亿元，"
                    f"平均 ROE {agg['avg_roe']}%、毛利率 {agg['avg_gross_margin']}%、净利率 {agg['avg_net_margin']}%。")

    # ---- 数据保障 ----
    def _ensure_data(self, code: str) -> None:
        with session_scope() as session:
            has = FinancialRepository(session).latest_report_date(code)
        if has:
            return
        logger.info("基本面：DB 无 %s 财务数据，即时采集", code)
        from invest_agent.collectors.jianwei.financial_collector import FinancialCollector

        fc = FinancialCollector()
        try:
            fc.collect(code)
        finally:
            fc.close()

    # ---- 指标抽取 ----
    def _extract(self, fin: FinancialRepository, code: str):
        metrics: dict = {}
        # 关键指标当前值
        snapshot: dict = {}
        for mk, (_st, acc_code, label, typ) in KEY_METRICS.items():
            series = fin.series(code, acc_code)
            if not series:
                continue
            latest = series[-1]
            snapshot[mk] = {
                "label": label,
                "code": acc_code,
                "type": typ,
                "report_date": latest.report_date,
                "value": latest.value,
                "yoy": latest.yoy,
                "unit": latest.unit,
                "display": self._fmt(latest.value, typ, latest.unit),
            }
        metrics["snapshot"] = snapshot

        charts: list[ChartSpec] = []
        # 营收/归母净利润 年度趋势（取报告期 1231 的年报）
        rev = self._annual(fin.series(code, "TotOperRev"))
        npr = self._annual(fin.series(code, "NetProfitExclMinIntInc"))
        if rev:
            dates = [self._year(r.report_date) for r in rev]
            charts.append(ChartSpec(
                kind="bar",
                title="营收与归母净利润（亿元）",
                data={
                    "x": dates,
                    "series": [
                        {"name": "营业总收入", "data": [round(r.value / _YI, 2) for r in rev]},
                        {"name": "归母净利润",
                         "data": [round(self._match(npr, r.report_date) / _YI, 2) for r in rev]},
                    ],
                },
            ))
        # 盈利能力趋势（毛利率/净利率/ROE）
        gm = self._annual(fin.series(code, "GrossProfitMargin"))
        nm = self._annual(fin.series(code, "NetProfitMargin"))
        roe = self._annual(fin.series(code, "RoeWeighted"))
        if gm or nm or roe:
            base = gm or nm or roe
            dates = [self._year(r.report_date) for r in base]
            series_list = []
            if gm:
                series_list.append({"name": "毛利率%", "data": [round(r.value, 2) for r in gm]})
            if nm:
                series_list.append({"name": "净利率%", "data": [round(r.value, 2) for r in nm]})
            if roe:
                series_list.append({"name": "ROE(加权)", "data": [round(r.value, 2) for r in roe]})
            charts.append(ChartSpec(
                kind="line", title="盈利能力趋势(%)",
                data={"x": dates, "series": series_list},
            ))
        return metrics, charts

    @staticmethod
    def _annual(series):
        """筛选年报（报告期以 1231 结尾），最近 6 期升序。"""
        ann = [r for r in series if r.report_date.endswith("1231")]
        return ann[-6:]

    @staticmethod
    def _match(series, report_date) -> float:
        for r in series:
            if r.report_date == report_date:
                return r.value
        return 0.0

    @staticmethod
    def _year(report_date: str) -> str:
        return report_date[:4] if report_date else ""

    @staticmethod
    def _fmt(value: float, typ: str, unit: str) -> str:
        if typ == "amount":
            return f"{value / _YI:.2f} 亿元"
        if typ == "ratio":
            return f"{value:.2f}%"
        return f"{value:.2f}{('/' + unit) if unit and unit != ' ' else ''}".strip()

    # ---- 公司画像 ----
    @staticmethod
    def _profile(inst) -> dict:
        if inst is None:
            return {}
        extra = {}
        try:
            extra = json.loads(inst.extra) if inst.extra else {}
        except (ValueError, TypeError):
            extra = {}
        return {
            "code": inst.code,
            "name": inst.name or inst.short_name,
            "short_name": inst.short_name,
            "industry": inst.industry,
            "sector": inst.sector,
            "board": inst.board,
            "list_date": inst.list_date,
            "briefing": (extra.get("briefing") or "")[:300],
            "main_business": extra.get("mainBusiness") or "",
            "comp_property": extra.get("compProperty") or "",
            "chairman": extra.get("chairman") or "",
        }

    # ---- RAG 质性补充 ----
    def _retrieve(self, context: FaceContext, target: FaceTarget) -> list[dict]:
        retriever = context.get_retriever()
        query = f"{target.display} 基本面 商业模式 护城河 财务 业绩"
        try:
            chunks = retriever.retrieve(query, top_k=context.settings.face_text_top_k)
        except Exception as exc:  # noqa: BLE001  无向量库/无数据不应阻断
            logger.info("基本面 RAG 召回跳过：%s", exc)
            return []
        refs = []
        for i, ch in enumerate(chunks, 1):
            refs.append({
                "index": i,
                "title": ch.title or f"文档#{ch.document_id}",
                "publish_time": ch.publish_time or "时间未知",
                "text": ch.text,
            })
        return refs

    # ---- LLM 叙述 ----
    def _summarize(self, context, target, profile, metrics, references) -> str:
        snap = metrics.get("snapshot", {})
        if not snap:
            return ""
        lines = [f"{v['label']}：{v['display']}（{v['report_date']}，同比{v.get('yoy', 0):+.2%}）"
                 for v in snap.values()]
        metric_text = "\n".join(lines)
        ref_text = "\n".join(
            f"[{r['index']}] {r['title']}（{r['publish_time']}）：{r['text'][:300]}"
            for r in references
        ) or "（暂无研报文本补充）"

        prompt = (
            f"你是严谨的基本面分析师。请基于以下结构化财务数据与研报片段，"
            f"为「{profile.get('name', target.display)}（{target.code}，{profile.get('industry', '')}）」"
            f"撰写一段 200-350 字的基本面分析，覆盖：盈利质量与成长性、盈利能力（毛利率/净利率/ROE）、"
            f"现金流与财务稳健性、以及主营业务与竞争壁垒的定性判断。客观、不臆测、不给确定性投资建议；"
            f"引用研报内容处用 [n] 角标标注。\n\n"
            f"【公司画像】主营：{profile.get('main_business', '')}；性质：{profile.get('comp_property', '')}；"
            f"上市板：{profile.get('board', '')}\n\n"
            f"【关键财务指标】\n{metric_text}\n\n【研报片段】\n{ref_text}\n"
        )
        try:
            return context.get_router().chat(
                messages=[{"role": "user", "content": prompt}]
            ).strip()
        except Exception as exc:  # noqa: BLE001  LLM 不可用时退化为指标罗列
            logger.warning("基本面 LLM 小结失败，退化为指标罗列：%s", exc)
            return "关键财务指标：\n" + metric_text
