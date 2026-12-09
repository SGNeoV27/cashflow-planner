"""Inheritance tax scenario report (PDF).

One report compares several plans (the Baseline and its scenarios) on the same
IHT settings: a summary table and chart, then a page per scenario with the
second-death (or single) calculation and the asset-by-asset breakdown. Where a
scenario includes lifetime gifts and the estate is valued now, each figure is
shown for death more than 7 years after the gifts and for death within 7 years.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from io import BytesIO

from reportlab.graphics.charts.barcharts import HorizontalBarChart
from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, Image, KeepTogether, NextPageTemplate,
                                PageBreak, PageTemplate, Paragraph, Spacer, TableStyle)

from cashflow_engine import Plan, project
from cashflow_engine.engine import age_on
from cashflow_engine.iht import GIFT_TYPES, PLANNING, IHTResult, iht_by_age, iht_valuation
from cashflow_engine.models import LEFT_TO, IHTSettings

from .pdf import (BURGUNDY, FIRM, GOLD, GREY, LOGO, MARGIN, RULE, SERIES, _furniture, _NumberedCanvas,
                  _register_fonts, _styles, _table)


def gbp(x: float) -> str:
    """Pounds and pence, as in the firm's IHT reports."""
    return f"-£{abs(x):,.2f}" if x < -0.004 else f"£{abs(x):,.2f}"


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def long_date(d: date) -> str:
    return f"{_ordinal(d.day)} {d:%B %Y}"


def client_names(plan: Plan) -> str:
    c, p = plan.client, plan.partner
    if not p:
        return c.name
    cs, ps = c.name.split(), p.name.split()
    if len(cs) > 1 and len(ps) > 1 and cs[-1] == ps[-1]:
        return f"{cs[0]} & {ps[0]} {cs[-1]}"
    return f"{c.name} & {p.name}"


def first_names(plan: Plan) -> str:
    c, p = plan.client, plan.partner
    return f"{c.name.split()[0]} and {p.name.split()[0]}" if p else c.name.split()[0]


@dataclass
class IHTReportData:
    plans: list[Plan]
    results: list[IHTResult]
    settings: IHTSettings
    prepared: date = field(default_factory=date.today)
    adviser: str | None = None
    by_age: list[tuple[int, float]] = field(default_factory=list)  # IHT on the first plan at each age

    @property
    def base(self) -> Plan:
        return self.plans[0]

    def labels(self) -> list[str]:
        return [p.name for p in self.plans]

    def after(self, r: IHTResult):
        return r.outcomes[0]

    def within(self, r: IHTResult):
        return r.outcomes[-1]


def build_iht(plans: list[Plan], settings: IHTSettings | None = None, prepared: date | None = None,
              adviser: str | None = None, over_time: bool = True) -> IHTReportData:
    """Value each plan's estate on the same IHT settings (the first plan's, unless given)."""
    s = settings or plans[0].assumptions.iht
    results = [iht_valuation(p, s) for p in plans]
    by_age = iht_by_age(plans[0], s, project(plans[0])) if over_time else []
    return IHTReportData(plans=list(plans), results=results, settings=s, prepared=prepared or date.today(),
                         adviser=adviser, by_age=by_age)


# --------------------------------------------------------------------------- sections
def _cover(d: IHTReportData, st):
    who = client_names(d.base)
    by = f"Created by {d.adviser}" if d.adviser else ""
    return [Spacer(1, 35 * mm), Image(str(LOGO), 70 * mm, 70 * mm), Spacer(1, 16 * mm),
            Paragraph("Inheritance Tax Planning", st["cover_title"]), Paragraph("for", st["cover"]),
            Paragraph(f"<b>{who}</b>", st["cover_title"]),
            *([Paragraph(by, st["cover"])] if by else []), Paragraph(FIRM, st["cover"]),
            Spacer(1, 40 * mm),
            Paragraph(f"{long_date(d.prepared)}. This report is an illustration based on current legislation "
                      "and the assumptions inside. It is not a guarantee.", st["cover"])]


def _intro(d: IHTReportData, st, width):
    r0 = d.results[0]
    names = first_names(d.base)
    when = ("values stay at their " + f"{d.base.start_date:%B %Y}" + " levels with no growth"
            if r0.valuation == "now" else
            f"the estate grows as in the cashflow forecast until the assumed death at age "
            f"{r0.ages['client']}")
    pension_rule = ("under the rules that apply from 6 April 2027, when unused pension funds become part of the "
                    "estate," if r0.pensions_counted else "under the rules before 6 April 2027 (pensions outside "
                    "the estate),")
    out = [Paragraph("Introduction", st["h1"]),
           Paragraph(f"The following report contains an inheritance tax planning forecast for {names}. It "
                     f"analyses your assets in order to illustrate how much of your estate is liable to inheritance "
                     f"tax {pension_rule} and how different planning decisions could change the amount of "
                     "inheritance tax payable.", st["body"]),
           Paragraph(f"Throughout this report several assumptions have been made, including that {when}. In "
                     "reality these figures may change and have a significant impact on the results shown. We "
                     "recommend regularly reviewing the assumptions made in this report.", st["body"]),
           Paragraph("Overview", st["h1"]), Paragraph("Forecasts included:", st["body"])]
    for i, (p, r) in enumerate(zip(d.plans, d.results)):
        desc = f" – {p.description}" if p.description else ""
        out.append(Paragraph(f"- {p.name}{desc}", st["body"]))
    out.append(Paragraph("A forecast in this context is an alternative Inheritance Tax simulation and can be used to "
                         "see how different financial decisions can affect your Inheritance Tax bill."
                         + (" Where a scenario includes lifetime gifts, the result is shown both for death more than "
                            "7 years after the gifts and for death within 7 years."
                            if any(r.has_gift_columns for r in d.results) else ""), st["small"]))
    return out


def _settings(d: IHTReportData, st, width):
    s, r0, p = d.settings, d.results[0], d.base
    basis = "Second death" if r0.basis == "second_death" else "Single estate"
    growth = ("0.00% (values as at the start date)" if r0.valuation == "now"
              else f"As the cashflow forecast (inflation {p.assumptions.inflation * 100:.2f}%)")
    rows = [["Forecast start date", f"{p.start_date.day} {p.start_date:%b %Y}"],
            ["Assumed growth / CPI", growth], ["Basis", basis],
            ["Pensions in the estate", f"From {s.pensions_from.day} {s.pensions_from:%b %Y}"
             + ("" if r0.pensions_counted else " (not counted at this date)")]]
    out = [PageBreak(), Paragraph("Forecast: IHT scenarios", st["h1"]),
           _table([["Setting", ""], *rows], [width * 0.55, width * 0.45], st, right_from=1)]
    people = [("client", p.client)] + ([("partner", p.partner)] if p.partner else [])
    for who, person in people:
        prev = s.transferred_nrb if who == "client" else 0.0
        age = r0.ages.get(who)
        out += [Spacer(1, 8),
                _table([[person.name, ""], ["Assumed age at death", f"{age} ({r0.death_date.year})"],
                        ["Has a previously deceased spouse?", "Yes" if prev else "No"]],
                       [width * 0.55, width * 0.45], st, right_from=1)]
    nrb, rnrb = s.nil_rate_band, s.residence_nil_rate_band
    will = lambda k: LEFT_TO.get(k, k).lower()
    if r0.basis == "second_death":
        first = r0.first_death.name if r0.first_death else p.client.name
        out.append(Spacer(1, 8))
        out.append(_table([["Wills", ""], ["First to die (assumed)", first],
                           ["Residue on the first death to", LEFT_TO.get(s.residue_first, s.residue_first)],
                           ["Residue on the second death to", LEFT_TO.get(s.residue_second, s.residue_second)]],
                          [width * 0.55, width * 0.45], st, right_from=1))
        if any(r.first_lines for r in d.results):
            out.append(Paragraph("Where an asset is left to someone other than the surviving spouse, it is taxed on the "
                                 "first death against that person's own nil rate band (and residence nil rate band, "
                                 "for a home left to children). Only the unused share of their bands passes to the "
                                 "survivor.", st["small"]))
        else:
            out.append(Paragraph(f"Everything is assumed to pass to the surviving spouse on first death (spouse "
                                 f"exemption), so both nil rate bands (2 x £{nrb:,.0f}) and both residence nil rate "
                                 f"bands (2 x £{rnrb:,.0f}) are available on second death, subject to the taper for "
                                 f"estates over £{s.taper_threshold:,.0f}.", st["small"]))
    else:
        out.append(Paragraph(f"The residue of the estate is assumed to be left to {will(s.residue_second)}.", st["small"]))
    return out


def _assets(d: IHTReportData, st, width):
    p, r = d.base, d.results[0]
    rows = [["Asset", "Type", "Owned by", "Planning", "Value"]]
    for l in r.lines:
        if l.kind == "debt":
            continue
        planning = ("On first death: " if l.death == "first" else "") + l.label
        rows.append([Paragraph(l.name, st["cell"]), Paragraph(l.category, st["cell"]), Paragraph(l.owner, st["cell"]),
                     Paragraph(planning, st["cell"]), gbp(l.value)])
    debts = sum(l.debt for l in r.lines)
    rows.append(["Total gross assets", "", "", "", gbp(r.total_gross_assets)])
    t = _table(rows, [w * width for w in (0.28, 0.17, 0.17, 0.22, 0.16)], st, right_from=4, total_row=True)
    when = f"{p.start_date:%B %Y}" if r.valuation == "now" else f"{r.death_date:%B %Y} in today's money"
    out = [PageBreak(), Paragraph("Assets included in this forecast", st["h1"]), t,
           Paragraph(f"Values as at {when}." + (f" Debts of {gbp(debts)} (such as mortgages) are deducted."
                                                if debts else ""), st["small"])]
    return out


def _summary(d: IHTReportData, st, width):
    gifts = any(r.has_gift_columns or r.gifts for r in d.results)
    base_after = d.after(d.results[0]).total_tax
    head = ["Scenario", "Gross estate at death", "Lifetime gifts", "IHT - death after 7 years"]
    if gifts:
        head += ["IHT - death within 7 years"]
    head += [f"Saving vs {d.plans[0].name}" + (" (after 7 yrs)" if gifts else ""),
             "Passing to family" + (" (after 7 yrs)" if gifts else "")]
    hs = st["cell"].clone("hs", textColor=colors.white, fontName="OpenSans-SemiBold")
    rows = [[Paragraph(h, hs) for h in head]]
    for p, r in zip(d.plans, d.results):
        a, w = d.after(r), d.within(r)
        name = f"<b>{p.name}</b>" + (f"<br/>{p.description}" if p.description else "")
        row = [Paragraph(name, st["cell"]), gbp(a.gross_estate), gbp(a.gifts), gbp(a.total_tax)]
        if gifts:
            row.append(gbp(w.total_tax))
        row += [gbp(base_after - a.total_tax), gbp(a.passing_to_family)]
        rows.append(row)
    n = len(head)
    widths = [0.24] + [(1 - 0.24) / (n - 1)] * (n - 1)
    out = [PageBreak(), Paragraph("Summary of scenarios", st["h1"]),
           _table(rows, [w * width for w in widths], st, right_from=1), Spacer(1, 8),
           Paragraph("Estimated IHT liability by scenario", st["h2"]), _hbar(d, width, gifts)]
    no_gift = [p.name for p, r in zip(d.plans, d.results) if not r.gifts]
    if gifts and no_gift:
        out.append(Paragraph(f"{', '.join(no_gift)} include{'s' if len(no_gift) == 1 else ''} no lifetime gifts, so "
                             "the result is the same whether death is before or after 7 years.", st["small"]))
    out.append(Paragraph("\"Passing to family\" is the estate plus lifetime gifts, less IHT (and less anything left "
                         "to a spouse or charity). Pension money used to buy an annuity is turned into income and is "
                         "not passed on.", st["small"]))
    return out


def _hbar(d: IHTReportData, width, gifts: bool) -> Drawing:
    n = len(d.results)
    height = 30 + n * (22 if gifts else 14) + 30
    dr = Drawing(width, height)
    ch = HorizontalBarChart()
    ch.x, ch.y, ch.width, ch.height = 70, 30, width - 90, height - 45
    after = [d.after(r).total_tax for r in reversed(d.results)]
    within = [d.within(r).total_tax for r in reversed(d.results)]
    ch.data = [after, within] if gifts else [after]
    ch.categoryAxis.categoryNames = [p.name[:14] for p in reversed(d.plans)]
    ch.categoryAxis.labels.fontName = "OpenSans"
    ch.categoryAxis.labels.fontSize = 7
    ch.valueAxis.valueMin = 0
    ch.valueAxis.labels.fontName = "OpenSans"
    ch.valueAxis.labels.fontSize = 7
    ch.valueAxis.labelTextFormat = lambda v: f"£{v / 1000:,.0f}k"
    ch.valueAxis.visibleGrid = True
    ch.valueAxis.gridStrokeColor = RULE
    ch.valueAxis.gridStrokeWidth = 0.3
    ch.barSpacing = 1
    ch.groupSpacing = 4
    ch.bars[0].fillColor, ch.bars[0].strokeColor = BURGUNDY, None
    if gifts:
        ch.bars[1].fillColor, ch.bars[1].strokeColor = GOLD, None
    dr.add(ch)
    legend = [("IHT - death more than 7 years after gifts", BURGUNDY)] + (
        [("IHT - death within 7 years of gifts", GOLD)] if gifts else [])
    for i, (label, c) in enumerate(legend):
        x = 70 + i * 200
        dr.add(Rect(x, 6, 6, 6, fillColor=c, strokeColor=None))
        dr.add(String(x + 10, 6, label, fontName="OpenSans", fontSize=7))
    return dr


def _scenario_page(d: IHTReportData, i: int, st, width):
    p, r = d.plans[i], d.results[i]
    two = r.has_gift_columns
    base = d.after(d.results[0]).total_tax, d.within(d.results[0]).total_tax
    death = "On Second Death" if r.basis == "second_death" else "On Death"
    labels = [o.label for o in r.outcomes]
    any_gifts = any(o.gifts for o in r.outcomes)
    rows = [[death, *labels]] if two else [[death, ""]]

    def add(label, fn, always=True):
        vals = [fn(o) for o in r.outcomes]
        if always or any(abs(v) > 0.004 for v in vals):
            rows.append([label, *[gbp(v) for v in vals]])

    fd = r.first_death if r.first_death and (r.first_death.to_others + r.first_death.to_charity) > 0.005 else None
    if fd:
        add(f"Left on the First Death ({fd.name}) to Others", lambda o: fd.to_others + fd.to_charity)
        add("IHT on the First Death", lambda o: fd.tax)
    add("Gross Assets in the Estate" + (" on Second Death" if fd else ""), lambda o: o.gross_estate)
    add("Debts (e.g. mortgages)", lambda o: o.debts, always=False)
    if any_gifts:
        add("Lifetime Gifts to Children (PETs)", lambda o: o.gifts)
    add("Pension Used for Annuities (no value on death)", lambda o: o.annuitised)
    add("Left to Spouse or Charity (exempt)", lambda o: o.exempt, always=False)
    add("Business / Agricultural Relief", lambda o: o.reliefs, always=False)
    add("Residential NRB Used", lambda o: o.rnrb_used)
    add("NRB Used by the Estate", lambda o: o.nrb_used_by_estate)
    if any_gifts or any(o.failed_gifts for o in r.outcomes):
        add("NRB Used by Failed Gifts (PET 7-year rule)", lambda o: o.nrb_used_by_gifts)
    add("Remaining Estate Liable to IHT", lambda o: o.taxable_estate)
    add("IHT on the Estate" + (" (36% charity rate)" if any(o.estate_rate < 0.4 for o in r.outcomes) else ""),
        lambda o: o.tax_on_estate)
    if any_gifts or any(o.failed_gifts for o in r.outcomes):
        taper = any(o.taper_applied for o in r.outcomes)
        add("IHT on Failed Gifts" + ("" if taper else " (before taper relief)"), lambda o: o.tax_on_gifts)
    add("IHT To Pay", lambda o: o.total_tax)
    if i > 0:
        add(f"Change vs {d.plans[0].name}", lambda o: o.total_tax - (base[0] if o is r.outcomes[0] else base[1]))
    if two:
        t = _table(rows, [width * 0.5, width * 0.25, width * 0.25], st, right_from=1)
    else:
        t = _table(rows, [width * 0.7, width * 0.3], st, right_from=1)
    t.setStyle(TableStyle([("FONT", (0, len(rows) - (2 if i > 0 else 1)), (-1, len(rows) - (2 if i > 0 else 1)),
                            "OpenSans-Bold", 9)]))
    title = f"{p.name}" + (f" - {p.description}" if p.description else "")
    out = [PageBreak(), Paragraph(title, st["h1"]), t, Spacer(1, 6)]
    # Explanations worked out from the figures.
    a, w = r.outcomes[0], r.outcomes[-1]
    notes = []
    if a.rnrb_lost > 0.5:
        notes.append(f"The estate is over £{d.settings.taper_threshold:,.0f}, so {gbp(a.rnrb_lost)} of the residence "
                     "nil rate band is lost to the taper.")
    if fd:
        notes.append(f"{fd.name} is assumed to die first and leave {gbp(fd.to_others + fd.to_charity)} to people other "
                     f"than their spouse. This uses {gbp(fd.nrb_used)} of their nil rate band"
                     + (f" and {gbp(fd.rnrb_used)} of their residence nil rate band" if fd.rnrb_used else "")
                     + (f", with IHT of {gbp(fd.tax)}" if fd.tax else "")
                     + f". The survivor's estate gets {fd.nrb_passed:.0%} of a second nil rate band and "
                       f"{fd.rnrb_passed:.0%} of a second residence nil rate band.")
    if any(o.estate_rate < 0.4 for o in r.outcomes):
        notes.append("At least 10% of the estate is left to charity, so the rest is taxed at 36%.")
    if not any(l.residence and not l.exempt for l in r.lines):
        notes.append("No home is left to direct descendants, so the residence nil rate band is not used.")
    if a.annuitised:
        notes.append(f"{gbp(a.annuitised)} of pension was used to buy annuities, which have no value on death. The "
                     "IHT saving comes from that money being turned into income for life, so it is no longer there to "
                     "pass on.")
    if two:
        nrb_left = w.nil_rate_band - w.nrb_used_by_gifts
        notes.append(f"PET 7-year rule: the gifts of {gbp(w.gifts)} are Potentially Exempt Transfers. If death is "
                     f"within 7 years they fail and use {gbp(w.nrb_used_by_gifts)} of the nil rate band first, "
                     f"reducing the allowance left for the estate to {gbp(nrb_left)}."
                     + (f" The {gbp(w.failed_gifts - w.nrb_used_by_gifts)} above the nil rate band is taxed at "
                        f"{d.settings.rate:.0%} ({gbp(w.tax_on_gifts_before_taper)}, payable by the recipients and "
                        "reduced by taper relief if death is 3-7 years after the gift)."
                        if w.tax_on_gifts_before_taper else "")
                     + " Gifts are not counted in the £2m taper test, so they can restore some residence nil rate "
                       "band straight away.")
    elif r.gifts and r.valuation == "forecast":
        failed = [g for g in r.gifts if g.years_before_death is not None and g.years_before_death < 7]
        if failed:
            notes.append(f"{len(failed)} gift(s) made within 7 years of the assumed death fail and use the nil rate "
                         "band first" + (", with taper relief on the tax" if a.taper_applied else "") + ".")
    for n_ in notes:
        out.append(Paragraph(n_, st["small"]))
    out += [Spacer(1, 6), Paragraph(f"Asset breakdown - {p.name}", st["h2"])]
    head = ["Asset Name", "IHT Planning", f"Value ({r.death_date.year})"] + (
        [f"Liable to IHT ({'after 7 yrs' if k == 0 else 'within 7 yrs'})" for k in range(2)] if two
        else ["Liable to IHT"])
    hs = st["cell"].clone("hs2", textColor=colors.white, fontName="OpenSans-SemiBold")
    rows = [[Paragraph(h, hs) for h in head]]
    for l in r.lines:
        planning = ("On first death: " if l.death == "first" else "") + l.label
        value = l.value - l.debt if l.kind != "debt" else -l.debt
        rows.append([Paragraph(f"{l.name} - {l.owner}" if l.owner and l.kind != "debt" else l.name, st["cell"]),
                     Paragraph(planning, st["cell"]), gbp(value), *[gbp(x) for x in l.liable]])
    first_taxable = r.first_death.taxable if r.first_death else 0.0
    rows.append(["Total", "", gbp(sum(l.value - l.debt for l in r.lines)),
                 *[gbp(o.taxable_estate + first_taxable) for o in r.outcomes]])
    widths = [0.34, 0.26, 0.14] + ([0.13, 0.13] if two else [0.26])
    out.append(_table(rows, [w_ * width for w_ in widths], st, right_from=2, total_row=True))
    out.append(Paragraph("Allowances are set against the assets in the order listed, with the residence nil rate band "
                         "set against the main residence, for illustration. Values are after any mortgage. "
                         f"\"Liable to IHT\" is the value taxed at "
                         f"{min(o.estate_rate for o in r.outcomes):.0%}.", st["small"]))
    if r.gifts:
        g_rows = [["Gift", "Type", "Given by", "Date", "Amount"]]
        for g in r.gifts:
            g_rows.append([Paragraph(g.name, st["cell"]), GIFT_TYPES.get(g.gift_type, g.gift_type),
                           Paragraph(g.owner, st["cell"]), f"{g.when.day} {g.when:%b %Y}", gbp(g.amount)])
        out += [Paragraph("Lifetime gifts", st["h2"]),
                _table(g_rows, [w_ * width for w_ in (0.3, 0.26, 0.18, 0.12, 0.14)], st, right_from=4)]
    return out


def _over_time(d: IHTReportData, st, width):
    if len(d.by_age) < 2:
        return []
    ages = [a for a, _ in d.by_age]
    tax = [t for _, t in d.by_age]
    dr = Drawing(width, 70 * mm)
    lp = LinePlot()
    lp.x, lp.y, lp.width, lp.height = 50, 25, width - 70, 70 * mm - 45
    lp.data = [list(zip(ages, tax))]
    lp.lines[0].strokeColor, lp.lines[0].strokeWidth = BURGUNDY, 1.5
    lp.xValueAxis.valueMin, lp.xValueAxis.valueMax = ages[0], ages[-1]
    lp.xValueAxis.valueSteps = [a for a in ages if a % 5 == 0]
    lp.yValueAxis.valueMin = 0
    lp.yValueAxis.valueMax = max(max(tax) * 1.15, 1000)
    for ax in (lp.xValueAxis, lp.yValueAxis):
        ax.labels.fontName, ax.labels.fontSize = "OpenSans", 7
    lp.yValueAxis.labelTextFormat = lambda v: f"£{v / 1000:,.0f}k"
    lp.yValueAxis.visibleGrid, lp.yValueAxis.gridStrokeColor = True, RULE
    dr.add(lp)
    dr.add(String(50, 5, "Client's age at the assumed (second) death", fontName="OpenSans", fontSize=7, fillColor=GREY))
    return [CondPageBreak(110 * mm), Paragraph(f"How the IHT bill could change over time - {d.plans[0].name}", st["h1"]),
            Paragraph("The inheritance tax if death happened at the end of each year of the cashflow forecast, using "
                      "the forecast's growth, spending and inflation assumptions, in today's money. Gifts in the plan "
                      "fall out of account 7 years after they are made.", st["body"]), dr]


def _notes(d: IHTReportData, st, width):
    s, r0 = d.settings, d.results[0]
    names = first_names(d.base)
    notes = [
        ("Basis", "Second death. What the first to die leaves to the surviving spouse is exempt (spouse exemption), "
                  "and the share of their nil rate band and residence nil rate band they don't use transfers to the "
                  "survivor. Anything they leave to others is taxed on the first death. Both deaths are valued at "
                  "the same point." if r0.basis == "second_death" else
                  "The client's own estate, including half of anything owned jointly."),
        ("Who inherits", "Each asset follows the will's residue unless it is left to someone else. Gifts to a spouse "
                         "or civil partner and to charity are exempt. The residence nil rate band is only available on "
                         "a home left to direct descendants (children, grandchildren, step-children and their "
                         "spouses); a home left to other people or a discretionary trust doesn't qualify. Leaving at "
                         "least 10% of the estate's baseline amount to charity reduces the rate to 36%."),
        ("Pensions from April 2027", "From 6 April 2027 unused pension funds and death benefits form part of the "
                                     "estate for IHT. Where death is after 75, beneficiaries also pay income tax at "
                                     "their marginal rate on what they draw from inherited pensions. This is not shown."),
        ("PET 7-year rule", "Gifts to individuals or an absolute trust are Potentially Exempt Transfers. If the person "
                            "making the gift dies within 7 years, the gift becomes chargeable and is set against the "
                            "nil rate band first, reducing the nil rate band left for the estate pound for pound. "
                            "After 7 years the gift is fully exempt. Gifts are not counted when testing the estate "
                            "against the residence nil rate band taper."),
        ("Taper relief", "Where gifts exceed the nil rate band and death is 3 to 7 years after the gift, the tax on the "
                         "gift is reduced by 20% to 80%. Taper relief does not reduce the nil rate band used by the "
                         "gift."),
        ("Annual exemptions", f"Each of {names} can give £{s.annual_exemption:,.0f} a year free of IHT, with one year "
                              "carried forward. " + ("These have been applied to failed gifts." if s.use_annual_exemptions
                                                     else "These have not been applied, so the within-7-year figures "
                                                          "are prudent.")),
        ("Trusts", "A bond in trust is assumed to be held in an absolute (bare) trust, which is a PET. A discretionary "
                   "trust would be a chargeable lifetime transfer, with a 20% entry charge on amounts above the "
                   "available nil rate band and periodic and exit charges, which are not shown. The settlors must not "
                   "benefit from the trust, or the gift with reservation rules keep it in their estate."),
        ("Annuities", "Tax-free cash is taken first and held as cash in the estate. The rest buys a lifetime annuity "
                      "with no value on death. A guarantee period or value protection could bring a value back into "
                      "the estate. Annuity income that is not spent builds up in the estate only in the cashflow "
                      "forecast."),
        ("Allowances used", f"Nil rate band £{s.nil_rate_band:,.0f} and residence nil rate band "
                            f"£{s.residence_nil_rate_band:,.0f} per person, both frozen to 5 April {s.frozen_until}. "
                            f"The residence nil rate band is reduced by £1 for every £2 the estate exceeds "
                            f"£{s.taper_threshold:,.0f}. IHT at {s.rate:.0%}."),
        ("Not included", "Funeral costs, the downsizing addition, quick succession relief, the 14-year rule for "
                         "trusts, and the limit on 100% business and agricultural relief. Lifetime gifts are set "
                         "against the survivor's estate."),
    ]
    rows = [[Paragraph(f"<b>{k}</b>", st["cell"]), Paragraph(v, st["cell"])] for k, v in notes]
    t = _table([["Notes and assumptions", ""], *rows], [width * 0.24, width * 0.76], st, right_from=None)
    return [PageBreak(), Paragraph("Notes and assumptions", st["h1"]), t, Spacer(1, 8),
            Paragraph("This report is an illustration based on current legislation and the assumptions above. It is "
                      "not a recommendation. Tax rules and allowances may change.", st["small"])]


def render_iht_pdf(d: IHTReportData) -> bytes:
    _register_fonts()
    st = _styles()
    buf = BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=26 * mm,
                          bottomMargin=20 * mm, title=f"Inheritance Tax Planning for {client_names(d.base)}",
                          author=FIRM)
    pw, ph = A4
    furniture = _furniture(client_names(d.base), long_date(d.prepared), "Inheritance Tax Planning for")
    doc.addPageTemplates([
        PageTemplate("cover", [Frame(MARGIN, MARGIN, pw - 2 * MARGIN, ph - 2 * MARGIN, id="c")], pagesize=A4),
        PageTemplate("portrait", [Frame(MARGIN, 20 * mm, pw - 2 * MARGIN, ph - 46 * mm, id="p")],
                     onPage=furniture, pagesize=A4),
    ])
    width = pw - 2 * MARGIN
    story = _cover(d, st) + [NextPageTemplate("portrait"), PageBreak()]
    story += _intro(d, st, width)
    story += _settings(d, st, width)
    story += _assets(d, st, width)
    story += _summary(d, st, width)
    for i in range(len(d.plans)):
        story += _scenario_page(d, i, st, width)
    story += _over_time(d, st, width)
    story += _notes(d, st, width)
    doc.build(story, canvasmaker=_NumberedCanvas)
    return buf.getvalue()
