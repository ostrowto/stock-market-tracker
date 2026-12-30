"""
End-of-Day (EOD) Portfolio Email Summary via Gmail SMTP (or any TLS SMTP server).
Credentials are read strictly from environment variables / `.env` (never hardcoded).
"""

import os
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape


def smtp_status():
    host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_APP_PASSWORD", "").strip()
    sender = os.getenv("SMTP_FROM", user).strip() or user
    sched = os.getenv("EMAIL_SCHEDULE_TIME", "22:15").strip()
    configured = bool(host and user and password)
    return {
        "configured": configured,
        "host": host,
        "port": port,
        "sender_masked": (user[:3] + "***@" + user.split("@", 1)[1]) if ("@" in user) else "",
        "schedule_warsaw": sched,
    }


def send_portfolio_summary_email(recipient_email, profile_name, portfolio_rows, totals_by_currency, today_db_stats=None):
    """
    Send a clean HTML + plaintext end-of-day portfolio summary to `recipient_email`.
    Returns (ok: bool, message: str).
    """
    cfg = smtp_status()
    if not cfg["configured"]:
        return False, "Gmail SMTP is not configured in .env (set SMTP_USER and SMTP_APP_PASSWORD)."
    if not recipient_email or "@" not in recipient_email:
        return False, "Recipient email is missing or invalid."

    host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_APP_PASSWORD", "").strip()
    sender = os.getenv("SMTP_FROM", user).strip() or user

    date_str = datetime.now().strftime("%Y-%m-%d")
    subject = f"[Stock Market Tracker] EOD Portfolio Summary — {profile_name} ({date_str})"

    lines = [
        f"Stock Market Tracker — End-of-Day Summary ({date_str})",
        f"Investor Profile: {profile_name}",
        "EDUCATIONAL PURPOSES ONLY — NOT FINANCIAL ADVICE.",
        "",
    ]
    rows_html = []
    for r in portfolio_rows:
        pnl_str = f"{r['pnl_abs']:+.2f} ({r['pnl_pct']:+.2f}%)" if r.get("pnl_abs") is not None else "—"
        val_str = f"{r['market_value']:.2f} {r['currency']}" if r.get("market_value") is not None else "—"
        price_str = f"{r['last_price']:.4f}" if r.get("last_price") is not None else "—"
        lines.append(f"- {r['symbol']} ({r['broker']}): {r['shares']} sh @ {price_str} = {val_str} | P&L: {pnl_str}")
        cls = "#2f7d42" if (r.get("pnl_abs") or 0) >= 0 else "#b43d32"
        rows_html.append(
            f"<tr>"
            f"<td style='padding:7px;border-bottom:1px solid #e4d8c0'><strong>{escape(r['symbol'])}</strong><br><small style='color:#746753'>{escape(r['name'])}</small></td>"
            f"<td style='padding:7px;border-bottom:1px solid #e4d8c0'>{escape(r['broker'])}</td>"
            f"<td style='padding:7px;border-bottom:1px solid #e4d8c0;text-align:right'>{r['shares']}</td>"
            f"<td style='padding:7px;border-bottom:1px solid #e4d8c0;text-align:right'>{price_str}</td>"
            f"<td style='padding:7px;border-bottom:1px solid #e4d8c0;text-align:right'><strong>{val_str}</strong></td>"
            f"<td style='padding:7px;border-bottom:1px solid #e4d8c0;text-align:right;color:{cls};font-weight:700'>{pnl_str}</td>"
            f"</tr>"
        )

    totals_text = " | ".join(
        f"{cur}: {t['market_value']:.2f} (P&L {t['pnl_abs']:+.2f})"
        for cur, t in (totals_by_currency or {}).items()
    ) or "No priced holdings"
    lines.extend(["", f"Totals: {totals_text}"])

    db_note = ""
    if today_db_stats:
        db_note = (
            f"Database Saved Today (UTC): +{today_db_stats.get('candles_today', 0)} candles "
            f"(Phone: {today_db_stats.get('from_phone_today', 0)} / API: {today_db_stats.get('from_pull_today', 0)})"
        )
        lines.append(db_note)

    html = f"""
    <html><body style="font-family:Segoe UI,Arial,sans-serif;background:#f7f1e3;color:#2c241b;padding:20px">
      <div style="max-width:720px;margin:auto;background:#fffaf0;border:1px solid #d9cbb2;border-radius:14px;padding:18px">
        <h2 style="margin:0 0 4px">Stock Market Tracker — EOD Summary</h2>
        <p style="margin:0 0 12px;color:#746753;font-size:13px">Profile: <strong>{escape(profile_name)}</strong> · {date_str} · <em>Educational use only</em></p>
        <p style="background:#efe7d6;padding:9px 12px;border-radius:8px;font-size:13px"><strong>Totals:</strong> {escape(totals_text)}</p>
        <table style="width:100%;border-collapse:collapse;font-size:13px;margin-top:10px">
          <thead>
            <tr style="background:#eadcc1;text-align:left">
              <th style="padding:7px">Asset</th><th style="padding:7px">Broker</th>
              <th style="padding:7px;text-align:right">Shares</th><th style="padding:7px;text-align:right">Last</th>
              <th style="padding:7px;text-align:right">Value</th><th style="padding:7px;text-align:right">P&amp;L</th>
            </tr>
          </thead>
          <tbody>{''.join(rows_html) or '<tr><td colspan="6" style="padding:12px;color:#746753">No positions yet.</td></tr>'}</tbody>
        </table>
        <p style="margin:12px 0 0;font-size:12px;color:#746753">{escape(db_note)}</p>
      </div>
    </body></html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient_email
    msg.attach(MIMEText("\n".join(lines), "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))

    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(user, password)
            server.sendmail(sender, [recipient_email], msg.as_string())
        return True, f"Sent EOD summary to {recipient_email}"
    except Exception as exc:
        return False, f"SMTP error: {type(exc).__name__}: {exc}"
