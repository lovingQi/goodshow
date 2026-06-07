"""模板蓝图注册表测试：P1–P15 齐全、enabled 标志、prompt 文件落盘存在。"""
from __future__ import annotations

from invest_agent.config import PROJECT_ROOT
from invest_agent.report.template_registry import (
    _BLUEPRINTS,
    get_blueprint,
    list_blueprints,
)

_ENABLED = {"P1", "P2", "P3", "P4", "P8", "P9", "P13", "P14", "P15"}
_DISABLED = {"P5", "P6", "P7", "P10", "P11", "P12"}


def test_all_p1_p15_present():
    for i in range(1, 16):
        assert get_blueprint(f"P{i}") is not None, f"缺少模板 P{i}"


def test_enabled_disabled_flags():
    enabled_ids = {b.template_id for b in list_blueprints(include_disabled=False)}
    assert _ENABLED <= enabled_ids
    for tid in _DISABLED:
        assert get_blueprint(tid).enabled is False


def test_prompt_files_exist_on_disk():
    for b in _BLUEPRINTS.values():
        if b.prompt_file:
            path = PROJECT_ROOT / "prompts" / b.prompt_file
            assert path.exists(), f"{b.template_id} 缺少 prompt 文件：{b.prompt_file}"


def test_scopes_valid():
    for b in _BLUEPRINTS.values():
        assert b.scope in ("company", "industry", "market")
