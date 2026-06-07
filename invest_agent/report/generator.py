"""报告生成编排：意图 → 分章节召回 → 生成 → 引用 → 渲染。"""
from __future__ import annotations

from dataclasses import dataclass, field

from jinja2 import Environment, FileSystemLoader, select_autoescape

from invest_agent.config import PROJECT_ROOT, get_settings
from invest_agent.llm.router import LLMRouter
from invest_agent.logging_config import get_logger
from invest_agent.report.citation import Citation, CitationRegistry
from invest_agent.report.renderer import render_markdown
from invest_agent.report.templates import TemplateSpec, get_template
from invest_agent.retrieval.retriever import Retriever

logger = get_logger(__name__)

# 模板类型 -> prompt 子目录
_PROMPT_DIRS = {"brief": "report_brief"}


@dataclass
class GeneratedReport:
    content: str
    citations: list[Citation]
    usage: list[tuple[str, int, int]] = field(default_factory=list)


class ReportGenerator:
    def __init__(
        self,
        retriever: Retriever | None = None,
        router: LLMRouter | None = None,
    ) -> None:
        self.settings = get_settings()
        self._usage: list[tuple[str, int, int]] = []
        # 共享一个带计量回调的 router
        self.router = router or LLMRouter(usage_hook=self._on_usage)
        self.retriever = retriever or Retriever(router=self.router)
        self.jinja = Environment(
            loader=FileSystemLoader(str(PROJECT_ROOT / "prompts")),
            autoescape=select_autoescape(enabled_extensions=()),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def _on_usage(self, model: str, ptok: int, ctok: int) -> None:
        self._usage.append((model, ptok, ctok))

    def generate(
        self,
        industry: str,
        time_window: str = "",
        template_type: str = "brief",
    ) -> GeneratedReport:
        template: TemplateSpec = get_template(template_type)
        prompt_dir = _PROMPT_DIRS[template_type]
        system_tmpl = self.jinja.get_template(f"{prompt_dir}/system.md")
        section_tmpl = self.jinja.get_template(f"{prompt_dir}/section.md")

        system_prompt = system_tmpl.render(industry=industry)
        registry = CitationRegistry()
        rendered_sections: list[tuple[str, str]] = []

        for spec in template.sections:
            query = f"{industry} {spec.query_hint}".strip()
            chunks = self.retriever.retrieve(query, industry=industry or None)
            references = registry.references_for(chunks)

            user_prompt = section_tmpl.render(
                section_title=spec.title,
                instruction=spec.instruction,
                time_window=time_window or "近期",
                references=references,
            )
            if references:
                body = self.router.chat(
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ]
                )
            else:
                body = "（现有知识库中暂无与本章节相关的资料。）"
            rendered_sections.append((spec.title, body))
            logger.info("章节完成：%s（引用 %d 条）", spec.title, len(references))

        content = render_markdown(
            template_name=template.name,
            industry=industry,
            time_window=time_window,
            sections=rendered_sections,
            citations=registry.all(),
        )
        return GeneratedReport(
            content=content,
            citations=registry.all(),
            usage=list(self._usage),
        )
