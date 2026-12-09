"""Neutral fact-find record, independent of the source system."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class FFPerson:
    name: str = ""
    date_of_birth: date | None = None
    marital_status: str | None = None
    employment_status: str | None = None
    retirement_age: int | None = None
    state_pension_age: int | None = None
    state_pension_weekly: float | None = None
    health: str | None = None
    smoker: bool | None = None
    scottish_taxpayer: bool | None = None
    life_expectancy: int | None = None


@dataclass
class FFItem:
    """An income or expense line."""

    name: str
    amount: float
    frequency: str  # weekly | monthly | quarterly | annual | one_off
    owner: str | None = None
    category: str | None = None  # e.g. housing, motoring
    priority: str | None = None  # essential | discretionary
    timeframe: str | None = None  # as written in the source
    net: bool | None = None
    kind: str | None = None  # incomes: employment | state_pension | db_pension | rental | other ...
    # A gross income that the fact find also gives net: the net amount and frequency.
    net_amount: float | None = None
    net_frequency: str | None = None
    # From the standard import template: exact ages and increase (None = inflation).
    start_age: int | None = None
    end_age: int | None = None
    increase: float | None = None
    asset: str | None = None  # description of the property or asset it is tied to


@dataclass
class FFHolding:
    """A pension, savings or investment holding."""

    kind: str  # pension | isa | gia | cash | other
    name: str
    value: float
    provider: str | None = None
    owner: str | None = None
    reference: str | None = None
    valuation_date: date | None = None
    # From the standard import template.
    charge: float | None = None  # current ongoing charges, % a year
    atr: int | None = None
    managed: bool | None = None
    iht: str | None = None  # estate | exempt | outside
    left_to: str | None = None  # key of cashflow_engine.models.LEFT_TO
    notes: str | None = None


@dataclass
class FFAsset:
    """A non-financial asset, such as a home."""

    description: str
    value: float
    original_value: float | None = None
    owner: str | None = None
    # From the standard import template.
    kind: str | None = None  # an ASSET_KINDS key
    share: float | None = None  # share owned (0-1)
    mortgage: float | None = None
    mortgage_end_age: int | None = None
    growth: float | None = None  # None = inflation
    iht: str | None = None  # rnrb | estate | exempt | outside
    left_to: str | None = None  # key of cashflow_engine.models.LEFT_TO
    notes: str | None = None


@dataclass
class FFGift:
    """A gift made in the last 7 years (for inheritance tax)."""

    description: str
    amount: float
    date: date
    gift_type: str = "pet"
    owner: str | None = None


@dataclass
class FactFind:
    source: str  # "cashcalc" | "io"
    clients: list[FFPerson] = field(default_factory=list)
    completed_on: date | None = None
    incomes: list[FFItem] = field(default_factory=list)
    expenses: list[FFItem] = field(default_factory=list)
    holdings: list[FFHolding] = field(default_factory=list)
    other_assets: list[FFAsset] = field(default_factory=list)
    liabilities: list[dict] = field(default_factory=list)
    gifts: list[FFGift] = field(default_factory=list)
    # Settings given in the import (template): start_date, inflation, atr, basis, end_age, return_scenario.
    assumptions: dict = field(default_factory=dict)
    objectives: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def warn(self, message: str) -> None:
        self.warnings.append(message)
