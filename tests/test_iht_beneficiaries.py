"""Inheritance tax: who each asset is left to (spouse, children, others, charity).

All figures are made up. Expected values are worked out by hand in the comments.
The couple is the one in test_iht.py: Alan (client) and Beth, an estate of £2.4m:
Alan's SIPP £300k, Beth's SIPP £100k, and jointly ISAs £200k, cash £300k, a
rental flat £500k and the home £1m. No growth or inflation.
"""

from datetime import date
from io import BytesIO

import pytest
from openpyxl import load_workbook

from cashflow_engine import Person, Plan, Pot, PotType, Assumptions
from cashflow_engine.iht import iht_valuation
from cashflow_engine.models import IHTSettings
from cashflow_engine.serialize import dumps, loads
from fact_find_import.template import make_template, read_template
from reporting import build_iht, render_iht_pdf

from test_iht import couple


def left(plan: Plan, item_id: str, who: str) -> Plan:
    for x in [*plan.pots, *plan.assets]:
        if x.id == item_id:
            x.left_to = who
    return plan


def test_everything_to_the_partner_is_unchanged():
    # The default wills: the residue to the partner, then to the children.
    r = iht_valuation(couple())
    f = r.first_death
    assert f.name == "Alan Test" and f.estate == 1_300_000 and f.to_partner == 1_300_000
    assert f.tax == 0 and f.nrb_passed == 1 and f.rnrb_passed == 1
    assert r.first_lines == []
    assert r.outcomes[0].total_tax == pytest.approx(640_000)


def test_pension_left_to_children_on_first_death():
    r = iht_valuation(left(couple(), "sa", "children"))
    f = r.first_death
    # Alan's £300k SIPP uses £300k of his £325k nil rate band; no tax.
    assert f.to_others == 300_000 and f.nrb_used == 300_000 and f.tax == 0
    assert f.nrb_passed == pytest.approx(25 / 325) and f.rnrb_passed == 1
    [line] = r.first_lines
    assert line.name == "Alan SIPP" and line.death == "first" and line.liable == [0.0]
    o = r.outcomes[0]
    # Survivor: £2.1m, so £50k of the £350k residence band is lost; NRB £325k + £25k.
    assert o.gross_estate == 2_100_000
    assert o.rnrb_used == 300_000 and o.nil_rate_band == pytest.approx(350_000)
    assert o.total_tax == pytest.approx(0.4 * (2_100_000 - 300_000 - 350_000))  # £580,000


def test_home_left_to_children_on_first_death():
    r = iht_valuation(left(couple(), "home", "children"))
    f = r.first_death
    # Alan's half of the home (£500k): £175k residence band, then £325k nil rate band.
    assert f.rnrb_used == 175_000 and f.nrb_used == 325_000 and f.tax == 0
    assert f.nrb_passed == 0 and f.rnrb_passed == 0
    o = r.outcomes[0]
    # Survivor: £1.9m with one of each band, and Beth's half of the home.
    assert o.gross_estate == 1_900_000 and o.rnrb_used == 175_000
    assert o.total_tax == pytest.approx(0.4 * (1_900_000 - 175_000 - 325_000))  # £560,000


def test_home_left_to_other_people_loses_the_residence_band():
    r = iht_valuation(left(couple(), "home", "family"))
    f = r.first_death
    # £500k to (say) siblings: £325k nil rate band, £175k taxed at 40%. His residence band is unused.
    assert f.rnrb_used == 0 and f.tax == pytest.approx(70_000) and f.rnrb_passed == 1
    o = r.outcomes[0]
    assert o.rnrb_used == 0  # Beth's half of the home also goes to other people
    assert o.tax_on_estate == pytest.approx(0.4 * (1_900_000 - 325_000))
    assert o.total_tax == pytest.approx(630_000 + 70_000)
    assert any("other people" in l.label for l in r.lines)


def test_partner_choice_on_second_death_follows_the_residue():
    # Beth's own SIPP "to the partner": Alan dies first, so on Beth's death it goes to the children.
    r = iht_valuation(left(couple(), "sb", "partner"))
    assert r.first_lines == [] and r.outcomes[0].total_tax == pytest.approx(640_000)


def test_partner_dies_first():
    s = IHTSettings(first_death="partner")
    r = iht_valuation(left(couple(), "sb", "children"), s)
    f = r.first_death
    assert f.name == "Beth Test" and f.to_others == 100_000 and f.nrb_used == 100_000
    assert f.nrb_passed == pytest.approx(225 / 325)


def test_residue_to_children_on_first_death():
    # A will leaving everything to the children on the first death.
    r = iht_valuation(couple(), IHTSettings(residue_first="children"))
    f = r.first_death
    # Alan's £1.3m: residence band on his half of the home, then the nil rate band.
    assert f.to_others == 1_300_000 and f.rnrb_used == 175_000 and f.nrb_used == 325_000
    assert f.tax == pytest.approx(0.4 * 800_000)
    o = r.outcomes[0]
    assert o.gross_estate == 1_100_000 and o.total_tax == pytest.approx(320_000 + 0.4 * (1_100_000 - 500_000))


def single(**kw) -> Plan:
    return Plan(client=Person("Cara Test", date(1950, 3, 1)), start_date=date(2027, 1, 1),
                pots=[Pot("isa", "ISA", PotType.ISA, 900_000, 0.0), Pot("cash", "Cash", PotType.CASH, 100_000, 0.0)],
                assumptions=Assumptions(inflation=0.0, end_age=95), **kw)


def test_charity_rate_36_percent():
    r = iht_valuation(left(single(), "cash", "charity"))
    o = r.outcomes[0]
    # Baseline £900k + £100k - £325k = £675k; £100k is over 10%, so 36%.
    assert o.exempt == 100_000 and o.charity == 100_000 and o.estate_rate == 0.36
    assert o.total_tax == pytest.approx(0.36 * 575_000)
    assert o.passing_to_family == pytest.approx(1_000_000 - 100_000 - 0.36 * 575_000)


def test_charity_under_10_percent_keeps_40_percent():
    p = left(single(), "cash", "charity")
    p.pots[1].value = 50_000
    o = iht_valuation(p).outcomes[0]
    # Baseline £625k; £50k is under £62.5k.
    assert o.estate_rate == 0.40 and o.total_tax == pytest.approx(0.4 * 575_000)


def test_single_basis_spouse_exemption():
    s = IHTSettings(basis="single")
    base = iht_valuation(couple(), s).outcomes[0]
    o = iht_valuation(left(couple(), "isa", "partner"), s).outcomes[0]
    # Alan's £1.3m share; his half of the ISAs (£100k) goes to Beth, exempt.
    assert base.total_tax == pytest.approx(0.4 * (1_300_000 - 175_000 - 325_000))
    assert o.exempt == 100_000 and o.total_tax == pytest.approx(base.total_tax - 40_000)


def test_left_to_saves_and_reports():
    p = left(couple(), "home", "children")
    assert loads(dumps(p)).assets[1].left_to == "children"
    d = build_iht([couple(), p], over_time=False)
    assert render_iht_pdf(d)[:4] == b"%PDF"


def test_template_reads_left_to():
    wb = load_workbook(BytesIO(make_template()))
    ws = wb["People"]
    ws["B4"], ws["B5"] = "Sam Example", "02/04/1958"
    ws = wb["Accounts"]
    for j, v in enumerate(["Client", "ISA", None, "ISA", 10_000, None, None, None, None, None, None, None,
                           "Charity"], start=1):
        ws.cell(row=4, column=j, value=v)
    ws = wb["Property"]
    for j, v in enumerate(["Client", "Home", "Main residence", 300_000, None, None, None, None, None, None, None,
                           "Children / grandchildren"], start=1):
        ws.cell(row=4, column=j, value=v)
    buf = BytesIO()
    wb.save(buf)
    ff = read_template(buf.getvalue())
    assert ff.holdings[0].left_to == "charity" and ff.other_assets[0].left_to == "children"
