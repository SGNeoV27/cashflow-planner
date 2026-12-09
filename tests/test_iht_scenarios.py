"""IHT scenarios: changes to how the estate is handled, applied on top of the Baseline.

Uses the couple from test_iht.py (estate £2.4m, IHT £640,000 now). Expected
values are worked out by hand in the comments.
"""

import pytest

from cashflow_engine.iht import iht_valuation
from cashflow_engine.iht_scenarios import apply_iht_scenario, suggested_iht_scenarios
from cashflow_engine.models import IHTAction, IHTScenario
from cashflow_engine.serialize import dumps, loads

from test_iht import couple


def tax(plan, scenario):
    return [o.total_tax for o in iht_valuation(apply_iht_scenario(plan, scenario)).outcomes]


def test_scenario_leaves_the_plan_alone():
    p = couple()
    sc = IHTScenario("a", "Gift", "Gift £150k", [IHTAction("gift", "Gift", 150_000, pot_id="cash")])
    q = apply_iht_scenario(p, sc)
    assert q.name == "Gift" and q.description == "Gift £150k" and len(q.events) == 1
    assert p.events == [] and q.assumptions == p.assumptions


def test_gift_now():
    # £150k out of the estate: £2.25m, so £125k of residence band lost instead of £200k.
    sc = IHTScenario("a", "Gift", actions=[IHTAction("gift", "Gift", 150_000, pot_id="cash")])
    after, within = tax(couple(), sc)
    assert after == pytest.approx(0.4 * (2_250_000 - 225_000 - 650_000))  # £550,000
    assert within == pytest.approx(0.4 * (2_250_000 - 225_000 - 500_000))  # the gift uses £150k of NRB


def test_annuities_with_both_pensions():
    # 25% of £400k is cash; £300k is gone. £2.1m: £300k residence band, £650k NRB.
    sc = IHTScenario("a", "Annuities", actions=[IHTAction("annuity", pot_id="sa"), IHTAction("annuity", pot_id="sb")])
    assert tax(couple(), sc) == [pytest.approx(0.4 * (2_100_000 - 300_000 - 650_000))]


def test_sell_the_home_and_move():
    # The £1m home is sold into cash; the £500k flat becomes the home (RNRB £150k after the taper).
    sc = next(x for x in suggested_iht_scenarios(couple()) if x.id == "sug-move")
    assert tax(couple(), sc) == [pytest.approx(0.4 * (2_400_000 - 150_000 - 650_000))]


def test_who_inherits():
    sc = IHTScenario("a", "Home to children", actions=[IHTAction("inherit", item_id="home", left_to="children")])
    assert tax(couple(), sc) == [pytest.approx(560_000)]  # as in test_iht_beneficiaries


def test_suggestions_and_saving():
    p = couple()
    sug = suggested_iht_scenarios(p)
    assert [x.name for x in sug][:4] == ["Gift to children now", "Investment bond in trust",
                                         "Buy annuities with the pensions", "Annuities and a gift"]
    for sc in sug:  # none adds IHT; gifts, trusts and annuities reduce it
        assert tax(p, sc)[0] <= 640_000
        assert tax(p, sc)[0] < 640_000 or sc.id == "sug-move"
    p.iht_scenarios = sug
    back = loads(dumps(p))
    assert back.iht_scenarios[2].actions[1].pot_id == "sb"
