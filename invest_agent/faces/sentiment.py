"""情绪面 Face：见微全网舆情 + 情绪温度分（公司/行业/宏观）+ LLM 叙述。

闭环：保障舆情与温度分数据（必要时即时采集/计算）→ 取目标层级温度与相关舆情 →
构图（温度计/分布/趋势）→ 生成情绪小结。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from invest_agent.faces.base import ChartSpec, FaceContext, FaceModule, FaceResult, FaceTarget
from invest_agent.faces.sentiment_score import SentimentScorer
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    SentimentNewsRepository,
    SentimentScoreRepository,
)

logger = get_logger(__name__)


class SentimentFace(FaceModule):
    key = "sentiment"
    title = "情绪面"

    def run(self, target: FaceTarget, context: FaceContext) -> FaceResult:
        self._ensure_data(context)

        scope_level, scope_key, fallback = self._resolve_scope(target)

        with session_scope() as session:
            score_repo = SentimentScoreRepository(session)
            news_repo = SentimentNewsRepository(session)
            score = score_repo.latest(scope_level, scope_key)
            note = ""
            if (score is None or score.sample_size == 0) and fallback:
                fb_level, fb_key = fallback
                score = score_repo.latest(fb_level, fb_key)
                if score is not None:
                    note = f"（该标的近期个股舆情样本不足，下列温度为其{self._level_cn(fb_level)}「{fb_key}」整体情绪）"
                    scope_level, scope_key = fb_level, fb_key
            curve = score_repo.curve(scope_level, scope_key, limit=30)
            news = self._fetch_news(news_repo, target, scope_level, scope_key)

        if score is None:
            return FaceResult.empty(self.key, self.title, "暂无情绪温度数据")

        metrics = {
            "scope_level": scope_level,
            "scope_key": scope_key,
            "temperature": score.temperature,
            "pos_count": score.pos_count,
            "neg_count": score.neg_count,
            "neu_count": score.neu_count,
            "sample_size": score.sample_size,
            "note": note,
        }
        charts = self._charts(score, curve)
        news_brief = [
            {
                "title": n.title,
                "label": n.sentiment_label,
                "value": n.sentiment_value,
                "source": n.source,
                "time": n.publish_time,
                "url": n.url,
            }
            for n in news[:12]
        ]
        metrics["news"] = news_brief
        summary = self._summarize(context, target, metrics, news_brief, note)
        return FaceResult(
            face=self.key, title=self.title, status="ok",
            summary=summary, metrics=metrics, charts=charts,
        )

    # ---- 数据保障 ----
    def _ensure_data(self, context: FaceContext) -> None:
        since = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d 00:00")
        with session_scope() as session:
            recent = SentimentNewsRepository(session).recent_count(since)
            today_score = SentimentScoreRepository(session).latest("macro", "MACRO")
        if recent < 30:
            logger.info("情绪：近两日舆情样本不足(%d)，即时采集", recent)
            from invest_agent.collectors.jianwei.sentiment_collector import SentimentCollector

            sc = SentimentCollector(context.settings)
            try:
                sc.collect(market="A股")
            except Exception as exc:  # noqa: BLE001
                logger.warning("情绪即时采集失败：%s", exc)
            finally:
                sc.close()
            SentimentScorer(context.settings).compute_and_store()
        elif today_score is None or today_score.score_date != datetime.now().strftime("%Y%m%d"):
            SentimentScorer(context.settings).compute_and_store()

    # ---- scope 解析 ----
    def _resolve_scope(self, target: FaceTarget):
        if target.level == "industry":
            return "industry", (target.industry or target.name), None
        if target.level == "company" and target.code:
            fallback = ("industry", target.industry) if target.industry else ("macro", "MACRO")
            return "company", target.code, fallback
        return "macro", "MACRO", None

    def _fetch_news(self, news_repo, target, scope_level, scope_key):
        if target.level == "company" and target.code:
            rows = news_repo.for_company(target.code, limit=20)
            if rows:
                return rows
        if scope_level == "industry":
            return news_repo.query(industry=scope_key, limit=20)
        return news_repo.query(limit=20)

    # ---- 图表 ----
    def _charts(self, score, curve) -> list[ChartSpec]:
        charts = [
            ChartSpec(kind="gauge", title="情绪温度", data={"value": round(score.temperature, 1), "min": 0, "max": 100}),
            ChartSpec(kind="pie", title="情绪分布", data={"series": [
                {"name": "正面", "value": score.pos_count},
                {"name": "负面", "value": score.neg_count},
                {"name": "中性", "value": score.neu_count},
            ]}),
        ]
        if len(curve) >= 2:
            charts.append(ChartSpec(
                kind="line", title="情绪温度曲线",
                data={"x": [c.score_date for c in curve],
                      "series": [{"name": "温度", "data": [round(c.temperature, 1) for c in curve]}]},
            ))
        return charts

    # ---- LLM 叙述 ----
    def _summarize(self, context, target, metrics, news_brief, note) -> str:
        temp = metrics["temperature"]
        mood = "偏乐观" if temp >= 60 else ("偏悲观" if temp <= 40 else "中性")
        news_text = "\n".join(
            f"- [{n['label']}] {n['title']}（{n['source']} {n['time']}）" for n in news_brief[:10]
        ) or "（近期无相关舆情）"
        prompt = (
            f"你是市场情绪分析师。请基于以下「{target.display}」的舆情温度与近期舆情，"
            f"写一段 150-250 字的情绪面分析：当前情绪温度 {temp:.1f}/100（{mood}，"
            f"正面{metrics['pos_count']}/负面{metrics['neg_count']}/中性{metrics['neu_count']}，样本{metrics['sample_size']}）。"
            f"请概括情绪主线、主要利好/利空事件、以及情绪的潜在拐点信号。客观、不臆测。{note}\n\n"
            f"【近期舆情】\n{news_text}\n"
        )
        try:
            return context.get_router().chat(messages=[{"role": "user", "content": prompt}]).strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("情绪 LLM 小结失败，退化为概述：%s", exc)
            return f"情绪温度 {temp:.1f}/100（{mood}）。{note}"

    @staticmethod
    def _level_cn(level: str) -> str:
        return {"company": "公司", "industry": "行业", "macro": "市场"}.get(level, level)
