"""Branded PDF forecast report.

Layout: Open Sans throughout, 11pt body text and 13pt headings, the firm's logo
on the cover, a running header and footer, and "Page X of Y" numbering. The
year-by-year table is on landscape pages so every column fits.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import STATE_DEFAULTS, Drawing, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, Image, KeepTogether, NextPageTemplate,
                                PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle)

from .summary import ReportData, money, pct

HERE = Path(__file__).parent
LOGO = HERE / "assets" / "logo.png"
FIRM = "Footes Financial Planning"

# Brand colours taken from the logo.
BURGUNDY = colors.HexColor("#8A1C3D")
GOLD = colors.HexColor("#B39B5E")
GREY = colors.HexColor("#555555")
LIGHT = colors.HexColor("#F4F0E6")
RULE = colors.HexColor("#D9CFB4")
SERIES = [BURGUNDY, GOLD, colors.HexColor("#5E6B73"), colors.HexColor("#C77B8E"),
          colors.HexColor("#D8C89A"), colors.HexColor("#2F4F5F"), colors.HexColor("#9C8A7A")]

BODY_PT, HEADING_PT, TABLE_PT, WIDE_TABLE_PT = 11, 13, 9, 7.5
MARGIN = 20 * mm


def _register_fonts() -> None:
    # Charts start from this font before any text is drawn; keep it Open Sans too.
    STATE_DEFAULTS["fontName"] = "OpenSans"
    if "OpenSans" in pdfmetrics.getRegisteredFontNames():
        return
    for name, file in [("OpenSans", "OpenSans-Regular.ttf"), ("OpenSans-SemiBold", "OpenSans-SemiBold.ttf"),
                       ("OpenSans-Bold", "OpenSans-Bold.ttf")]:
        pdfmetrics.registerFont(TTFont(name, str(HERE / "fonts" / file)))
    pdfmetrics.registerFontFamily("OpenSans", normal="OpenSans", bold="OpenSans-Bold",
                                  italic="OpenSans", boldItalic="OpenSans-Bold")


def _styles() -> dict[str, ParagraphStyle]:
    body = ParagraphStyle("body", fontName="OpenSans", fontSize=BODY_PT, leading=BODY_PT * 1.45,
                          textColor=colors.HexColor("#222222"), spaceAfter=6)
    return {
        "body": body,
        "small": ParagraphStyle("small", parent=body, fontSize=TABLE_PT, leading=TABLE_PT * 1.35, spaceAfter=0),
        "h1": ParagraphStyle("h1", parent=body, fontName="OpenSans-Bold", fontSize=HEADING_PT,
                             leading=HEADING_PT * 1.3, textColor=BURGUNDY, spaceBefore=4, spaceAfter=8,
                             keepWithNext=1),
        "h2": ParagraphStyle("h2", parent=body, fontName="OpenSans-SemiBold", fontSize=HEADING_PT,
                             leading=HEADING_PT * 1.3, textColor=GREY, spaceBefore=10, spaceAfter=6,
                             keepWithNext=1),
        "cover_title": ParagraphStyle("ct", parent=body, fontName="OpenSans-Bold", fontSize=HEADING_PT,
                                      leading=HEADING_PT * 1.4, textColor=BURGUNDY, alignment=TA_CENTER),
        "cover": ParagraphStyle("cv", parent=body, alignment=TA_CENTER, textColor=GREY),
        "kpi_label": ParagraphStyle("kl", parent=body, fontSize=TABLE_PT, leading=TABLE_PT * 1.3,
                                    textColor=GREY, spaceAfter=0),
        "kpi_value": ParagraphStyle("kv", parent=body, fontName="OpenSans-Bold", fontSize=HEADING_PT,
                                    leading=HEADING_PT * 1.3, textColor=BURGUNDY, spaceAfter=0),
        "cell": ParagraphStyle("cell", parent=body, fontSize=TABLE_PT, leading=TABLE_PT * 1.3, spaceAfter=0),
        "cell_r": ParagraphStyle("cellr", parent=body, fontSize=TABLE_PT, leading=TABLE_PT * 1.3, spaceAfter=0,
                                 alignment=TA_RIGHT),
    }


# --------------------------------------------------------------------------- page furniture
class _NumberedCanvas(rl_canvas.Canvas):
    """Holds every page until the end so the footer can say 'Page X of Y'."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages: list[dict] = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            if self._pageNumber > 1:
                w, _ = self._pagesize
                self.setFont("OpenSans", 8)
                self.setFillColor(GREY)
                self.drawRightString(w - MARGIN, 10 * mm, f"Page {self._pageNumber} of {total}")
            super().showPage()
        super().save()


def _furniture(client: str, prepared: str, title: str = "Financial forecast for"):
    def draw(c: rl_canvas.Canvas, doc) -> None:
        w, h = c._pagesize
        c.saveState()
        # Header: small logo, report title and a gold rule.
        c.drawImage(str(LOGO), MARGIN, h - 17 * mm, 11 * mm, 11 * mm, mask="auto", preserveAspectRatio=True)
        c.setFont("OpenSans-SemiBold", 9)
        c.setFillColor(BURGUNDY)
        c.drawRightString(w - MARGIN, h - 12 * mm, f"{title} {client}")
        c.setFont("OpenSans", 8)
        c.setFillColor(GREY)
        c.drawRightString(w - MARGIN, h - 15.5 * mm, f"Prepared {prepared}")
        c.setStrokeColor(GOLD)
        c.setLineWidth(0.8)
        c.line(MARGIN, h - 19 * mm, w - MARGIN, h - 19 * mm)
        # Footer: firm and a reminder that figures are illustrative.
        c.setStrokeColor(RULE)
        c.setLineWidth(0.5)
        c.line(MARGIN, 14 * mm, w - MARGIN, 14 * mm)
        c.setFont("OpenSans", 8)
        c.drawString(MARGIN, 10 * mm, f"{FIRM}  ·  Illustrative only, not guaranteed. Figures in today's money.")
        c.restoreState()
    return draw


# --------------------------------------------------------------------------- building blocks
def client_names(plan) -> str:
    """Both clients' names for a joint case, e.g. "Alan & Beth Smith"."""
    c, p = plan.client, plan.partner
    if not p:
        return c.name
    cs, ps = c.name.split(), p.name.split()
    if len(cs) > 1 and len(ps) > 1 and cs[-1] == ps[-1]:
        return f"{' '.join(cs[:-1])} & {' '.join(ps[:-1])} {cs[-1]}"
    return f"{c.name} & {p.name}"


def _table(rows, widths, st, header_rows=1, right_from=1, zebra=True, font_pt=TABLE_PT, total_row=False):
    """A styled table. Columns from ``right_from`` onwards are right-aligned (numbers).
    Header text wraps onto two lines when a column is too narrow for it."""
    head = {a: ParagraphStyle(f"th{a}", fontName="OpenSans-SemiBold", fontSize=font_pt, leading=font_pt + 2,
                              textColor=colors.white, alignment=a) for a in (TA_LEFT, TA_RIGHT)}
    data = []
    for i, row in enumerate(rows):
        out = []
        for j, v in enumerate(row):
            if isinstance(v, (Paragraph, Image, Drawing)):
                out.append(v)
            elif i < header_rows and v != "" and widths and j < len(widths) and \
                    stringWidth(str(v), "OpenSans-SemiBold", font_pt) > widths[j] - 8:
                align = TA_RIGHT if right_from is not None and j >= right_from else TA_LEFT
                out.append(Paragraph(str(v), head[align]))
            else:
                out.append(str(v))
        data.append(out)
    t = Table(data, colWidths=widths, repeatRows=header_rows)
    style = [
        ("FONT", (0, 0), (-1, -1), "OpenSans", font_pt),
        ("FONT", (0, 0), (-1, header_rows - 1), "OpenSans-SemiBold", font_pt),
        ("TEXTCOLOR", (0, 0), (-1, header_rows - 1), colors.white),
        ("BACKGROUND", (0, 0), (-1, header_rows - 1), BURGUNDY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, header_rows), (-1, -1), 0.25, RULE),
    ]
    if right_from is not None:
        style.append(("ALIGN", (right_from, 0), (-1, -1), "RIGHT"))
    if zebra:
        for r in range(header_rows, len(data)):
            if (r - header_rows) % 2 == 1:
                style.append(("BACKGROUND", (0, r), (-1, r), LIGHT))
    if total_row:
        style += [("FONT", (0, -1), (-1, -1), "OpenSans-Bold", font_pt),
                  ("LINEABOVE", (0, -1), (-1, -1), 0.8, GOLD), ("BACKGROUND", (0, -1), (-1, -1), colors.white)]
    t.setStyle(TableStyle(style))
    return t


def _kpis(data: ReportData, st, width) -> Table:
    figs = data.key_figures()
    cells = [[Paragraph(label, st["kpi_label"]), Paragraph(value, st["kpi_value"])] for label, value in figs]
    per_row = 2
    grid = []
    for i in range(0, len(cells), per_row):
        chunk = cells[i:i + per_row]
        while len(chunk) < per_row:
            chunk.append(None)
        grid.append([[c[0], c[1]] if c else "" for c in chunk])
    t = Table(grid, colWidths=[width / per_row] * per_row)
    t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "OpenSans", TABLE_PT),
                           ("BACKGROUND", (0, 0), (-1, -1), LIGHT), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                           ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.white),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def _age_labels(ages: list[int]) -> list[str]:
    return [str(a) if (a % 5 == 0 or i == 0) else "" for i, a in enumerate(ages)]


LEGEND_COL = 125  # points per legend entry


def _bar_chart(width, height, ages, series: list[tuple[str, list[float]]], title: str,
               markers: dict[int, str] | None = None) -> Drawing:
    n_rows = -(-len(series) // max(1, int((width - 45) // LEGEND_COL))) if series else 1
    extra = (n_rows - 1) * 11
    d = Drawing(width, height + extra)
    chart = VerticalBarChart()
    chart.x, chart.y = 45, 40 + extra
    chart.width, chart.height = width - 60, height - 75
    chart.data = [vals for _, vals in series] or [[0] * len(ages)]
    chart.categoryAxis.style = "stacked"
    chart.categoryAxis.categoryNames = _age_labels(ages)
    chart.categoryAxis.labels.fontName = "OpenSans"
    chart.categoryAxis.labels.fontSize = 7
    chart.categoryAxis.labels.dy = -2
    chart.categoryAxis.strokeColor = GREY
    chart.valueAxis.valueMin = 0
    chart.valueAxis.labels.fontName = "OpenSans"
    chart.valueAxis.labels.fontSize = 7
    chart.valueAxis.labelTextFormat = lambda v: f"£{v / 1000:,.0f}k" if v else "£0"
    chart.valueAxis.gridStrokeColor = RULE
    chart.valueAxis.gridStrokeWidth = 0.3
    chart.valueAxis.visibleGrid = True
    chart.valueAxis.strokeColor = GREY
    chart.barLabels.fontName = "OpenSans"
    chart.barSpacing = 0.5
    chart.groupSpacing = 1
    for i in range(len(chart.data)):
        chart.bars[i].fillColor = SERIES[i % len(SERIES)]
        chart.bars[i].strokeColor = None
    d.add(chart)
    d.add(String(45, height + extra - 14, title, fontName="OpenSans-SemiBold", fontSize=9, fillColor=GREY))
    if markers:
        # Mark the years with life events, so they show on the timeline.
        n = len(ages)
        step = chart.width / max(n, 1)
        for i, a in enumerate(ages):
            if a in markers:
                x = chart.x + step * (i + 0.5)
                top = chart.y + chart.height + 3
                d.add(Polygon([x - 3, top + 5, x + 3, top + 5, x, top], fillColor=BURGUNDY, strokeColor=None))
    # The legend wraps onto as many rows as it needs, below the chart.
    per_row = max(1, int((width - 45) // LEGEND_COL))
    n_rows = -(-len(series) // per_row) if series else 1
    for i, (name, _) in enumerate(series):
        col, row = i % per_row, i // per_row
        x, y = 45 + col * LEGEND_COL, 4 + (n_rows - 1 - row) * 11
        d.add(Rect(x, y, 6, 6, fillColor=SERIES[i % len(SERIES)], strokeColor=None))
        label = name if len(name) <= 30 else name[:29] + "…"
        d.add(String(x + 10, y, label, fontName="OpenSans", fontSize=7, fillColor=colors.black))
    return d


# --------------------------------------------------------------------------- sections
def _cover(data: ReportData, st, width):
    out = [Spacer(1, 35 * mm), Image(str(LOGO), 70 * mm, 70 * mm), Spacer(1, 18 * mm),
           Paragraph("Financial Forecast", st["cover_title"]),
           Paragraph(f"Prepared for {client_names(data.plan)}", st["cover"]),
           Paragraph(f"Plan: {data.plan.name}", st["cover"]),
           Paragraph(data.basis_label, st["cover"]),
           Paragraph(f"Prepared {data.prepared.day} {data.prepared:%B %Y}", st["cover"]),
           Spacer(1, 45 * mm),
           Paragraph(f"{FIRM}. This report is an illustration based on the assumptions shown inside. "
                     "It is not a guarantee of future values.", st["cover"])]
    return out


def _summary(data: ReportData, st, width):
    f = data.forecast
    run_out = f.assets_depletion_age()
    if run_out is None:
        headline = (f"Based on the assumptions in this report, your savings last throughout the plan to age "
                    f"{f.final_age}, ending at <b>{money(f.final_savings)}</b> in today's money.")
    else:
        headline = (f"Based on the assumptions in this report, your savings are forecast to run out at "
                    f"<b>age {run_out}</b>. After that, spending would need to be met from other sources.")
    # Total assets come first: savings, plus property less any mortgage.
    ages = [r.age for r in f.rows]
    series = data.asset_series()
    title = "Total assets at the end of each year, by age" + (
        "" if data.assets_view == "total" else (" and type" if data.assets_view == "type" else " and account"))
    if data.plan.assets:
        title += " (property less mortgages)"
    return [Paragraph("Summary", st["h1"]), Paragraph(headline, st["body"]), Spacer(1, 4),
            _bar_chart(width, 80 * mm, ages, series, title), Spacer(1, 6),
            _kpis(data, st, width), Spacer(1, 10),
            Paragraph("All figures are in today's money: future amounts have been reduced by the assumed rate of "
                      "inflation so they can be compared with prices now.", st["body"])]


def _assumptions(data: ReportData, st, width):
    p, a = data.plan, data.plan.assumptions
    c = p.client
    rules = a.tax_rules
    rows = [["Assumption", "Value"],
            ["Client", f"{c.name}, born {c.date_of_birth.day} {c.date_of_birth:%B %Y} (age {data.age_now})"],
            *([["Partner", f"{p.partner.name}, born {p.partner.date_of_birth.day} {p.partner.date_of_birth:%B %Y}"
                + (f", planned retirement age {p.partner.retirement_age}" if p.partner.retirement_age else "")]]
              if p.partner and p.partner.date_of_birth else []),
            ["Forecast basis", data.basis_text],
            ["Plan runs", f"From {p.start_date.day} {p.start_date:%b %Y} to age {a.end_age}"
                          + ("; the first year runs to your next birthday" if getattr(a, "part_first_year", True)
                             else "; each year is a whole year from the start date")],
            ["Inflation", pct(a.inflation, 1) + " a year"],
            ["Investment return scenario", a.return_scenario.capitalize()],
            ["Income tax", f"{rules.tax_year} rules, {'Scottish' if c.scottish_taxpayer else 'rest of UK'} rates; "
                           f"thresholds frozen until April {rules.frozen_until}"],
            ["Pension lump sum allowance", money(rules.lump_sum_allowance) + " (frozen)"]]
    if c.state_pension_age:
        rows.append(["State Pension age", str(c.state_pension_age)])
    if c.retirement_age:
        rows.append(["Planned retirement age", str(c.retirement_age)])
    out = [Paragraph("About you and our assumptions", st["h1"]),
           _table(rows, [width * 0.38, width * 0.62], st, right_from=None)]
    used = sorted({str(pt.atr) for pt in p.pots if pt.atr is not None})
    if a.atr_returns and used:
        r = [["Attitude to risk", "Lower", "Central", "Upper"]]
        for k in used:
            row = a.atr_returns.get(k)
            if row:
                r.append([f"{k} – {row['label']}", pct(row["lower"], 1), pct(row["central"], 1), pct(row["upper"], 1)])
        inc = included_text(p)
        out += [Paragraph("Assumed investment returns by attitude to risk", st["h2"]),
                Paragraph(f"This report uses the <b>{a.return_scenario}</b> return for each attitude to risk."
                          + (f" These returns already include {inc}, but not our adviser charge."
                             if inc and "adviser" not in a.atr_net_of else
                             (f" These returns already include {inc}." if inc else " These returns are before charges.")),
                          st["body"]),
                _table(r, [width * 0.46] + [width * 0.18] * 3, st)]
    return out


def included_text(plan) -> str:
    """e.g. "fund charges, DFM fees, transaction costs and platform charges"."""
    names = {"fmc": "fund charges", "dfm": "DFM fees", "transaction": "transaction costs",
             "platform": "platform charges", "adviser": "adviser charges", "other": "other charges"}
    items = [names.get(k, k) for k in ["fmc", "dfm", "transaction", "platform", "adviser", "other"]
             if k in (getattr(plan.assumptions, "atr_net_of", None) or [])]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _investments(data: ReportData, st, width):
    rows = [["Account", "Type", "Value today", "Return basis", "Gross", "Charges", "Net"]]
    pots = data.pot_rows()
    for r in pots:
        charges = pct(r["charges"]) + (f" + {money(r['fixed'])}" if r["fixed"] else "")
        name = r["name"] + (" <font color='#8A1C3D'>*</font>" if r["managed"] else "")
        if r["platform"]:
            name += f"<br/><font size='7' color='#555555'>on {r['platform']}</font>"
        rows.append([Paragraph(name, st["cell"]), r["type"], money(r["value"]),
                     Paragraph(r["basis"], st["cell"]), pct(r["gross"]), charges, pct(r["net"])])
    rows.append(["Total", "", money(sum(r["value"] for r in pots)), "", "", "", ""])
    widths = [w * width for w in (0.2, 0.15, 0.13, 0.22, 0.09, 0.12, 0.09)]
    t = _table(rows, widths, st, right_from=None, total_row=True)
    t.setStyle(TableStyle([("ALIGN", (2, 0), (2, -1), "RIGHT"), ("ALIGN", (4, 0), (-1, -1), "RIGHT")]))
    inc = included_text(data.plan)
    out = [Paragraph("Your savings and investments", st["h1"]),
           Paragraph("Gross is the assumed return. Net is the return after the percentage charges taken from the "
                     "account. Any fixed annual fee is taken in addition."
                     + (f" Where the return comes from the attitude to risk table it already includes {inc}, so "
                        "those are not taken off again." if inc else ""), st["body"]), t]
    if any(r["managed"] for r in pots):
        out.append(Paragraph("* Managed by us: our ongoing adviser fee applies, and our initial fee if the account is "
                             "being transferred to us. Other accounts don't pay our fees.", st["small"]))
    ages = [r.age for r in data.forecast.rows]
    series = [(p.name, [r.pots[p.id].closing for r in data.forecast.rows]) for p in data.plan.pots]
    markers = {e["age"]: e["name"] for e in data.event_timeline()}
    out += [Spacer(1, 10), _bar_chart(width, 80 * mm, ages, series, "Savings at the end of each year, by age", markers)]
    if markers:
        out.append(Paragraph("Triangles above the bars mark years with a life event.", st["small"]))
    return out


def _property(data: ReportData, st, width):
    if not data.plan.assets:
        return []
    rows = [["Property / asset", "Type", "Value", "Share", "Your share", "Growth", "Plans"]]
    items = data.asset_rows()
    for r in items:
        rows.append([Paragraph(r["name"], st["cell"]), Paragraph(r["kind"], st["cell"]), money(r["value"]),
                     pct(r["share"], 0), money(r["value"] * r["share"]), Paragraph(r["growth"], st["cell"]),
                     Paragraph(r["plans"] or "–", st["cell"])])
    rows.append(["Total", "", "", "", money(sum(r["value"] * r["share"] for r in items)), "", ""])
    widths = [w * width for w in (0.2, 0.14, 0.12, 0.07, 0.12, 0.12, 0.23)]
    t = _table(rows, widths, st, right_from=None, total_row=True)
    t.setStyle(TableStyle([("ALIGN", (2, 0), (4, -1), "RIGHT")]))
    f = data.forecast
    ages = [r.age for r in f.rows]
    series = [("Savings and investments", [max(0.0, r.savings_end) for r in f.rows])]
    series += [(x.name, [r.assets[x.id].closing for r in f.rows]) for x in data.plan.assets]
    out = [CondPageBreak(110 * mm), Paragraph("Your property and other assets", st["h1"]),
           Paragraph("These are not drawn on to pay for spending in the forecast, but they are part of your wealth "
                     "and your estate. Values are in today's money; any mortgage is taken off for net worth.",
                     st["body"]), t, Spacer(1, 10),
           _bar_chart(width, 75 * mm, ages, series, "Net worth: savings plus property, by age")]
    if any(r.liabilities for r in f.rows):
        out.append(Paragraph("The chart shows gross values; outstanding mortgages are deducted in the net worth "
                             "column of the year-by-year table.", st["small"]))
    return out


def _charges(data: ReportData, st, width):
    out = [CondPageBreak(90 * mm), Paragraph("Charges and their impact", st["h1"]),
           Paragraph("Ongoing charges are taken each year as a percentage of the account's current value, so they "
                     "rise and fall with the value of your investments. Fixed fees are a set amount each year.",
                     st["body"])]
    rows = [["Account", "Charge", "Rate", "Fixed fee", "First year", "Whole plan"]]
    items = data.charge_rows()
    for r in items:
        rows.append([Paragraph(r["pot"], st["cell"]), Paragraph(r["charge"], st["cell"]), r["rate"], r["fixed"],
                     money(r["year1"]), money(r["total"])])
    if items:
        rows.append(["Total", "", "", "", money(sum(r["year1"] for r in items)),
                     money(sum(r["total"] for r in items))])
        widths = [w * width for w in (0.2, 0.32, 0.1, 0.1, 0.13, 0.15)]
        out.append(_table(rows, widths, st, right_from=2, total_row=True))
    else:
        out.append(Paragraph("No ongoing charges have been entered for this plan.", st["body"]))
    one_off = data.plan.one_off_charges
    if one_off:
        r2 = [["One-off charge", "Account", "Rate", "At age"]]
        for c in one_off:
            r2.append([c.name, data.pot_name(c.pot_id), pct(c.rate), str(c.age)])
        out += [Paragraph("One-off charges", st["h2"]),
                _table(r2, [width * 0.4, width * 0.3, width * 0.15, width * 0.15], st, right_from=2)]
    impact = data.charges_impact()
    total = data.forecast.totals()["charges"]
    out += [Paragraph("Impact of charges", st["h2"]),
            Paragraph(f"Over the whole plan, charges total <b>{money(total)}</b> in today's money. Because "
                      f"money taken in charges no longer grows, the forecast without any charges would end with "
                      f"<b>{money(data.no_charges.final_savings)}</b> at age {data.forecast.final_age}, which is "
                      f"<b>{money(impact)}</b> more than the forecast with charges "
                      f"({money(data.forecast.final_savings)}).", st["body"])]
    nc_out = data.no_charges.assets_depletion_age()
    wc_out = data.forecast.assets_depletion_age()
    if nc_out != wc_out:
        out.append(Paragraph(f"Without charges, savings would {'last throughout the plan' if nc_out is None else f'run out at age {nc_out}'}"
                             f" rather than {'lasting throughout' if wc_out is None else f'running out at age {wc_out}'}.",
                             st["body"]))
    return out


def _income_spending(data: ReportData, st, width):
    out = [PageBreak(), Paragraph("Income, spending and life events", st["h1"])]
    if data.plan.incomes:
        rows = [["Income", "Type", "Amount", "When", "Increases", "Taxable"]]
        for r in data.income_rows():
            rows.append([Paragraph(r["name"], st["cell"]), r["kind"], f"{money(r['amount'])} {r['freq']}",
                         Paragraph(r["when"], st["cell"]), Paragraph(r["escalation"], st["cell"]), r["taxable"]])
        out += [Paragraph("Income", st["h2"]),
                _table(rows, [w * width for w in (0.22, 0.16, 0.18, 0.2, 0.15, 0.09)], st, right_from=None)]
    if data.plan.expenses:
        rows = [["Spending", "Category", "Amount", "When", "Increases"]]
        for r in data.expense_rows():
            rows.append([Paragraph(r["name"], st["cell"]), r["category"], f"{money(r['amount'])} {r['freq']}",
                         Paragraph(r["when"], st["cell"]), Paragraph(r["escalation"], st["cell"])])
        out += [Paragraph("Spending", st["h2"]),
                _table(rows, [w * width for w in (0.3, 0.15, 0.2, 0.2, 0.15)], st, right_from=None)]
    if data.plan.contributions:
        rows = [["Contribution", "Into", "Amount", "When", "Paid by"]]
        for r in data.contribution_rows():
            rows.append([Paragraph(r["name"], st["cell"]), Paragraph(r["pot"], st["cell"]),
                         f"{money(r['amount'])} {r['freq']}", Paragraph(r["when"], st["cell"]), r["source"]])
        out += [Paragraph("Contributions", st["h2"]),
                _table(rows, [w * width for w in (0.24, 0.2, 0.18, 0.2, 0.18)], st, right_from=None)]
    if data.plan.withdrawals:
        rows = [["Scheduled withdrawal", "From", "Amount", "Basis", "Method", "When"]]
        for r in data.withdrawal_rows():
            rows.append([Paragraph(r["name"], st["cell"]), Paragraph(r["pot"], st["cell"]),
                         f"{money(r['amount'])} {r['freq']}", r["basis"], Paragraph(r["method"], st["cell"]),
                         Paragraph(r["when"], st["cell"])])
        out += [Paragraph("Scheduled withdrawals and retirement income", st["h2"]),
                _table(rows, [w * width for w in (0.2, 0.16, 0.16, 0.13, 0.17, 0.18)], st, right_from=None)]
    if data.plan.events:
        rows = [["Life event", "Type", "Amount", "When", "Increases", "Paid from"]]
        for r in data.event_rows():
            rows.append([Paragraph(r["name"], st["cell"]), r["kind"], f"{money(r['amount'])} {r['freq']}",
                         Paragraph(r["when"], st["cell"]), Paragraph(r["escalation"], st["cell"]),
                         Paragraph(r["pot"], st["cell"])])
        out += [Paragraph("Life events", st["h2"]),
                _table(rows, [w * width for w in (0.2, 0.14, 0.17, 0.17, 0.14, 0.18)], st, right_from=None)]
        timeline = data.event_timeline()
        if timeline:
            rows = [["Age", "Year", "Event", "Cost", "From account", "From cashflow"]]
            for e in timeline:
                rows.append([str(e["age"]), str(e["year"]), Paragraph(e["name"], st["cell"]), money(e["amount"]),
                             money(e["from_pot"]), money(e["from_cashflow"])])
            out += [Paragraph("Life event timeline", st["h2"]),
                    _table(rows, [w * width for w in (0.08, 0.1, 0.32, 0.16, 0.17, 0.17)], st, right_from=3)]
    # Where the money comes from each year.
    rows_ = data.forecast.rows
    ages = [r.age for r in rows_]
    series = [("Income (before tax)", [max(0.0, r.total_income) for r in rows_]),
              ("Scheduled withdrawals", [max(0.0, r.net_withdrawals) for r in rows_]),
              ("Drawn to cover spending", [max(0.0, r.drawn_for_shortfall_net) for r in rows_])]
    markers = {e["age"]: e["name"] for e in data.event_timeline()}
    out += [CondPageBreak(85 * mm), Spacer(1, 6),
            _bar_chart(width, 80 * mm, ages, series, "Where the money comes from each year, by age", markers)]
    return out


def _tax(data: ReportData, st, width):
    f = data.forecast
    t = f.totals()
    out = [PageBreak(), Paragraph("Income tax and tax-free cash", st["h1"]),
           Paragraph(f"Over the plan, income tax totals <b>{money(t['income_tax'])}</b> and tax-free cash taken "
                     f"from pensions totals <b>{money(t['tax_free_cash'])}</b>. Tax is worked out on all of a person's "
                     f"taxable income together, including salary, State Pension, other pensions and rent, so pension "
                     f"withdrawals can fall into a higher band when other income is high.", st["body"])]
    if t["ni"] > 0.5:
        out.append(Paragraph(
            f"National Insurance on earnings totals <b>{money(t['ni'])}</b>. It is paid on salary and "
            f"self-employed profits until State Pension age.", st["body"]))
    if t["cgt"]:
        out.append(Paragraph(
            f"Selling investments in general investment accounts realises gains totalling "
            f"<b>{money(sum(r.capital_gains for r in f.rows))}</b> over the plan, with Capital Gains Tax of "
            f"<b>{money(t['cgt'])}</b>. Each year's gains above the annual exempt amount are taxed at "
            f"{pct(data.plan.assumptions.tax_rules.cgt_basic_rate, 0)} within the unused basic rate band and "
            f"{pct(data.plan.assumptions.tax_rules.cgt_higher_rate, 0)} above it.", st["body"]))
    couple = data.plan.partner is not None
    flat_by_row = [r.tax_paid - r.income_tax - r.cgt - r.national_insurance for r in f.rows]
    flat_total = sum(flat_by_row)
    if flat_total > 0.5:
        flat_pots = [p for p in data.plan.pots if p.tax_mode == "flat" and p.tax_rate > 0]
        rates = ", ".join(f"{p.name} {pct(p.tax_rate, 0)}" for p in flat_pots[:6]) + ("…" if len(flat_pots) > 6 else "")
        out.append(Paragraph(
            f"Some accounts are taxed at a flat rate on what is taken out instead of through the income tax "
            f"bands ({rates}). Tax at these flat rates totals <b>{money(flat_total)}</b> over the plan. It is "
            f"shown in the Flat-rate tax column below and included in the Tax column of the year-by-year "
            f"cashflow.", st["body"]))
    has_flat = flat_total > 0.5
    people = list(f.rows[0].tax_by_person) if f.rows else ["client"]
    names = {who: (f.rows[0].tax_by_person[who]["name"] if f.rows else who) for who in people}
    if couple:
        out.append(Paragraph(
            "Spending is recorded for the household, so the cashflow uses household income and tax. "
            "Each person is taxed separately on their own income, with their own personal allowance and "
            "bands; joint income and joint accounts are split equally between them. The household tax is "
            "the total of the two.", st["body"]))
    first = next((r for r in f.rows if any(p["bands"] for p in r.tax_by_person.values())), None)
    if first:
        out.append(Paragraph(f"How the tax is worked out at age {first.age}", st["h2"]))
        for who in people:
            pt = first.tax_by_person[who]
            if not pt["bands"]:
                continue
            rows = [["Band", "Rate", "Income in band", "Tax"]]
            for name, rate, amount, tax in pt["bands"]:
                rows.append([name, pct(rate, 0), money(amount), money(tax)])
            rows.append(["Total", "", money(sum(b[2] for b in pt["bands"])), money(pt["income_tax"])])
            who_txt = f"{pt['name']}: taxable" if couple else "Taxable"
            out += [Paragraph(f"{who_txt} income {money(pt['taxable_income'])}. Amounts above the personal "
                              f"allowance fall into these bands:", st["body"]),
                    _table(rows, [width * 0.35, width * 0.15, width * 0.25, width * 0.25], st, right_from=1,
                           total_row=True)]
    if couple:
        first_names = [names[w].split()[0] if names[w] else w for w in people]
        rows = [["Age", "Year", "Household taxable income", "Household income tax",
                 *[f"{n}'s tax" for n in first_names], "Tax-free cash"]]
    else:
        rows = [["Age", "Year", "Taxable income", "Income tax", "Tax-free cash", "Effective rate"]]
    if has_flat:
        rows[0].insert(4 + (len(people) if couple else 0), "Flat-rate tax")
    for n_row, r in enumerate(f.rows):
        if r.taxable_income <= 0 and r.tax_free_cash <= 0 and r.tax_paid <= 0:
            continue
        if couple:
            rows.append([str(r.age), str(r.year), money(r.taxable_income), money(r.income_tax),
                         *[money(r.tax_by_person[w]["income_tax"]) for w in people], money(r.tax_free_cash)])
        else:
            eff = r.income_tax / r.taxable_income if r.taxable_income else 0.0
            rows.append([str(r.age), str(r.year), money(r.taxable_income), money(r.income_tax),
                         money(r.tax_free_cash), pct(eff, 1)])
        if has_flat:
            rows[-1].insert(4 + (len(people) if couple else 0), money(flat_by_row[n_row]))
    if len(rows) > 1:
        if couple:
            rows.append(["Total", "", money(sum(r.taxable_income for r in f.rows)), money(t["income_tax"]),
                         *[money(sum(r.tax_by_person[w]["income_tax"] for r in f.rows)) for w in people],
                         money(t["tax_free_cash"])])
            widths = [0.08, 0.08, 0.18, 0.16, *([0.36 / len(people)] * len(people)), 0.14]
        else:
            rows.append(["Total", "", money(sum(r.taxable_income for r in f.rows)), money(t["income_tax"]),
                         money(t["tax_free_cash"]), ""])
            widths = [0.1, 0.1, 0.22, 0.2, 0.2, 0.18]
        if has_flat:
            at = 4 + (len(people) if couple else 0)
            rows[-1].insert(at, money(flat_total))
            widths.insert(at, 0.16)
            widths = [w / sum(widths) for w in widths]
        out += [Paragraph("Tax year by year", st["h2"]),
                _table(rows, [w * width for w in widths], st, right_from=0, total_row=True)]
    return out


def _scenarios(data: ReportData, st, width):
    if not data.scenarios:
        return []
    rows = [["Scenario", "Savings at end", "Money runs out", "Income tax", "Charges"]]
    for r in data.scenario_rows():
        rows.append([Paragraph(r["name"], st["cell"]), money(r["final"]),
                     "Never" if r["runs_out"] is None else f"Age {r['runs_out']}", money(r["income_tax"]),
                     money(r["charges"])])
    return [CondPageBreak(60 * mm), Paragraph("Comparing scenarios", st["h1"]),
            Paragraph("The same plan with different assumptions or events, to show how sensitive the forecast "
                      "is to them.", st["body"]),
            _table(rows, [w * width for w in (0.36, 0.17, 0.17, 0.15, 0.15)], st)]


YEAR_COLUMNS = [
    ("Year", lambda r: str(r.year)), ("Age", lambda r: str(r.age)),
    ("Savings at start", lambda r: money(r.savings_start)),
    ("Income", lambda r: money(r.total_income)),
    ("Scheduled withdrawals", lambda r: money(r.net_withdrawals)),
    ("Drawn for spending", lambda r: money(r.drawn_for_shortfall_net)),
    ("Spending", lambda r: money(r.total_expenses - r.event_costs)),
    ("Life events", lambda r: money(r.event_costs)),
    ("Contri-butions", lambda r: money(r.total_contributions)),
    ("Charges", lambda r: money(r.total_charges)),
    ("Tax", lambda r: money(r.tax_paid)),
    ("Tax-free cash", lambda r: money(r.tax_free_cash)),
    ("Savings at end", lambda r: money(r.savings_end)),
]


def _year_table(data: ReportData, st, width):
    cols = YEAR_COLUMNS + ([("Property less mortgage", lambda r: money(r.asset_value - r.liabilities)),
                            ("Net worth", lambda r: money(r.net_worth))] if data.plan.assets else [])
    head_style = ParagraphStyle("yh", parent=st["cell"], fontName="OpenSans-SemiBold", fontSize=WIDE_TABLE_PT,
                                leading=WIDE_TABLE_PT * 1.2, textColor=colors.white, alignment=TA_RIGHT)
    rows = [[Paragraph(name.replace("-", ""), head_style) for name, _ in cols]]
    for r in data.forecast.rows:
        rows.append([fn(r) for _, fn in cols])
    widths = [0.055, 0.04] + [(1 - 0.095) / (len(cols) - 2)] * (len(cols) - 2)
    t = _table(rows, [w * width for w in widths], st, right_from=0, font_pt=WIDE_TABLE_PT)
    return [Paragraph("Year-by-year cashflow", st["h1"]),
            Paragraph("Each plan year runs from one birthday to the next; the first year is a part year. "
                      "Spending excludes life events, which are shown separately.", st["body"]), t]


def _important(st):
    text = [
        "This forecast is an illustration only. It is based on the information you have given us and on the "
        "assumptions shown in this report, including investment returns, charges, inflation and tax rules. "
        "Actual returns, inflation and tax rules will differ and the value of investments can fall as well as "
        "rise, so the outcome is not guaranteed.",
        "Figures are shown in today's money. Tax is calculated using the current UK income tax rules described in "
        "the assumptions, with Capital Gains Tax on general investment accounts; National Insurance, Inheritance "
        "Tax and dividend or savings-income "
        "tax rates are not included.",
        "This report should be read together with our advice. Please contact us before acting on it.",
    ]
    return [CondPageBreak(60 * mm), Paragraph("Important information", st["h1"])] + [Paragraph(t, st["body"]) for t in text]


# --------------------------------------------------------------------------- entry point
def render_pdf(data: ReportData) -> bytes:
    _register_fonts()
    st = _styles()
    buf = BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=26 * mm,
                          bottomMargin=20 * mm, initialFontName="OpenSans", initialFontSize=BODY_PT,
                          title=f"Financial forecast – {client_names(data.plan)}",
                          author=FIRM, subject=data.plan.name)
    pw, ph = A4
    lw, lh = landscape(A4)
    furniture = _furniture(client_names(data.plan), f"{data.prepared.day} {data.prepared:%B %Y}")
    doc.addPageTemplates([
        PageTemplate("cover", [Frame(MARGIN, MARGIN, pw - 2 * MARGIN, ph - 2 * MARGIN, id="c")], pagesize=A4),
        PageTemplate("portrait", [Frame(MARGIN, 20 * mm, pw - 2 * MARGIN, ph - 46 * mm, id="p")],
                     onPage=furniture, pagesize=A4),
        PageTemplate("landscape", [Frame(MARGIN, 20 * mm, lw - 2 * MARGIN, lh - 46 * mm, id="l")],
                     onPage=furniture, pagesize=landscape(A4)),
    ])
    width = pw - 2 * MARGIN
    story = _cover(data, st, width)
    story += [NextPageTemplate("portrait"), PageBreak()]
    story += _summary(data, st, width)
    story += _assumptions(data, st, width)
    story += [PageBreak()] + _investments(data, st, width)
    story += _property(data, st, width)
    story += _charges(data, st, width)
    story += _income_spending(data, st, width)
    story += _tax(data, st, width)
    story += _scenarios(data, st, width)
    story += [NextPageTemplate("landscape"), PageBreak()]
    story += _year_table(data, st, lw - 2 * MARGIN)
    story += [NextPageTemplate("portrait"), PageBreak()]
    story += _important(st)
    doc.build(story, canvasmaker=_NumberedCanvas)
    return buf.getvalue()
