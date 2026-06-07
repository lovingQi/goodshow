"""前复权算法 make_fq（整套移植自 stock-analysis func.py，含追加增量分支）。

复权核心：preclose=(前收×10 - 分红 + 配股×配股价)/(10 + 配股 + 送转)
        adj = (preclose.shift(-1)/close).fillna(1)[::-1].cumprod()
本项目调用时传入不带 'adj' 列的全量 df_code → 走全量重算路径；
追加分支（flag_attach）代码原样保留但本期不触发。
"""
from __future__ import annotations

import datetime

import numpy as np
import pandas as pd


def make_fq(code, df_code, df_gbbq, df_cw="", start_date="", end_date="", fqtype="qfq"):
    """股票周期数据复权处理函数。

    :param code: str，具体股票代码
    :param df_code: DF，未除权的日线数据。列：date,open,high,low,close,vol,amount
    :param df_gbbq: DF，通达信导出的全股票股本变迁数据
    :param df_cw: dict，读入内存的全部财务文件 {报告期: DF}
    :param start_date / end_date: 可选，截取日期 "2020-10-10"
    :param fqtype: 复权类型，默认前复权
    :return: 复权后的 DF
    """
    # 先判断。如果有 adj 列且无 NaN，表示已处理完成，直接返回。否则当作新股处理。
    if "adj" in df_code.columns.to_list():
        if True in df_code["adj"].isna().to_list():
            first_index = np.where(df_code.isna())[0][0]
        else:
            return ""
    else:
        first_index = 0
        flag_newstock = True

    flag_attach = False  # True=追加数据模式  False=全部重新计算
    if "flag_newstock" not in dir():
        flag_newstock = False

    # 提取该股除权除息行到 df_cqcx，其他股本变迁行到 df_gbbq
    df_cqcx = df_gbbq.loc[(df_gbbq["code"] == code) & (df_gbbq["类别"] == "除权除息")]
    df_gbbq = df_gbbq.loc[(df_gbbq["code"] == code) & (
            (df_gbbq["类别"] == "股本变化") |
            (df_gbbq["类别"] == "送配股上市") |
            (df_gbbq["类别"] == "转配股上市"))]

    # 清洗 df_gbbq：可能同一日期有 配股上市、股本变化两行，避免合并索引冲突
    if True in df_gbbq.duplicated(subset=["权息日"], keep=False).to_list():
        del_index = []
        tmp_dict = df_gbbq.duplicated(subset=["权息日"], keep=False).to_dict()
        for k, v in tmp_dict.items():
            if v:
                del_index.append(df_gbbq.at[k, "送转股-后流通盘"])
                if len(del_index) > 1 and (tmp_dict.get(k + 1, False) == False):
                    del_index.remove(max(del_index))
                    df_gbbq = df_gbbq[~df_gbbq["送转股-后流通盘"].isin(del_index)]

    df_cqcx = df_cqcx.assign(date=pd.to_datetime(df_cqcx["权息日"], format="%Y%m%d"))
    df_cqcx.set_index("date", drop=True, inplace=True)
    df_cqcx["category"] = 1.0
    df_gbbq = df_gbbq.assign(date=pd.to_datetime(df_gbbq["权息日"], format="%Y%m%d"))
    df_gbbq.set_index("date", drop=True, inplace=True)
    if len(df_cqcx) > 0:
        cqcx_lastest_date = df_cqcx.index[-1].strftime("%Y-%m-%d")
    else:
        cqcx_lastest_date = str(datetime.date.today())
        flag_newstock = True

    # 判断追加还是重新生成。前复权特性：除权后历史数据都要变。
    if cqcx_lastest_date not in df_code.loc[first_index:, "date"].to_list() and not flag_newstock:
        if "adj" in df_code.columns.to_list():
            flag_attach = True
            df_code_original = df_code
            df_code = df_code.iloc[first_index:]
            df_code.reset_index(drop=True, inplace=True)
            df_code_original.dropna(how="any", inplace=True)
            df_code_original["date"] = pd.to_datetime(df_code_original["date"], format="%Y-%m-%d")
            df_code_original.set_index("date", drop=True, inplace=True)

    # 单独提取流通股处理（流通股有变更时间节点，最后才填充 nan）
    if not flag_attach:
        if "流通股" in df_code.columns.to_list():
            df_ltg = pd.DataFrame(index=df_code.index)
            df_ltg["date"] = df_code["date"]
            df_ltg["流通股"] = df_code["流通股"]
            del df_code["流通股"]
        else:
            df_ltg = pd.DataFrame(index=df_code.index)
            df_ltg["date"] = df_code["date"]
            df_ltg["流通股"] = np.nan
    else:
        df_ltg = pd.DataFrame(index=df_code.index)
        del df_code["流通股"]
        ltg_lastest_value = df_code_original.at[df_code_original.index[-1], "流通股"]
        df_ltg["date"] = df_code["date"]
        df_ltg["流通股"] = np.nan
        df_ltg.at[0, "流通股"] = ltg_lastest_value
    df_gbbq = df_gbbq.rename(columns={"送转股-后流通盘": "流通股"})  # 改名以便 update 匹配
    df_ltg["date"] = pd.to_datetime(df_ltg["date"], format="%Y-%m-%d")
    df_ltg.set_index("date", drop=True, inplace=True)
    df_ltg.update(df_gbbq, overwrite=False)
    if not flag_attach:
        # 股本变迁里的流通股单位是万股，转换与财报单位（股）统一
        df_ltg["流通股"] = df_ltg["流通股"] * 10000

    with pd.option_context("mode.chained_assignment", None):
        df_code["date"] = pd.to_datetime(df_code["date"], format="%Y-%m-%d")
    df_code.set_index("date", drop=True, inplace=True)
    df_code.insert(df_code.shape[1], "if_trade", True)

    # 标识当日是否除权除息日
    data = pd.concat([df_code, df_cqcx[["category"]][df_code.index[0]:]], axis=1)

    data["if_trade"] = pd.Series(data["if_trade"], dtype="boolean").fillna(False)
    data["if_trade"] = data["if_trade"].astype(bool)
    data.ffill(inplace=True)

    # 写入除权除息数据
    data = pd.concat([data, df_cqcx[["分红-前流通盘", "配股-后总股本", "配股价-前总股本",
                                     "送转股-后流通盘"]][df_code.index[0]:]], axis=1)
    data = data.fillna(0)
    data["preclose"] = (data["close"].shift(1) * 10 - data["分红-前流通盘"] + data["配股-后总股本"]
                        * data["配股价-前总股本"]) / (10 + data["配股-后总股本"] + data["送转股-后流通盘"])
    # 计算每日复权因子，前复权最近一次股本变迁的复权因子为 1
    data["adj"] = (data["preclose"].shift(-1) / data["close"]).fillna(1)[::-1].cumprod()
    data["open"] = data["open"] * data["adj"]
    data["high"] = data["high"] * data["adj"]
    data["low"] = data["low"] * data["adj"]
    data["close"] = data["close"] * data["adj"]
    data = data[data["if_trade"]]  # 只保留 if_trade=true 的行

    # 抛弃过程列，且 open!=0 的行
    data = data.drop(["分红-前流通盘", "配股-后总股本", "配股价-前总股本",
                      "送转股-后流通盘", "if_trade", "category", "preclose"], axis=1)[data["open"] != 0]

    # 如果没有传参进来，就读取财务文件，否则用传参值
    if df_cw == "":
        cw_dict = {}  # 本项目恒传 df_cw（cw_dict）；无 ucfg 时退化为空
    else:
        cw_dict = df_cw

    # 计算换手率：财报公开后股本才变更，有效区间“当前财报日至未来”
    e_date = "20990101"
    for cw_date in cw_dict:
        if df_ltg.index[0].strftime("%Y%m%d") <= cw_date <= df_ltg.index[-1].strftime("%Y%m%d") \
                and len(cw_dict[cw_date]) > 0:
            if (cw_dict[cw_date][0] == code).any():
                code_df_index = cw_dict[cw_date][cw_dict[cw_date][0] == code].index.to_list()[0]
                if int(cw_dict[cw_date].iat[code_df_index, 239]) != 0:
                    df_ltg.at[df_ltg[cw_date:e_date].index[0], "流通股"] = float(
                        cw_dict[cw_date].iat[code_df_index, 239])

    # df_ltg 拼接回原 DF
    data = pd.concat([data, df_ltg], axis=1)

    data = data.ffill()
    data = data.bfill()  # 弥补开始几行空值
    data = data.round({"open": 2, "high": 2, "low": 2, "close": 2})
    if "流通股" in data.columns.to_list():
        data["流通市值"] = data["流通股"] * data["close"]
        data["换手率"] = data["vol"] / data["流通股"] * 100
        data = data.round({"流通市值": 2, "换手率": 2})
    if flag_attach:  # 追加模式附加最新处理的数据
        data = pd.concat([df_code_original, data], axis=0, ignore_index=True)

    if len(start_date) == 0 and len(end_date) == 0:
        pass
    elif len(start_date) != 0 and len(end_date) == 0:
        data = data[start_date:]
    elif len(start_date) == 0 and len(end_date) != 0:
        data = data[:end_date]
    elif len(start_date) != 0 and len(end_date) != 0:
        data = data[start_date:end_date]
    data.reset_index(drop=False, inplace=True)  # date 列回到第 1 列
    return data
