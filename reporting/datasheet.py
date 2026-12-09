"""Client data and assumptions sheet (PDF): everything entered for a plan, for the team to check.

It shows the inputs, not the forecast: people, accounts with their returns and
charges, property, income, spending, contributions, withdrawals, life events,
annuities, gifts, the withdrawal order and every assumption.
"""

from __future__ import annotations

from datetime import date
from io import BytesIO

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer

from cashflow_engine import Plan
from cashflow_engine.engine import age_on, gross_growth
from cashflow_engine.models import ASSET_KINDS, LEFT_TO, owner_role

from .pdf import FIRM, MARGIN, _furniture, _NumberedCanvas, _register_fonts, _styles, _table
from .summary import EVENT_LABELS, FREQ, INCOME_LABELS, METHODS, POT_TYPES, escalation, money, pct, when

IHT_LABELS = {"estate": "Residual estate", "rnrb": "Home to direct descendants (RNRB)", "exempt": "Exempt",
              "outside": "Outside the estate"}


def _d(d: date | None) -> str:
    return f"{d.day} {d:%b %Y}" if d else "–"


def _who(plan: Plan, owner) -> str:
    r = owner_role(owner, plan)
    if r == "joint":
        return "Joint"
    p = plan.partner if r == "partner" else plan.client
    return p.name.split()[0] if p and p.name else r.capitalize()


def render_data_pdf(plan: Plan, prepared: date | None = None) -> bytes:
    _register_fonts()
    st = _styles()
    prepared = prepared or date.today()
    buf = BytesIO()
    page = landscape(A4)
    doc = BaseDocTemplate(buf, pagesize=page, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=26 * mm,
                          bottomMargin=20 * mm, title=f"Client data and assumptions - {plan.client.name}", author=FIRM)
    w, h = page
    doc.addPageTemplates([PageTemplate("l", [Frame(MARGIN, 20 * mm, w - 2 * MARGIN, h - 46 * mm, id="l")],
                                       onPage=_furniture(plan.client.name, f"{prepared.day} {prepared:%B %Y}",
                                                         "Client data and assumptions for"))])
    width = w - 2 * MARGIN
    P = lambda t: Paragraph(str(t), st["cell"])
    a = plan.assumptions
    story = [Paragraph(f"Client data and assumptions: {plan.name}", st["h1"]),
             Paragraph("Everything entered for this forecast, for checking before it is used. Amounts are in today's "
                       "money; percentages are a year.", st["body"])]

    def section(title, head, rows, widths, right_from=None):
        if not rows:
            return
        story.extend([Paragraph(title, st["h2"]),
                      _table([head, *rows], [x * width for x in widths], st, right_from=right_from)])

    people = [("Client", plan.client)] + ([("Partner", plan.partner)] if plan.partner else [])
    section("People", ["", "Name", "Date of birth", "Age at start", "Retirement age", "State Pension age",
                       "Life expectancy", "Scottish taxpayer"],
            [[r, p.name, _d(p.date_of_birth), str(age_on(p.date_of_birth, plan.start_date)),
              str(p.retirement_age or "–"), str(p.state_pension_age or "–"), str(p.life_expectancy or "–"),
              "Yes" if p.scottish_taxpayer else "No"] for r, p in people],
            (0.08, 0.2, 0.12, 0.1, 0.12, 0.13, 0.12, 0.13))

    basis = "Gross (UK income tax, NI and CGT worked out)" if a.basis == "gross" else "Net (incomes after tax, flat rates)"
    rows = [["Plan start", _d(plan.start_date)], ["Plan to age", str(a.end_age)], ["Forecast basis", basis],
            ["Inflation", pct(a.inflation)], ["Return scenario", a.return_scenario.capitalize()],
            ["Real rate method", a.real_rate_method], ["Surplus saved", pct(a.surplus_to_save, 0)
             + (f" into {next((p.name for p in plan.pots if p.id == a.surplus_pot_id), '–')}" if a.surplus_pot_id else "")],
            ["Tax year", f"{a.tax_rules.tax_year}, thresholds frozen to April {a.tax_rules.frozen_until}"],
            ["Withdrawal order", ", then ".join(next((p.name for p in plan.pots if p.id == pid), pid)
                                           for pid in plan.withdrawal_order) or "–"]]
    i = a.iht
    rows += [["IHT basis", "Second death" if i.basis == "second_death" else "Single estate"],
             ["IHT bands", f"NRB {money(i.nil_rate_band)}, RNRB {money(i.residence_nil_rate_band)}, taper above "
                           f"{money(i.taper_threshold)}, rate {pct(i.rate, 0)}, frozen to April {i.frozen_until}"],
             ["IHT valuation", "Now" if i.death_age is None else f"At the client's age {i.death_age}"],
             ["Wills (IHT)", (f"First to die: {(plan.partner if i.first_death == 'partner' and plan.partner else plan.client).name}; "
                              f"residue on first death to {LEFT_TO.get(i.residue_first, i.residue_first).lower()}; "
                              if plan.partner and i.basis == "second_death" else "")
                             + f"residue to {LEFT_TO.get(i.residue_second, i.residue_second).lower()}"]]
    section("Assumptions", ["Assumption", "Value"], [[k, P(v)] for k, v in rows], (0.25, 0.75))

    used = sorted({str(p.atr) for p in plan.pots if p.atr is not None})
    if used and a.atr_returns:
        section("Assumed returns by attitude to risk (already include: "
                + (", ".join(a.atr_net_of) if getattr(a, "atr_net_of", None) else "no charges") + ")", ["ATR", "Lower", "Central", "Upper"],
                [[f"{k} – {a.atr_returns[k].get('label', '')}", pct(a.atr_returns[k]["lower"]),
                  pct(a.atr_returns[k]["central"]), pct(a.atr_returns[k]["upper"])] for k in used if k in a.atr_returns],
                (0.4, 0.2, 0.2, 0.2), right_from=1)

    rows = []
    for p in plan.pots:
        charges = "; ".join(f"{c.label} {pct(c.rate)}" + (f" + {money(c.amount)}" if c.amount else "")
                            for c in p.active_charges() if c.rate or c.amount or c.tiers) or "None"
        g = gross_growth(p, plan)
        basis_ = p.product or (f"{p.portfolio} (ATR {p.atr})" if p.portfolio else
                               (f"ATR {p.atr}" if p.atr is not None and not p.growth_custom else "Custom rate"))
        tax = {"uk": "UK income tax", "cgt": "CGT"}.get(p.tax_mode, f"Flat {pct(p.tax_rate, 0)}")
        flags = ", ".join(x for x in ["Managed by us" if p.managed else "", "Transfer in" if p.transfer else "",
                                      f"on {p.platform}" if p.platform else ""] if x)
        rows.append([P(p.name), _who(plan, p.owner), P(POT_TYPES.get(p.type.value, p.type.value)), money(p.value),
                     P(basis_), pct(g), P(charges + (f" ({flags})" if flags else "")), P(tax),
                     P(IHT_LABELS.get(p.iht, p.iht) + (f", relief {pct(p.iht_relief, 0)}" if p.iht_relief else "")
                       + (f", left to {LEFT_TO[p.left_to].lower()}" if p.left_to in LEFT_TO and p.left_to else ""))])
    section("Pensions, savings and investments", ["Account", "Owner", "Type", "Value", "Return basis", "Gross",
                                                  "Charges", "Tax", "IHT"],
            rows, (0.15, 0.06, 0.1, 0.08, 0.11, 0.06, 0.24, 0.09, 0.11))

    rows = []
    for x in plan.assets:
        plans_ = "; ".join(t for t in [
            f"mortgage {money(x.mortgage)}" + (f" to age {x.mortgage_end_age}" if x.mortgage_end_age else " interest-only")
            if x.mortgage else "",
            f"buy at {x.buy_age}" if x.buy_age is not None else "",
            f"sell at {x.sell_age} ({pct(x.sale_costs, 1)} costs)" if x.sell_age is not None else "",
            f"base cost {money(x.cost_basis)}" if x.cost_basis is not None else ""] if t)
        rows.append([P(x.name), _who(plan, x.owner), P(ASSET_KINDS.get(x.kind, x.kind)), money(x.value),
                     pct(x.share, 0), "With inflation" if x.growth_rate is None else pct(x.growth_rate),
                     P(plans_ or "–"), P(IHT_LABELS.get(x.iht_treatment, x.iht_treatment)
                       + (f", left to {LEFT_TO[x.left_to].lower()}" if x.left_to in LEFT_TO and x.left_to else ""))])
    section("Property and other assets", ["Asset", "Owner", "Type", "Value (whole)", "Share", "Growth", "Mortgage, sale, CGT",
                                          "IHT"], rows, (0.17, 0.07, 0.12, 0.1, 0.06, 0.09, 0.25, 0.14))

    section("Income", ["Income", "Owner", "Type", "Amount", "Frequency", "When", "Increase", "Taxable"],
            [[P(x.name), _who(plan, x.owner), INCOME_LABELS.get(x.kind, x.kind), money(x.amount), FREQ.get(x.frequency, ""),
              P(when(x)), escalation(x), "Yes" if x.taxable else "No"] for x in plan.incomes],
            (0.22, 0.07, 0.13, 0.09, 0.08, 0.17, 0.14, 0.1))
    section("Expenditure", ["Item", "Owner", "Category", "Amount", "Frequency", "When", "Increase"],
            [[P(x.name), _who(plan, x.owner), (x.category or "").capitalize(), money(x.amount), FREQ.get(x.frequency, ""),
              P(when(x)), escalation(x)] for x in plan.expenses], (0.25, 0.07, 0.14, 0.1, 0.1, 0.2, 0.14))
    pot = lambda pid: next((p.name for p in plan.pots if p.id == pid), "Cashflow (withdrawal order)")
    section("Contributions", ["Contribution", "Into", "Amount", "Frequency", "When", "Source"],
            [[P(x.name), P(pot(x.pot_id)), money(x.amount), FREQ.get(x.frequency, ""), P(when(x)),
              "Employer / external" if x.external else "From cashflow"] for x in plan.contributions],
            (0.25, 0.2, 0.1, 0.1, 0.2, 0.15))
    section("Scheduled withdrawals", ["Withdrawal", "From", "Amount", "Frequency", "Basis", "Method", "When"],
            [[P(x.name), P(pot(x.pot_id)), money(x.amount), FREQ.get(x.frequency, ""), x.basis.capitalize(),
              P(METHODS.get(x.method, "Account's default") if x.method else "Account's default"), P(when(x))]
             for x in plan.withdrawals], (0.2, 0.17, 0.1, 0.09, 0.08, 0.18, 0.18))
    section("Life events and gifts", ["Event", "Type", "Amount", "Frequency", "When", "Paid from", "IHT"],
            [[P(x.name), EVENT_LABELS.get(x.kind, x.kind.capitalize()), money(x.amount), FREQ.get(x.frequency, ""),
              P(when(x)), P(pot(x.pot_id)), (x.iht_gift or "–").upper()] for x in plan.events],
            (0.22, 0.13, 0.1, 0.09, 0.18, 0.18, 0.1))
    section("Annuity purchases", ["Annuity", "Pension used", "At age", "Tax-free cash", "Annuity rate", "Increase"],
            [[P(x.name), P(pot(x.pot_id)), str(x.age), pct(x.tax_free_share, 0), pct(x.rate),
              "With inflation" if x.increase is None else pct(x.increase)] for x in plan.annuities],
            (0.25, 0.25, 0.1, 0.13, 0.13, 0.14))
    section("Gifts made before the plan", ["Gift", "Given by", "Date", "Amount", "Type"],
            [[P(g.name), _who(plan, g.owner), _d(g.date), money(g.amount), g.gift_type.upper()] for g in plan.past_gifts],
            (0.35, 0.15, 0.15, 0.15, 0.2))
    story += [Spacer(1, 8), Paragraph(f"{FIRM}. Prepared {prepared.day} {prepared:%B %Y} for checking. "
                                      "Not a forecast or advice.", st["small"])]
    doc.build(story, canvasmaker=_NumberedCanvas)
    return buf.getvalue()
