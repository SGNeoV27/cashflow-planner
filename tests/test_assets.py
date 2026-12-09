"""Property and other non-liquid assets: growth, mortgages, purchases, sales and net worth."""

from datetime import date

import pytest

from cashflow_engine import (
    Asset, Assumptions, Expense, Frequency, Income, Person, Plan, Pot, PotType, project,
)
from cashflow_engine.serialize import dumps, loads


def plan(*assets, inflation=0.0, basis="gross", **kw) -> Plan:
    """A client aged exactly 60 on 1 Jan 2027; whole years from the start date."""
    p = Plan(
        client=Person("Test", date(1967, 1, 1)),
        start_date=date(2027, 1, 1),
        pots=[Pot("cash", "Cash", PotType.CASH, 50_000, growth_rate=inflation)],
        withdrawal_order=["cash"],
        assets=list(assets),
        assumptions=Assumptions(inflation=inflation, end_age=70, basis=basis, part_first_year=False,
                                growth_timing="after_flows"),
        **kw,
    )
    return p


def test_asset_grows_in_real_terms_and_counts_in_net_worth():
    f = project(plan(Asset("home", "Home", value=400_000, growth_rate=0.04), inflation=0.02))
    r0, r1 = f.rows[0], f.rows[1]
    assert r0.assets["home"].opening == 400_000
    assert r0.asset_value == pytest.approx(408_000)  # 4% - 2% inflation
    assert r1.asset_value == pytest.approx(408_000 * 1.02)
    assert r0.net_worth == pytest.approx(r0.savings_end + 408_000)
    assert r0.net_worth_start == pytest.approx(450_000)
    # Liquid savings are untouched by the property.
    assert r0.savings_end == pytest.approx(50_000)


def test_growth_defaults_to_inflation_and_share_is_applied():
    f = project(plan(Asset("btl", "Half share", kind="buy_to_let", value=220_000, share=0.5), inflation=0.03))
    assert all(r.asset_value == pytest.approx(110_000) for r in f.rows)


def test_mortgage_is_repaid_evenly_to_its_end_age():
    f = project(plan(Asset("home", "Home", value=300_000, growth_rate=0.0, mortgage=100_000, mortgage_end_age=64)))
    debts = [round(r.liabilities) for r in f.rows[:6]]
    assert debts == [75_000, 50_000, 25_000, 0, 0, 0]
    assert f.rows[0].net_worth == pytest.approx(50_000 + 300_000 - 75_000)


def test_interest_only_mortgage_shrinks_in_real_terms():
    f = project(plan(Asset("home", "Home", value=300_000, mortgage=100_000), inflation=0.02))
    assert f.rows[0].liabilities == pytest.approx(100_000 / 1.02)


def test_sale_pays_proceeds_into_chosen_account_and_stops_rent():
    a = Asset("btl", "Rental flat", kind="buy_to_let", value=200_000, growth_rate=0.0, mortgage=50_000,
              sell_age=63, sale_costs=0.02, sale_pot_id="cash")
    p = plan(a, basis="net", incomes=[Income("Rent", 1_000, Frequency.MONTHLY, start_age=60, asset_id="btl")])
    f = project(p)
    sale = f.row_at_age(63)
    assert sale.assets["btl"].proceeds == pytest.approx(200_000 - 4_000 - 50_000)
    assert sale.pots["cash"].asset_sales == pytest.approx(146_000)
    assert sale.asset_value == 0 and sale.liabilities == 0
    assert f.row_at_age(62).total_income == pytest.approx(12_000)
    assert sale.total_income == 0  # the rent stops in the year of sale
    # The proceeds end up in cash (the rent is spent, as no surplus is saved).
    assert sale.savings_end == pytest.approx(50_000 + 146_000)
    assert f.asset_sale_age("btl") == 63


def test_sale_with_no_account_goes_to_the_cash_pot():
    f = project(plan(Asset("h", "House", value=100_000, growth_rate=0.0, sell_age=61)))
    assert f.row_at_age(61).pots["cash"].asset_sales == pytest.approx(100_000)


def test_cgt_on_investment_property_but_not_the_main_residence():
    btl = Asset("btl", "Flat", kind="buy_to_let", value=203_000, growth_rate=0.0, sell_age=61, cost_basis=100_000)
    home = Asset("home", "Home", kind="main_residence", value=500_000, growth_rate=0.0, sell_age=61, cost_basis=100_000)
    f = project(plan(btl, home))
    ay = f.row_at_age(61).assets
    assert ay["home"].cgt == 0
    # £103,000 gain less the £3,000 exempt amount; no other income so some at 18%, the rest at 24%.
    assert ay["btl"].cgt == pytest.approx(37_700 * 0.18 + (100_000 - 37_700) * 0.24, rel=0.02)
    assert f.row_at_age(61).cgt == pytest.approx(ay["btl"].cgt)


def test_purchase_paid_from_a_pot_less_the_mortgage():
    a = Asset("new", "New home", value=60_000, growth_rate=0.0, mortgage=20_000, buy_age=62, buy_pot_id="cash")
    f = project(plan(a))
    assert f.row_at_age(61).asset_value == 0
    r = f.row_at_age(62)
    assert r.asset_purchases == pytest.approx(40_000)
    assert r.pots["cash"].events_gross == pytest.approx(40_000)
    assert r.asset_value == pytest.approx(60_000) and r.liabilities == pytest.approx(20_000)
    assert r.events and r.events[0]["name"] == "Buy New home"
    assert r.net_worth == pytest.approx(r.net_worth_start)  # buying moves money, it doesn't lose it


def test_expense_tied_to_an_asset_starts_when_bought():
    a = Asset("hol", "Holiday home", kind="second_home", value=10_000, growth_rate=0.0, buy_age=62, buy_pot_id="cash")
    p = plan(a, expenses=[Expense("Running costs", 1_000, start_age=60, asset_id="hol")])
    f = project(p)
    assert [r.total_expenses - r.asset_purchases for r in f.rows[:4]] == [0, 0, 1_000, 1_000]


def test_assets_round_trip_through_json():
    p = plan(Asset("home", "Home", value=1, sell_age=80, sale_pot_id="cash"))
    q = loads(dumps(p))
    assert q.assets[0] == p.assets[0]
