"""通达信离线日线源测试（离线，不依赖真实文件 / pytdx）。"""
from __future__ import annotations

import struct

import pandas as pd

from invest_agent.collectors.tdx import price_collector, reader
from invest_agent.collectors.tdx.fq import make_fq
from invest_agent.config import Settings
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import DailyPriceRepository

# gbbq 列定义（与 reader.load_gbbq 一致）
_GBBQ_COLS = ["code", "权息日", "类别",
              "分红-前流通盘", "配股价-前总股本", "送转股-后流通盘", "配股-后总股本"]


def _empty_gbbq() -> pd.DataFrame:
    return pd.DataFrame(columns=_GBBQ_COLS)


def _raw_df(code: str, closes: list[float]) -> pd.DataFrame:
    rows = []
    for i, c in enumerate(closes, start=2):
        d = f"2024-01-{i:02d}"
        rows.append([d, code, c, c + 0.5, c - 0.5, c, 1000 + i, 10000.0])
    return pd.DataFrame(rows, columns=["date", "code", "open", "high", "low", "close", "vol", "amount"])


def test_read_day_file_parsing(tmp_path):
    # 一条 32 字节记录：date, open*100, high*100, low*100, close*100, amount(float), vol, reserved
    rec = struct.pack("IIIIIfII", 20240102, 1050, 1100, 1000, 1080, 123456.0, 2000, 0)
    fp = tmp_path / "sh600000.day"
    fp.write_bytes(rec)

    df = reader.read_day_file(str(fp), "600000")
    assert len(df) == 1
    row = df.iloc[0]
    assert row["date"] == "2024-01-02"
    assert row["code"] == "600000"
    assert row["open"] == 10.5
    assert row["high"] == 11.0
    assert row["low"] == 10.0
    assert row["close"] == 10.8
    assert row["vol"] == 2000
    assert row["amount"] == 123456.0


def test_split_market():
    assert reader.split_market("600519") == ("sh", "600519")
    assert reader.split_market("000001") == ("sz", "000001")
    assert reader.split_market("300750") == ("sz", "300750")
    assert reader.split_market("835174") == ("bj", "835174")
    assert reader.split_market("920819") == ("bj", "920819")
    assert reader.split_market("sh000300") == ("sh", "000300")
    assert reader.split_market("SZ399001") == ("sz", "399001")


def test_make_fq_no_dividend_adj_is_one():
    # 无除权除息 → 复权因子恒为 1，收盘价保持不变
    code = "600000"
    df_raw = _raw_df(code, [10.0, 11.0, 12.0])
    out = make_fq(code, df_raw, _empty_gbbq(), df_cw={})
    assert not isinstance(out, str)
    assert "adj" in out.columns
    assert all(abs(a - 1.0) < 1e-9 for a in out["adj"].tolist())
    assert out.sort_values("date")["close"].tolist() == [10.0, 11.0, 12.0]


def test_get_price_collector_selection():
    from invest_agent.collectors.akshare.price_collector import PriceCollector
    from invest_agent.collectors.price_source import get_price_collector
    from invest_agent.collectors.tdx.price_collector import TdxPriceCollector

    assert isinstance(get_price_collector(Settings(tdx_enabled=True)), TdxPriceCollector)
    assert isinstance(get_price_collector(Settings(tdx_enabled=False)), PriceCollector)


def test_tdx_collect_persists(temp_db, monkeypatch):
    code = "600000"
    settings = Settings(tdx_enabled=True, tdx_store_days=500)

    price_collector.clear_cache()
    monkeypatch.setattr(reader, "load_gbbq", lambda path: _empty_gbbq())
    monkeypatch.setattr(reader, "load_cw_dict", lambda pkl, dat=None: {})
    monkeypatch.setattr(price_collector.os.path, "isfile", lambda p: True)
    monkeypatch.setattr(reader, "read_day_file", lambda path, c: _raw_df(c, [10.0, 11.0, 12.0]))

    stats = price_collector.TdxPriceCollector(settings).collect(code)
    assert stats.rows == 3

    with session_scope() as s:
        rows = DailyPriceRepository(s).range(code, limit=10)
    assert len(rows) == 3
    last = rows[-1]
    assert abs(last.close - 12.0) < 1e-9
    assert abs(last.adj - 1.0) < 1e-9
    # change_pct = (12-11)/11*100
    assert abs(last.change_pct - (1.0 / 11.0 * 100)) < 1e-3
    price_collector.clear_cache()


def test_tdx_collect_index_no_fq(temp_db, monkeypatch):
    idx = "sh000300"
    settings = Settings(tdx_enabled=True, tdx_index_list="sh999999,sh000300,sz399001")

    price_collector.clear_cache()
    monkeypatch.setattr(price_collector.os.path, "isfile", lambda p: True)
    monkeypatch.setattr(reader, "read_day_file", lambda path, c: _raw_df(c, [3000.0, 3100.0]))
    # 指数不应触发 gbbq/cw 加载（若触发则报错）
    def _boom(*a, **k):
        raise AssertionError("指数不应加载 gbbq/cw")
    monkeypatch.setattr(reader, "load_gbbq", _boom)
    monkeypatch.setattr(reader, "load_cw_dict", _boom)

    stats = price_collector.TdxPriceCollector(settings).collect(idx)
    assert stats.rows == 2
    with session_scope() as s:
        rows = DailyPriceRepository(s).range(idx.lower(), limit=10)
    assert len(rows) == 2
    assert abs(rows[-1].adj - 1.0) < 1e-9
    assert rows[-1].float_shares == 0.0
    price_collector.clear_cache()
