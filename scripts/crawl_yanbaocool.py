"""yanbaocool 研报采集命令行脚本。

需先在 .env 配置 JIANWEI_AUTH_TOKEN（推荐）或 YANBAOCOOL_COOKIE。

用法：
    source ~/rich/TradingAgents/tradingagents_env/bin/activate
    # 仅预览检索结果（不下载）
    python scripts/crawl_yanbaocool.py --title 新能源 --preview
    # 采集并入库（最多 5 篇）
    python scripts/crawl_yanbaocool.py --title 新能源 --max-items 5
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 允许从项目根直接运行
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from invest_agent.collectors.yanbaocool.collector import YanbaocoolCollector  # noqa: E402
from invest_agent.logging_config import setup_logging  # noqa: E402
from invest_agent.schemas.collect import CollectRequest  # noqa: E402
from invest_agent.storage.database import init_db  # noqa: E402


def build_request(args: argparse.Namespace) -> CollectRequest:
    return CollectRequest(
        title_include=args.title,
        text_include=args.text,
        company=args.company,
        institution=args.institution or [],
        industry=args.industry,
        date_start=args.date_start,
        date_end=args.date_end,
        max_items=args.max_items,
        page_size=args.page_size,
        sort_by=args.sort_by,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="yanbaocool 研报采集")
    parser.add_argument("--title", default="", help="标题包含词")
    parser.add_argument("--text", default="", help="正文包含词（全文检索）")
    parser.add_argument("--company", default="", help="公司名称/代码")
    parser.add_argument("--institution", action="append", help="研究机构（可多次）")
    parser.add_argument("--industry", default="", help="入库行业标签")
    parser.add_argument("--date-start", default="", dest="date_start", help="起始日期 YYYY-MM-DD")
    parser.add_argument("--date-end", default="", dest="date_end", help="结束日期 YYYY-MM-DD")
    parser.add_argument("--max-items", type=int, default=5, dest="max_items", help="最多采集篇数")
    parser.add_argument("--page-size", type=int, default=20, dest="page_size", help="每页条数")
    parser.add_argument("--sort-by", default="relativity", dest="sort_by", help="排序方式")
    parser.add_argument("--preview", action="store_true", help="仅检索预览，不下载入库")
    args = parser.parse_args()

    setup_logging()
    req = build_request(args)
    collector = YanbaocoolCollector()

    if args.preview:
        result = collector.preview(req)
        print(f"命中 totalCount={result.total_count}，本页 {len(result.items)} 条：")
        for it in result.items:
            print(f"  [{it.id}] {it.date} | {it.institution} | {it.title}")
        return

    init_db()
    stats = collector.collect(req)
    print(
        f"采集完成：matched={stats.matched} attempted={stats.attempted} "
        f"ingested={stats.ingested} skipped={stats.skipped}"
    )
    if stats.failures:
        print(f"失败 {len(stats.failures)} 篇：")
        for f in stats.failures:
            print(f"  [{f['id']}] {f['title']}：{f['error']}")


if __name__ == "__main__":
    main()
