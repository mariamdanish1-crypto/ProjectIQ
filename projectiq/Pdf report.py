"""One-page PDF report for a project (ReportLab)."""
import re
from io import BytesIO
from datetime import datetime

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepInFrame

NAVY = colors.HexColor("#0B1F3A")
CYAN = colors.HexColor("#1B9AC4")
LIGHT = colors.HexColor("#EAF2FA")
GREY = colors.HexColor("#5B6B80")


_FIX = str.maketrans({"\u2013": "-", "\u2014": "-", "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2026": "...", "\u00a0": " "})


def _t(x, n=None):
    """Safe text for the PDF: no None, standard characters only, XML-escaped, optionally shortened."""
    s = "" if x is None or (not isinstance(x, str) and pd.isna(x)) else str(x)
    s = s.translate(_FIX).encode("latin-1", "replace").decode("latin-1")
    if n and len(s) > n:
        s = s[: n - 3] + "..."
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _rich(s):
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)


def _date(v):
    try:
        return pd.to_datetime(v).strftime("%Y-%m-%d")
    except Exception:
        return ""


def _table(rows, widths, header_bg=NAVY):
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), header_bg), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C7D3E0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return t


def build_project_pdf(project, latest, metrics, enriched, ai_text=None):
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.3 * cm, bottomMargin=1.2 * cm,
                            title=f"ProjectIQ report {project.get('project_id', '')}")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=18, textColor=NAVY, alignment=0, spaceAfter=2)
    sub = ParagraphStyle("sub", parent=ss["Normal"], fontSize=8.5, textColor=GREY, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=ss["Heading3"], fontName="Helvetica-Bold", fontSize=10.5, textColor=CYAN, spaceBefore=7, spaceAfter=3)
    body = ParagraphStyle("body", parent=ss["Normal"], fontSize=8.5, leading=11)
    small = ParagraphStyle("small", parent=ss["Normal"], fontSize=7, textColor=GREY, leading=9)
    W = doc.width
    story = []

    story.append(Paragraph("PROJECTIQ  |  Project progress report", ParagraphStyle("eb", parent=small, textColor=CYAN, fontName="Helvetica-Bold")))
    story.append(Paragraph(_t(project.get("project_name"), 80), h1))
    story.append(Paragraph(
        f"Project ID: {_t(project.get('project_id'))} &nbsp;|&nbsp; Status: {_t(project.get('status'))} &nbsp;|&nbsp; Stage: {_t(project.get('stage'))} "
        f"&nbsp;|&nbsp; Manager: {_t(project.get('manager') or 'n/a')}<br/>Schedule file: {_t(latest.get('filename'), 70)} &nbsp;|&nbsp; Data date: {_t(latest.get('data_date'))}", sub))

    def fmt(v, suf=""):
        return "N/A" if v is None or (not isinstance(v, str) and pd.isna(v)) else f"{v:.1f}{suf}"
    slip = metrics.get("finish_slip_days")
    cards = [
        ["WEIGHTED ACTUAL", "PLANNED PROGRESS", "PROGRESS VARIANCE"],
        [fmt(metrics.get("actual_progress"), "%"), fmt(metrics.get("planned_progress"), "%"), (f"{metrics['progress_variance']:+.1f} pp" if metrics.get("progress_variance") is not None else "N/A")],
        ["FORECAST FINISH", "BASELINE FINISH", "FINISH SLIP"],
        [_t(metrics.get("forecast_finish") or "N/A"), _t(metrics.get("baseline_finish") or "N/A"), (f"{slip:+d} days" if slip is not None else "N/A")],
    ]
    kt = Table(cards, colWidths=[W / 3] * 3, rowHeights=[14, 26, 14, 26])
    kt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT), ("TEXTCOLOR", (0, 0), (-1, 0), GREY), ("TEXTCOLOR", (0, 2), (-1, 2), GREY),
        ("FONTSIZE", (0, 0), (-1, 0), 7), ("FONTSIZE", (0, 2), (-1, 2), 7), ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"), ("FONTNAME", (0, 3), (-1, 3), "Helvetica-Bold"),
        ("FONTSIZE", (0, 1), (-1, 1), 14), ("FONTSIZE", (0, 3), (-1, 3), 14), ("TEXTCOLOR", (0, 1), (-1, 1), NAVY), ("TEXTCOLOR", (0, 3), (-1, 3), NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#C7D3E0")),
    ]))
    story.append(kt)

    pct = pd.to_numeric(enriched["actual_pct"], errors="coerce").fillna(0) if "actual_pct" in enriched else pd.Series(0, index=enriched.index)
    is_late = enriched["is_late"].fillna(False).astype(bool) if "is_late" in enriched else pd.Series(False, index=enriched.index)
    is_crit = enriched["is_critical"].fillna(False).astype(bool) if "is_critical" in enriched else pd.Series(False, index=enriched.index)
    story.append(Spacer(1, 5))
    story.append(Paragraph(
        f"<b>{len(enriched)}</b> activities &nbsp;|&nbsp; <b>{int((pct >= 100).sum())}</b> completed &nbsp;|&nbsp; "
        f"<b>{int(is_late.sum())}</b> late &nbsp;|&nbsp; <b>{int((is_crit & (pct < 100)).sum())}</b> critical or near-critical and still open", body))

    if ai_text:
        story.append(Paragraph("Summary (AI-written from the numbers in this report)", h2))
        for line in str(ai_text).splitlines():
            line = line.strip()
            if not line:
                continue
            if line[:1] in "-*•" and not line.startswith("**"):
                story.append(Paragraph(_rich(_t(line.lstrip("-*• ").strip())), body, bulletText="•"))
            else:
                story.append(Paragraph(_rich(_t(line)), ParagraphStyle("hd", parent=body, spaceBefore=3) if line.startswith("**") else body))

    def listing(df, title):
        story.append(Paragraph(title, h2))
        rows = [["Activity ID", "Activity", "Finish", "% done", "Float (d)"]]
        for _, r in df.head(8).iterrows():
            fl = pd.to_numeric(r.get("total_float_days"), errors="coerce")
            rows.append([_t(r.get("activity_id"), 16), _t(r.get("activity_name"), 62), _date(r.get("finish_dt", r.get("finish"))),
                         "" if pd.isna(pd.to_numeric(r.get("actual_pct"), errors="coerce")) else f"{float(r['actual_pct']):.0f}",
                         "" if pd.isna(fl) else f"{fl:.0f}"])
        if len(rows) == 1:
            story.append(Paragraph("None found in the uploaded schedule.", body))
        else:
            story.append(_table(rows, [2.6 * cm, W - 2.6 * cm - 2.2 * cm - 1.5 * cm - 1.7 * cm, 2.2 * cm, 1.5 * cm, 1.7 * cm]))

    late = enriched[is_late]
    if "finish_dt" in late:
        late = late.sort_values("finish_dt")
    listing(late, "Oldest late activities (top 8)")
    crit = enriched[is_crit & (pct < 100)]
    if "total_float_days" in crit:
        crit = crit.assign(_f=pd.to_numeric(crit["total_float_days"], errors="coerce")).sort_values("_f")
    listing(crit, "Critical or near-critical open activities (top 8)")

    story.append(Spacer(1, 8))
    story.append(Paragraph(
        f"Generated by ProjectIQ on {datetime.now().strftime('%Y-%m-%d %H:%M')}. All figures are calculated from the uploaded schedule file. "
        "AI-written text only restates those figures and should be checked before it is shared.", small))

    doc.build([KeepInFrame(W, doc.height, story, mode="shrink")])
    return buf.getvalue()
