"""通达信离线数据解析（移植自 stock-analysis func.py / readTDX_cw.py）。

- read_day_file：解析 vipdoc/*/lday/*.day（32 字节定长）→ 不复权 DataFrame
- historyfinancialreader：解析专业财务 gpcw*.dat → DataFrame（col0=code, col238=总股本, col239=流通股本）
- list_local_cwfile / load_cw_dict：载入全部专业财务到 {报告期: DataFrame}
- load_gbbq：用 pytdx 解密本地 gbbq 股本变迁 → DataFrame
- 代码 ↔ tdx 文件 映射
"""
from __future__ import annotations

import os
import struct
from decimal import Decimal
from struct import unpack

import pandas as pd

from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

# gbbq 类别整数 → 中文（移植自 readTDX_cw.py）
_GBBQ_CATEGORY = {
    "1": "除权除息", "2": "送配股上市", "3": "非流通股上市", "4": "未知股本变动", "5": "股本变化",
    "6": "增发新股", "7": "股份回购", "8": "增发新股上市", "9": "转配股上市", "10": "可转债上市",
    "11": "扩缩股", "12": "非流通股缩股", "13": "送认购权证", "14": "送认沽权证",
}


def split_market(code: str) -> tuple[str, str]:
    """股票/指数代码 → (market, 纯数字代码)。支持带 sh/sz/bj 前缀或纯数字。"""
    c = str(code).strip().lower()
    if c[:2] in ("sh", "sz", "bj"):
        return c[:2], c[2:]
    if c.startswith("920"):
        return "bj", c
    head = c[0] if c else ""
    if head == "6":
        return "sh", c
    if head in ("0", "3", "1"):
        return "sz", c
    if head in ("4", "8"):
        return "bj", c
    if head in ("9", "5"):
        return "sh", c
    return "sh", c


def day_path(tdx_path: str, code: str) -> str:
    """返回 .day 文件绝对路径：{tdx_path}/vipdoc/{market}/lday/{market}{num}.day"""
    market, num = split_market(code)
    return os.path.join(tdx_path, "vipdoc", market, "lday", f"{market}{num}.day")


def read_day_file(path: str, code: str) -> pd.DataFrame:
    """解析通达信 .day 文件（32 字节一组）→ 不复权 DataFrame。

    移植自 func.day2csv 的解析逻辑：unpack('IIIIIfII')。
    a[0]=日期 a[1..4]=开高低收(/100) a[5]=成交额(元) a[6]=成交量(股)
    返回列：date(YYYY-MM-DD), code, open, high, low, close, vol, amount
    """
    with open(path, "rb") as f:
        buf = f.read()
    rows: list[list] = []
    for begin in range(0, len(buf) - 31, 32):
        a = unpack("IIIIIfII", buf[begin:begin + 32])
        a_date = f"{str(a[0])[0:4]}-{str(a[0])[4:6]}-{str(a[0])[6:8]}"
        rows.append([
            a_date,
            code,
            a[1] / 100.0,
            a[2] / 100.0,
            a[3] / 100.0,
            a[4] / 100.0,
            a[6],
            float(Decimal(a[5]).quantize(Decimal("1."), rounding="ROUND_HALF_UP")),
        ])
    return pd.DataFrame(rows, columns=["date", "code", "open", "high", "low", "close", "vol", "amount"])


def latest_day_date(path: str) -> str:
    """只读 .day 文件最后一条记录，廉价获取最新交易日（'YYYYMMDD'）。"""
    size = os.path.getsize(path)
    if size < 32:
        return ""
    with open(path, "rb") as f:
        f.seek(size - 32)
        rec = f.read(32)
    a = unpack("IIIIIfII", rec)
    return str(a[0])


def historyfinancialreader(filepath: str) -> pd.DataFrame:
    """读取解析通达信专业财务 gpcw*.dat（原样移植自 func.py）。

    返回 DataFrame：col0=code，其后为财务字段（col238=总股本, col239=流通股本）。
    """
    cw_file = open(filepath, "rb")
    header_pack_format = "<1hI1H3L"
    header_size = struct.calcsize(header_pack_format)
    stock_item_size = struct.calcsize("<6s1c1L")
    data_header = cw_file.read(header_size)
    stock_header = struct.unpack(header_pack_format, data_header)
    max_count = stock_header[2]
    report_size = stock_header[4]
    report_fields_count = int(report_size / 4)
    report_pack_format = "<{}f".format(report_fields_count)
    results = []
    for stock_idx in range(0, max_count):
        cw_file.seek(header_size + stock_idx * struct.calcsize("<6s1c1L"))
        si = cw_file.read(stock_item_size)
        stock_item = struct.unpack("<6s1c1L", si)
        code = stock_item[0].decode("utf-8")
        foa = stock_item[2]
        cw_file.seek(foa)
        info_data = cw_file.read(struct.calcsize(report_pack_format))
        cw_info = list(struct.unpack(report_pack_format, info_data))
        cw_info.insert(0, code)
        results.append(cw_info)
    cw_file.close()
    return pd.DataFrame(results)


def list_local_cwfile(cw_dat_dir: str, ext_name: str) -> list[str]:
    """列出 cw 目录下 gpcw????????.{ext} 格式（16 字符）文件（移植自 list_localTDX_cwfile）。"""
    if not os.path.isdir(cw_dat_dir):
        return []
    out: list[str] = []
    for file in os.listdir(cw_dat_dir):
        if len(file) == 16 and file[:4] == "gpcw" and file[-4:] == "." + ext_name:
            out.append(file)
    return out


def load_cw_dict(cw_pkl_dir: str, cw_dat_dir: str | None = None) -> dict:
    """载入全部专业财务到内存字典 {报告期(YYYYMMDD): DataFrame}（移植自 readall_local_cwfile）。

    若提供 cw_dat_dir，则先把缺失 pkl 的 gpcw*.dat 解析生成 pkl（去掉联网下载，
    财务文件由用户在通达信客户端盘后下载到 vipdoc/cw）。
    """
    os.makedirs(cw_pkl_dir, exist_ok=True)
    if cw_dat_dir:
        existing = set(os.listdir(cw_pkl_dir))
        for datname in list_local_cwfile(cw_dat_dir, "dat"):
            pklname = datname[:-4] + ".pkl"
            if pklname not in existing:
                try:
                    df = historyfinancialreader(os.path.join(cw_dat_dir, datname))
                    df.to_pickle(os.path.join(cw_pkl_dir, pklname), compression=None)
                    logger.info("cw 解析生成 %s", pklname)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("cw 解析失败 %s：%s", datname, exc)
    out: dict = {}
    for cwfile in os.listdir(cw_pkl_dir):
        fp = os.path.join(cw_pkl_dir, cwfile)
        if cwfile.endswith(".pkl") and os.path.getsize(fp) != 0:
            out[cwfile[4:-4]] = pd.read_pickle(fp, compression=None)
    logger.info("载入 cw 专业财务 %d 个报告期", len(out))
    return out


def load_gbbq(gbbq_path: str) -> pd.DataFrame:
    """解密本地 gbbq 股本变迁文件 → DataFrame（移植自 readTDX_cw.py）。

    依赖 pytdx（惰性导入）。返回列：
    code, 权息日, 类别, 分红-前流通盘, 配股价-前总股本, 送转股-后流通盘, 配股-后总股本
    """
    import pytdx.reader.gbbq_reader

    df = pytdx.reader.gbbq_reader.GbbqReader().get_df(gbbq_path)
    if "market" in df.columns:
        df = df.drop(columns=["market"])
    df.columns = ["code", "权息日", "类别",
                  "分红-前流通盘", "配股价-前总股本", "送转股-后流通盘", "配股-后总股本"]
    df["类别"] = df["类别"].astype("object")
    df["code"] = df["code"].astype("object")
    loc = df.columns.get_loc("类别")
    for i in range(df.shape[0]):
        raw = str(df.iat[i, loc])
        # 容错：新版 gbbq 可能出现 >14 的类别码，未知码保留原值（不会命中复权过滤名）
        df.iat[i, loc] = _GBBQ_CATEGORY.get(raw, raw)
    logger.info("载入 gbbq 股本变迁 %d 行", df.shape[0])
    return df
