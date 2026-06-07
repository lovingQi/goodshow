"""基本面采集器：见微 corp/dtl + fin/dtls → 落库 Instrument + FinancialStatement。"""
from __future__ import annotations

import json
from dataclasses import dataclass

from invest_agent.collectors.jianwei.client import JianweiDataClient
from invest_agent.collectors.jianwei.models import (
    CORP_FIELD_MAP,
    CORP_PROFILE_FIELDS,
    STATEMENT_ARRAYS,
)
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    FinancialRepository,
    InstrumentRepository,
)

logger = get_logger(__name__)


@dataclass
class FinancialCollectStats:
    code: str = ""
    instrument_upserted: bool = False
    statement_rows: int = 0


def _norm_date(raw: str) -> str:
    """'2001-08-27T00:00:00' / '20260331' -> 'yyyymmdd'。"""
    if not raw:
        return ""
    raw = str(raw)
    if "T" in raw:
        raw = raw.split("T", 1)[0]
    return raw.replace("-", "")[:8]


class FinancialCollector:
    def __init__(
        self,
        settings: Settings | None = None,
        client: JianweiDataClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._owns_client = client is None

    def _get_client(self) -> JianweiDataClient:
        if self._client is None:
            self._client = JianweiDataClient(self.settings)
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()

    def collect(self, code: str) -> FinancialCollectStats:
        client = self._get_client()
        stats = FinancialCollectStats(code=code)

        corp = client.get_corp_detail(code)
        instrument_fields = self._build_instrument_fields(corp)
        fin = client.get_financials(code, year=self.settings.jianwei_fin_years)
        currency = str(fin.get("currency") or "")
        rows = self._build_financial_rows(code, fin, currency)

        with session_scope() as session:
            InstrumentRepository(session).upsert(code, **instrument_fields)
            stats.instrument_upserted = True
            stats.statement_rows = FinancialRepository(session).upsert_many(rows)

        logger.info(
            "基本面采集完成：%s 财务行数=%d 行业=%s",
            code, stats.statement_rows, instrument_fields.get("industry", ""),
        )
        return stats

    @staticmethod
    def _build_instrument_fields(corp: dict) -> dict:
        fields: dict = {"market": "A"}
        for dst, src in CORP_FIELD_MAP.items():
            val = corp.get(src)
            if val:
                fields[dst] = _norm_date(val) if dst == "list_date" else str(val)
        profile = {k: corp.get(k) for k in CORP_PROFILE_FIELDS if corp.get(k) not in (None, "")}
        fields["extra"] = json.dumps(profile, ensure_ascii=False)
        return fields

    @staticmethod
    def _build_financial_rows(code: str, fin: dict, currency: str) -> list[dict]:
        rows: list[dict] = []
        for array_key, st_type in STATEMENT_ARRAYS.items():
            for acc in fin.get(array_key) or []:
                acc_code = str(acc.get("code") or "")
                acc_name = str(acc.get("name") or "")
                unit = str(acc.get("unit") or "")
                for it in acc.get("items") or []:
                    report_date = _norm_date(it.get("date"))
                    if not report_date:
                        continue
                    rows.append(
                        {
                            "instrument_code": code,
                            "statement_type": st_type,
                            "account_code": acc_code,
                            "account_name": acc_name,
                            "report_date": report_date,
                            "rpt_type": str(it.get("rptType") or ""),
                            "value": _to_float(it.get("value")),
                            "yoy": _to_float(it.get("yoy")),
                            "qoq": _to_float(it.get("qoq")),
                            "unit": unit,
                            "currency": currency,
                        }
                    )
        return rows


def _to_float(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0
