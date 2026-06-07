"""技术面 Face：akshare 日线 → stockstats 指标（MACD/RSI/MA/EMA）→ 信号与图表 + LLM 小结。"""
from __future__ import annotations

from datetime import datetime

from invest_agent.faces.base import ChartSpec, FaceContext, FaceModule, FaceResult, FaceTarget
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import DailyPriceRepository, TechnicalRepository

logger = get_logger(__name__)

_CHART_TAIL = 120  # 图表展示最近交易日数


class TechnicalFace(FaceModule):
    key = "technical"
    title = "技术面"

    def run(self, target: FaceTarget, context: FaceContext) -> FaceResult:
        if target.level != "company" or not target.code:
            return FaceResult.empty(self.key, self.title, "技术面仅支持个股粒度")

        prices = self._ensure_prices(target.code, context.settings)
        if len(prices) < 35:
            return FaceResult.empty(self.key, self.title, "行情数据不足，无法计算技术指标")

        latest, series = self._compute(prices, context.settings)
        self._persist_snapshot(target.code, prices[-1].trade_date, latest)

        metrics = {**latest, "signals": self._signals(latest)}
        charts = self._charts(series)
        summary = self._summarize(context, target, metrics)
        return FaceResult(
            face=self.key, title=self.title, status="ok",
            summary=summary, metrics=metrics, charts=charts,
        )

    # ---- 数据保障 ----
    def _ensure_prices(self, code: str, settings):
        with session_scope() as session:
            rows = DailyPriceRepository(session).range(code, limit=settings.technical_history_days)
        today = datetime.now().strftime("%Y%m%d")
        fresh = bool(rows) and rows[-1].trade_date >= self._last_trading_guess()
        if len(rows) >= 35 and fresh:
            return rows
        logger.info("技术面：%s 行情缺失/过期，采集 akshare 日线", code)
        from invest_agent.collectors.akshare.price_collector import PriceCollector

        try:
            PriceCollector(settings).collect(code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("技术面价格采集失败：%s", exc)
        with session_scope() as session:
            return DailyPriceRepository(session).range(code, limit=settings.technical_history_days)

    @staticmethod
    def _last_trading_guess() -> str:
        # 粗略：最近 5 天内有数据即视为新鲜（避免周末/节假日误判）
        from datetime import timedelta

        return (datetime.now() - timedelta(days=5)).strftime("%Y%m%d")

    # ---- 指标计算 ----
    def _compute(self, prices, settings):
        import pandas as pd
        from stockstats import StockDataFrame

        df = pd.DataFrame([{
            "date": p.trade_date, "open": p.open, "high": p.high,
            "low": p.low, "close": p.close, "volume": p.volume, "amount": p.amount,
        } for p in prices])
        sdf = StockDataFrame.retype(df.copy())

        inds = settings.technical_indicators_list
        ma_windows = settings.technical_ma_windows_list
        wanted: list[str] = []
        if "macd" in inds:
            wanted += ["macd", "macds", "macdh"]
        if "rsi" in inds:
            wanted += ["rsi_6", "rsi_12", "rsi_14"]
        if "ma" in inds:
            wanted += [f"close_{w}_sma" for w in ma_windows]
        if "ema" in inds:
            wanted += ["close_12_ema", "close_26_ema"]
        for col in wanted:
            _ = sdf[col]

        dates = df["date"].tolist()
        closes = [round(float(c), 2) for c in df["close"].tolist()]

        def col(name):
            return [round(float(x), 4) if x == x else None for x in sdf[name].tolist()]

        last = sdf.iloc[-1]

        def val(name):
            v = last[name]
            return round(float(v), 4) if v == v else None

        latest = {
            "trade_date": dates[-1],
            "close": closes[-1],
            "change_pct": round(float(prices[-1].change_pct), 2),
        }
        if "macd" in inds:
            latest.update(macd=val("macd"), macd_signal=val("macds"), macd_hist=val("macdh"))
        if "rsi" in inds:
            latest.update(rsi_6=val("rsi_6"), rsi_12=val("rsi_12"), rsi_14=val("rsi_14"))
        if "ma" in inds:
            for w in ma_windows:
                latest[f"ma{w}"] = val(f"close_{w}_sma")
        if "ema" in inds:
            latest.update(ema_12=val("close_12_ema"), ema_26=val("close_26_ema"))

        series = {
            "dates": dates,
            "close": closes,
            "ma": {w: col(f"close_{w}_sma") for w in ma_windows} if "ma" in inds else {},
            "macd": col("macd") if "macd" in inds else [],
            "macds": col("macds") if "macd" in inds else [],
            "macdh": col("macdh") if "macd" in inds else [],
            "rsi_6": col("rsi_6") if "rsi" in inds else [],
            "rsi_14": col("rsi_14") if "rsi" in inds else [],
        }
        return latest, series

    def _persist_snapshot(self, code: str, trade_date: str, latest: dict) -> None:
        rows = []
        for k, v in latest.items():
            if k in ("trade_date",) or v is None:
                continue
            rows.append({"instrument_code": code, "trade_date": trade_date, "name": k, "value": float(v)})
        try:
            with session_scope() as session:
                TechnicalRepository(session).upsert_many(rows)
        except Exception as exc:  # noqa: BLE001
            logger.debug("技术指标快照落库跳过：%s", exc)

    # ---- 信号 ----
    def _signals(self, m: dict) -> list[str]:
        sig = []
        close = m.get("close")
        ma20 = m.get("ma20")
        ma60 = m.get("ma60")
        if close and ma20:
            sig.append("站上20日均线（偏多）" if close >= ma20 else "跌破20日均线（偏空）")
        if ma20 and ma60:
            sig.append("20日上穿60日（多头排列）" if ma20 >= ma60 else "20日位于60日下方（空头格局）")
        macd, macds = m.get("macd"), m.get("macd_signal")
        if macd is not None and macds is not None:
            sig.append("MACD 在信号线上方（金叉区）" if macd >= macds else "MACD 在信号线下方（死叉区）")
        rsi = m.get("rsi_14")
        if rsi is not None:
            if rsi >= 70:
                sig.append(f"RSI={rsi:.0f} 超买")
            elif rsi <= 30:
                sig.append(f"RSI={rsi:.0f} 超卖")
            else:
                sig.append(f"RSI={rsi:.0f} 中性")
        return sig

    # ---- 图表 ----
    def _charts(self, series: dict) -> list[ChartSpec]:
        tail = _CHART_TAIL
        dates = series["dates"][-tail:]
        charts = []
        price_series = [{"name": "收盘", "data": series["close"][-tail:]}]
        for w, vals in (series.get("ma") or {}).items():
            price_series.append({"name": f"MA{w}", "data": vals[-tail:]})
        charts.append(ChartSpec(kind="line", title="价格与均线", data={"x": dates, "series": price_series}))
        if series.get("macd"):
            charts.append(ChartSpec(kind="line", title="MACD", data={"x": dates, "series": [
                {"name": "MACD", "data": series["macd"][-tail:]},
                {"name": "Signal", "data": series["macds"][-tail:]},
                {"name": "Hist", "data": series["macdh"][-tail:], "type": "bar"},
            ]}))
        if series.get("rsi_6"):
            charts.append(ChartSpec(kind="line", title="RSI", data={"x": dates, "series": [
                {"name": "RSI6", "data": series["rsi_6"][-tail:]},
                {"name": "RSI14", "data": series["rsi_14"][-tail:]},
            ]}))
        return charts

    # ---- LLM 小结 ----
    def _summarize(self, context, target, metrics) -> str:
        sig_text = "；".join(metrics.get("signals", [])) or "无明显信号"
        ma_text = "，".join(
            f"MA{w}={metrics.get(f'ma{w}')}" for w in (5, 10, 20, 60) if metrics.get(f"ma{w}") is not None
        )
        prompt = (
            f"你是技术分析师。请基于「{target.display}」的技术指标，写一段 120-200 字的技术面分析："
            f"最新收盘 {metrics.get('close')}（涨跌 {metrics.get('change_pct')}%），"
            f"MACD={metrics.get('macd')}/信号={metrics.get('macd_signal')}，RSI14={metrics.get('rsi_14')}，{ma_text}。"
            f"当前信号：{sig_text}。请研判趋势（多/空/震荡）、动能与超买超卖状态，指出关键支撑/压力位参考。"
            f"客观、不臆测、不给确定性买卖点。"
        )
        try:
            return context.get_router().chat(messages=[{"role": "user", "content": prompt}]).strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("技术面 LLM 小结失败，退化为信号罗列：%s", exc)
            return f"收盘 {metrics.get('close')}（{metrics.get('change_pct')}%）。技术信号：{sig_text}。"
