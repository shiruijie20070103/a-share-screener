# -*- coding: utf-8 -*-
"""
生成排版整洁、带东方财富直达超链接的多工作表 Excel 选股报告
同时输出到：
- docs/选股结果_最新.xlsx （供网页一键下载）
- exports/选股结果_YYYYMMDD.xlsx （供本地留档与 Gmail 邮件附件发送）
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_JSON = ROOT_DIR / "docs" / "data" / "market_data.json"
DOCS_XLSX = ROOT_DIR / "docs" / "选股结果_最新.xlsx"
EXPORTS_DIR = ROOT_DIR / "exports"


def style_worksheet(ws, col_widths: List[int]) -> None:
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="Microsoft YaHei", size=10, color="111827")
    up_font = Font(name="Microsoft YaHei", size=10, bold=True, color="DC2626")
    down_font = Font(name="Microsoft YaHei", size=10, bold=True, color="16A34A")
    lhb_font = Font(name="Microsoft YaHei", size=10, bold=True, color="EA580C")
    link_font = Font(name="Microsoft YaHei", size=10, underline="single", color="2563EB")
    thin_side = Side(border_style="thin", color="E2E8F0")
    cell_border = Border(bottom=thin_side)

    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"

    for col_idx, width in enumerate(col_widths, start=1):
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = width
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    ws.row_dimensions[1].height = 26

    for row_idx in range(2, ws.max_row + 1):
        ws.row_dimensions[row_idx].height = 22
        for col_idx in range(1, ws.max_column + 1):
            c = ws.cell(row=row_idx, column=col_idx)
            c.font = body_font
            c.border = cell_border
            val = c.value
            if isinstance(val, str):
                if val == "有龙虎榜":
                    c.font = lhb_font
                    c.alignment = Alignment(horizontal="center", vertical="center")
                elif val.startswith("http"):
                    c.hyperlink = val
                    c.value = "打开东方财富 ↗"
                    c.font = link_font
                    c.alignment = Alignment(horizontal="center", vertical="center")
                elif val.endswith("%") and (val.startswith("+") or val.startswith("-")):
                    c.font = up_font if val.startswith("+") else down_font
                    c.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    c.alignment = Alignment(horizontal="left", vertical="center")
            else:
                c.alignment = Alignment(horizontal="right", vertical="center")


def write_stock_sheet(ws, stocks: List[Dict[str, Any]], pool_key: str) -> None:
    headers = [
        "股票名称", "代码", "龙虎榜", "所属板块与主营",
        "最新价", "涨跌幅", "换手率(%)", "量比",
        "总市值(亿)", "市盈率PE", "ROE(%)", "股息率(%)",
        "入选核心看点", "东方财富详情"
    ]
    ws.append(headers)
    for s in stocks:
        sign = "+" if s["change"] >= 0 else ""
        url = f"https://quote.eastmoney.com/{s['market']}{s['code']}.html"
        tag = s.get("tags", {}).get(pool_key) or s.get("tags", {}).get("custom", "")
        ws.append([
            s["name"],
            s["code"],
            "有龙虎榜" if s.get("lhb") else "",
            s["sector"],
            s["price"],
            f"{sign}{s['change']:.2f}%",
            s["turnover"],
            s["volRatio"],
            s["mktCap"],
            s["pe"],
            s["roe"],
            s["dividend"],
            tag,
            url,
        ])
    style_worksheet(ws, [12, 10, 11, 36, 10, 11, 11, 9, 12, 10, 10, 10, 26, 16])


def export_market_excel(payload: Dict[str, Any] | None = None) -> Path:
    if payload is None:
        payload = json.loads(DATA_JSON.read_text(encoding="utf-8"))

    meta = payload["meta"]
    stocks = payload["stocks"]
    sectors = payload["sectors"]
    etfs = payload["etfs"]

    wb = Workbook()

    # 1. 短中线共振
    ws_res = wb.active
    ws_res.title = "短中线共振"
    res_list = sorted(
        [s for s in stocks if "resonance" in s["pools"]],
        key=lambda x: x["scores"]["short"],
        reverse=True,
    )
    write_stock_sheet(ws_res, res_list, "short")

    # 2. 短线强势
    ws_short = wb.create_sheet("短线强势")
    short_list = sorted(
        [s for s in stocks if "short" in s["pools"]],
        key=lambda x: x["scores"]["short"],
        reverse=True,
    )
    write_stock_sheet(ws_short, short_list, "short")

    # 3. 中线趋势
    ws_mid = wb.create_sheet("中线趋势")
    mid_list = sorted(
        [s for s in stocks if "mid" in s["pools"]],
        key=lambda x: x["scores"]["mid"],
        reverse=True,
    )
    write_stock_sheet(ws_mid, mid_list, "mid")

    # 4. 高换手活跃 (>=10%)
    ws_hot = wb.create_sheet("高换手活跃")
    hot_list = sorted(
        [s for s in stocks if "turnover" in s["pools"] and s["turnover"] >= 10.0],
        key=lambda x: x["turnover"],
        reverse=True,
    )
    write_stock_sheet(ws_hot, hot_list, "turnover")

    # 5. 长线价值
    ws_long = wb.create_sheet("长线价值")
    long_list = sorted(
        [s for s in stocks if "long" in s["pools"]],
        key=lambda x: x["scores"]["long"],
        reverse=True,
    )
    write_stock_sheet(ws_long, long_list, "long")

    # 6. 热门板块
    ws_sec = wb.create_sheet("热门板块")
    ws_sec.append(["板块名称", "今日涨跌", "5日涨跌", "主力净流入(亿)", "上涨占比(%)", "00/60主板领涨股", "板块说明"])
    for sec in sectors[:30]:
        s1 = "+" if sec["change1d"] >= 0 else ""
        s5 = "+" if sec["change5d"] >= 0 else ""
        leaders_txt = "、".join(
            f"{l['name']}({l['code']} {'+' if l['change']>=0 else ''}{l['change']:.1f}%{'·龙虎榜' if l['lhb'] else ''})"
            for l in sec["leaders"]
        )
        ws_sec.append([
            sec["name"],
            f"{s1}{sec['change1d']:.2f}%",
            f"{s5}{sec['change5d']:.2f}%",
            sec["netFlowYi"],
            sec["upRatio"],
            leaders_txt,
            sec["desc"],
        ])
    style_worksheet(ws_sec, [14, 11, 11, 15, 13, 46, 36])

    # 7. 精选ETF
    ws_etf = wb.create_sheet("精选ETF")
    ws_etf.append(["ETF名称", "代码", "最新价", "今日涨跌", "近20日涨跌", "成交额(亿)", "状态提示", "跟踪赛道说明", "东财详情"])
    for e in etfs[:60]:
        se = "+" if e["change"] >= 0 else ""
        s20 = "+" if e["gain20"] >= 0 else ""
        url = f"https://quote.eastmoney.com/{e['market']}{e['code']}.html"
        ws_etf.append([
            e["name"],
            e["code"],
            e["price"],
            f"{se}{e['change']:.2f}%",
            f"{s20}{e['gain20']:.2f}%",
            e["amountYi"],
            e["note"],
            e["desc"],
            url,
        ])
    style_worksheet(ws_etf, [18, 10, 10, 11, 12, 12, 26, 38, 16])

    # 8. 市场概况
    ws_meta = wb.create_sheet("市场概况")
    ws_meta.append(["统计项目", "数值 / 说明"])
    summary_rows = [
        ("数据交易日", meta["tradeDate"]),
        ("更新时间", meta["updatedAt"]),
        ("纳入00/60主板股票数（已剔除ST/停牌/次新）", meta["totalMainBoard"]),
        ("主板上涨 / 下跌 / 平盘家数", f"{meta['upCount']} 涨 / {meta['downCount']} 跌 / {meta['flatCount']} 平"),
        ("主板涨停 / 跌停家数", f"{meta['limitUpCount']} 涨停 / {meta['limitDownCount']} 跌停"),
        ("今日登上龙虎榜主板股数", meta["lhbMainBoardCount"]),
        ("短中线共振入选数", meta["counts"]["resonance"]),
        ("短线强势入选数", meta["counts"]["short"]),
        ("中线趋势入选数", meta["counts"]["mid"]),
        ("高换手(>=10%)入选数", meta["counts"]["turnover"]),
        ("长线价值入选数", meta["counts"]["long"]),
    ]
    for r in summary_rows:
        ws_meta.append(list(r))
    style_worksheet(ws_meta, [38, 32])

    DOCS_XLSX.parent.mkdir(parents=True, exist_ok=True)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    dated_path = EXPORTS_DIR / f"A股主板选股_{meta['tradeDate'].replace('-', '')}.xlsx"

    wb.save(DOCS_XLSX)
    wb.save(dated_path)
    print(f"Excel 已生成：{dated_path}")
    return dated_path


if __name__ == "__main__":
    export_market_excel()
