# -*- coding: utf-8 -*-
"""
一键主入口：
1. 抓取并计算全市场 00/60 主板股票、热门板块、精选 ETF 与龙虎榜数据 -> 更新网页数据文件
2. 生成多工作表精美 Excel 报告
3. 按需发送 Gmail 每日短线+中线简报
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 确保可以直接导入同目录模块
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_data import build_all_market_data
from export_excel import export_market_excel
from send_gmail import send_daily_gmail


def main() -> None:
    parser = argparse.ArgumentParser(description="A股主板选股器每日构建与推送")
    parser.add_argument("--send-mail", action="store_true", help="构建完成后发送 Gmail 邮件")
    parser.add_argument("--scheduled", action="store_true", help="定时任务模式：若今日A股休市则不重复发邮件")
    args = parser.parse_args()

    payload = build_all_market_data()
    xlsx_path = export_market_excel(payload)

    if args.send_mail:
        send_daily_gmail(payload, xlsx_path=xlsx_path, only_on_trading_day=args.scheduled)


if __name__ == "__main__":
    main()
