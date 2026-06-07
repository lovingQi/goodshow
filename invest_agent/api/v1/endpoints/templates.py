"""报告模板蓝图（P1…P15）列表端点。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from invest_agent.api.deps import verify_api_key
from invest_agent.report.template_registry import list_blueprints
from invest_agent.schemas.template import TemplateOut

router = APIRouter()


@router.get("/templates", response_model=list[TemplateOut], dependencies=[Depends(verify_api_key)])
def list_templates(include_disabled: bool = False) -> list[TemplateOut]:
    """已启用（或全部）报告模板蓝图。"""
    return [
        TemplateOut(
            template_id=b.template_id,
            name=b.name,
            scope=b.scope,
            description=b.description,
            faces=b.faces,
            prompt_file=b.prompt_file,
            enabled=b.enabled,
        )
        for b in list_blueprints(include_disabled=include_disabled)
    ]
