"""Carrying Baseline changes into scenarios the adviser chooses."""

import copy
from pathlib import Path

import pytest

from cashflow_engine.rebase import apply_changes, baseline_changes
from cashflow_engine.serialize import plan_to_dict
from fixtures import voyant_baseline_plan


@pytest.fixture
def base():
    return plan_to_dict(voyant_baseline_plan())


def edited(base):
    new = copy.deepcopy(base)
    new["pots"].append({**new["pots"][-1], "id": "isa2", "name": "New ISA", "value": 20_000})
    new["withdrawal_order"].append("isa2")
    new["client"]["retirement_age"] = 62
    new["expenses"][0]["amount"] = 200
    new["expenses"] = [e for e in new["expenses"] if e["name"] != "Security"]
    return new


def test_changes_are_listed_in_plain_words(base):
    labels = [c.label for c in baseline_changes(base, edited(base))]
    assert "Client: retirement age 60 → 62" in labels
    assert "Account added: New ISA (£20,000)" in labels
    assert "Spending removed: Security" in labels
    assert "Spending Food / Housekeeping: amount £150 → £200" in labels
    assert baseline_changes(base, copy.deepcopy(base)) == []


def test_scenario_takes_changes_but_keeps_its_own(base):
    scenario = copy.deepcopy(base)
    scenario["name"] = "Retire at 58"
    scenario["client"]["retirement_age"] = 58  # the scenario's own change
    r = apply_changes(scenario, baseline_changes(base, edited(base)))
    p = r.plan
    assert p["client"]["retirement_age"] == 58 and p["name"] == "Retire at 58"
    assert "New ISA" in [x["name"] for x in p["pots"]] and "isa2" in p["withdrawal_order"]
    assert "Security" not in [e["name"] for e in p["expenses"]]
    assert p["expenses"][0]["amount"] == 200
    assert r.kept == ["Client: retirement age"]
    assert scenario["client"]["retirement_age"] == 58 and len(scenario["pots"]) == len(base["pots"])  # not mutated


def test_only_chosen_changes(base):
    changes = baseline_changes(base, edited(base))
    ids = {c.id for c in changes if "New ISA" in c.label}
    r = apply_changes(copy.deepcopy(base), changes, only=ids)
    assert r.applied == ["Account added: New ISA (£20,000)"]


def test_api_updates_only_ticked_scenarios(tmp_path, monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    monkeypatch.setenv("CASHFLOW_DB", str(tmp_path / "c.db"))
    import webapp.app as appmod
    appmod = importlib.reload(appmod)
    with TestClient(appmod.app) as c:
        c.post("/api/unlock", json={"passphrase": "a good passphrase"})
        cid = c.post("/api/clients", json={"name": "Test", "date_of_birth": "1965-01-07", "retirement_age": 60}).json()["id"]
        base = c.get(f"/api/clients/{cid}/plans/Baseline").json()["plan"]
        for n in ("A", "B"):
            c.post(f"/api/clients/{cid}/plans", json={"plan": {**base, "name": n}})
        new = copy.deepcopy(base)
        new["client"]["retirement_age"] = 65
        pv = c.post(f"/api/clients/{cid}/baseline-changes", json={"plan": new}).json()
        assert pv["changes"] == ["Client: retirement age 60 → 65"]
        assert [s["name"] for s in pv["scenarios"]] == ["A", "B"]
        r = c.post(f"/api/clients/{cid}/plans", json={"plan": new, "update_scenarios": ["A"]}).json()
        assert r["updated_scenarios"] == ["A"]
        ages = {n: c.get(f"/api/clients/{cid}/plans/{n}").json()["plan"]["client"]["retirement_age"] for n in "AB"}
        assert ages == {"A": 65, "B": 60}
        notes = [e["detail"].get("note") for e in c.get(f"/api/clients/{cid}/audit").json()]
        assert any(n and n.startswith("Updated from the Baseline") for n in notes)
        appmod._state["store"].close()
