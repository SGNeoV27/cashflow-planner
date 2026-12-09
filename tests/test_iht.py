"""Inheritance tax: second-death and single estates, RNRB taper, failed gifts, annuities and pensions.

All figures are made up. Expected values are worked out by hand in the comments.
"""

from datetime import date

import pytest

from cashflow_engine import (
    Asset, Assumptions, Frequency, LifeEvent, Person, Plan, Pot, PotType, project,
)
from cashflow_engine.iht import iht_by_age, iht_valuation, taper_relief
from cashflow_engine.models import AnnuityPurchase, IHTSettings, PastGift
from cashflow_engine.serialize import dumps, loads


def couple(**kw) -> Plan:
    """Clients aged 72 and 70, no growth or inflation, an estate of £2.4m."""
    return Plan(
        client=Person("Alan Test", date(1954, 6, 1)), partner=Person("Beth Test", date(1956, 6, 1)),
        start_date=date(2027, 1, 1),
        pots=[Pot("sa", "Alan SIPP", PotType.PENSION, 300_000, 0.0, owner="client"),
              Pot("sb", "Beth SIPP", PotType.PENSION, 100_000, 0.0, owner="partner"),
              Pot("isa", "ISAs", PotType.ISA, 200_000, 0.0, owner="joint"),
              Pot("cash", "Cash", PotType.CASH, 300_000, 0.0, owner="joint")],
        assets=[Asset("btl", "Rental flat", kind="buy_to_let", value=500_000, owner="joint"),
                Asset("home", "Home", kind="main_residence", value=1_000_000, owner="joint")],
        withdrawal_order=["cash", "isa"],
        assumptions=Assumptions(inflation=0.0, end_age=95),
        **kw,
    )


def test_second_death_with_tapered_rnrb():
    r = iht_valuation(couple())
    [o] = r.outcomes
    assert o.gross_estate == 2_400_000
    # £400k over £2m loses £200k of the £350k residence band.
    assert o.rnrb_lost == 200_000 and o.rnrb_used == 150_000
    assert o.nrb_used_by_estate == 650_000
    assert o.taxable_estate == 2_400_000 - 150_000 - 650_000
    assert o.total_tax == pytest.approx(0.4 * 1_600_000)
    # Allowances go against items in order: pensions first, the home last (less the RNRB).
    liable = {l.name: l.liable[0] for l in r.lines}
    assert liable["Alan SIPP"] == 0 and liable["ISAs"] == 0
    assert liable["Cash"] == 300_000 - 50_000
    assert liable["Home"] == 850_000
    assert sum(liable.values()) == pytest.approx(o.taxable_estate)


def test_single_basis_counts_own_and_half_joint_items():
    p = couple()
    p.assumptions.iht = IHTSettings(basis="single")
    o = iht_valuation(p).outcomes[0]
    # Alan's SIPP + half of the ISAs, cash, flat and home.
    assert o.gross_estate == 300_000 + 1_000_000
    assert o.rnrb_used == 175_000
    assert o.total_tax == pytest.approx(0.4 * (1_300_000 - 175_000 - 325_000))


def test_transferred_nil_rate_band_for_a_widow():
    p = couple(name="x")
    p.partner = None
    p.assumptions.iht = IHTSettings(basis="single", transferred_nrb=1.0, transferred_rnrb=0.5)
    o = iht_valuation(p).outcomes[0]
    assert o.nil_rate_band == 650_000
    assert o.rnrb_max == pytest.approx(262_500 - o.rnrb_lost)


def test_pensions_left_out_before_april_2027_when_asked():
    p = couple()
    p.start_date = date(2026, 12, 1)
    p.assumptions.iht = IHTSettings(pensions_now=False)
    r = iht_valuation(p)
    assert not r.pensions_counted
    assert r.outcomes[0].gross_estate == 2_000_000
    assert {l.name: l.planning for l in r.lines}["Alan SIPP"] == "pension_excluded"


def test_gift_now_gives_after_and_within_7_year_results():
    p = couple(events=[LifeEvent("Gift to children", 800_000, Frequency.ONE_OFF, start_age=72, pot_id="cash",
                                 kind="gift")])
    p.pots[3].value = 1_000_000  # £3.1m before the gift
    after, within = iht_valuation(p).outcomes
    assert after.label == "Death after 7 years" and within.label == "Death within 7 years"
    # The estate is £2.3m after the gift: £150k of RNRB lost either way.
    assert after.gross_estate == within.gross_estate == 2_300_000
    assert after.rnrb_used == within.rnrb_used == 200_000
    assert after.total_tax == pytest.approx(0.4 * (2_300_000 - 200_000 - 650_000))
    # Within 7 years the gift uses the whole NRB and £150k of it is taxed (before taper relief).
    assert within.nrb_used_by_gifts == 650_000 and within.nrb_used_by_estate == 0
    assert within.tax_on_gifts == pytest.approx(0.4 * 150_000)
    assert within.total_tax == pytest.approx(0.4 * (2_300_000 - 200_000) + 60_000)
    assert after.passing_to_family == pytest.approx(2_300_000 + 800_000 - after.total_tax)


def test_exempt_gift_is_ignored():
    p = couple(events=[LifeEvent("Gifts from income", 10_000, Frequency.ONE_OFF, start_age=72, pot_id="cash",
                                 kind="gift", gift_type="exempt")])
    assert len(iht_valuation(p).outcomes) == 1


def test_annuity_takes_pension_out_of_the_estate():
    p = couple(annuities=[AnnuityPurchase("Lifetime annuity", "sa", 72, rate=0.07)])
    o = iht_valuation(p).outcomes[0]
    # 25% tax-free cash (£75k) goes to cash; £225k buys the annuity.
    assert o.annuitised == 225_000
    assert o.gross_estate == 2_400_000 - 225_000
    f = project(p)
    assert f.rows[1].annuity_income == pytest.approx(225_000 * 0.07)
    assert f.rows[0].pots["cash"].transfers_in == 75_000
    assert f.rows[0].tax_free_cash == 75_000


def test_death_in_the_forecast_applies_taper_relief_and_the_7_year_rule():
    p = couple(events=[LifeEvent("Gift", 1_000_000, Frequency.ONE_OFF, start_age=72, pot_id="cash", kind="gift")])
    p.pots[3].value = 1_300_000
    # Death at the end of the year at 76 (1 June 2031), 4.4 years after the gift:
    # it fails, with 40% taper relief (4-5 years).
    at76 = iht_valuation(p, death_age=76).outcomes[0]
    assert at76.failed_gifts == 1_000_000
    assert at76.tax_on_gifts_before_taper == pytest.approx(0.4 * 350_000)
    assert at76.tax_on_gifts == pytest.approx(0.4 * 350_000 * (1 - 0.4))
    assert at76.taper_applied
    # Death 7.4 years later: the gift is exempt.
    at79 = iht_valuation(p, death_age=79).outcomes[0]
    assert at79.failed_gifts == 0 and at79.nrb_used_by_estate == 650_000
    ages = dict(iht_by_age(p))
    assert ages[79] < ages[76]


def test_past_gift_within_7_years_uses_the_nil_rate_band():
    p = couple(past_gifts=[PastGift("Gift to son", 100_000, date(2024, 1, 1))])
    o = iht_valuation(p, death_age=72).outcomes[0]
    assert o.nrb_used_by_gifts == 100_000


def test_mortgage_and_business_relief_reduce_the_estate():
    p = couple()
    p.assets[0].mortgage = 200_000
    p.pots[1].iht_relief = 1.0  # e.g. AIM shares qualifying for business relief (illustrative)
    o = iht_valuation(p).outcomes[0]
    assert o.debts == 200_000 and o.reliefs == 100_000
    assert o.taxable_estate == 2_400_000 - 200_000 - 100_000 - (350_000 - 100_000) - 650_000


@pytest.mark.parametrize("years,relief", [(2.9, 0), (3, 0.2), (4.5, 0.4), (5, 0.6), (6.99, 0.8), (7, 1)])
def test_taper_relief(years, relief):
    assert taper_relief(years) == relief


def test_iht_settings_round_trip():
    p = couple(annuities=[AnnuityPurchase("A", "sa", 75)], past_gifts=[PastGift("G", 1, date(2025, 1, 1))])
    p.assumptions.iht.death_age = 90
    q = loads(dumps(p))
    assert q.assumptions.iht == p.assumptions.iht and q.annuities == p.annuities and q.past_gifts == p.past_gifts


def test_iht_report_shows_every_scenario():
    from io import BytesIO
    from pypdf import PdfReader
    from reporting import build_iht, render_iht_pdf
    base = couple(name="Scenario 1", description="As is")
    gift = couple(name="Scenario 2", description="Gift £800k",
                  events=[LifeEvent("Gift", 800_000, Frequency.ONE_OFF, start_age=72, pot_id="cash", kind="gift")])
    gift.pots[3].value = 1_000_000
    d = build_iht([base, gift])
    text = "".join(pg.extract_text() for pg in PdfReader(BytesIO(render_iht_pdf(d))).pages)
    assert "Inheritance Tax Planning" in text and "Alan & Beth Test" in text
    assert "Summary of scenarios" in text and "Scenario 2 - Gift £800k" in text
    assert "£640,000.00" in text  # Scenario 1 IHT
    assert "Death within 7 years" in text and "PET 7-year rule" in text
