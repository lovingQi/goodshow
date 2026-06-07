"""报告模板定义（首期：行业简报单模板）。

每个模板由若干章节组成；每章节定义：标题、用于 RAG 召回的检索查询、生成指引。
后续可扩展周报/月报/深度研报。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SectionSpec:
    key: str
    title: str
    query_hint: str       # 召回该章节素材时的检索关键词（会拼接行业）
    instruction: str      # 该章节的写作指引


@dataclass
class TemplateSpec:
    template_type: str
    name: str
    sections: list[SectionSpec]


BRIEF_TEMPLATE = TemplateSpec(
    template_type="brief",
    name="行业简报",
    sections=[
        SectionSpec(
            key="overview",
            title="行业概览",
            query_hint="行业整体现状 规模 趋势 概况",
            instruction="用 3-5 句话概述该行业当前整体态势与近期关键变化。",
        ),
        SectionSpec(
            key="policy",
            title="政策与动态",
            query_hint="政策 监管 规划 补贴 重大事件 公告",
            instruction="梳理近期与该行业相关的政策、监管或重大事件及其影响。",
        ),
        SectionSpec(
            key="chain",
            title="产业链与公司",
            query_hint="产业链 上游 下游 龙头公司 供需 价格",
            instruction="分析产业链关键环节、供需与代表性公司的动向。",
        ),
        SectionSpec(
            key="risk",
            title="风险提示",
            query_hint="风险 不确定性 下行 挑战 竞争",
            instruction="列出 2-4 条主要风险点，简明扼要。",
        ),
        SectionSpec(
            key="conclusion",
            title="结论与展望",
            query_hint="展望 预期 投资 机会 趋势判断",
            instruction="给出对该行业的总体判断与短期展望（不构成投资建议）。",
        ),
    ],
)


_TEMPLATES = {BRIEF_TEMPLATE.template_type: BRIEF_TEMPLATE}


def get_template(template_type: str) -> TemplateSpec:
    if template_type not in _TEMPLATES:
        raise ValueError(
            f"未知模板类型：{template_type}（可用：{', '.join(_TEMPLATES)}）"
        )
    return _TEMPLATES[template_type]
