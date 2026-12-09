"""The standard Excel import template: blank template, reading a filled one, and the plan it makes.

The filled template here is made up.
"""

from datetime import date, datetime
from io import BytesIO

import pytest
from openpyxl import load_workbook

from cashflow_engine import project
from cashflow_engine.iht import iht_valuation
from fact_find_import.template import make_template, read_template
from fact_find_import.to_plan import to_plan


def fill(rows: dict[str, list[list]], people=None, assumptions=None) -> bytes:
    wb = load_workbook(BytesIO(make_template()))
    for sheet, data in rows.items():
        ws = wb[sheet]
        for i, row in enumerate(data, start=4):
            for j, v in enumerate(row, start=1):
                ws.cell(row=i, column=j, value=v)
    ws = wb["People"]
    for i, (client, partner) in enumerate(people or [], start=4):
        ws.cell(row=i, column=2, value=client)
        ws.cell(row=i, column=3, value=partner)
    ws = wb["Assumptions"]
    for i, v in enumerate(assumptions or [], start=4):
        ws.cell(row=i, column=2, value=v)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


PEOPLE = [("Sam Example", "Jo Example"), (datetime(1958, 4, 2), "21/08/1960"), (None, None), (67, 67),
          (230.25, None), ("No", "No"), (None, None), ("Retired", "Retired")]


@pytest.fixture(scope="module")
def ff():
    data = fill({
        "Income": [["Client", "Rent from flat", "Rental", 900, "Monthly", None, None, None, None, "Flat"],
                   ["Partner", "State Pension", "State Pension", 230.25, "Weekly", "Gross", 67, None, None, None],
                   ["Joint", "Dividends", "Investment", "1,200", "Annual", "Net", None, None, 0, None]],
        "Expenditure": [["Joint", "Living costs", "Household", "Essential", 2500, "Monthly", None, None, None, None],
                        ["Joint", "Holidays", "Leisure", "Discretionary", 6000, "Annual", None, 80, None, None]],
        "Accounts": [["Client", "Example SIPP", "Provider A", "Pension", 250_000, datetime(2026, 12, 1), 1.05, 5,
                      "P123", "No", None, None],
                     ["Partner", "Example ISA", "Provider B", "ISA", 40_000, None, None, None, None, "Yes", None, None],
                     ["Joint", "Savings", "Bank", "Cash", 60_000, None, None, None, None, None, None, None],
                     ["Client", "Mystery", None, None, "n/a", None, None, None, None, None, None, None]],
        "Property": [["Joint", "Home", "Main residence", 600_000, None, 50_000, 70, 3, None, None, None],
                     ["Client", "Flat", "Buy to let", 200_000, 50, None, None, None, 80_000, "Residual estate", None]],
        "Gifts": [["Client", "Gift to daughter", 20_000, "01/03/2024", "PET"]],
    }, people=PEOPLE, assumptions=[datetime(2026, 12, 1), 6, 2.5, "Gross", 95, "Central"])
    return read_template(data)


def test_blank_template_has_every_sheet():
    wb = load_workbook(BytesIO(make_template()))
    assert wb.sheetnames == ["Read me", "People", "Income", "Expenditure", "Accounts", "Property", "Gifts",
                             "Assumptions"]
    assert [c.value for c in wb["Accounts"][3]][:5] == ["Owner", "Name", "Provider", "Type", "Value £"]


def test_people_and_assumptions(ff):
    assert [(c.name, c.date_of_birth) for c in ff.clients] == [("Sam Example", date(1958, 4, 2)),
                                                               ("Jo Example", date(1960, 8, 21))]
    assert ff.clients[0].state_pension_weekly == 230.25
    assert ff.assumptions == {"start_date": date(2026, 12, 1), "atr": 6, "inflation": 0.025, "basis": "gross",
                              "end_age": 95, "return_scenario": "central"}


def test_rows_and_warnings(ff):
    assert [h.name for h in ff.holdings] == ["Example SIPP", "Example ISA", "Savings"]
    assert ff.holdings[0].charge == pytest.approx(0.0105) and ff.holdings[0].atr == 5
    assert any("Mystery has no value" in w for w in ff.warnings)
    assert ff.incomes[2].amount == 1200 and ff.incomes[2].net is True
    assert ff.incomes[0].net is False  # rent with no Gross/Net given is taken as gross
    assert ff.other_assets[1].share == 0.5 and ff.other_assets[0].mortgage == 50_000
    assert ff.gifts[0].date == date(2024, 3, 1)


def test_plan_from_template(ff):
    plan = to_plan(ff, start_date=ff.assumptions["start_date"], atr=ff.assumptions["atr"], basis="gross")
    assert plan.partner.name == "Jo Example"
    sipp = next(p for p in plan.pots if p.name == "Example SIPP")
    assert sipp.atr == 5 and [c.rate for c in sipp.charges] == [0.0105] and sipp.owner == "client"
    assert next(p for p in plan.pots if p.name == "Example ISA").managed
    home, flat = plan.assets
    assert (home.kind, home.owner, home.mortgage, home.mortgage_end_age, home.growth_rate) == (
        "main_residence", "joint", 50_000, 70, 0.03)
    assert (flat.kind, flat.share, flat.cost_basis, flat.iht) == ("buy_to_let", 0.5, 80_000, "estate")
    rent = next(i for i in plan.incomes if i.name == "Rent from flat")
    assert rent.asset_id == flat.id and rent.taxable
    # The client's State Pension comes from the People sheet; the partner's from Income.
    sps = [(i.name, i.owner) for i in plan.incomes if i.kind == "state_pension"]
    assert ("State Pension", "partner") in sps and any(o == "client" for _, o in sps)
    holidays = next(e for e in plan.expenses if e.name == "Holidays")
    assert holidays.end_age == 80
    assert plan.past_gifts[0].amount == 20_000 and plan.past_gifts[0].owner == "client"
    assert project(plan).rows
    assert iht_valuation(plan).outcomes[0].gross_estate > 0


def test_not_a_template():
    from openpyxl import Workbook
    wb = Workbook()
    buf = BytesIO()
    wb.save(buf)
    with pytest.raises(ValueError):
        read_template(buf.getvalue())
