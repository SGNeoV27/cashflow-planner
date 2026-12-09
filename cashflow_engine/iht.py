"""Inheritance tax on a plan's estate.

An IHT valuation takes the values of everything the client (and partner) own,
either **now** (as at the plan start, after any sales, gifts and annuity
purchases planned for the first year) or at an **assumed age at death** taken
from the cashflow forecast, and works out the inheritance tax:

* Second-death basis (default for couples): the first death (the client's,
  unless set otherwise) and then the survivor's. Each account and property is
  left to someone (``left_to``), or follows the will's residue: to the partner
  on the first death and to the children on the second, by default. What is
  left to the partner is spouse-exempt and joins the survivor's estate; what is
  left to anyone else is taxed on the first death against that person's own
  bands, and the share of the bands they don't use passes to the survivor. When
  everything goes to the partner, the survivor's estate has two nil rate bands
  and two residence nil rate bands. Single basis: the client's own estate
  (their own items plus half of joint ones) with one of each, plus any share
  transferred from a previous late spouse.
* Left to charity is exempt, and if at least 10% of the estate's baseline
  amount goes to charity, the rest is taxed at 36% instead of 40%.
* Unused pension funds count in the estate on deaths from 6 April 2027.
  Pension money used to buy an annuity has no value on death.
* The residence nil rate band applies to a home (an asset marked "rnrb", by
  default the main residence) left to direct descendants, up to its value less
  any mortgage, and is reduced by £1 for every £2 the estate is over £2m. Lifetime
  gifts are not counted in that test.
* Gifts (life events of kind "gift" or "trust", and gifts made before the plan)
  are potentially exempt (PETs) or chargeable lifetime transfers (CLTs). If
  death is within 7 years they fail: they use the nil rate band first, in date
  order, and any excess is taxed at 40% less taper relief (3-7 years).
* Debts secured on a property (mortgages) are deducted from it. Business and
  agricultural relief is a share of an item's value.

For a valuation "now" with lifetime gifts there are two results: death more
than 7 years after the gifts (they are all exempt) and death within 7 years
(they all fail, shown before taper relief), as in the firm's IHT reports.

Everything is in today's terms. The bands are frozen in cash terms until
``IHTSettings.frozen_until``, so they shrink in today's money until then and
are assumed to rise with inflation after.

Simplifications: both deaths are valued at the same point; lifetime gifts are
set against the survivor's (second) estate; a home left to a trust is treated
as not qualifying for the residence band. Not modelled: the 14-year rule for
CLTs, lifetime IHT on CLTs, the downsizing addition, quick succession relief,
the cap on 100% business and agricultural relief, and income tax on inherited
pensions.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date

from .engine import Forecast, age_on, project
from .models import ASSET_KINDS, LEFT_TO, Frequency, IHTSettings, Plan, PotType, owner_role

PLANNING = {
    "estate": "Leave to Residual Estate",
    "rnrb": "Legacy to Direct Descendant (RNRB)",
    "exempt": "Exempt (spouse or charity)",
    "outside": "Outside the estate (e.g. in trust)",
}
POT_CATEGORY = {"pension": "D.C. Pension"}
GIFT_TYPES = {"pet": "Potentially exempt transfer", "clt": "Chargeable lifetime transfer", "exempt": "Exempt gift"}


def taper_relief(years: float) -> float:
    """Share of the tax on a failed gift taken off for the years survived."""
    if years < 3:
        return 0.0
    if years >= 7:
        return 1.0
    return {3: 0.2, 4: 0.4, 5: 0.6, 6: 0.8}[int(years)]


@dataclass
class EstateLine:
    name: str
    category: str
    owner: str
    planning: str  # key of PLANNING, or "pension_excluded"
    value: float  # the share counted for this estate, before debts and reliefs
    debt: float = 0.0
    relief: float = 0.0
    kind: str = ""  # pot type or asset kind
    # Who receives it (a key of LEFT_TO, resolved through the will), and on which
    # death: "first" for the first of a couple to die, "" for the final estate.
    beneficiary: str = ""
    death: str = ""
    chosen: bool = False  # True when left_to was set on the item (not the will's residue)
    # Value taxed at the IHT rate, per outcome (same order as IHTResult.outcomes).
    liable: list[float] = field(default_factory=list)

    @property
    def in_estate(self) -> bool:
        return self.planning in ("estate", "rnrb", "exempt")

    @property
    def exempt(self) -> bool:
        """Spouse or charity exemption."""
        return self.planning == "exempt" or self.beneficiary in ("partner", "charity")

    @property
    def residence(self) -> bool:
        """A home passing to direct descendants: can use the residence nil rate band."""
        return self.planning == "rnrb" and self.beneficiary in ("", "children")

    @property
    def label(self) -> str:
        """How it is treated, for reports."""
        if self.planning == "pension_excluded":
            return "Outside the estate before 6 April 2027"
        if self.planning in ("outside", "exempt") or not self.chosen and self.beneficiary in ("", "children"):
            return PLANNING[self.planning]
        b = self.beneficiary
        text = {"partner": "Left to spouse (exempt)", "charity": "Left to charity (exempt)",
                "children": "Left to children" + (" (RNRB)" if self.residence else ""),
                "family": "Left to other people", "trust": "Left to a discretionary trust"}.get(b, PLANNING[self.planning])
        return text

    @property
    def net(self) -> float:
        return max(0.0, self.value - self.debt - self.relief)


@dataclass
class GiftLine:
    name: str
    amount: float  # today's terms
    gift_type: str
    owner: str
    when: date
    years_before_death: float | None  # None for a valuation now


@dataclass
class IHTOutcome:
    label: str
    gross_estate: float = 0.0
    debts: float = 0.0
    exempt: float = 0.0
    reliefs: float = 0.0
    pensions_in_estate: float = 0.0
    annuitised: float = 0.0
    gifts: float = 0.0  # lifetime gifts made (outside the estate)
    failed_gifts: float = 0.0  # chargeable gifts that fail (after annual exemptions)
    nil_rate_band: float = 0.0
    nrb_used_by_gifts: float = 0.0
    nrb_used_by_estate: float = 0.0
    rnrb_max: float = 0.0
    rnrb_lost: float = 0.0  # to the £2m taper
    rnrb_used: float = 0.0
    taxable_estate: float = 0.0
    tax_on_estate: float = 0.0
    tax_on_gifts_before_taper: float = 0.0
    taper_relief: float = 0.0
    tax_on_gifts: float = 0.0
    total_tax: float = 0.0
    passing_to_family: float = 0.0
    taper_applied: bool = False  # True when gift tax includes taper relief
    charity: float = 0.0  # left to charity in the final estate
    estate_rate: float = 0.40  # 36% when enough is left to charity
    first_death: "FirstDeath | None" = None

    @property
    def net_estate(self) -> float:
        return self.gross_estate - self.debts


@dataclass
class FirstDeath:
    """The first death of a couple, on the second-death basis."""
    name: str
    estate: float = 0.0  # the first to die's share, net of debts
    to_partner: float = 0.0
    to_charity: float = 0.0
    to_others: float = 0.0  # net value left to anyone else (taxable)
    reliefs: float = 0.0
    nil_rate_band: float = 0.0
    nrb_used: float = 0.0
    rnrb_max: float = 0.0
    rnrb_used: float = 0.0
    taxable: float = 0.0
    rate: float = 0.40
    tax: float = 0.0
    nrb_passed: float = 1.0  # share of each band passing to the survivor
    rnrb_passed: float = 1.0


@dataclass
class IHTResult:
    plan_name: str
    description: str
    basis: str
    valuation: str  # "now" | "forecast"
    death_date: date
    ages: dict[str, int]  # {"client": 70, "partner": 69}
    pensions_counted: bool
    lines: list[EstateLine]
    gifts: list[GiftLine]
    outcomes: list[IHTOutcome]
    first_death: FirstDeath | None = None

    @property
    def has_gift_columns(self) -> bool:
        return len(self.outcomes) > 1

    @property
    def total_gross_assets(self) -> float:
        return sum(l.value for l in self.lines)

    @property
    def first_lines(self) -> list[EstateLine]:
        return [l for l in self.lines if l.death == "first"]

    @property
    def estate_lines(self) -> list[EstateLine]:
        return [l for l in self.lines if l.death != "first"]


def _snapshot_plan(plan: Plan) -> Plan:
    """The plan with only first-year actions (sales, purchases, one-off events,
    annuities) and no growth, charges, income or spending: values "now"."""
    p = copy.deepcopy(plan)
    a = p.assumptions
    start = age_on(p.client.date_of_birth, p.start_date)
    a.inflation = 0.0
    a.part_first_year = False
    a.growth_timing = "after_flows"
    a.end_age = start + 1
    a.surplus_to_save = 0.0
    p.incomes, p.expenses, p.contributions, p.withdrawals, p.one_off_charges = [], [], [], [], []
    p.events = [e for e in p.events if e.frequency == Frequency.ONE_OFF and e.start_date is None
                and e.start_age <= start]
    for e in p.events:
        e.start_age = start
    for pot in p.pots:
        pot.growth_rate, pot.growth_custom, pot.atr = 0.0, True, None
        pot.charges, pot.charge_rate, pot.initial_fee, pot.platform = [], 0.0, 0.0, None
    for x in p.assets:
        x.growth_rate = 0.0
    return p


def _years_after(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 February
        return date(d.year + years, 2, 28)


def _years_between(a: date, b: date) -> float:
    """Whole years from a to b (by calendar date), plus the part year."""
    if b <= a:
        return 0.0
    whole = b.year - a.year - ((b.month, b.day) < (a.month, a.day))
    anniversary = _years_after(a, whole)
    return whole + (b - anniversary).days / 365.0


def _people_ages(plan: Plan, on: date) -> dict[str, int]:
    out = {"client": age_on(plan.client.date_of_birth, on)}
    if plan.partner:
        out["partner"] = age_on(plan.partner.date_of_birth, on)
    return out


def _owner_label(plan: Plan, owner) -> str:
    first = lambda p: p.name.split()[0] if p and p.name else ""
    r = owner_role(owner, plan)
    if r == "joint":
        return f"{first(plan.client)} & {first(plan.partner)} (joint)" if plan.partner else plan.client.name
    return (plan.partner if r == "partner" else plan.client).name


def iht_valuation(plan: Plan, settings: IHTSettings | None = None, death_age: int | None = ...,
                  forecast: Forecast | None = None) -> IHTResult:
    """The inheritance tax on the plan's estate.

    ``death_age`` (the client's) overrides the settings' age; ``None`` values
    the estate now. ``forecast`` can be passed in to avoid projecting again.
    """
    s = settings or plan.assumptions.iht
    if death_age is ...:
        death_age = s.death_age
    infl = plan.assumptions.inflation
    start_age = age_on(plan.client.date_of_birth, plan.start_date)

    def row_start(i: int) -> date:
        """The date plan year ``i`` starts (birthday to birthday, or whole years from the start)."""
        if i == 0:
            return plan.start_date
        if getattr(plan.assumptions, "part_first_year", True):
            return _years_after(plan.client.date_of_birth, start_age + i)
        return _years_after(plan.start_date, i)

    if death_age is None:
        valuation = "now"
        f = project(_snapshot_plan(plan))
        row = f.rows[0]
        elapsed = 0.0
        death_date = plan.start_date
        rows_to_death = f.rows[:1]
    else:
        valuation = "forecast"
        f = forecast or project(plan)
        idx = max(0, min(len(f.rows) - 1, death_age - start_age))
        row = f.rows[idx]
        elapsed = sum(r.fraction for r in f.rows[:idx + 1])
        death_date = row_start(idx + 1)
        rows_to_death = f.rows[:idx + 1]

    # Bands in today's terms: frozen in cash until frozen_until, then rising with inflation.
    unfreeze = max(0.0, (date(s.frozen_until, 4, 6) - plan.start_date).days / 365.25)
    band_scale = (1 + infl) ** -min(elapsed, unfreeze)
    couple = s.basis == "second_death" and plan.partner is not None
    nrb_one = s.nil_rate_band * band_scale
    rnrb_one = s.residence_nil_rate_band * band_scale
    threshold = s.taper_threshold * band_scale
    pensions_counted = death_date >= s.pensions_from or (valuation == "now" and s.pensions_now)
    first_role = (s.first_death if s.first_death in ("client", "partner") else "client") if couple else None
    first_person = (plan.partner if first_role == "partner" else plan.client) if couple else None

    def weight(owner) -> float:
        if couple:
            return 1.0
        r = owner_role(owner, plan)
        return {"client": 1.0, "joint": 0.5 if plan.partner else 1.0, "partner": 0.0}[r]

    def first_share(owner) -> float:
        """The first to die's share of an item (couples, second-death basis)."""
        r = owner_role(owner, plan)
        return 1.0 if r == first_role else (0.5 if r == "joint" else 0.0)

    def resolve(left_to: str, stage: str) -> str:
        """Who receives an item on this death ("first", "second" or "single")."""
        b = left_to if left_to in LEFT_TO and left_to else ""
        if not b:
            b = s.residue_first if stage == "first" else s.residue_second
        if b == "partner" and stage == "second":
            b = s.residue_second if s.residue_second != "partner" else "children"
        if b == "partner" and stage == "single" and plan.partner is None:
            b = "children"
        return b or "children"

    # ------------------------------------------------------------------ estate lines
    # Each item: (sort order, line template, value, debt, relief share, left_to).
    lines: list[tuple[int, EstateLine]] = []
    first_items: list[tuple[int, EstateLine]] = []
    first_total = {"net": 0.0, "partner": 0.0}

    def add(order: int, name, cat, owner, planning, value, debt, relief_share, kind, left_to):
        chosen = bool(left_to and left_to in LEFT_TO)
        if not couple:
            w = weight(owner)
            v, d = value * w, debt * w
            if v <= 0.005 and d <= 0.005:
                return
            lines.append((order, EstateLine(name, cat, _owner_label(plan, owner), planning, v, debt=d,
                                            relief=max(0.0, v - d) * relief_share, kind=kind,
                                            beneficiary=resolve(left_to, "single"), chosen=chosen)))
            return
        survivor = 1.0
        f = first_share(owner)
        if f > 0 and planning in ("estate", "rnrb", "exempt"):
            b1 = resolve(left_to, "first")
            v1, d1 = value * f, debt * f
            first_total["net"] += max(0.0, v1 - d1)
            if b1 == "partner" or planning == "exempt":
                first_total["partner"] += max(0.0, v1 - d1) if b1 == "partner" else 0.0
            else:
                survivor -= f
                first_items.append((order, EstateLine(name, cat, _owner_label(plan, owner), planning, v1, debt=d1,
                                                      relief=max(0.0, v1 - d1) * relief_share, kind=kind,
                                                      beneficiary=b1, death="first", chosen=chosen)))
        v, d = value * survivor, debt * survivor
        if v <= 0.005 and d <= 0.005:
            return
        lines.append((order, EstateLine(name, cat, _owner_label(plan, owner), planning, v, debt=d,
                                        relief=max(0.0, v - d) * relief_share, kind=kind,
                                        beneficiary=resolve(left_to, "second"), chosen=chosen)))

    for n, pot in enumerate(plan.pots):
        v = row.pots[pot.id].closing
        if v <= 0.005:
            continue
        planning = pot.iht or "estate"
        if pot.type == PotType.PENSION and not pensions_counted and planning != "outside":
            planning = "pension_excluded"
        cat = POT_CATEGORY.get(pot.type.value, "Cash / Investments")
        order = 0 if pot.type == PotType.PENSION else (2 if pot.type in (PotType.CASH, PotType.CURRENT_ACCOUNT) else 1)
        add(order * 1000 + n, pot.name, cat, pot.owner, planning, v, 0.0, pot.iht_relief or 0.0, pot.type.value,
            getattr(pot, "left_to", ""))
    for n, x in enumerate(plan.assets):
        ay = row.assets.get(x.id)
        if ay is None or ay.closing <= 0.005:
            continue
        kind_label = ASSET_KINDS.get(x.kind, x.kind)
        cat = f"Property - {kind_label}" if x.is_property else kind_label
        planning = x.iht_treatment
        order = 4 if planning == "rnrb" else 3
        add(order * 1000 + n, x.name, cat, x.owner, planning, ay.closing, ay.mortgage, x.iht_relief or 0.0, x.kind,
            getattr(x, "left_to", ""))
    if row.overdraft > 0.005:
        lines.append((2999, EstateLine("Borrowing to meet spending", "Debt", _owner_label(plan, "joint"), "estate",
                                       0.0, debt=row.overdraft, kind="debt")))
    lines.sort(key=lambda t: t[0])
    first_items.sort(key=lambda t: t[0])
    est = [l for _, l in lines]
    first_lines = [l for _, l in first_items]

    # ------------------------------------------------------------------ first death
    def estate_rate(chargeable: float, charity: float, nrb_avail: float) -> float:
        """36% when at least 10% of the baseline amount is left to charity."""
        baseline = chargeable + charity - nrb_avail
        return 0.36 if charity > 0.005 and baseline > 0 and charity >= 0.1 * baseline else s.rate

    first: FirstDeath | None = None
    if couple:
        first = FirstDeath(first_person.name)
        first.estate = first_total["net"]
        first.to_partner = first_total["partner"]
        first.nil_rate_band = nrb_one
        rnrb_lost = min(rnrb_one, max(0.0, (first.estate - threshold) / 2))
        first.rnrb_max = rnrb_one - rnrb_lost
        taxable_lines = [l for l in first_lines if not l.exempt]
        first.to_charity = sum(l.net for l in first_lines if l.beneficiary == "charity")
        first.reliefs = sum(l.relief for l in taxable_lines)
        first.to_others = sum(l.net for l in taxable_lines)
        first.rnrb_used = min(first.rnrb_max, sum(l.net for l in taxable_lines if l.residence))
        first.nrb_used = min(nrb_one, max(0.0, first.to_others - first.rnrb_used))
        first.taxable = max(0.0, first.to_others - first.rnrb_used - nrb_one)
        first.rate = estate_rate(first.to_others, first.to_charity, nrb_one)
        first.tax = first.taxable * first.rate
        first.nrb_passed = (nrb_one - first.nrb_used) / nrb_one if nrb_one else 0.0
        first.rnrb_passed = (first.rnrb_max - first.rnrb_used) / first.rnrb_max if first.rnrb_max > 0 else 0.0
        # Liable value per line: the residence band, then the nil rate band, in order.
        rl, nl = first.rnrb_used, nrb_one
        for l in first_lines:
            if l.exempt:
                l.liable.append(0.0)
                continue
            v = l.net
            if l.residence:
                take = min(rl, v)
                rl -= take
                v -= take
            take = min(nl, v)
            nl -= take
            l.liable.append(v - take)
        nrb = nrb_one * (1 + first.nrb_passed)
        rnrb_full = rnrb_one * (1 + first.rnrb_passed)
    else:
        nrb = nrb_one * (1 + min(1.0, s.transferred_nrb))
        rnrb_full = rnrb_one * (1 + min(1.0, s.transferred_rnrb))

    annuitised = sum(r.annuities_bought for r in rows_to_death)

    # ------------------------------------------------------------------ gifts
    gifts: list[GiftLine] = []
    for r in rows_to_death:
        for e in r.events:
            ev = next((x for x in plan.events if x.name == e["name"]), None)
            gtype = ev.iht_gift if ev is not None else None
            if not gtype or not e["amount"]:
                continue
            when = row_start(rows_to_death.index(r))
            yrs = None if valuation == "now" else _years_between(when, death_date)
            gifts.append(GiftLine(e["name"], e["amount"] * weight(ev.owner if ev else None), gtype,
                                  _owner_label(plan, ev.owner if ev else None), when, yrs))
    for g in plan.past_gifts:
        yrs = _years_between(g.date, plan.start_date if valuation == "now" else death_date)
        if yrs < 7:
            gifts.append(GiftLine(g.name, g.amount * weight(g.owner), g.gift_type, _owner_label(plan, g.owner),
                                  g.date, yrs))
    gifts.sort(key=lambda g: g.when)

    # ------------------------------------------------------------------ outcomes
    plan_gifts = [g for g in gifts if g.gift_type != "exempt" and g.when >= plan.start_date]
    if valuation == "now" and plan_gifts:
        scenarios = [("Death after 7 years", False), ("Death within 7 years", True)]
    else:
        scenarios = [("Death now" if valuation == "now" else f"Death at age {death_age}", None)]

    outcomes = []
    for label, all_fail in scenarios:
        o = IHTOutcome(label)
        o.gross_estate = sum(l.value for l in est if l.in_estate)
        o.debts = sum(l.debt for l in est if l.in_estate)
        o.exempt = sum(max(0.0, l.value - l.debt) for l in est if l.in_estate and l.exempt)
        o.charity = sum(l.net for l in est if l.in_estate and l.beneficiary == "charity" and l.planning != "exempt")
        o.reliefs = sum(l.relief for l in est if l.in_estate and not l.exempt)
        o.first_death = first
        o.pensions_in_estate = sum(l.value for l in est if l.in_estate and l.kind == "pension")
        o.annuitised = annuitised
        o.gifts = sum(g.amount for g in gifts if g.gift_type != "exempt")
        o.nil_rate_band = nrb

        # Failed gifts use the nil rate band first, in date order.
        used_by_year: dict[tuple[str, int], float] = {}
        cum = 0.0
        tax_before = tax_after = 0.0
        for g in gifts:
            if g.gift_type == "exempt":
                continue
            if all_fail is None:
                fails = g.years_before_death is not None and g.years_before_death < 7
            elif g.when < plan.start_date:
                fails = all_fail  # past gifts: treated with the plan's gifts
            else:
                fails = all_fail
            if not fails:
                continue
            chargeable = g.amount
            if s.use_annual_exemptions:
                key = (g.owner, g.when.year)
                allowance = s.annual_exemption * (2 if (g.owner, g.when.year - 1) not in used_by_year else 1)
                left = max(0.0, allowance - used_by_year.get(key, 0.0))
                used = min(left, chargeable)
                used_by_year[key] = used_by_year.get(key, 0.0) + used
                chargeable -= used
            over_before = max(0.0, cum - nrb)
            cum += chargeable
            excess = max(0.0, cum - nrb) - over_before
            t = excess * s.rate
            relief = taper_relief(g.years_before_death) if (all_fail is None and g.years_before_death is not None) else 0.0
            tax_before += t
            tax_after += t * (1 - relief)
            o.failed_gifts += chargeable
        o.nrb_used_by_gifts = min(nrb, o.failed_gifts)
        o.tax_on_gifts_before_taper = tax_before
        o.tax_on_gifts = tax_after
        o.taper_relief = tax_before - tax_after
        o.taper_applied = all_fail is None and o.taper_relief > 0

        # Residence nil rate band, tapered on the estate before reliefs and exemptions.
        o.rnrb_lost = min(rnrb_full, max(0.0, (o.net_estate - threshold) / 2))
        o.rnrb_max = rnrb_full - o.rnrb_lost
        residence = sum(l.net for l in est if l.in_estate and l.residence and not l.exempt)
        o.rnrb_used = min(o.rnrb_max, residence)

        chargeable_estate = sum(l.net for l in est if l.in_estate and not l.exempt) \
            - sum(l.debt for l in est if l.kind == "debt")
        nrb_left = nrb - o.nrb_used_by_gifts
        o.nrb_used_by_estate = min(nrb_left, max(0.0, chargeable_estate - o.rnrb_used))
        o.taxable_estate = max(0.0, chargeable_estate - o.rnrb_used - nrb_left)
        o.estate_rate = estate_rate(chargeable_estate, o.charity, nrb_left)
        o.tax_on_estate = o.taxable_estate * o.estate_rate
        first_tax = first.tax if first else 0.0
        o.total_tax = o.tax_on_estate + o.tax_on_gifts + first_tax
        first_family = (first.to_others - first.tax) if first else 0.0
        o.passing_to_family = o.net_estate - o.exempt + o.gifts - o.tax_on_estate - o.tax_on_gifts + first_family
        outcomes.append(o)

        # Liable value per line: the residence band against the home, then the
        # nil rate band against the items in the order listed.
        rnrb_left, nrb_rest = o.rnrb_used, nrb_left
        for l in est:
            if not l.in_estate or l.exempt or l.kind == "debt":
                l.liable.append(0.0)
                continue
            v = l.net
            if l.residence:
                take = min(rnrb_left, v)
                rnrb_left -= take
                v -= take
            take = min(nrb_rest, v)
            nrb_rest -= take
            l.liable.append(v - take)
        debt_lines = [l for l in est if l.kind == "debt"]
        if debt_lines and o.taxable_estate < sum(l.liable[-1] for l in est):
            # Unsecured debt reduces what's taxed; take it off the last liable items.
            cut = sum(l.liable[-1] for l in est) - o.taxable_estate
            for l in reversed(est):
                c = min(cut, l.liable[-1])
                l.liable[-1] -= c
                cut -= c

    for l in first_lines:  # the first death is the same in every outcome
        l.liable = l.liable[:1] * len(outcomes)
    ages = _people_ages(plan, death_date)
    return IHTResult(plan_name=plan.name, description=getattr(plan, "description", "") or "", basis=s.basis if couple else "single",
                     valuation=valuation, death_date=death_date, ages=ages, pensions_counted=pensions_counted,
                     lines=first_lines + est, gifts=gifts, outcomes=outcomes, first_death=first)


def iht_by_age(plan: Plan, settings: IHTSettings | None = None, forecast: Forecast | None = None) -> list[tuple[int, float]]:
    """IHT if death (the second death, on that basis) happened at the end of each forecast year."""
    f = forecast or project(plan)
    out = []
    for r in f.rows:
        res = iht_valuation(plan, settings, death_age=r.age, forecast=f)
        out.append((r.age, res.outcomes[0].total_tax))
    return out
