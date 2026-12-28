# -*- coding: utf-8 -*-
"""
Gmail 每日选股推送模块（每晚越南时间 19:00 自动触发）
遵照用户偏好：
1. 邮件正文只放「短中线共振」「短线强势」「中线趋势」（不放长线，保持清爽）
2. 每只股票清晰展示：名字 + 代码 + 所属板块说明 + 若上榜标注 [有龙虎榜]
3. 附带完整 Excel 附件；密码仅从环境变量（GitHub Secrets 加密保险箱）或本地忽略文件读取
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
LOCAL_CFG_PATH = ROOT_DIR / "gmail_config.json"
DATA_DIR = ROOT_DIR / "docs" / "data"
CN_TZ = dt.timezone(dt.timedelta(hours=8))
VN_TZ = dt.timezone(dt.timedelta(hours=7))


def load_mail_credentials() -> Dict[str, str]:
    user = os.environ.get("GMAIL_USER", "").strip()
    pwd = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    to_addr = os.environ.get("GMAIL_TO", "").strip()
    web_url = os.environ.get("APP_WEB_URL", "").strip()

    if (not user or not pwd) and LOCAL_CFG_PATH.exists():
        try:
            cfg = json.loads(LOCAL_CFG_PATH.read_text(encoding="utf-8"))
            user = user or str(cfg.get("gmail_user", "")).strip()
            pwd = pwd or str(cfg.get("gmail_app_password", "")).strip()
            to_addr = to_addr or str(cfg.get("gmail_to", "")).strip()
            web_url = web_url or str(cfg.get("app_web_url", "")).strip()
        except Exception:
            pass

    # 去掉应用专用密码中间可能复制进来的空格
    pwd = pwd.replace(" ", "")
    return {
        "user": user,
        "password": pwd,
        "to": to_addr or user,
        "web_url": web_url,
    }


def render_stock_table_html(title: str, subtitle: str, stocks: List[Dict[str, Any]], tag_key: str) -> str:
    if not stocks:
        return f"""
        <div style="margin-top:20px;">
          <h3 style="margin:0 0 4px;font-size:16px;color:#0f172a;">{title}</h3>
          <p style="margin:0;font-size:12px;color:#64748b;">今日暂无符合该条件的 00/60 主板股票。</p>
        </div>
        """

    rows_html = []
    for s in stocks:
        is_up = s["change"] >= 0
        color = "#dc2626" if is_up else "#16a34a"
        sign = "+" if is_up else ""
        url = f"https://quote.eastmoney.com/{s['market']}{s['code']}.html"
        lhb_badge = (
            '<span style="display:inline-block;margin-left:5px;padding:1px 5px;border-radius:4px;'
            'background:#fff7ed;color:#ea580c;border:1px solid #fdba74;font-size:11px;font-weight:600;">有龙虎榜</span>'
            if s.get("lhb") else ""
        )
        tag = s.get("tags", {}).get(tag_key) or s.get("tags", {}).get("custom", "")

        rows_html.append(f"""
        <tr>
          <td style="padding:9px 8px;border-bottom:1px solid #e2e8f0;">
            <div>
              <a href="{url}" style="font-weight:700;font-size:14px;color:#0f172a;text-decoration:none;">{s['name']}</a>
              <span style="font-family:monospace;font-size:12px;color:#64748b;margin-left:4px;">{s['code']}</span>
              {lhb_badge}
            </div>
            <div style="font-size:12px;color:#64748b;margin-top:2px;">{s['sector']}</div>
          </td>
          <td style="padding:9px 8px;border-bottom:1px solid #e2e8f0;text-align:right;white-space:nowrap;">
            <div style="font-weight:700;font-size:13.5px;color:{color};">{sign}{s['change']:.2f}%</div>
            <div style="font-size:12px;color:#64748b;">{s['price']:.2f} 元</div>
          </td>
          <td style="padding:9px 8px;border-bottom:1px solid #e2e8f0;text-align:right;white-space:nowrap;">
            <div style="font-size:12.5px;color:#0f172a;">换手 {s['turnover']:.1f}%</div>
            <div style="font-size:11.5px;color:#64748b;">{tag}</div>
          </td>
        </tr>
        """)

    return f"""
    <div style="margin-top:22px;">
      <h3 style="margin:0 0 3px;font-size:16px;color:#0f172a;">{title}</h3>
      <p style="margin:0 0 8px;font-size:12px;color:#64748b;">{subtitle}</p>
      <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;">
        <thead>
          <tr style="background:#f8fafc;font-size:12px;color:#64748b;">
            <th align="left" style="padding:8px;border-bottom:1px solid #e2e8f0;">股票(00/60) · 所属板块</th>
            <th align="right" style="padding:8px;border-bottom:1px solid #e2e8f0;">涨跌 / 现价</th>
            <th align="right" style="padding:8px;border-bottom:1px solid #e2e8f0;">换手 / 看点</th>
          </tr>
        </thead>
        <tbody>
          {''.join(rows_html)}
        </tbody>
      </table>
    </div>
    """


def build_email_html(payload: Dict[str, Any], web_url: str = "") -> str:
    meta = payload["meta"]
    stocks = payload["stocks"]

    res_list = sorted(
        [s for s in stocks if "resonance" in s["pools"]],
        key=lambda x: x["scores"]["short"],
        reverse=True,
    )[:10]
    short_list = sorted(
        [s for s in stocks if "short" in s["pools"]],
        key=lambda x: x["scores"]["short"],
        reverse=True,
    )[:18]
    mid_list = sorted(
        [s for s in stocks if "mid" in s["pools"]],
        key=lambda x: x["scores"]["mid"],
        reverse=True,
    )[:18]

    btn_html = ""
    if web_url:
        btn_html = f"""
        <div style="margin-top:14px;">
          <a href="{web_url}" style="display:inline-block;padding:9px 18px;background:#2563eb;color:#ffffff;text-decoration:none;border-radius:8px;font-size:13px;font-weight:600;">
            📱 打开我的在线选股器（看高换手 / 长线 / 板块 / ETF / 自订因子）
          </a>
        </div>
        """

    res_block = render_stock_table_html(
        f"⭐ 短中线共振精选（共 {meta['counts']['resonance']} 只，展示前 {len(res_list)} 只）",
        "中线多头趋势完好 + 今日短线放量启动",
        res_list,
        "short",
    ) if res_list else ""

    short_block = render_stock_table_html(
        f"⚡ 短线强势精选（共 {meta['counts']['short']} 只，展示前 {len(short_list)} 只）",
        "只含 00/60 主板 · 短期均线向上 + 明显放量 + 强度靠前",
        short_list,
        "short",
    )

    mid_block = render_stock_table_html(
        f"📈 中线趋势精选（共 {meta['counts']['mid']} 只，展示前 {len(mid_list)} 只）",
        "只含 00/60 主板 · 多头趋势 + 贴近20日线不追高 + 业绩稳健",
        mid_list,
        "mid",
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin:0;padding:0;background:#f8fafc;">
    <div style="max-width:680px;margin:0 auto;padding:16px;background:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Microsoft YaHei',sans-serif;color:#0f172a;">
      <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:16px;">
        <h2 style="margin:0 0 6px;font-size:18px;">A股主板每日选股简报（{meta['tradeDate']}）</h2>
        <div style="font-size:13px;color:#475569;line-height:1.6;">
          00/60主板概况：<strong style="color:#dc2626;">涨 {meta['upCount']}</strong> /
          <strong style="color:#16a34a;">跌 {meta['downCount']}</strong> ·
          涨停 <strong style="color:#dc2626;">{meta['limitUpCount']}</strong> 家 ·
          今日上龙虎榜 <strong style="color:#ea580c;">{meta['lhbMainBoardCount']}</strong> 只
        </div>
        {btn_html}
      </div>

      {res_block}
      {short_block}
      {mid_block}

      <p style="margin-top:22px;font-size:12px;color:#94a3b8;text-align:center;">
        完整名单（含高换手、热门板块、精选ETF与长线池）已附在邮件 Excel 附件中，或直接打开在线选股网页随时筛选。
      </p>
    </div>
</body>
</html>
    """


def _deliver_via_gmail_smtp(
    user: str,
    password: str,
    recipients: List[str],
    msg: EmailMessage,
) -> None:
    """支持 465 SSL 与 587 STARTTLS 双端口自动切换与重试，避免云端偶发断连。"""
    ssl_ctx = ssl.create_default_context()
    attempts = [
        ("SSL", 465),
        ("STARTTLS", 587),
        ("SSL", 465),
    ]
    last_exc: Optional[Exception] = None

    for idx, (mode, port) in enumerate(attempts, start=1):
        try:
            if mode == "SSL":
                with smtplib.SMTP_SSL("smtp.gmail.com", port, timeout=30, context=ssl_ctx) as server:
                    server.ehlo()
                    server.login(user, password)
                    server.send_message(msg, from_addr=user, to_addrs=recipients)
            else:
                with smtplib.SMTP("smtp.gmail.com", port, timeout=30) as server:
                    server.ehlo()
                    server.starttls(context=ssl_ctx)
                    server.ehlo()
                    server.login(user, password)
                    server.send_message(msg, from_addr=user, to_addrs=recipients)
            return
        except smtplib.SMTPAuthenticationError as exc:
            raise RuntimeError(
                "Gmail 登录认证失败（可能是 Google 账号修改过密码，导致 16 位应用专用密码失效，"
                "请到 https://myaccount.google.com/apppasswords 重新生成并更新 GMAIL_APP_PASSWORD）。"
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            last_exc = exc
            print(f"[警告] Gmail SMTP ({mode}:{port}) 第 {idx}/{len(attempts)} 次尝试失败: {exc}")
            if idx < len(attempts):
                time.sleep(3 * idx)

    raise RuntimeError(f"Gmail 邮件多次重试后仍发送失败: {last_exc}") from last_exc


def send_daily_gmail(
    payload: Dict[str, Any],
    xlsx_path: Optional[Path] = None,
    only_on_trading_day: bool = False,
) -> bool:
    creds = load_mail_credentials()
    if not creds["user"] or not creds["password"]:
        print("[提示] 未配置 GMAIL_USER / GMAIL_APP_PASSWORD，跳过邮件发送。")
        return False

    trade_date = payload.get("meta", {}).get("tradeDate", "")
    if only_on_trading_day:
        today_cn = dt.datetime.now(CN_TZ).strftime("%Y-%m-%d")
        if trade_date and trade_date != today_cn:
            print(f"[提示] 今日 ({today_cn}) 为 A 股休市日（最新交易日为 {trade_date}），跳过重复邮件推送。")
            return False
        if payload.get("meta", {}).get("lastEmailedDate") == trade_date:
            print(f"[提示] 交易日 {trade_date} 的每日邮件已发送过，跳过重复发送。")
            return False
        # 若避峰定时在 18:45~18:59 (越南时间) 提前跑完数据，精准等待至 19:00 整点发信
        now_vn = dt.datetime.now(VN_TZ)
        if now_vn.hour == 18 and now_vn.minute >= 40:
            target_19 = now_vn.replace(hour=19, minute=0, second=0, microsecond=0)
            wait_sec = (target_19 - now_vn).total_seconds()
            if 0 < wait_sec <= 1200:
                print(f"数据已就绪，等待 {int(wait_sec)} 秒至越南时间 19:00 准时发信...")
                time.sleep(wait_sec)

    recipients = [addr.strip() for addr in creds["to"].split(",") if addr.strip()]
    msg = EmailMessage()
    msg["From"] = formataddr(("A股主板选股器", creds["user"]))
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = (
        f"📊 A股主板选股 ({trade_date}) · "
        f"短线{payload['meta']['counts']['short']}只 / 中线{payload['meta']['counts']['mid']}只"
    )

    plain_fallback = (
        f"A股主板每日选股简报（{trade_date}）\n"
        f"短线 {payload['meta']['counts']['short']} 只 / 中线 {payload['meta']['counts']['mid']} 只。\n"
        f"请使用支持 HTML 的邮件客户端查看详情，或打开在线选股器：{creds['web_url']}"
    )
    msg.set_content(plain_fallback, subtype="plain", charset="utf-8")

    html_body = build_email_html(payload, creds["web_url"])
    msg.add_alternative(html_body, subtype="html", charset="utf-8")

    if xlsx_path and xlsx_path.exists():
        msg.add_attachment(
            xlsx_path.read_bytes(),
            maintype="application",
            subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=xlsx_path.name,
        )

    _deliver_via_gmail_smtp(creds["user"], creds["password"], recipients, msg)

    print(f"Gmail 每日简报已成功发送至：{', '.join(recipients)}")

    # 记录今日已发送，避免重复发信
    if trade_date:
        payload.setdefault("meta", {})["lastEmailedDate"] = trade_date
        json_path = DATA_DIR / "market_data.json"
        js_path = DATA_DIR / "market_data.js"
        if DATA_DIR.exists():
            json_str = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            json_path.write_text(json_str, encoding="utf-8")
            js_path.write_text(f"window.MARKET_DATA = {json_str};\n", encoding="utf-8")

    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="单独发送今日 A 股主板选股 Gmail 简报")
    parser.add_argument("--scheduled", action="store_true", help="定时任务模式：非交易日或当日已发则跳过")
    args = parser.parse_args()

    json_path = DATA_DIR / "market_data.json"
    if not json_path.exists():
        raise FileNotFoundError(f"未找到数据文件: {json_path}")

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    trade_date = payload.get("meta", {}).get("tradeDate", "").replace("-", "")
    candidate_xlsx = ROOT_DIR / "exports" / f"A股主板选股_{trade_date}.xlsx"
    if not candidate_xlsx.exists():
        candidate_xlsx = ROOT_DIR / "docs" / "选股结果_最新.xlsx"

    send_daily_gmail(
        payload,
        xlsx_path=candidate_xlsx if candidate_xlsx.exists() else None,
        only_on_trading_day=args.scheduled,
    )


if __name__ == "__main__":
    main()
