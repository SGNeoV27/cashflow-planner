"""Figures shared by the PDF report and the Excel export.

Both outputs are built from the same ``ReportData`` so they always agree with
each other and with the engine (and therefore with the screens, which show the
same engine output).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date

from cashflow_engine import Forecast, Plan, project
from cashflow_engine.engine import age_on, gross_growth
from cashflow_engine.models import ASSET_KINDS, CHARGE_KINDS, PROPERTY_KINDS, Frequency

# Groups for the total assets chart's breakdown by type.
POT_GROUPS = {"pension": "Pensions", "isa": "ISAs", "gia": "Investment accounts", "cash": "Cash",
              "current_account": "Cash"}

FREQ = {Frequency.ANNUAL: "a year", Frequency.MONTHLY: "a month", Frequency.WEEKLY: "a week",
        Frequency.ONE_OFF: "one-off"}
INCOME_LABELS = {"employment": "Employment", "self_employment": "Self-employment",
                 "state_pension": "State Pension", "db_pension": "Defined benefit pension",
                 "rental": "Rental", "investment": "Investment", "other": "Other"}
EVENT_LABELS = {"property_purchase": "Property purchase", "home_improvements": "Home improvements",
                "vehicle": "Vehicle", "gift": "Gift", "care": "Care", "healthcare": "Healthcare",
                "other": "Other"}
METHODS = {"ufpls": "UFPLS (25% tax-free, 75% taxable)", "drawdown": "Flexi-access drawdown",
           "tax_free_cash": "Tax-free cash"}
POT_TYPES = {"pension": "Pension", "isa": "ISA", "gia": "General investment account", "cash": "Cash",
             "current_account": "Current account", "property": "Property", "other": "Other"}


def money(x: float, signed: bool = False) -> str:
    v = round(x)
    if v == 0:
        return "£0"
    s = f"£{abs(v):,}"
    return f"-{s}" if v < 0 else (f"+{s}" if signed else s)


def pct(x: float, dp: int = 2) -> str:
    return f"{x * 100:.{dp}f}%"


def _d(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def when(item) -> str:
    """'From age 67 to 90', 'From 1 Jul 2034', 'At age 62' and so on."""
    start = _d(item.start_date) if item.start_date else f"age {item.start_age}"
    if item.frequency == Frequency.ONE_OFF:
        return f"At {start}"
    if item.end_date:
        end = _d(item.end_date)
    elif item.end_age is not None:
        end = f"age {item.end_age}"
    else:
        end = None
    return f"From {start}" + (f" to {end}" if end else " onwards")


def escalation(item) -> str:
    if item.inflation is None:
        return "With inflation"
    return "Level (no increase)" if item.inflation == 0 else f"{pct(item.inflation, 1)} a year"


def without_charges(plan: Plan) -> Plan:
    p = copy.deepcopy(plan)
    p.name = f"{plan.name} without charges"
    for pot in p.pots:
        pot.charges = []
        pot.charge_rate = 0.0
        pot.initial_fee = 0.0
        pot.platform = None
    p.one_off_charges = []
    return p


@dataclass
class ReportData:
    plan: Plan
    forecast: Forecast
    no_charges: Forecast
    scenarios: list[tuple[Plan, Forecast]] = field(default_factory=list)
    prepared: date = field(default_factory=date.today)
    # How the total assets chart is split: "total", "type" (pensions, ISAs, cash,
    # property...) or "account" (every account and property).
    assets_view: str = "type"

    def asset_series(self, view: str | None = None) -> list[tuple[str, list[float]]]:
        """Total assets each year (savings plus property less mortgages), split for a chart."""
        view = view or self.assets_view
        rows, plan = self.forecast.rows, self.plan
        pots = [(p.name, POT_GROUPS.get(p.type.value, "Other investments"), [max(0.0, r.pots[p.id].closing) for r in rows])
                for p in plan.pots]
        # Property less its own mortgage.
        assets = [(x.name, "Home" if x.kind == "main_residence" else
                   ("Other property" if x.kind in PROPERTY_KINDS else "Other assets"),
                   [max(0.0, r.assets[x.id].closing - r.assets[x.id].mortgage) for r in rows])
                  for x in plan.assets]
        items = pots + assets
        if view == "account":
            out = [(n, v) for n, _, v in items]
        elif view == "total":
            out = [("Total assets", [sum(v[i] for _, _, v in items) for i in range(len(rows))])]
        else:
            groups: dict[str, list[float]] = {}
            for _, g, v in items:
                acc = groups.setdefault(g, [0.0] * len(rows))
                for i, x in enumerate(v):
                    acc[i] += x
            order = list(POT_GROUPS.values()) + ["Other investments", "Home", "Other property", "Other assets"]
            out = sorted(groups.items(), key=lambda kv: order.index(kv[0]))
        return [(n, v) for n, v in out if any(abs(x) > 0.5 for x in v)] or out[:1]

    # ----------------------------------------------------------------- headline
    @property
    def age_now(self) -> int:
        return age_on(self.plan.client.date_of_birth, self.plan.start_date)

    @property
    def is_net(self) -> bool:
        return getattr(self.plan.assumptions, "basis", "gross") == "net"

    @property
    def basis_label(self) -> str:
        return "Net forecast" if self.is_net else "Gross forecast"

    @property
    def basis_text(self) -> str:
        if self.is_net:
            return ("Net: incomes are shown after tax, as you receive them, and money taken from each account "
                    "is taxed at that account's flat rate. Income tax and National Insurance are not worked out.")
        return ("Gross: incomes are shown before tax, and income tax, National Insurance and Capital Gains Tax "
                "are worked out each year under the UK rules described below.")

    def key_figures(self) -> list[tuple[str, str]]:
        f, t = self.forecast, self.forecast.totals()
        run_out = f.assets_depletion_age()
        ret = self.plan.client.retirement_age
        at_ret = ([(f"Savings at retirement (age {ret})", money(f.savings_at_age(ret)))]
                  if ret and self.age_now < ret <= f.final_age else [])
        flat = t["tax"] - t["income_tax"] - t["cgt"] - t["ni"]
        return [
            ("Savings and investments today", money(sum(p.value for p in self.plan.pots))),
            *at_ret,
            (f"Savings at age {f.final_age}", money(f.final_savings)),
            ("Money lasts", "Throughout the plan" if run_out is None else f"Runs out at age {run_out}"),
            ("Total income tax", money(t["income_tax"])),
            *([("Total Capital Gains Tax", money(t["cgt"]))] if t["cgt"] else []),
            *([("Total National Insurance", money(t["ni"]))] if t["ni"] > 0.5 else []),
            *([("Tax at flat rates on withdrawals", money(flat))] if flat > 0.5 else []),
            ("Total tax-free cash taken", money(t["tax_free_cash"])),
            ("Total charges", money(t["charges"])),
            ("Total life event costs", money(t["events"])),
            *([("Net worth today (incl. property)", money(f.rows[0].net_worth_start)),
               (f"Net worth at age {f.final_age}", money(f.final_net_worth))] if self.plan.assets and f.rows else []),
        ]

    # ----------------------------------------------------------------- pots
    def pot_rows(self) -> list[dict]:
        out = []
        for p in self.plan.pots:
            r = self.forecast.pot_rates[p.id]
            basis = ("Custom rate" if p.growth_custom or p.atr is None else
                     f"ATR {p.atr} ({self.atr_label(p.atr)})")
            if p.product:
                basis = p.product
            elif p.portfolio:
                basis = f"{p.portfolio} (ATR {p.atr})" if p.atr else p.portfolio
            out.append({"id": p.id, "name": p.name, "type": POT_TYPES.get(p.type.value, p.type.value),
                        "value": p.value, "basis": basis, "gross": r["gross"], "charges": r["charges"],
                        "net": r["net"], "fixed": r["fixed_fees"], "managed": p.managed, "platform": p.platform,
                        "runs_out": self.forecast.pot_depletion_age(p.id)})
        return out

    # ----------------------------------------------------------------- property
    def asset_rows(self) -> list[dict]:
        f = self.forecast
        out = []
        for x in self.plan.assets:
            first = f.rows[0].assets.get(x.id) if f.rows else None
            plans = []
            if x.buy_age is not None:
                plans.append(f"Buy at {x.buy_age}" + (f" from {self.pot_name(x.buy_pot_id)}" if x.buy_pot_id else ""))
            if x.sell_age is not None:
                sold = next((r.assets[x.id] for r in f.rows if r.assets[x.id].sold), None)
                plans.append(f"Sell at {x.sell_age}" + (f", net proceeds {money(sold.proceeds)}" if sold else ""))
            if x.mortgage:
                plans.append(f"Mortgage {money(x.mortgage)}" + (f" repaid by {x.mortgage_end_age}" if x.mortgage_end_age
                                                              else " (interest-only)"))
            out.append({"id": x.id, "name": x.name, "kind": ASSET_KINDS.get(x.kind, x.kind), "value": x.value,
                        "share": x.share, "owned": x.owned_value if first is None else (first.opening or x.owned_value),
                        "growth": "With inflation" if x.growth_rate is None else pct(x.growth_rate, 1) + " a year",
                        "plans": "; ".join(plans)})
        return out

    def atr_label(self, atr: int) -> str:
        row = self.plan.assumptions.atr_returns.get(str(atr))
        return row["label"] if row else ""

    # ----------------------------------------------------------------- charges
    def charge_rows(self) -> list[dict]:
        """Itemised charges for each pot: rate, first-year £ and total £ over the plan."""
        from cashflow_engine.engine import INITIAL_FEE, PLATFORM_CHARGE, WRAPPER_FEE, included_in_return
        out = []
        IN_RETURN = " (in the assumed return)"
        first = self.forecast.rows[0] if self.forecast.rows else None
        for p in self.plan.pots:
            if p.initial_charge() > 0:
                amt = sum(r.pots[p.id].charges_by_type.get(INITIAL_FEE, 0.0) for r in self.forecast.rows)
                out.append({"pot": p.name, "charge": INITIAL_FEE, "rate": pct(p.initial_charge()) + " once",
                            "fixed": "", "year1": amt, "total": amt})
            inc = included_in_return(p, self.plan)
            if p.platform and "platform" in inc:
                rate = self.forecast.pot_rates[p.id].get("platform", 0.0)
                out.append({"pot": p.name, "charge": f"{PLATFORM_CHARGE} ({p.platform})",
                            "rate": f"{pct(rate)}{IN_RETURN}", "fixed": "", "year1": 0.0, "total": 0.0})
            if p.platform:
                rate = self.forecast.pot_rates[p.id].get("platform", 0.0)
                for label in (PLATFORM_CHARGE, WRAPPER_FEE):
                    total = sum(r.pots[p.id].charges_by_type.get(label, 0.0) for r in self.forecast.rows)
                    if total:
                        yr1 = first.pots[p.id].charges_by_type.get(label, 0.0) if first else 0.0
                        out.append({"pot": p.name, "charge": f"{label} ({p.platform})",
                                    "rate": f"Tiered ({pct(rate)} now)" if label == PLATFORM_CHARGE else "",
                                    "fixed": "", "year1": yr1, "total": total})
            for c in p.active_charges():
                label = c.label
                if c.kind in inc:
                    if c.rate or c.tiers:
                        out.append({"pot": p.name, "charge": label, "rate": pct(c.effective_rate(p.value)) + IN_RETURN,
                                    "fixed": "", "year1": 0.0, "total": 0.0})
                    continue
                total = sum(r.pots[p.id].charges_by_type.get(label, 0.0) for r in self.forecast.rows)
                yr1 = first.pots[p.id].charges_by_type.get(label, 0.0) if first else 0.0
                if c.rate == 0 and c.amount == 0 and not c.tiers and total == 0:
                    continue
                rate = (f"Tiered ({pct(c.effective_rate(p.value))} now)" if c.tiers else
                        (pct(c.rate) if c.rate else ""))
                out.append({"pot": p.name, "charge": label,
                            "rate": rate, "fixed": money(c.amount) if c.amount else "",
                            "year1": yr1, "total": total})
        return out

    def charges_by_kind(self) -> dict[str, float]:
        """Total charges over the plan by charge type, across all pots."""
        totals: dict[str, float] = {}
        for r in self.forecast.rows:
            for py in r.pots.values():
                for k, v in py.charges_by_type.items():
                    totals[k] = totals.get(k, 0.0) + v
        order = list(CHARGE_KINDS.values())
        return dict(sorted(totals.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99))

    def charges_impact(self) -> float:
        """How much more the client would have at the end of the plan with no charges at all."""
        return self.no_charges.final_savings - self.forecast.final_savings

    # ----------------------------------------------------------------- items
    def income_rows(self):
        return [{"name": i.name, "kind": INCOME_LABELS.get(i.kind, i.kind), "amount": i.amount,
                 "freq": FREQ[i.frequency], "when": when(i), "escalation": escalation(i),
                 "taxable": "Yes" if i.taxable else "No"} for i in self.plan.incomes]

    def expense_rows(self):
        return [{"name": e.name, "category": (e.category or "").capitalize(), "amount": e.amount,
                 "freq": FREQ[e.frequency], "when": when(e), "escalation": escalation(e)}
                for e in self.plan.expenses]

    def pot_name(self, pid: str | None) -> str:
        if not pid:
            return "Cashflow (withdrawal order)"
        for p in self.plan.pots:
            if p.id == pid:
                return p.name
        return pid

    def withdrawal_rows(self):
        out = []
        for w in self.plan.withdrawals:
            pot = next((p for p in self.plan.pots if p.id == w.pot_id), None)
            method = ""
            if pot is not None and pot.type.value == "pension" and pot.tax_mode == "uk":
                method = METHODS.get(w.method or pot.withdrawal_method, "")
            out.append({"name": w.name, "pot": self.pot_name(w.pot_id), "amount": w.amount,
                        "freq": FREQ[w.frequency], "basis": "Net (after tax)" if w.basis == "net" else "Gross",
                        "method": method, "when": when(w), "escalation": escalation(w)})
        return out

    def contribution_rows(self):
        return [{"name": c.name, "pot": self.pot_name(c.pot_id), "amount": c.amount, "freq": FREQ[c.frequency],
                 "when": when(c), "source": "Employer / external" if c.external else "From cashflow"}
                for c in self.plan.contributions]

    def event_rows(self):
        return [{"name": e.name, "kind": EVENT_LABELS.get(e.kind, e.kind), "amount": e.amount,
                 "freq": FREQ[e.frequency], "when": when(e), "escalation": escalation(e),
                 "pot": self.pot_name(e.pot_id)} for e in self.plan.events]

    def event_timeline(self) -> list[dict]:
        """Every life event payment as it happens in the forecast."""
        return [{"age": r.age, "year": r.year, **e} for r in self.forecast.rows for e in r.events]

    # ----------------------------------------------------------------- scenarios
    def scenario_rows(self) -> list[dict]:
        out = []
        for plan, f in [(self.plan, self.forecast), *self.scenarios]:
            t = f.totals()
            run_out = f.assets_depletion_age()
            out.append({"name": plan.name, "final": f.final_savings, "runs_out": run_out,
                        "income_tax": t["income_tax"], "charges": t["charges"]})
        return out


def build(plan: Plan, scenarios: list[Plan] = (), prepared: date | None = None,
          assets_view: str = "type") -> ReportData:
    others = [(s, project(s)) for s in scenarios if s.name != plan.name]
    return ReportData(plan=plan, forecast=project(plan), no_charges=project(without_charges(plan)),
                      scenarios=others, prepared=prepared or date.today(),
                      assets_view=assets_view if assets_view in ("total", "type", "account") else "type")


__all__ = ["ReportData", "build", "money", "pct", "gross_growth"]
