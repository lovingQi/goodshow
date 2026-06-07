"""通达信离线日线源（前复权流水线）。

移植自参考项目 stock-analysis（作者 wking）：
- reader.py：.day / gbbq / cw 解析与代码→文件映射
- fq.py：make_fq 前复权算法（整套移植，含追加增量分支）
- price_collector.py：TdxPriceCollector，读本地离线数据 → 前复权 → 落库 DailyPrice
"""
