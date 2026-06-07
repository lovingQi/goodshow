"""资金面 Face：主力净流入 + 龙虎榜 + 北向（eastmoney）+ 图表/信号 + LLM 小结。"""
from __future__ import annotations

from datetime import datetime, timedelta

from invest_agent.faces.base import ChartSpec, FaceContext, FaceModule, FaceResult, FaceTarget
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    CapitalFlowRepository,
    DragonTigerRepository,
    NorthCapitalRepository,
)

logger = get_logger(__name__)

_YI = 1e8


class CapitalFace(FaceModule):
    key = "capital"
    title = "资金面"

    def run(self, target: FaceTarget, context: FaceContext) -> FaceResult:
        if target.level != "company" or not target.code:
            return FaceResult.empty(self.key, self.title, "资金面（主力/龙虎榜）仅支持个股粒度")

        flows = self._ensure_data(target.code, context.settings)

        with session_scope() as session:
            dragons = DragonTigerRepository(session).recent(target.code, limit=10)
            north = NorthCapitalRepository(session).range("MARKET", limit=20)
            dragon_list = [{
                "date": d.trade_date, "reason": d.reason,
                "net": round(d.net_amount / _YI, 3), "change_pct": d.change_pct,
            } for d in dragons]

        if not flows and not dragon_list:
            return FaceResult.empty(
                self.key, self.title,
                "暂无资金流数据（eastmoney 主力资金接口当前不可达，请稍后重试或检查网络/代理）",
            )

        metrics, charts = self._build(flows, dragon_list, north)
        summary = self._summarize(context, target, metrics)
        status = "ok" if flows else "partial"
        return FaceResult(
            face=self.key, title=self.title, status=status,
            summary=summary, metrics=metrics, charts=charts,
        )

    # ---- 数据保障 ----
    def _ensure_data(self, code: str, settings):
        with session_scope() as session:
            rows = CapitalFlowRepository(session).range(code, limit=60)
        fresh = bool(rows) and rows[-1].trade_date >= (datetime.now() - timedelta(days=5)).strftime("%Y%m%d")
        if rows and fresh:
            return rows
        logger.info("资金面：%s 资金流缺失/过期，采集 eastmoney", code)
        from invest_agent.collectors.eastmoney.capital_collector import CapitalCollector

        cc = CapitalCollector(settings)
        try:
            cc.collect(code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("资金面采集失败：%s", exc)
        finally:
            cc.close()
        with session_scope() as session:
            return CapitalFlowRepository(session).range(code, limit=60)

    # ---- 指标与图表 ----
    def _build(self, flows, dragon_list, north):
        north_latest = north[-1].net_buy_amount if north else 0.0
        north_active = any(abs(n.net_buy_amount) > 1e-6 for n in north)

        metrics = {
            "dragon_tiger_count_90d": len(dragon_list),
            "dragon_tiger_recent": dragon_list[:5],
            "north_latest": round(north_latest / _YI, 3) if north_active else None,
            "north_available": north_active,
            "main_flow_available": bool(flows),
        }
        charts: list[ChartSpec] = []

        if flows:
            latest = flows[-1]
            last5 = sum(f.main_net_inflow for f in flows[-5:])
            last20 = sum(f.main_net_inflow for f in flows[-20:])
            pos_days5 = sum(1 for f in flows[-5:] if f.main_net_inflow > 0)
            metrics.update({
                "main_net_inflow_latest": round(latest.main_net_inflow / _YI, 3),
                "main_net_ratio_latest": round(latest.main_net_ratio, 2),
                "main_net_5d": round(last5 / _YI, 3),
                "main_net_20d": round(last20 / _YI, 3),
                "pos_days_in_5": pos_days5,
                "signals": self._signals(latest, last5, last20, dragon_list),
            })
            tail = flows[-30:]
            dates = [f.trade_date for f in tail]
            charts = [
                ChartSpec(kind="bar", title="主力净流入(亿元，近30日)", data={
                    "x": dates,
                    "series": [{"name": "主力净额", "data": [round(f.main_net_inflow / _YI, 3) for f in tail]}],
                }),
                ChartSpec(kind="line", title="主力净占比%(近30日)", data={
                    "x": dates,
                    "series": [{"name": "主力净占比", "data": [round(f.main_net_ratio, 2) for f in tail]}],
                }),
                ChartSpec(kind="pie", title="最新资金结构", data={"series": [
                    {"name": "超大单", "value": round(latest.super_large_net / _YI, 3)},
                    {"name": "大单", "value": round(latest.large_net / _YI, 3)},
                    {"name": "中单", "value": round(latest.medium_net / _YI, 3)},
                    {"name": "小单", "value": round(latest.small_net / _YI, 3)},
                ]}),
            ]
        else:
            sig = [f"近90日上榜龙虎榜 {len(dragon_list)} 次"] if dragon_list else []
            sig.append("主力净流入数据当前不可达")
            metrics["signals"] = sig
        return metrics, charts

    def _signals(self, latest, last5, last20, dragon_list) -> list[str]:
        sig = []
        sig.append("最新主力净流入" if latest.main_net_inflow > 0 else "最新主力净流出")
        sig.append(f"近5日主力{'净流入' if last5 > 0 else '净流出'} {abs(last5)/_YI:.2f}亿")
        sig.append(f"近20日主力{'净流入' if last20 > 0 else '净流出'} {abs(last20)/_YI:.2f}亿")
        if dragon_list:
            sig.append(f"近90日上榜龙虎榜 {len(dragon_list)} 次")
        return sig

    # ---- LLM 小结 ----
    def _summarize(self, context, target, metrics) -> str:
        north_text = (
            f"北向最新净流入 {metrics['north_latest']} 亿元"
            if metrics.get("north_available")
            else "北向资金日度数据自2024年8月起停止披露，暂不可用"
        )
        dragon_text = "；".join(
            f"{d['date']} {d['reason']}（净{d['net']}亿）" for d in metrics.get("dragon_tiger_recent", [])
        ) or "近90日未上龙虎榜"
        if metrics.get("main_flow_available"):
            flow_text = (
                f"最新主力净流入 {metrics['main_net_inflow_latest']} 亿元（净占比 {metrics['main_net_ratio_latest']}%），"
                f"近5日合计 {metrics['main_net_5d']} 亿、近20日合计 {metrics['main_net_20d']} 亿，"
                f"近5日有 {metrics['pos_days_in_5']} 天净流入。"
            )
        else:
            flow_text = "主力净流入明细当前不可达（仅基于龙虎榜与北向数据分析）。"
        prompt = (
            f"你是资金面分析师。请基于「{target.display}」的资金数据写一段 130-200 字分析："
            f"{flow_text}{north_text}。龙虎榜：{dragon_text}。"
            f"请研判主力资金态度（流入/流出/分歧）、持续性与筹码博弈，客观、不臆测。"
        )
        try:
            return context.get_router().chat(messages=[{"role": "user", "content": prompt}]).strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("资金面 LLM 小结失败，退化为信号罗列：%s", exc)
            return "；".join(metrics.get("signals", []))
