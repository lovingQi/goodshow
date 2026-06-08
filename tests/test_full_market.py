"""全A批处理采集测试（离线，monkeypatch 各 collector）。"""
from __future__ import annotations

from datetime import date

from invest_agent.collectors.batch import full_market
from invest_agent.collectors.batch.full_market import FullMarketCollector, _expected_report_date
from invest_agent.storage.database import session_scope
from invest_agent.storage.models_market import FinancialStatement
from invest_agent.storage.repositories_market import InstrumentRepository


def _seed_instruments(codes_a: list[str], codes_other: list[tuple[str, str]] | None = None) -> None:
    with session_scope() as s:
        repo = InstrumentRepository(s)
        for c in codes_a:
            repo.upsert(c, market="A", name=c)
        for c, mk in (codes_other or []):
            repo.upsert(c, market=mk, name=c)


def _install_stubs(monkeypatch, rec: dict) -> None:
    import invest_agent.collectors.akshare.price_collector as price_mod
    import invest_agent.collectors.eastmoney.capital_collector as cap_mod
    import invest_agent.collectors.jianwei.financial_collector as fin_mod

    monkeypatch.setattr("time.sleep", lambda *a, **k: None)
    rec.setdefault("fin", [])
    rec.setdefault("price", [])
    rec.setdefault("cap", [])
    rec.setdefault("north", 0)
    rec.setdefault("price_fail", set())

    class StubFin:
        def __init__(self, settings=None):
            pass

        def collect(self, code):
            rec["fin"].append(code)

        def close(self):
            pass

    class StubPrice:
        def __init__(self, settings=None):
            pass

        def collect(self, code, days=None):
            if code in rec["price_fail"]:
                raise RuntimeError("boom")
            rec["price"].append(code)

    class StubCap:
        def __init__(self, settings=None):
            pass

        def collect(self, code, include_north=False):
            rec["cap"].append(code)

        def collect_market_north(self):
            rec["north"] += 1
            return 1

        def close(self):
            pass

    monkeypatch.setattr(fin_mod, "FinancialCollector", StubFin)
    monkeypatch.setattr(price_mod, "PriceCollector", StubPrice)
    monkeypatch.setattr(cap_mod, "CapitalCollector", StubCap)
    # 离线：日线源回退 akshare 桩（关闭通达信源，避免读本地 .day / 采集指数）
    from invest_agent.config import get_settings
    monkeypatch.setattr(get_settings(), "tdx_enabled", False)
    # 离线：禁用真实票池刷新（避免触发 akshare），run 只用 seeded 票池
    monkeypatch.setattr(FullMarketCollector, "_refresh_universe", lambda self: 0)


def test_expected_report_date():
    assert _expected_report_date(date(2026, 1, 15)) == "20251231"
    assert _expected_report_date(date(2026, 4, 29)) == "20251231"
    assert _expected_report_date(date(2026, 4, 30)) == "20260331"
    assert _expected_report_date(date(2026, 9, 1)) == "20260630"
    assert _expected_report_date(date(2026, 11, 1)) == "20260930"


def test_list_all_codes(temp_db):
    _seed_instruments(["600519", "000001"], codes_other=[("00700", "HK")])
    with session_scope() as s:
        codes = InstrumentRepository(s).list_all_codes("A")
    assert set(codes) == {"600519", "000001"}


def test_run_incremental_skip_financial(temp_db, monkeypatch):
    rec: dict = {}
    _install_stubs(monkeypatch, rec)
    _seed_instruments(["600519", "000001"])

    expected = _expected_report_date()
    with session_scope() as s:  # 600519 已有最新报告期 → 应跳过
        s.add(FinancialStatement(
            instrument_code="600519", statement_type="is", account_code="a", report_date=expected,
        ))

    result = FullMarketCollector().run(kinds=("financial",))
    assert "600519" not in rec["fin"]
    assert "000001" in rec["fin"]
    assert result["skipped"] == 1
    assert result["ok"] == 1
    assert result["failed"] == 0


def test_run_captures_failures_and_retry(temp_db, monkeypatch):
    rec: dict = {}
    _install_stubs(monkeypatch, rec)
    rec["price_fail"] = {"000001"}
    _seed_instruments(["600519", "000001"])

    result = FullMarketCollector().run(kinds=("prices",))
    assert result["failed"] == 1
    assert any(f["code"] == "000001" and f["kind"] == "prices" for f in result["failures"])
    assert "600519" in rec["price"]

    # 放开失败 → 重采应只针对失败的 (000001, prices)
    rec["price_fail"] = set()
    rec["price"] = []
    retry = FullMarketCollector().run_failed(result["failures"])
    assert rec["price"] == ["000001"]
    assert retry["ok"] == 1
    assert retry["failed"] == 0


def test_resolve_universe_triggers_refresh(temp_db, monkeypatch):
    def fake_refresh(self):
        with session_scope() as s:
            repo = InstrumentRepository(s)
            for c in ["600519", "000001", "300750"]:
                repo.upsert(c, market="A", name=c)
        return 3

    monkeypatch.setattr(FullMarketCollector, "_refresh_universe", fake_refresh)
    # 空表 < 阈值 → 自动触发刷新
    codes = FullMarketCollector()._resolve_universe()
    assert set(codes) == {"600519", "000001", "300750"}


def test_tdx_skip_if_current(temp_db, monkeypatch):
    """通达信源：DB 最新交易日 == .day 最新交易日 → 跳过；落后则采集。"""
    from invest_agent.collectors import price_source
    from invest_agent.collectors.tdx import reader as tdx_reader
    from invest_agent.config import get_settings
    from invest_agent.storage.repositories_market import DailyPriceRepository

    s = get_settings()
    monkeypatch.setattr(s, "tdx_enabled", True)
    monkeypatch.setattr(s, "tdx_skip_if_current", True)
    monkeypatch.setattr(s, "tdx_index_list", "")  # 本测试不涉指数
    monkeypatch.setattr(FullMarketCollector, "_refresh_universe", lambda self: 0)
    monkeypatch.setattr("time.sleep", lambda *a, **k: None)

    _seed_instruments(["600000", "000001"])
    with session_scope() as sess:
        DailyPriceRepository(sess).upsert_many([
            {"instrument_code": "600000", "trade_date": "20260605", "close": 9.0},
            {"instrument_code": "000001", "trade_date": "20260601", "close": 10.0},
        ])

    monkeypatch.setattr(tdx_reader, "day_path", lambda tdx, code: f"/fake/{code}.day")
    monkeypatch.setattr(tdx_reader, "latest_day_date", lambda path: "20260605")
    monkeypatch.setattr("os.path.isfile", lambda p: True)

    collected: list[str] = []

    class StubPrice:
        def collect(self, code, days=None):
            collected.append(code)

    monkeypatch.setattr(price_source, "get_price_collector", lambda settings=None: StubPrice())

    result = FullMarketCollector().run(kinds=("prices",))
    assert collected == ["000001"]       # 600000 已最新被跳过
    assert result["skipped"] == 1
    assert result["ok"] == 1
    assert result["failed"] == 0


def test_north_collected_once(temp_db, monkeypatch):
    rec: dict = {}
    _install_stubs(monkeypatch, rec)
    _seed_instruments(["600519", "000001"])

    result = FullMarketCollector().run(kinds=("capital",))
    assert rec["north"] == 1
    assert sorted(rec["cap"]) == ["000001", "600519"]
    assert result["ok"] == 2
