"""Plan data model.

Everything the engine needs to run a forecast lives in a ``Plan``. The model is
plain data (dataclasses) so it can be saved to JSON, versioned for the audit
trail and copied safely to build scenarios.

Conventions
-----------
* Money is in pounds, entered in **today's terms** (the value at the plan start).
* Rates are decimals: 0.05 means 5% a year.
* Ages are whole years of the primary client. An item runs from ``start_age``
  up to and including ``end_age``.
* ``inflation=None`` on an item means "use the plan's assumed inflation", so the
  item keeps its value in today's terms.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum

from .platforms import Platform
from .tax import TaxRules


class PotType(str, Enum):
    CURRENT_ACCOUNT = "current_account"
    CASH = "cash"
    ISA = "isa"
    GIA = "gia"
    PENSION = "pension"  # SIPP, personal, workplace DC
    OTHER = "other"


class Frequency(str, Enum):
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"
    ONE_OFF = "one_off"


PER_YEAR = {
    Frequency.WEEKLY: 52,
    Frequency.MONTHLY: 12,
    Frequency.QUARTERLY: 4,
    Frequency.ANNUAL: 1,
}


@dataclass
class Person:
    name: str
    date_of_birth: date
    retirement_age: int | None = None
    state_pension_age: int | None = None
    life_expectancy: int | None = None
    scottish_taxpayer: bool = False


CHARGE_KINDS = {
    "fmc": "Fund management charge (FMC/OCF)",
    "platform": "Platform charge",
    "dfm": "Discretionary fund management (DFM)",
    "transaction": "Transaction costs",
    "adviser": "Ongoing adviser charge",
    "other": "Other ongoing charge",
    "fixed": "Fixed annual fee",
}


# Charges that the firm takes, so they only apply to products the firm manages.
FIRM_CHARGE_KINDS = {"adviser"}


@dataclass
class Charge:
    """One ongoing charge on a pot: a % of the pot's value, or a fixed £ a year.

    A charge can instead be tiered by value (``tiers``), as many platforms are.
    Each tier is ``[upper, rate]`` with the upper limit in £ (today's money) and
    ``None`` for the top tier. With ``tier_basis`` "banded" each slice of the
    value pays its own tier's rate; with "whole" the whole value pays the rate
    of the tier it falls in.
    """

    kind: str  # one of CHARGE_KINDS
    rate: float = 0.0  # % of value per year
    amount: float = 0.0  # fixed £ per year, today's terms (rises with inflation)
    name: str | None = None
    tiers: list[list] | None = None  # [[upper £ or None, rate], ...]
    tier_basis: str = "banded"  # "banded" | "whole"

    @property
    def label(self) -> str:
        return self.name or CHARGE_KINDS.get(self.kind, self.kind)

    def percent_on(self, value: float) -> float:
        """The charge as £ a year on ``value``, excluding any fixed amount."""
        if not self.tiers:
            return value * self.rate
        if self.tier_basis == "whole":
            for upper, rate in self.tiers:
                if upper is None or value <= upper:
                    return value * rate
            return value * self.tiers[-1][1]
        total, lower = 0.0, 0.0
        for upper, rate in self.tiers:
            top = value if upper is None else min(value, upper)
            if top > lower:
                total += (top - lower) * rate
            if upper is None or value <= upper:
                break
            lower = upper
        return total

    def effective_rate(self, value: float) -> float:
        if not self.tiers:
            return self.rate
        return self.percent_on(value) / value if value > 0 else self.tiers[0][1]


@dataclass
class Pot:
    """A savings pot, investment or pension."""

    id: str
    name: str
    type: PotType
    value: float
    growth_rate: float  # gross nominal return per year, before charges
    charge_rate: float = 0.0  # ongoing charges per year, % of value
    tax_rate: float = 0.0  # flat tax on withdrawals (e.g. 0.2, or 0.15 after 25% tax-free)
    owner: str | None = None
    # Where the growth assumption came from (for display and the audit trail).
    # The engine always uses growth_rate; these only record the basis.
    atr: int | None = None  # attitude to risk, 1-10
    portfolio: str | None = None  # e.g. a model portfolio name
    product: str | None = None  # e.g. "Premium Bonds"
    # When the pot has an ATR and growth isn't custom, growth comes from the
    # plan's ATR table and return scenario; otherwise growth_rate is used.
    growth_custom: bool = False
    # Itemised ongoing charges. When empty, ``charge_rate`` is used.
    charges: list[Charge] = field(default_factory=list)
    # "flat": withdrawals taxed at tax_rate. "uk": pension withdrawals taxed under
    # UK income tax with tax-free cash (pensions only).
    tax_mode: str = "flat"
    withdrawal_method: str = "ufpls"  # pensions: "ufpls" | "drawdown" | "tax_free_cash"
    crystallised: float = 0.0  # pensions: part of the value already crystallised
    # Products the firm manages. Only these pay the firm's ongoing adviser fee
    # and, when transferred in, the initial fee.
    managed: bool = False
    transfer: bool = False  # being transferred in (initial fee applies if managed)
    initial_fee: float = 0.0  # one-off % of the value, taken at the start of the plan
    # General investment accounts: "cgt" taxes gains on withdrawals. The base
    # cost is what was paid in (None = same as today's value, so no gain yet).
    cost_basis: float | None = None
    # Investment platform (e.g. "Aviva"): its tiered charges on the client's
    # total value there replace any "platform" charge in ``charges``.
    platform: str | None = None
    wrapper: str | None = None  # e.g. "isa", "pension_choice"; None = from the pot type
    # Inheritance tax: "estate" (left in the residual estate), "exempt" (to a
    # spouse or charity) or "outside" (outside the estate, e.g. written in trust).
    # Pensions count in the estate only on deaths from 6 April 2027.
    iht: str = "estate"
    iht_relief: float = 0.0  # business / agricultural relief, as a share (1.0 = 100%)
    # Who it is left to on death (a key of LEFT_TO): "" follows the will's residue.
    left_to: str = ""

    def active_charges(self) -> list[Charge]:
        """Ongoing charges that apply: the firm's own only on managed products."""
        items = self.charges or ([Charge("other", rate=self.charge_rate, name="Ongoing charges")]
                                 if self.charge_rate else [])
        return [c for c in items if (self.managed or c.kind not in FIRM_CHARGE_KINDS)
                and not (self.platform and c.kind == "platform")]

    def percent_charges(self, value: float | None = None) -> float:
        """Total % charges a year, at ``value`` (default: today's value) for tiered charges."""
        v = self.value if value is None else value
        return sum(c.effective_rate(v) for c in self.active_charges())

    def initial_charge(self) -> float:
        return self.initial_fee if (self.managed and self.transfer) else 0.0


@dataclass
class CashflowItem:
    """An income, expense, contribution or planned withdrawal."""

    name: str
    amount: float
    frequency: Frequency = Frequency.ANNUAL
    start_age: int = 0
    end_age: int | None = None  # None = until the end of the plan
    inflation: float | None = None  # None = assumed inflation (flat in today's terms)
    category: str | None = None  # e.g. "essential", "discretionary", "care"
    # Optional exact dates; they override the ages and pro-rate the year they fall in.
    start_date: date | None = None
    end_date: date | None = None
    # Whose it is: "client", "partner" or "joint" (None = the client). It decides
    # whose income tax it counts towards, and a partner's item uses the
    # partner's age for start_age and end_age.
    owner: str | None = None
    # Tied to a property or other asset (e.g. rent from it, or its running
    # costs): the item stops once the asset is sold and starts once it's bought.
    asset_id: str | None = None

    def active(self, age: int) -> bool:
        if self.frequency == Frequency.ONE_OFF:
            return age == self.start_age
        return age >= self.start_age and (self.end_age is None or age <= self.end_age)

    def annual_amount(self) -> float:
        if self.frequency == Frequency.ONE_OFF:
            return self.amount
        return self.amount * PER_YEAR[self.frequency]


INCOME_KINDS = ["employment", "self_employment", "state_pension", "db_pension", "rental", "investment", "other"]


@dataclass
class Income(CashflowItem):
    # Taxable incomes are entered gross and income tax is worked out on them;
    # non-taxable incomes are entered as the net amount received.
    taxable: bool = False
    kind: str = "other"


@dataclass
class Expense(CashflowItem):
    pass


@dataclass
class Contribution(CashflowItem):
    pot_id: str = ""
    external: bool = False  # True = paid from outside the plan's cashflow (e.g. employer)


@dataclass
class Withdrawal(CashflowItem):
    """A scheduled withdrawal from a pot, paid to the client as income."""

    pot_id: str = ""
    basis: str = "net"  # "net": amount received after tax; "gross": amount taken before tax
    method: str | None = None  # pensions: "ufpls" | "drawdown" | "tax_free_cash"; None = pot's default


ASSET_KINDS = {
    "main_residence": "Main residence",
    "second_home": "Second / holiday home",
    "buy_to_let": "Buy to let",
    "commercial": "Commercial property",
    "land": "Land",
    "business": "Business interest",
    "chattels": "Chattels and possessions",
    "other": "Other asset",
}

# Kinds of asset that are property (for CGT and reporting).
PROPERTY_KINDS = {"main_residence", "second_home", "buy_to_let", "commercial", "land"}


@dataclass
class Asset:
    """Property or another asset that is not drawn on to fund spending.

    It is shown alongside the savings and investments (as net worth) and is
    counted for inheritance tax. ``value`` is the whole asset's market value
    today; ``share`` is the part the client and partner own (0.5 for a half
    share with someone outside the plan). Growth is nominal, like a pot's;
    ``None`` means it keeps pace with inflation.

    ``mortgage`` is the debt secured on it (the clients' share), in pounds
    today. It is repaid evenly until ``mortgage_end_age`` (any repayments belong
    in Expenditure), or stays as it is, interest-only, if there's no end age.

    An asset bought later has ``buy_age``: its price (at today's value, grown
    at its rate) is paid from ``buy_pot_id`` or from the cashflow. An asset sold
    has ``sell_age``: the proceeds, after ``sale_costs`` (a % of the price), the
    mortgage, and CGT on investment property in a gross forecast, are paid into
    ``sale_pot_id``, or into the cashflow for the year if no account is chosen.
    """

    id: str
    name: str
    kind: str = "main_residence"
    value: float = 0.0
    share: float = 1.0
    owner: str | None = None  # "client", "partner", "joint"
    growth_rate: float | None = None  # nominal; None = inflation
    mortgage: float = 0.0
    mortgage_end_age: int | None = None
    buy_age: int | None = None
    buy_pot_id: str | None = None
    sell_age: int | None = None
    sale_costs: float = 0.0
    sale_pot_id: str | None = None
    # Base cost for CGT on a sale (investment property only). None = no gain.
    cost_basis: float | None = None
    # Inheritance tax: "rnrb" (a home left to direct descendants, which can use
    # the residence nil rate band), "estate", "exempt" or "outside". None = "rnrb"
    # for the main residence, otherwise "estate".
    iht: str | None = None
    iht_relief: float = 0.0  # business / agricultural relief, as a share
    # Who it is left to on death (a key of LEFT_TO): "" follows the will's residue.
    left_to: str = ""

    @property
    def iht_treatment(self) -> str:
        return self.iht or ("rnrb" if self.kind == "main_residence" else "estate")

    @property
    def is_property(self) -> bool:
        return self.kind in PROPERTY_KINDS

    @property
    def owned_value(self) -> float:
        return self.value * self.share


EVENT_KINDS = ["property_purchase", "home_improvements", "vehicle", "gift", "trust", "care", "healthcare", "other"]


@dataclass
class LifeEvent(CashflowItem):
    """A one-off or recurring cost, paid from a chosen pot or from the general cashflow."""

    pot_id: str | None = None  # None = paid from cashflow (any shortfall drawn in the usual order)
    kind: str = "other"
    # For gifts, how inheritance tax treats them: "pet" (potentially exempt: to a
    # person or a bare trust), "clt" (chargeable: e.g. a discretionary trust) or
    # "exempt" (spouse, charity, annual exemption, normal expenditure out of income).
    # None = "pet" for a gift event, otherwise not a gift.
    gift_type: str | None = None

    @property
    def iht_gift(self) -> str | None:
        if self.gift_type:
            return None if self.gift_type == "none" else self.gift_type
        return "pet" if self.kind in ("gift", "trust") else None


@dataclass
class AnnuityPurchase:
    """Buying a lifetime annuity with a pension pot.

    At ``age`` (the pot owner's), ``tax_free_share`` of the pot is taken as
    tax-free cash (paid into ``cash_pot_id``, or the first cash account) and the
    rest buys an annuity. The annuity pays ``rate`` x the purchase price a year
    (taxable, for life), rising by ``increase`` (None = with inflation), and has
    no value on death.
    """

    name: str
    pot_id: str
    age: int
    tax_free_share: float = 0.25
    rate: float = 0.0
    increase: float | None = 0.0
    cash_pot_id: str | None = None


@dataclass
class OneOffCharge:
    """A one-off percentage fee on a pot, e.g. an initial advice fee."""

    name: str
    pot_id: str
    rate: float
    age: int


@dataclass
class PastGift:
    """A gift made before the plan started, still within the IHT 7-year window."""

    name: str
    amount: float
    date: date
    gift_type: str = "pet"  # "pet" | "clt"
    owner: str | None = None


# Who an asset is left to on death. "children" means direct descendants (children,
# grandchildren, step-children), who can inherit a home with the residence nil
# rate band; "trust" is a discretionary trust (taxable, no residence band).
LEFT_TO = {
    "": "As the will's residue",
    "partner": "Spouse or civil partner",
    "children": "Children or grandchildren",
    "family": "Other people",
    "charity": "Charity",
    "trust": "Discretionary trust",
}


IHT_ACTIONS = {
    "gift": "Gift",                 # to a person (PET) or into a trust (PET or CLT)
    "trust": "Investment bond in trust",
    "annuity": "Buy an annuity",
    "sell": "Sell a property",
    "inherit": "Change who inherits",
}


@dataclass
class IHTAction:
    """One change in an IHT scenario. Which fields apply depends on ``kind``:

    * gift / trust: ``amount`` from ``pot_id`` by ``owner`` at ``age`` (the
      client's; None = now), as a ``gift_type`` "pet" or "clt".
    * annuity: the whole of pension ``pot_id`` at ``age`` (the owner's; None =
      now), with ``tax_free_share`` taken as cash and an income of ``rate``.
      With no ``pot_id``, every pension of ``owner``: "both" (default),
      "client" or "partner".
    * sell: property ``item_id`` at ``age`` (None = now), proceeds into ``pot_id``.
    * inherit: item ``item_id`` (an account or property) left to ``left_to``,
      and optionally its IHT treatment ``iht`` (e.g. "rnrb" for a new home).
    """

    kind: str = "gift"
    name: str = ""
    amount: float = 0.0
    pot_id: str | None = None
    item_id: str | None = None
    owner: str | None = None
    age: int | None = None
    gift_type: str = "pet"
    tax_free_share: float = 0.25
    rate: float = 0.05
    left_to: str = ""
    iht: str | None = None


@dataclass
class IHTScenario:
    """A way of handling the estate to reduce inheritance tax, applied on top
    of the plan without changing its growth or other assumptions."""

    id: str
    name: str
    description: str = ""
    actions: list[IHTAction] = field(default_factory=list)


@dataclass
class IHTSettings:
    """Inheritance tax rules and the assumptions for an IHT valuation."""

    nil_rate_band: float = 325_000
    residence_nil_rate_band: float = 175_000
    taper_threshold: float = 2_000_000  # the residence band falls £1 for every £2 above this
    rate: float = 0.40
    # The bands stay frozen in cash terms until the start of this tax year, then
    # are assumed to rise with inflation.
    frozen_until: int = 2031
    # Unused pension funds count in the estate on deaths from this date.
    pensions_from: date = field(default_factory=lambda: date(2027, 4, 6))
    # "second_death": a couple leaving everything to each other, so the survivor's
    # estate has both nil rate bands. "single": the client's own estate.
    basis: str = "second_death"
    # Share (0-1) of a previous late spouse's bands that the client can claim.
    transferred_nrb: float = 0.0
    transferred_rnrb: float = 0.0
    # The client's age at the assumed death; None = values now (as at the plan start).
    death_age: int | None = None
    # Each giver's £3,000 a year annual exemption, set against gifts when they fail.
    use_annual_exemptions: bool = False
    annual_exemption: float = 3_000
    # Count pensions in a valuation "now" even before 6 April 2027 (to show the new rules).
    pensions_now: bool = True
    # The wills (keys of LEFT_TO). On the second-death basis, who dies first, who
    # gets the residue on the first death, and who gets it on the second death.
    # Each account or property can be left to someone else (its ``left_to``).
    first_death: str = "client"
    residue_first: str = "partner"
    residue_second: str = "children"


@dataclass
class Assumptions:
    inflation: float = 0.025
    end_age: int = 100
    # Share of any yearly surplus that is saved (into ``surplus_pot_id``); the rest is spent.
    surplus_to_save: float = 0.0
    surplus_pot_id: str | None = None
    # Nominal interest on any unfunded shortfall once every pot is empty.
    overdraft_rate: float = 0.0
    # How a nominal rate becomes a real one: "additive" (r - i, as Voyant does)
    # or "fisher" ((1 + r) / (1 + i) - 1).
    real_rate_method: str = "additive"
    # True: the first year runs to the next birthday and is a part year (Voyant's
    # original forecasts). False: every year is a whole year from the start date
    # (Voyant's newer gross forecasts).
    part_first_year: bool = True
    # When growth is added each year: "after_flows" grows the balance left after
    # contributions and withdrawals (Voyant's original forecasts); "on_opening"
    # grows the opening balance, as if money moves at the end of the year
    # (Voyant's newer gross forecasts).
    growth_timing: str = "after_flows"
    # "gross": income entered before tax, with UK income tax, National Insurance
    # and CGT worked out. "net": income entered after tax and each account taxed
    # at its flat rate (Voyant's net forecast). The report says which it is.
    basis: str = "gross"
    # Assumed gross returns by attitude to risk: {"5": {"lower": .02, "central": .04, "upper": .06}}.
    # A copy is kept with each plan so a saved forecast keeps the returns it used.
    atr_returns: dict = field(default_factory=dict)
    return_scenario: str = "central"  # "lower" | "central" | "upper"
    # Charges already taken off the ATR returns (Neo, 2026-12-09: the benchmark
    # returns include DFM, fund and platform charges but not adviser charges).
    # For a pot whose growth comes from the ATR table these are not deducted
    # again; the adviser charge, other charges and fixed fees still are.
    atr_net_of: list[str] = field(default_factory=lambda: ["fmc", "dfm", "transaction", "platform"])
    tax_rules: TaxRules = field(default_factory=TaxRules)
    # Platform charge tables used by this plan (a copy of the firm's, editable per client).
    platforms: list[Platform] = field(default_factory=list)
    iht: IHTSettings = field(default_factory=IHTSettings)


@dataclass
class Plan:
    client: Person
    start_date: date
    pots: list[Pot] = field(default_factory=list)
    incomes: list[Income] = field(default_factory=list)
    expenses: list[Expense] = field(default_factory=list)
    contributions: list[Contribution] = field(default_factory=list)
    withdrawals: list[Withdrawal] = field(default_factory=list)
    one_off_charges: list[OneOffCharge] = field(default_factory=list)
    events: list[LifeEvent] = field(default_factory=list)
    # Property and other assets that aren't drawn on for spending.
    assets: list[Asset] = field(default_factory=list)
    annuities: list[AnnuityPurchase] = field(default_factory=list)
    # Gifts made before the plan starts (for the inheritance tax 7-year rule).
    past_gifts: list[PastGift] = field(default_factory=list)
    description: str = ""  # what this plan or scenario is, for reports
    # Inheritance tax planning scenarios: changes to how assets are handled
    # (gifts, trusts, annuities, sales, who inherits), applied on top of this
    # plan. Kept on the Baseline; separate from the cashflow scenarios.
    iht_scenarios: list[IHTScenario] = field(default_factory=list)
    # Pots drawn, in order, to cover a shortfall. Pots not listed are never drawn.
    withdrawal_order: list[str] = field(default_factory=list)
    assumptions: Assumptions = field(default_factory=Assumptions)
    partner: Person | None = None
    name: str = "Baseline"

    def pot(self, pot_id: str) -> Pot:
        for p in self.pots:
            if p.id == pot_id:
                return p
        raise KeyError(f"No pot with id {pot_id!r}")

    def asset(self, asset_id: str) -> Asset:
        for a in self.assets:
            if a.id == asset_id:
                return a
        raise KeyError(f"No asset with id {asset_id!r}")


# How each forecast basis is calculated, matching Voyant's two kinds of forecast:
# its net forecasts run birthday to birthday with a part first year and money moving
# before growth; its gross forecasts run whole years with growth on the opening balance.
BASIS_SETTINGS = {
    "net": {"basis": "net", "part_first_year": True, "growth_timing": "after_flows"},
    "gross": {"basis": "gross", "part_first_year": False, "growth_timing": "on_opening"},
}


def apply_basis(assumptions: "Assumptions", basis: str) -> "Assumptions":
    """Set a plan's forecast basis ("net" or "gross") and the year timing that goes with it."""
    if basis not in BASIS_SETTINGS:
        raise ValueError(f"Forecast basis must be net or gross, not {basis!r}")
    for k, v in BASIS_SETTINGS[basis].items():
        setattr(assumptions, k, v)
    return assumptions


def owner_role(owner: str | None, plan: "Plan") -> str:
    """Normalise an owner ("client", "partner", "joint", or a person's name) to a role."""
    if not owner:
        return "client"
    o = owner.strip().lower()
    if o in ("client", "partner", "joint"):
        return o if (o == "client" or plan.partner) else "client"
    if plan.partner:
        names = plan.partner.name.lower().split()
        if o == plan.partner.name.lower() or (names and o == names[0]):
            return "partner"
    return "client"
