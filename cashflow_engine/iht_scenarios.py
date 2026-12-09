"""Inheritance tax planning scenarios.

An IHT scenario changes only how the estate is handled: gifts, investment
bonds written in trust, annuity purchases, selling a property, and who each
item is left to. It is applied on top of the plan (normally the Baseline), so
growth, charges, income and spending stay as they are. The scenarios are kept
on the plan (``Plan.iht_scenarios``) and are separate from the cashflow
scenarios, which are saved copies of the whole plan.
"""

from __future__ import annotations

import copy

from .engine import age_on
from .models import (AnnuityPurchase, Frequency, IHTAction, IHTScenario, LifeEvent, Plan, PotType,
                     owner_role)


def _age_now(plan: Plan, who: str = "client") -> int:
    person = plan.partner if who == "partner" and plan.partner else plan.client
    return age_on(person.date_of_birth, plan.start_date)


def pension_owner(pot, plan: Plan) -> str:
    r = owner_role(pot.owner, plan)
    return "partner" if r == "partner" else "client"


def _cash_pot(plan: Plan) -> str | None:
    for p in plan.pots:
        if p.type in (PotType.CASH, PotType.CURRENT_ACCOUNT):
            return p.id
    return plan.pots[0].id if plan.pots else None


def apply_iht_scenario(plan: Plan, scenario: IHTScenario) -> Plan:
    """A copy of ``plan`` with the scenario's changes made, named after the scenario."""
    p = copy.deepcopy(plan)
    p.name = scenario.name
    p.description = scenario.description
    p.iht_scenarios = []
    items = {x.id: x for x in [*p.pots, *p.assets]}
    for n, a in enumerate(scenario.actions):
        if a.kind in ("gift", "trust"):
            if a.amount <= 0:
                continue
            p.events.append(LifeEvent(
                a.name or ("Investment bond in trust" if a.kind == "trust" else "Gift"), a.amount,
                Frequency.ONE_OFF, start_age=a.age if a.age is not None else _age_now(p),
                pot_id=a.pot_id, kind=a.kind, gift_type=a.gift_type or "pet", owner=a.owner,
                category="IHT planning"))
        elif a.kind == "annuity":
            if a.pot_id:
                chosen = [x for x in p.pots if x.id == a.pot_id]
            else:  # every pension of the person (or both people)
                whose = a.owner if a.owner in ("client", "partner") else "both"
                chosen = [x for x in p.pots if x.type == PotType.PENSION and x.value > 0
                          and (whose == "both" or pension_owner(x, p) == whose)]
            for pot in chosen:
                who = pension_owner(pot, p)
                age = a.age if a.age is not None else _age_now(p, who)
                p.annuities.append(AnnuityPurchase(f"Annuity from {pot.name}", pot.id, age,
                                                   tax_free_share=a.tax_free_share, rate=a.rate,
                                                   cash_pot_id=_cash_pot(p)))
        elif a.kind == "sell":
            x = next((x for x in p.assets if x.id == a.item_id), None)
            if x is None:
                continue
            x.sell_age = a.age if a.age is not None else _age_now(p)
            x.sale_pot_id = a.pot_id or x.sale_pot_id or _cash_pot(p)
        elif a.kind == "inherit":
            x = items.get(a.item_id or "")
            if x is None:
                continue
            x.left_to = a.left_to or ""
            if a.iht:
                x.iht = a.iht
    return p


def suggested_iht_scenarios(plan: Plan) -> list[IHTScenario]:
    """Starting points like those in the firm's IHT reports, sized from the plan.

    The adviser adds one with a click and then changes the amounts.
    """
    out: list[IHTScenario] = []
    cash = sorted([p for p in plan.pots if p.type in (PotType.CASH, PotType.CURRENT_ACCOUNT)],
                  key=lambda p: -p.value)
    invest = sorted([p for p in plan.pots if p.type in (PotType.GIA, PotType.ISA, PotType.OTHER)],
                    key=lambda p: -p.value)
    pensions = [p for p in plan.pots if p.type == PotType.PENSION and p.value > 0]
    homes = [x for x in plan.assets if x.kind == "main_residence"]
    source = (cash + invest)[0] if cash or invest else None
    bond_from = (invest + cash)[0] if invest or cash else None

    def rounded(v: float, step: float = 25_000) -> float:
        return max(step, round(v / step) * step)

    if source is not None:
        amount = rounded(min(250_000, source.value * 0.5))
        out.append(IHTScenario("sug-gift", "Gift to children now",
                               f"Gift £{amount:,.0f} to the children now from {source.name} (a PET: outside the "
                               "estate after 7 years)",
                               [IHTAction("gift", "Gift to children", amount, pot_id=source.id)]))
    if bond_from is not None:
        amount = rounded(min(500_000, bond_from.value * 0.75))
        out.append(IHTScenario("sug-trust", "Investment bond in trust",
                               f"Invest £{amount:,.0f} from {bond_from.name} in a bond written in an absolute "
                               "trust for the children (a PET)",
                               [IHTAction("trust", "Investment bond in trust", amount, pot_id=bond_from.id)]))
    if pensions:
        whose = {pension_owner(p, plan) for p in pensions}
        both = plan.partner is not None and whose == {"client", "partner"}
        out.append(IHTScenario("sug-annuity", "Buy annuities with the pensions",
                               "Take 25% tax-free cash and buy lifetime annuities with "
                               + ("both clients' pensions" if both else "the pensions")
                               + ", which removes them from the estate (an annuity has no value on death)",
                               [IHTAction("annuity", "Annuities", owner="both")]))
        if both:
            for who, person in (("client", plan.client), ("partner", plan.partner)):
                first = person.name.split()[0]
                out.append(IHTScenario(f"sug-annuity-{who}", f"Annuity: {first}'s pensions only",
                                       f"{first} takes 25% tax-free cash and buys a lifetime annuity with their "
                                       "pensions; the other pensions stay in the estate",
                                       [IHTAction("annuity", f"Annuity ({first})", owner=who)]))
    if pensions and source is not None:
        out.append(IHTScenario("sug-annuity-gift", "Annuities and a gift",
                               "Buy annuities with the pensions and gift to the children now",
                               [IHTAction("annuity", "Annuities", owner="both"),
                                IHTAction("gift", "Gift to children", rounded(min(250_000, source.value * 0.5)),
                                          pot_id=source.id)]))
    others = [x for x in plan.assets if x.is_property and x.kind != "main_residence"]
    if homes and others:
        home, new = homes[0], others[0]
        out.append(IHTScenario("sug-move", f"Sell {home.name} and live in {new.name}",
                               f"Sell {home.name} and move to {new.name}, which becomes the home passed to the "
                               "children (residence nil rate band); the proceeds are held in cash",
                               [IHTAction("sell", f"Sell {home.name}", item_id=home.id, pot_id=_cash_pot(plan)),
                                IHTAction("inherit", f"{new.name} becomes the home", item_id=new.id,
                                          iht="rnrb")]))
    if homes and plan.partner:
        out.append(IHTScenario("sug-home-first", "Home to the children on the first death",
                               f"The first to die leaves their share of {homes[0].name} to the children, using "
                               "their own residence nil rate band",
                               [IHTAction("inherit", f"{homes[0].name} to the children", item_id=homes[0].id,
                                          left_to="children")]))
    # The annuity scenarios come first: the default starting point.
    return sorted(out, key=lambda sc: 0 if sc.id.startswith("sug-annuity") and sc.id != "sug-annuity-gift" else 1)
