"""见微数据响应的轻量结构与常量映射。"""
from __future__ import annotations

# finInfo 中四张报表数组 -> 本系统 statement_type
STATEMENT_ARRAYS = {
    "bsAccounts": "bs",   # 资产负债表
    "isAccounts": "is",   # 利润表
    "csAccounts": "cs",   # 现金流量表
    "devAccounts": "dev", # 衍生/财务指标
}

# 基本面关键指标：metric_key -> (statement_type, account_code, 中文标签, 类型)
# 类型：amount=金额（随单位）/ ratio=百分比 / value=数值（如 ROE 加权、EPS）
KEY_METRICS: dict[str, tuple[str, str, str, str]] = {
    "total_revenue": ("is", "TotOperRev", "营业总收入", "amount"),
    "revenue": ("is", "OperRev", "营业收入", "amount"),
    "net_profit_parent": ("is", "NetProfitExclMinIntInc", "归母净利润", "amount"),
    "net_profit": ("is", "NetProfitInclMinIntInc", "净利润", "amount"),
    "net_profit_deducted": ("is", "NetProfitAfterDedNrLp", "扣非净利润", "amount"),
    "ocf": ("cs", "NetCashFlowsOperAct", "经营活动现金流净额", "amount"),
    "icf": ("cs", "NetCashFlowsInvAct", "投资活动现金流净额", "amount"),
    "roe_weighted": ("dev", "RoeWeighted", "ROE-加权", "value"),
    "gross_margin": ("dev", "GrossProfitMargin", "销售毛利率", "ratio"),
    "net_margin": ("dev", "NetProfitMargin", "销售净利率", "ratio"),
    "debt_to_assets": ("dev", "Debt2Assets", "资产负债率", "ratio"),
    "eps_basic": ("dev", "EpsBasic", "每股收益-基本", "value"),
}

# corpInfo -> Instrument 字段映射
CORP_FIELD_MAP = {
    "name": "name",
    "short_name": "sName",
    "industry": "swInd1",   # 申万一级（聚合主用）
    "sector": "swInd2",     # 申万二级
    "board": "listBoard",
    "list_date": "listDate",
}

# 写入 instrument.extra(JSON) 的画像字段
CORP_PROFILE_FIELDS = [
    "engName", "briefing", "mainBusiness", "businessScope", "compProperty",
    "chairman", "president", "regCapital", "employees", "foundDate",
    "prov", "city", "exchange", "swInd1", "swInd2", "swInd3", "indexMem",
]
