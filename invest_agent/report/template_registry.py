"""报告模板蓝图注册表（对应 P1-P15 提示词）。

每个蓝图声明：作用域（company/industry/market）、所需的面集合、对应 prompt 文件。
编排器据此调度面 Agent 并选用 prompt 生成报告。模板随阶段逐步解锁（enabled）。

解锁策略：
- 分析型研究模板：输入完全来自五面数据（P1/P2/P3/P4/P8/P9/P13/P14/P15）。
- 决策类模板（P5/P6/P7/P10/P11/P12）：依赖用户私有上下文（持仓/备注），已随「我的持仓」
  通道开启；编排器在合成时注入持仓上下文，无持仓时退化为基于公开数据的检视。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from invest_agent.faces.registry import (
    FACE_CAPITAL,
    FACE_EVENT,
    FACE_FUNDAMENTAL,
    FACE_SENTIMENT,
    FACE_TECHNICAL,
)

_PB = "report_brief/"


@dataclass
class BlueprintSpec:
    template_id: str
    name: str
    scope: str                  # company / industry / market
    description: str
    faces: list[str] = field(default_factory=list)
    prompt_file: str = ""       # 相对 prompts/ 的路径
    enabled: bool = False


# 注意：部分 prompt 文件名带前导空格，需与磁盘文件严格一致。
_SPECS: list[BlueprintSpec] = [
    BlueprintSpec(
        "P1", "个股初始调研", "company",
        "建立目标公司的深度基本面档案（治理/壁垒/财务/周期/博弈五维），融合五面数据。",
        [FACE_FUNDAMENTAL, FACE_EVENT, FACE_SENTIMENT, FACE_CAPITAL, FACE_TECHNICAL],
        _PB + "P1-个股初始调研.md", True,
    ),
    BlueprintSpec(
        "P2", "确定 PVE 还是 PVP", "company",
        "判断当前标的属于价值投资(PVE)还是博弈(PVP)阶段：从基本面成长性与资金/技术博弈强度切入。",
        [FACE_FUNDAMENTAL, FACE_CAPITAL, FACE_TECHNICAL, FACE_SENTIMENT],
        _PB + "P2-确定PVE还是PVP.md", True,
    ),
    BlueprintSpec(
        "P3", "事件解读与动态博弈", "company",
        "围绕个股近期事件，解读催化剂、资金反应与情绪博弈，研判事件驱动机会与风险。",
        [FACE_EVENT, FACE_SENTIMENT, FACE_CAPITAL],
        _PB + " P3-事件解读与动态博弈.md", True,
    ),
    BlueprintSpec(
        "P4", "个股关注信息清单", "company",
        "为目标个股汇总五面关键信息清单，供持续跟踪与盘前盘后速览。",
        [FACE_FUNDAMENTAL, FACE_EVENT, FACE_SENTIMENT, FACE_CAPITAL, FACE_TECHNICAL],
        _PB + "P4-个股关注信息清单.md", True,
    ),
    BlueprintSpec(
        "P5", "防剁手冷静剂 (FOMO Killer)", "company",
        "入场前盈亏比与情绪检视，抑制追高冲动。结合用户持仓/备注上下文。",
        [FACE_TECHNICAL, FACE_CAPITAL, FACE_SENTIMENT],
        _PB + "P5-防剁手冷静剂 (FOMO Killer).md", True,
    ),
    BlueprintSpec(
        "P6", "利润守门员 (Profit Keeper)", "company",
        "持仓止盈/止损与离场纪律检视。结合用户持仓成本上下文。",
        [FACE_TECHNICAL, FACE_CAPITAL],
        _PB + " P6-利润守门员 (Profit Keeper).md", True,
    ),
    BlueprintSpec(
        "P7", "投资组合检查与仓位再平衡", "market",
        "组合层面的暴露检视与仓位再平衡建议。结合用户持仓组合上下文。",
        [],
        _PB + "P7-投资组合检查与仓位再平衡.md", True,
    ),
    BlueprintSpec(
        "P8", "宏观敏感度压力测试 (Macro Filter)", "company",
        "评估标的对宏观变量（利率/汇率/政策/周期）的敏感度，做情景压力测试。",
        [FACE_FUNDAMENTAL, FACE_SENTIMENT, FACE_EVENT],
        _PB + "P8-宏观敏感度压力测试 (Macro Filter).md", True,
    ),
    BlueprintSpec(
        "P9", "估值泡沫度量", "company",
        "结合基本面盈利质量与技术面位置，度量估值水平与潜在泡沫风险。",
        [FACE_FUNDAMENTAL, FACE_TECHNICAL],
        _PB + "P9-估值泡沫度量.md", True,
    ),
    BlueprintSpec(
        "P10", "期权策略参考", "company",
        "期权策略构建参考（结合技术/资金位置与用户持仓上下文）。",
        [FACE_TECHNICAL, FACE_CAPITAL],
        _PB + "P10-期权策略参考.md", True,
    ),
    BlueprintSpec(
        "P11", "投资交易复盘", "company",
        "对历史交易进行复盘归因，结合用户持仓/备注上下文。",
        [FACE_TECHNICAL, FACE_CAPITAL],
        _PB + "P11-投资交易复盘.md", True,
    ),
    BlueprintSpec(
        "P12", "投资纪律裁判长 (The Referee)", "company",
        "以投资纪律检视决策合规性（元提示词，结合用户持仓/备注上下文）。",
        [],
        _PB + " P12-投资纪律裁判长 (The Referee).md", True,
    ),
    BlueprintSpec(
        "P13", "市场扫描与信号提炼 (Market Scanner)", "market",
        "全市场扫描，提炼当下主线题材与情绪水位，输出候选池与信号。",
        [FACE_EVENT, FACE_SENTIMENT],
        _PB + "P13-市场扫描与信号提炼 (Market Scanner).md", True,
    ),
    BlueprintSpec(
        "P14", "行业板块研究", "industry",
        "基于行业成分股聚合的基本面 + 板块题材机会 + 行业情绪温度，输出板块格局与主线研判。",
        [FACE_FUNDAMENTAL, FACE_EVENT, FACE_SENTIMENT],
        _PB + "P14-热门板块个股逻辑挖掘 (Sector Hunter).md", True,
    ),
    BlueprintSpec(
        "P15", "事件触发公司深度洞察", "company",
        "由事件触发，对单一公司做事件—基本面—情绪—资金的深度穿透洞察。",
        [FACE_EVENT, FACE_FUNDAMENTAL, FACE_SENTIMENT, FACE_CAPITAL],
        _PB + " P15-事件触发公司深度洞察.md", True,
    ),
]

_BLUEPRINTS: dict[str, BlueprintSpec] = {s.template_id: s for s in _SPECS}

# 兼容旧引用
P1 = _BLUEPRINTS["P1"]
P14 = _BLUEPRINTS["P14"]


def get_blueprint(template_id: str) -> BlueprintSpec | None:
    return _BLUEPRINTS.get(template_id)


def register_blueprint(spec: BlueprintSpec) -> None:
    _BLUEPRINTS[spec.template_id] = spec


def list_blueprints(include_disabled: bool = False) -> list[BlueprintSpec]:
    items = list(_BLUEPRINTS.values())
    if not include_disabled:
        items = [b for b in items if b.enabled]
    return items
