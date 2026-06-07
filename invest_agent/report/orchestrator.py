"""报告编排器：按模板蓝图调度五面 Agent，聚合 FaceResult。

阶段0：实现「解析蓝图 → 跑面 → 聚合」核心闭环骨架；
报告正文 LLM 合成（prompt 渲染 + 引用）在阶段4 P1 跑通时补全 compose_report。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from invest_agent.config import PROJECT_ROOT
from invest_agent.faces.base import FaceContext, FaceResult, FaceTarget
from invest_agent.faces.registry import FACE_TITLES, get_face
from invest_agent.llm.router import LLMRouter
from invest_agent.logging_config import get_logger
from invest_agent.report.renderer import render_extended_report
from invest_agent.report.template_registry import BlueprintSpec, get_blueprint
from invest_agent.retrieval.retriever import Retriever

logger = get_logger(__name__)

# 决策类模板：依赖用户持仓/备注私有上下文
_DECISION_TEMPLATES = {"P5", "P6", "P7", "P10", "P11", "P12"}


@dataclass
class OrchestrationResult:
    target: FaceTarget
    template_id: str
    template_name: str
    face_results: list[FaceResult] = field(default_factory=list)
    content: str = ""                       # 报告正文 Markdown（阶段4 合成）
    references: list[dict] = field(default_factory=list)
    usage: list[tuple[str, int, int]] = field(default_factory=list)
    generated_at: str = ""

    def faces_dict(self) -> list[dict]:
        return [r.to_dict() for r in self.face_results]

    def to_payload(self) -> dict:
        """前端/存储用的结构化载荷（含各面图表）。"""
        return {
            "template_id": self.template_id,
            "template_name": self.template_name,
            "generated_at": self.generated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "target": {
                "level": self.target.level,
                "code": self.target.code,
                "name": self.target.display,
                "industry": self.target.industry,
                "market": self.target.market,
            },
            "content": self.content,
            "faces": self.faces_dict(),
            "references": self.references,
        }


class ReportOrchestrator:
    def __init__(
        self,
        router: LLMRouter | None = None,
        retriever: Retriever | None = None,
    ) -> None:
        self._usage: list[tuple[str, int, int]] = []
        self.router = router or LLMRouter(usage_hook=self._on_usage)
        self.retriever = retriever or Retriever(router=self.router)

    def _on_usage(self, model: str, ptok: int, ctok: int) -> None:
        self._usage.append((model, ptok, ctok))

    def _make_context(self, time_window: str) -> FaceContext:
        return FaceContext(
            router=self.router,
            retriever=self.retriever,
            time_window=time_window,
        )

    def resolve_faces(
        self, blueprint: BlueprintSpec, faces_override: list[str] | None = None
    ) -> list[str]:
        """模板声明的面 ∩ 已实现的面（保持声明顺序）。faces_override 优先。"""
        declared = faces_override or blueprint.faces
        resolved = [k for k in declared if get_face(k) is not None]
        missing = [k for k in declared if get_face(k) is None]
        if missing:
            logger.info("模板 %s 声明的面尚未实现，跳过：%s", blueprint.template_id, missing)
        return resolved

    def run_faces(
        self,
        target: FaceTarget,
        face_keys: list[str],
        time_window: str = "",
    ) -> list[FaceResult]:
        context = self._make_context(time_window)
        results: list[FaceResult] = []
        for key in face_keys:
            face = get_face(key)
            if face is None:
                continue
            logger.info("执行面：%s（%s）", key, target.display)
            results.append(face.safe_run(target, context))
        return results

    def orchestrate(
        self,
        template_id: str,
        target: FaceTarget,
        time_window: str = "",
        faces_override: list[str] | None = None,
    ) -> OrchestrationResult:
        blueprint = get_blueprint(template_id)
        if blueprint is None:
            raise ValueError(f"未知模板蓝图：{template_id}")

        face_keys = self.resolve_faces(blueprint, faces_override)
        face_results = self.run_faces(target, face_keys, time_window)

        result = OrchestrationResult(
            target=target,
            template_id=blueprint.template_id,
            template_name=blueprint.name,
            face_results=face_results,
            references=self._aggregate_references(face_results),
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            usage=list(self._usage),
        )
        result.content = self.compose_report(blueprint, result)
        result.usage = list(self._usage)
        return result

    def compose_report(
        self, blueprint: BlueprintSpec, result: OrchestrationResult
    ) -> str:
        """根据蓝图 prompt + 各面结果合成报告正文（LLM 综合 + 渲染）。"""
        prompt_text = self._load_prompt(blueprint, result.target)
        faces_digest = self._faces_digest(result.face_results)
        target = result.target

        system_prompt = (
            "你是面向 A 股市场的资深投研分析师。请基于下方提供的「五面结构化数据」"
            "（基本面/题材面/情绪面/资金面/技术面），按给定分析框架撰写一份专业、客观、"
            "有逻辑递进的研究报告正文。要求：\n"
            "- 仅依据给定数据与片段作答，不编造数字/事实；数据不足处明确说明；\n"
            "- 适配中国市场（A 股披露口径、中国会计准则、交易所规则），不要套用美股/SEC 表述；\n"
            "- 简体中文，专业术语可保留通用英文（ROE/MACD 等）；引用研报片段处用 [n] 角标；\n"
            "- 不要重复罗列原始数据表，重在分析、归纳与判断；不要给出确定性投资建议。"
        )
        user_ctx = self._load_user_context(blueprint, target)
        user_ctx_block = f"# 用户私有上下文\n{user_ctx}\n\n" if user_ctx else ""
        user_prompt = (
            f"# 分析框架（模板：{blueprint.name}）\n{prompt_text}\n\n"
            f"# 待分析标的\n{target.display}（{target.code}），所属行业：{target.industry or '未知'}\n\n"
            f"# 五面结构化数据（Context）\n{faces_digest}\n\n"
            f"{user_ctx_block}"
            f"请据此输出报告正文（Markdown，从二级标题开始组织，不要再写一级大标题）。"
        )
        try:
            body = self.router.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ]
            ).strip()
        except Exception as exc:  # noqa: BLE001  LLM 不可用时退化为各面小结拼接
            logger.warning("compose_report LLM 合成失败，退化为面小结拼接：%s", exc)
            body = self._fallback_body(result.face_results)

        return render_extended_report(
            blueprint_name=blueprint.name,
            target_display=target.display,
            target_code=target.code,
            body=body,
            face_results=result.face_results,
            references=result.references,
        )

    # ---- 辅助 ----
    @staticmethod
    def _load_user_context(blueprint: BlueprintSpec, target: FaceTarget) -> str:
        """决策类模板注入用户持仓/备注私有上下文；非决策类返回空串。"""
        if blueprint.template_id not in _DECISION_TEMPLATES:
            return ""
        from invest_agent.storage.database import session_scope
        from invest_agent.storage.repositories_user import (
            UserHoldingRepository,
            WatchlistRepository,
        )

        with session_scope() as session:
            hrepo = UserHoldingRepository(session)
            if blueprint.scope == "market" or blueprint.template_id == "P7":
                holdings = hrepo.list()
                if not holdings:
                    return "（用户未录入持仓，组合层面分析数据不足，请据此说明。）"
                lines = ["用户当前持仓组合："]
                for h in holdings:
                    lines.append(
                        f"- {h.name or h.code}（{h.code}）：成本 {h.cost_price}，"
                        f"数量 {h.shares}，开仓 {h.open_date or '—'}，备注 {h.note or '—'}"
                    )
                return "\n".join(lines)

            holding = hrepo.get(target.code) if target.code else None
            watch = WatchlistRepository(session).get(target.code) if target.code else None
            wnote = watch.note if watch else ""
            if holding is None and not wnote:
                return "（用户未录入该标的持仓/备注，决策检视基于公开数据进行。）"
            parts: list[str] = []
            if holding:
                parts.append(
                    f"持仓：成本 {holding.cost_price}，数量 {holding.shares}，"
                    f"开仓 {holding.open_date or '—'}，备注 {holding.note or '—'}"
                )
            if wnote:
                parts.append(f"自选备注：{wnote}")
            return "\n".join(parts)

    def _load_prompt(self, blueprint: BlueprintSpec, target: FaceTarget) -> str:
        if not blueprint.prompt_file:
            return ""
        path = PROJECT_ROOT / "prompts" / blueprint.prompt_file
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.warning("模板 prompt 读取失败 %s：%s", path, exc)
            return ""
        return text.replace("[[Ticker]]", target.display).replace("[Ticker]", target.display)

    @staticmethod
    def _faces_digest(face_results: list[FaceResult]) -> str:
        blocks: list[str] = []
        for fr in face_results:
            if fr.status not in ("ok",):
                blocks.append(f"## {fr.title}\n（{fr.status}）{fr.summary}")
                continue
            lines = [f"## {fr.title}", fr.summary or ""]
            metrics_line = ReportOrchestrator._metrics_brief(fr)
            if metrics_line:
                lines.append(f"关键指标：{metrics_line}")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    @staticmethod
    def _metrics_brief(fr: FaceResult) -> str:
        m = fr.metrics or {}
        if fr.face == "fundamental":
            snap = m.get("snapshot", {})
            parts = [f"{v.get('label')}={v.get('display')}" for v in snap.values()]
            return "；".join(parts[:8])
        if fr.face == "sentiment":
            return (f"温度={m.get('temperature')}（正{m.get('pos_count')}/负{m.get('neg_count')}"
                    f"/中{m.get('neu_count')}，样本{m.get('sample_size')}）")
        if fr.face == "event":
            return f"事件机会{m.get('count')}个"
        if fr.face == "capital":
            return "；".join(f"{k}={v}" for k, v in list(m.items())[:6] if not isinstance(v, (list, dict)))
        if fr.face == "technical":
            return "；".join(f"{k}={v}" for k, v in list(m.items())[:6] if not isinstance(v, (list, dict)))
        return ""

    @staticmethod
    def _aggregate_references(face_results: list[FaceResult]) -> list[dict]:
        refs: list[dict] = []
        idx = 1
        for fr in face_results:
            for r in fr.references or []:
                refs.append({
                    "index": idx,
                    "title": r.get("title", ""),
                    "publish_time": r.get("publish_time", ""),
                    "face": fr.face,
                })
                idx += 1
        return refs

    @staticmethod
    def _fallback_body(face_results: list[FaceResult]) -> str:
        parts = []
        for fr in face_results:
            if fr.summary:
                parts.append(f"## {fr.title}\n\n{fr.summary}")
        return "\n\n".join(parts) or "（各面暂无可用数据。）"

    @staticmethod
    def title_for(face_key: str) -> str:
        return FACE_TITLES.get(face_key, face_key)
