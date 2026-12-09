"""Turn a reviewed ``FactFind`` into a draft engine ``Plan``.

The fact find holds no growth, charge or inflation assumptions, so these come
from the firm's default assumptions (``FirmDefaults``) and the client's
attitude to risk. The adviser can change any of them afterwards.
"""

from __future__ import annotations

import re
from datetime import date

from cashflow_engine.models import apply_basis
from cashflow_engine.models import Charge, PastGift
from cashflow_engine import Asset, Assumptions, Expense, FirmDefaults, Frequency, Income, Person, Plan, Pot, PotType

from .factfind import FactFind
from .text import month_year

KIND_TO_POT = {
    "pension": PotType.PENSION, "isa": PotType.ISA, "gia": PotType.GIA,
    "cash": PotType.CASH, "other": PotType.OTHER,
}

def asset_kind(description: str, has_home: bool) -> str:
    """Guess an asset's kind from its description; the first home is the main residence."""
    d = description.lower()
    if re.search(r"buy.?to.?let|\bbtl\b|rental|let property|tenant", d):
        return "buy_to_let"
    if re.search(r"holiday|second home|caravan|villa|apartment abroad", d):
        return "second_home"
    if re.search(r"commercial|office|shop|warehouse", d):
        return "commercial"
    if re.search(r"\bland\b|field|plot", d):
        return "land"
    if re.search(r"business|shares in|company", d):
        return "business"
    if re.search(r"car|vehicle|jewel|art|chattel|content|boat|watch", d):
        return "chattels"
    if re.search(r"home|house|residence|property|flat|bungalow|cottage", d):
        return "second_home" if has_home else "main_residence"
    return "other"


def money_value(text) -> float | None:
    m = re.search(r"-?[\d,]+(?:\.\d+)?", str(text or ""))
    return float(m.group().replace(",", "")) if m else None


# Kept for older callers: import defaults are now the firm defaults.
ImportDefaults = FirmDefaults


def _slug(text: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "pot"
    slug, n = base, 2
    while slug in used:
        slug, n = f"{base}_{n}", n + 1
    used.add(slug)
    return slug


def _product(name: str, products: dict[str, float]) -> str | None:
    low = name.lower()
    for p in products:
        if p.lower() in low:
            return p
    return None


def to_plan(ff: FactFind, start_date: date, date_of_birth: date | None = None,
            defaults: FirmDefaults | None = None, atr: int | None = None, basis: str | None = None) -> Plan:
    d = defaults or FirmDefaults()
    basis = basis or d.default_basis
    atr = atr if atr is not None else d.default_atr
    if not ff.clients:
        raise ValueError("The fact find has no client")
    main = ff.clients[0]
    dob = date_of_birth or main.date_of_birth
    if dob is None:
        raise ValueError(f"A date of birth is needed for {main.name}")
    start_age = start_date.year - dob.year - ((start_date.month, start_date.day) < (dob.month, dob.day))

    others = [c for c in ff.clients[1:] if c.date_of_birth]
    partner_first = others[0].name.split()[0].lower() if others and others[0].name.split() else None

    def role(owner: str | None) -> str | None:
        """CashCalc gives owners as first names or "Joint"; the plan uses client/partner/joint."""
        if not owner or not others:
            return None
        o = owner.strip().lower()
        if o == "joint":
            return "joint"
        if o == partner_first or o == others[0].name.lower():
            return "partner"
        return "client"

    def age_at_start(who_dob: date) -> int:
        return start_date.year - who_dob.year - ((start_date.month, start_date.day) < (who_dob.month, who_dob.day))

    def start_for(owner: str | None) -> int:
        """A partner's items are timed by the partner's age, so they start at the partner's age today."""
        return age_at_start(others[0].date_of_birth) if role(owner) == "partner" else start_age

    used: set[str] = {"current"}
    pots = [Pot("current", "Current account", PotType.CURRENT_ACCOUNT, 0.0,
                growth_rate=d.current_account_return)]
    for h in ff.holdings:
        kind = h.kind if h.kind in KIND_TO_POT else "other"
        product = _product(f"{h.name} {h.provider or ''}", d.product_returns)
        if product:
            kind = "cash"
        invested = kind not in ("cash",) and not product
        pension = kind == "pension"
        pot_atr = (getattr(h, "atr", None) or atr) if invested else None
        charge = getattr(h, "charge", None)
        pots.append(Pot(
            id=_slug(h.name, used), name=h.name, type=KIND_TO_POT[kind], value=h.value,
            growth_rate=d.growth_for(kind, atr=pot_atr, product=product),
            # The current product's own charge, when the import gives one; otherwise the firm's defaults.
            charges=[Charge("fmc", rate=charge, name="Current product charges")] if charge is not None
            else d.charges_for(kind),
            tax_rate=d.tax.get(kind, 0.0), owner=role(h.owner),
            atr=pot_atr, product=product,
            tax_mode=d.pension_tax_mode if pension else (d.gia_tax_mode if kind == "gia" else "flat"),
            withdrawal_method=d.pension_withdrawal_method,
            platform=d.default_platform if invested and charge is None else None,
            managed=bool(getattr(h, "managed", None)), iht=getattr(h, "iht", None) or "estate",
            left_to=getattr(h, "left_to", None) or ""))

    def until(item):
        """'Until December 2026' ends the item at the end of that month."""
        t = (item.timeframe or "").strip()
        end = month_year(t) if t.lower().startswith("until") else None
        if end is None:
            return None
        return date(end.year + (end.month == 12), end.month % 12 + 1, 1)

    def current(items, what):
        """Leave out items whose end date has already passed, with a warning."""
        out = []
        for i in items:
            end = until(i)
            if end is not None and end <= start_date:
                ff.warn(f"{what}: {i.name} ended ({i.timeframe}) before the forecast starts, so it was left out")
                continue
            out.append(i)
        return out

    def ages(i) -> dict:
        """Exact ages and increase from the import template, where given."""
        out = {"start_age": i.start_age if getattr(i, "start_age", None) is not None else start_for(i.owner),
               "end_age": getattr(i, "end_age", None)}
        if getattr(i, "increase", None) is not None:
            out["inflation"] = i.increase
        return out

    expenses = [Expense(e.name, e.amount, Frequency(e.frequency), category=e.priority or e.category,
                        end_date=until(e), owner=role(e.owner), **ages(e))
                for e in current(ff.expenses, "Expenses")]
    # Gross pension, employment and rental income is taxable; amounts given net are
    # already after tax, so they aren't taxed again.
    taxable_kinds = {"employment", "self_employment", "state_pension", "db_pension", "rental"}
    def income(i) -> Income:
        amount, freq, taxable = i.amount, i.frequency, i.net is False and (i.kind or "other") in taxable_kinds
        if basis == "net" and taxable:
            if i.net_amount is not None:
                amount, freq = i.net_amount, i.net_frequency or i.frequency
            else:
                ff.warn(f"Incomes: {i.name} is given before tax; a net forecast needs the take-home "
                        f"amount, so please enter it")
        return Income(i.name, amount, Frequency(freq), category=i.category,
                      end_date=until(i), kind=i.kind or "other", owner=role(i.owner), taxable=taxable, **ages(i))

    incomes = [income(i) for i in current(ff.incomes, "Incomes")]
    # A State Pension given as a weekly amount on the person, if it isn't already an income.
    for n, person in enumerate([main, *others[:1]]):
        weekly = getattr(person, "state_pension_weekly", None)
        who = "partner" if n else ("client" if others else None)
        if weekly and not any(i.kind == "state_pension" and (i.owner or "client") == (who or "client") for i in incomes):
            incomes.append(Income(f"State Pension{' - ' + person.name.split()[0] if others else ''}", weekly,
                                  Frequency.WEEKLY, start_age=person.state_pension_age or 67,
                                  inflation=d.state_pension_increase, kind="state_pension", owner=who,
                                  taxable=basis != "net"))

    assets: list[Asset] = []
    used_ids: set[str] = set()
    for x in ff.other_assets:
        kind = getattr(x, "kind", None) or asset_kind(x.description, any(a.kind == "main_residence" for a in assets))
        assets.append(Asset(_slug(x.description or "asset", used_ids), x.description or "Asset", kind=kind,
                            value=x.value, owner=role(x.owner),
                            share=x.share if getattr(x, "share", None) is not None else 1.0,
                            mortgage=getattr(x, "mortgage", None) or 0.0,
                            mortgage_end_age=getattr(x, "mortgage_end_age", None),
                            growth_rate=getattr(x, "growth", None), iht=getattr(x, "iht", None),
                            left_to=getattr(x, "left_to", None) or "",
                            cost_basis=x.original_value if kind not in ("main_residence", "chattels") else None))
    # Income and spending tied to a property (e.g. rent) stop when it's sold.
    for item in [*incomes, *expenses]:
        src = next((i for i in [*ff.incomes, *ff.expenses] if i.name == item.name and getattr(i, "asset", None)), None)
        if src:
            match = next((a for a in assets if a.name.lower() == src.asset.lower()
                          or src.asset.lower() in a.name.lower()), None)
            if match:
                item.asset_id = match.id
            else:
                ff.warn(f"{item.name}: tied to {src.asset!r}, which isn't in Property & assets")
    # A mortgage's outstanding balance goes against the main residence (the
    # repayments are already in Expenditure).
    for r in ff.liabilities:
        what = (r.get("Type") or r.get("Description") or "").lower()
        owed = next((money_value(v) for k, v in r.items() if k.startswith("Outstanding") and v), None)
        if "mortgage" not in what or not owed:
            continue
        investment = re.search(r"invest|buy.?to.?let|btl|rental", what)
        fits = [a for a in assets if (a.kind != "main_residence" if investment else a.kind == "main_residence")
                and a.kind not in ("chattels", "business") and not a.mortgage]
        if len(fits) == 1:
            home = fits[0]
            home.mortgage = owed
            final = month_year(next((v for k, v in r.items() if k.startswith("Final") and v), None) or "")
            if final:
                home.mortgage_end_age = age_at_start(dob) + max(0, final.year - start_date.year)
            ff.warn(f"Mortgage: {owed:,.0f} outstanding was set against {home.name}"
                    + (f", repaid by age {home.mortgage_end_age}" if home.mortgage_end_age else
                       "; add the age it is repaid by, or leave blank for interest-only"))
        else:
            ff.warn(f"Mortgage: {owed:,.0f} outstanding ({r.get('Type') or 'mortgage'}) needs setting "
                    "against the right property by hand")
    if assets and ff.source != "template":
        ff.warn("Property and other assets were imported with growth at inflation; check their types, "
                "share owned and growth")
    past_gifts = [PastGift(g.description, g.amount, g.date, g.gift_type, role(g.owner)) for g in ff.gifts]

    rank = {k: n for n, k in enumerate(d.withdrawal_order)}
    order = [p.id for p in sorted(pots, key=lambda p: rank.get(p.type.value, 99))]

    partner = None
    if others:
        p2 = others[0]
        partner = Person(p2.name, p2.date_of_birth, p2.retirement_age, p2.state_pension_age,
                         life_expectancy=getattr(p2, "life_expectancy", None),
                         scottish_taxpayer=bool(getattr(p2, "scottish_taxpayer", None)))

    assumptions = apply_basis(
        Assumptions(inflation=d.inflation, end_age=d.end_age, atr_returns=d.atr_returns_snapshot(),
                    return_scenario=d.return_scenario, atr_net_of=list(d.atr_net_of),
                    platforms=d.platforms_snapshot()), basis)
    return Plan(
        name="Baseline",
        client=Person(main.name, dob, main.retirement_age, main.state_pension_age,
                      life_expectancy=getattr(main, "life_expectancy", None),
                      scottish_taxpayer=bool(getattr(main, "scottish_taxpayer", None))),
        partner=partner,
        start_date=start_date,
        pots=pots,
        assets=assets,
        past_gifts=past_gifts,
        incomes=incomes,
        expenses=expenses,
        withdrawal_order=order,
        assumptions=assumptions,
    )
