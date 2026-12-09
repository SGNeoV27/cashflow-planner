"""API smoke test: unlock, import, edit, scenario, compare, audit."""

import importlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fact_find_import.cashcalc import parse_cashcalc
from cashflow_engine.serialize import to_dict
from cashflow_engine import FirmDefaults

SAMPLE = Path(__file__).parent / "data" / "cashcalc_sample.txt"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_DB", str(tmp_path / "clients.db"))
    import webapp.app as appmod
    appmod = importlib.reload(appmod)
    with TestClient(appmod.app) as c:
        yield c
    if appmod._state["store"]:
        appmod._state["store"].close()


def test_locked_until_unlocked(client):
    assert client.get("/api/clients").status_code == 401
    assert client.post("/api/unlock", json={"passphrase": "short"}).status_code == 400
    assert client.post("/api/unlock", json={"passphrase": "a good passphrase"}).status_code == 200
    assert client.get("/api/clients").json() == []
    client.post("/api/lock", json={})
    assert client.post("/api/unlock", json={"passphrase": "wrong passphrase"}).status_code == 403


def test_import_edit_and_compare(client):
    client.post("/api/unlock", json={"passphrase": "a good passphrase"})
    ff = to_dict(parse_cashcalc(SAMPLE.read_text()))
    r = client.post("/api/import/confirm", json={
        "fact_find": ff, "atr": 6,
        "date_of_birth": "1965-01-07", "start_date": "2021-10-19"})
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    info = client.get(f"/api/clients/{cid}").json()
    assert info["name"] == "Test Client"
    assert not any("date of birth" in w for w in info["details"]["warnings"])

    plan = client.get(f"/api/clients/{cid}/plans/Baseline").json()["plan"]
    assert {p["growth_rate"] for p in plan["pots"] if p["type"] == "pension"} == {0.045}  # ATR 6 central
    assert plan["assumptions"]["inflation"] == 0.02
    f = client.post("/api/project", json=plan).json()
    assert f["rows"][0]["savings_start"] == pytest.approx(376_300)

    plan["name"] = "Inflation 4%"
    plan["assumptions"]["inflation"] = 0.04
    assert client.post(f"/api/clients/{cid}/plans", json={"plan": plan, "note": "test"}).json()["version"] == 1
    names = [x["plan_name"] for x in client.get(f"/api/clients/{cid}/compare").json()]
    assert names == ["Baseline", "Inflation 4%"]
    actions = [e["action"] for e in client.get(f"/api/clients/{cid}/audit").json()]
    assert actions == ["client created", "plan saved", "plan saved"]


def test_bad_plan_rejected(client):
    client.post("/api/unlock", json={"passphrase": "a good passphrase"})
    assert client.post("/api/project", json={"client": {}}).status_code == 400


def test_settings_edit_and_reset(client):
    client.post("/api/unlock", json={"passphrase": "a good passphrase"})
    d = client.get("/api/settings").json()
    assert d["atr_table"]["1"]["central"] == 0.02 and d["product_returns"] == {"Premium Bonds": 0.0}
    d["inflation"] = 0.03
    assert client.post("/api/settings", json={"defaults": d, "note": "test"}).status_code == 200
    assert client.get("/api/settings").json()["inflation"] == 0.03
    del d["atr_table"]["10"]
    assert client.post("/api/settings", json={"defaults": d}).status_code == 400
    assert client.post("/api/settings/reset", json={}).json()["inflation"] == 0.02


def test_report_downloads(client):
    client.post("/api/unlock", json={"passphrase": "a good passphrase"})
    ff = to_dict(parse_cashcalc(SAMPLE.read_text()))
    cid = client.post("/api/import/confirm", json={
        "fact_find": ff, "atr": 5, "date_of_birth": "1965-01-07", "start_date": "2021-10-19"}).json()["id"]
    plan = client.get(f"/api/clients/{cid}/plans/Baseline").json()["plan"]
    scenario = dict(plan, name="Inflation 4%", assumptions=dict(plan["assumptions"], inflation=0.04))
    client.post(f"/api/clients/{cid}/plans", json={"plan": scenario, "note": "test"})
    pdf = client.post("/api/report/pdf", json={"plan": plan, "client_id": cid})
    assert pdf.status_code == 200, pdf.text
    assert pdf.content[:5] == b"%PDF-"
    assert "attachment" in pdf.headers["content-disposition"]
    xlsx = client.post("/api/report/xlsx", json={"plan": plan, "client_id": cid})
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
    from io import BytesIO
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(xlsx.content))
    assert [c.value for c in wb["Scenarios"]["A"]][3:5] == ["Baseline", "Inflation 4%"]
    assert client.post("/api/report/doc", json={"plan": plan}).status_code == 404


def test_iht_screen_and_report(client, tmp_path, monkeypatch):
    client.post("/api/unlock", json={"passphrase": "a good passphrase"})
    ff = to_dict(parse_cashcalc(SAMPLE.read_text()))
    cid = client.post("/api/import/confirm", json={
        "fact_find": ff, "atr": 6, "date_of_birth": "1965-01-07", "start_date": "2026-12-01"}).json()["id"]
    plan = client.get(f"/api/clients/{cid}/plans/Baseline").json()["plan"]
    # A cashflow scenario is not an IHT scenario: it is not compared.
    plan["name"] = "Lower returns"
    client.post(f"/api/clients/{cid}/plans", json={"plan": plan, "note": "cashflow scenario"})
    sug = client.get(f"/api/clients/{cid}/iht/suggestions").json()
    assert "Gift to children now" in [x["name"] for x in sug]
    isa = plan["pots"][-1]["id"]
    gift = {"id": "g1", "name": "Gift the ISA", "description": "Gift £50k now",
            "actions": [{"kind": "gift", "name": "Gift to children", "amount": 50_000, "pot_id": isa}]}
    body = {"scenarios": [gift, sug[0] | {"id": "s1"}], "chosen": ["g1"]}
    r = client.post(f"/api/clients/{cid}/iht", json=body)
    assert r.status_code == 200, r.text
    base, g = r.json()["results"]
    assert base["plan_name"] == "Baseline" and g["plan_name"] == "Gift the ISA" and g["description"] == "Gift £50k now"
    assert base["outcomes"][0]["gross_estate"] > 0
    assert [o["label"] for o in g["outcomes"]] == ["Death after 7 years", "Death within 7 years"]
    assert g["outcomes"][0]["gifts"] == 50_000
    assert len(r.json()["by_age"]) > 30
    settings = r.json()["settings"] | {"death_age": 80}
    assert client.post(f"/api/clients/{cid}/iht/save", json={**body, "settings": settings}).status_code == 200
    saved = client.get(f"/api/clients/{cid}/plans/Baseline").json()["plan"]
    assert saved["assumptions"]["iht"]["death_age"] == 80
    assert [x["name"] for x in saved["iht_scenarios"]] == ["Gift the ISA", "Gift to children now"]
    assert saved["events"] == plan["events"]  # the Baseline itself is unchanged
    # Without scenarios in the request, the saved ones are used.
    assert len(client.post(f"/api/clients/{cid}/iht", json={}).json()["results"]) == 3
    pdf = client.post(f"/api/clients/{cid}/iht/pdf", json=body)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    # The desktop program saves the report to a folder instead of downloading it.
    import webapp.app as appmod
    monkeypatch.setattr(appmod, "REPORTS_DIR", tmp_path)
    r = client.post(f"/api/clients/{cid}/iht/pdf", json=body | {"save_to_disk": True, "open": False})
    saved_to = r.json()["saved"]
    assert saved_to.startswith(str(tmp_path)) and open(saved_to, "rb").read(4) == b"%PDF"


def test_template_download_import_and_data_sheet(client):
    from tests.test_import_template import PEOPLE, fill
    client.post("/api/unlock", json={"passphrase": "a good passphrase"})
    blank = client.get("/api/import/template")
    assert blank.status_code == 200 and blank.content[:2] == b"PK"
    data = fill({"Accounts": [["Client", "SIPP", "P", "Pension", 100_000] + [None] * 7],
                 "Property": [["Joint", "Home", "Main residence", 400_000] + [None] * 7]}, people=PEOPLE)
    r = client.post("/api/import", files={"file": ("client.xlsx", data)})
    assert r.status_code == 200, r.text
    ff = r.json()["fact_find"]
    assert ff["source"] == "template" and ff["other_assets"][0]["kind"] == "main_residence"
    cid = client.post("/api/import/confirm", json={"fact_find": ff, "start_date": "2026-12-01"}).json()["id"]
    plan = client.get(f"/api/clients/{cid}/plans/Baseline").json()["plan"]
    assert plan["partner"]["name"] == "Jo Example" and plan["assets"][0]["value"] == 400_000
    pdf = client.post("/api/report/datasheet", json={"plan": plan})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
