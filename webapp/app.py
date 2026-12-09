"""Local web app: the adviser's screens on top of the engine, importer and store.

Run with ``python -m webapp``. It listens on 127.0.0.1 only, so it can't be
reached from other computers, and client data stays in the encrypted database
on this machine.
"""

from __future__ import annotations

import os
import tempfile
from datetime import date
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from cashflow_engine import FirmDefaults, project
from cashflow_engine.rebase import apply_changes, baseline_changes
from cashflow_engine.serialize import from_dict, plan_from_dict, plan_to_dict, to_dict
from client_store import ClientStore, WrongPassphrase
from fact_find_import import read_fact_find
from fact_find_import.factfind import FactFind
from fact_find_import.reader import UnknownFormat
from fact_find_import.to_plan import to_plan
from cashflow_engine.iht_scenarios import apply_iht_scenario, suggested_iht_scenarios
from cashflow_engine.models import IHTScenario, IHTSettings
from fact_find_import.template import make_template
from reporting import build, build_iht, render_data_pdf, render_iht_pdf, render_pdf, render_xlsx
from reporting.pdf import client_names

STATIC = Path(__file__).parent / "static"
DEFAULT_DB = Path(os.environ.get("CASHFLOW_DB", Path.home() / "CashflowPlanner" / "clients.db"))

app = FastAPI(title="Footes Cashflow Forecast & IHT", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
_state: dict = {"store": None}


def store() -> ClientStore:
    s = _state["store"]
    if s is None:
        raise HTTPException(401, "Locked")
    return s


def forecast_json(plan) -> dict:
    f = project(plan)
    return {
        "plan_name": f.plan_name,
        "final_age": f.final_age,
        "final_savings": f.final_savings,
        "assets_run_out_at": f.assets_depletion_age(),
        "pots_run_out_at": {p.id: f.pot_depletion_age(p.id) for p in plan.pots},
        "pot_names": {p.id: p.name for p in plan.pots},
        "pot_types": {p.id: p.type.value for p in plan.pots},
        "pot_rates": f.pot_rates,
        "asset_names": {x.id: x.name for x in plan.assets},
        "asset_kinds": {x.id: x.kind for x in plan.assets},
        "final_net_worth": f.final_net_worth,
        "totals": f.totals(),
        "rows": to_dict(f.rows),
    }


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


# -- unlock -----------------------------------------------------------------
@app.get("/api/status")
def status():
    return {"unlocked": _state["store"] is not None, "db_exists": DEFAULT_DB.exists(),
            "db_path": str(DEFAULT_DB), "desktop": os.environ.get("CASHFLOW_DESKTOP") == "1",
            "reports_dir": str(REPORTS_DIR)}


@app.post("/api/unlock")
def unlock(passphrase: str = Body(..., embed=True)):
    if len(passphrase) < 8:
        raise HTTPException(400, "Use a passphrase of at least 8 characters")
    DEFAULT_DB.parent.mkdir(parents=True, exist_ok=True)
    try:
        _state["store"] = ClientStore(DEFAULT_DB, passphrase)
    except WrongPassphrase:
        raise HTTPException(403, "Incorrect passphrase")
    return {"ok": True}


@app.post("/api/lock")
def lock():
    if _state["store"]:
        _state["store"].close()
    _state["store"] = None
    return {"ok": True}


# -- firm-wide default assumptions -------------------------------------------
@app.get("/api/settings")
def get_settings():
    return to_dict(store().get_defaults())


@app.post("/api/settings")
def save_settings(body: dict = Body(...)):
    try:
        d = from_dict(FirmDefaults, body["defaults"])
        for k in range(1, 11):
            for sc in ("lower", "central", "upper"):
                d.atr_return(k, sc)
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(400, f"Settings are incomplete: {e}")
    store().save_defaults(d, body.get("note", ""))
    return {"ok": True}


@app.post("/api/settings/reset")
def reset_settings():
    store().save_defaults(FirmDefaults(), "Reset to original defaults")
    return to_dict(FirmDefaults())


# -- clients ----------------------------------------------------------------
@app.get("/api/clients")
def clients():
    return store().list_clients()


@app.post("/api/clients")
def create_client(body: dict = Body(...)):
    """Create a client with a blank baseline plan."""
    from cashflow_engine import Assumptions, Person, Plan, Pot, PotType
    from cashflow_engine.models import apply_basis

    dob = date.fromisoformat(body["date_of_birth"])
    defaults = store().get_defaults()
    plan = Plan(
        name="Baseline",
        client=Person(body["name"], dob, body.get("retirement_age")),
        start_date=date.fromisoformat(body.get("start_date") or date.today().isoformat()),
        pots=[Pot("current", "Current account", PotType.CURRENT_ACCOUNT, 0,
                  growth_rate=defaults.current_account_return)],
        withdrawal_order=["current"],
        assumptions=apply_basis(Assumptions(inflation=defaults.inflation, end_age=defaults.end_age,
                                            atr_returns=defaults.atr_returns_snapshot(),
                                            return_scenario=defaults.return_scenario,
                                            atr_net_of=list(defaults.atr_net_of),
                                            platforms=defaults.platforms_snapshot()),
                                body.get("basis") or defaults.default_basis),
    )
    cid = store().create_client(body["name"])
    store().save_plan(cid, plan, "Created")
    return {"id": cid}


@app.get("/api/clients/{cid}")
def client(cid: str):
    s = store()
    try:
        c = s.get_client(cid)
    except KeyError:
        raise HTTPException(404, "No such client")
    return {**c, "plans": s.plan_names(cid)}


@app.get("/api/clients/{cid}/plans/{name}")
def get_plan(cid: str, name: str, version: int | None = None):
    try:
        plan = store().load_plan(cid, name, version)
    except KeyError:
        raise HTTPException(404, "No such plan")
    return {"plan": plan_to_dict(plan), "versions": store().plan_versions(cid, name)}


def _baseline_update(cid: str, new: dict):
    """The changes from the saved Baseline to ``new``, and what each scenario would take."""
    s = store()
    try:
        old = plan_to_dict(s.load_plan(cid, "Baseline"))
    except KeyError:
        return [], []
    changes = baseline_changes(old, new)
    scenarios = []
    for n in s.plan_names(cid):
        if n == "Baseline" or not changes:
            continue
        r = apply_changes(plan_to_dict(s.load_plan(cid, n)), changes)
        scenarios.append((n, r))
    return changes, scenarios


@app.post("/api/clients/{cid}/baseline-changes")
def preview_baseline_changes(cid: str, body: dict = Body(...)):
    """Before the Baseline is saved: what changed, and which scenarios could take it."""
    changes, scenarios = _baseline_update(cid, body["plan"])
    return {"changes": [c.label for c in changes],
            "scenarios": [{"name": n, "applies": r.applied, "kept": r.kept} for n, r in scenarios]}


@app.post("/api/clients/{cid}/plans")
def save_plan(cid: str, body: dict = Body(...)):
    plan = plan_from_dict(body["plan"])
    updated = []
    if plan.name == "Baseline" and body.get("update_scenarios"):
        # Carry the Baseline's changes into the scenarios the adviser ticked.
        changes, scenarios = _baseline_update(cid, plan_to_dict(plan))
        wanted = set(body["update_scenarios"])
        for n, r in scenarios:
            if n in wanted and r.applied:
                note = "Updated from the Baseline: " + "; ".join(r.applied)
                if r.kept:
                    note += ". Kept this scenario's own: " + "; ".join(r.kept)
                store().save_plan(cid, plan_from_dict(r.plan), note)
                updated.append(n)
    version = store().save_plan(cid, plan, body.get("note", ""))
    return {"version": version, "updated_scenarios": updated}


@app.get("/api/clients/{cid}/compare")
def compare(cid: str):
    s = store()
    return [forecast_json(s.load_plan(cid, n)) for n in s.plan_names(cid)]


@app.get("/api/clients/{cid}/audit")
def audit(cid: str):
    return to_dict(store().audit_trail(cid))


# -- delivering reports -------------------------------------------------------
# In the desktop program (webapp.desktop) a download from the window can fail
# silently, so reports are saved to a folder and opened in the computer's own
# viewer instead. In a browser they download as usual.
REPORTS_DIR = Path(os.environ.get("CASHFLOW_REPORTS", Path.home() / "Documents" / "Footes reports"))


def _open_file(path: Path) -> None:
    import subprocess
    import sys
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass  # saved anyway; the adviser is told where


def _deliver(content: bytes, filename: str, mime: str, body: dict | None = None):
    """Send a report as a download, or (``save_to_disk``) save it and open it."""
    if body and body.get("save_to_disk"):
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path = REPORTS_DIR / filename
        stem, n = path.stem, 1
        while path.exists():
            n += 1
            path = REPORTS_DIR / f"{stem} ({n}){path.suffix}"
        path.write_bytes(content)
        if body.get("open", True):
            _open_file(path)
        return {"saved": str(path)}
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# -- inheritance tax ----------------------------------------------------------
def _iht_inputs(cid: str, body: dict):
    """The base plan (Baseline unless named) and the chosen IHT scenarios applied to it."""
    s = store()
    base = s.load_plan(cid, body.get("base") or "Baseline")
    if body.get("base_description") is not None:
        base.description = body["base_description"]
    scenarios = ([from_dict(IHTScenario, x) for x in body["scenarios"]] if body.get("scenarios") is not None
                 else base.iht_scenarios)
    chosen = body.get("chosen")
    plans = [base] + [apply_iht_scenario(base, sc) for sc in scenarios if chosen is None or sc.id in chosen]
    settings = from_dict(IHTSettings, body["settings"]) if body.get("settings") else base.assumptions.iht
    return plans, settings, scenarios


@app.get("/api/clients/{cid}/iht/suggestions")
def iht_suggestions(cid: str):
    """Suggested IHT scenarios for the client, sized from their Baseline."""
    return to_dict(suggested_iht_scenarios(store().load_plan(cid, "Baseline")))


@app.post("/api/clients/{cid}/iht")
def iht(cid: str, body: dict = Body(...)):
    """IHT on the Baseline and each chosen IHT scenario, on the same settings."""
    try:
        plans, settings, _ = _iht_inputs(cid, body)
        d = build_iht(plans, settings)
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as e:
        raise HTTPException(400, f"Could not value the estate: {e}")
    results = to_dict(d.results)
    for r, res in zip(results, d.results):
        for line, l in zip(r["lines"], res.lines):
            line["label"] = l.label
    return {"settings": to_dict(settings), "results": results, "by_age": d.by_age}


@app.post("/api/clients/{cid}/iht/save")
def save_iht(cid: str, body: dict = Body(...)):
    """Keep the IHT settings and the IHT scenarios with the Baseline."""
    s = store()
    p = s.load_plan(cid, "Baseline")
    before = (p.assumptions.iht, p.iht_scenarios, p.description)
    if body.get("settings"):
        p.assumptions.iht = from_dict(IHTSettings, body["settings"])
    if body.get("scenarios") is not None:
        p.iht_scenarios = [from_dict(IHTScenario, x) for x in body["scenarios"]]
    if body.get("base_description") is not None:
        p.description = body["base_description"]
    if (p.assumptions.iht, p.iht_scenarios, p.description) != before:
        s.save_plan(cid, p, body.get("note") or "Inheritance tax settings and scenarios")
    return {"ok": True}


@app.post("/api/clients/{cid}/iht/pdf")
def iht_pdf(cid: str, body: dict = Body(...)):
    try:
        plans, settings, _ = _iht_inputs(cid, body)
        content = render_iht_pdf(build_iht(plans, settings, adviser=body.get("adviser") or None))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as e:
        raise HTTPException(400, f"Could not make the IHT report: {e}")
    safe = "".join(ch for ch in client_names(plans[0]) if ch.isalnum() or ch in " -_&").strip()
    filename = f"IHT scenarios - {safe or 'client'} - {date.today():%Y-%m-%d}.pdf"
    return _deliver(content, filename, "application/pdf", body)


# -- forecasting ------------------------------------------------------------
@app.post("/api/project")
def run_forecast(plan: dict = Body(...)):
    try:
        return forecast_json(plan_from_dict(plan))
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(400, f"Plan is incomplete: {e}")


# -- fact-find import ---------------------------------------------------------
REPORT_TYPES = {
    "pdf": (render_pdf, "application/pdf"),
    "xlsx": (render_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}


@app.post("/api/report/{fmt}")
def report(fmt: str, body: dict = Body(...)):
    """The PDF report or Excel export for the plan on screen. With a client id,
    the client's other saved plans are included as scenarios to compare."""
    if fmt not in REPORT_TYPES and fmt != "datasheet":
        raise HTTPException(404, "Unknown report type")
    try:
        plan = plan_from_dict(body["plan"])
    except Exception as e:  # noqa: BLE001 - shown to the adviser
        raise HTTPException(400, f"Plan is not valid: {e}")
    if fmt == "datasheet":
        safe = "".join(ch for ch in f"{plan.client.name} {plan.name}" if ch.isalnum() or ch in " -_").strip()
        return _deliver(render_data_pdf(plan), f"Data and assumptions - {safe} - {date.today():%Y-%m-%d}.pdf",
                        "application/pdf", body)
    others = []
    cid = body.get("client_id")
    if cid:
        s = store()
        others = [s.load_plan(cid, n) for n in s.plan_names(cid) if n != plan.name]
    render, mime = REPORT_TYPES[fmt]
    content = render(build(plan, others, assets_view=body.get("assets_view") or "type"))
    safe = "".join(ch for ch in f"{plan.client.name} {plan.name}" if ch.isalnum() or ch in " -_").strip()
    filename = f"Forecast - {safe or 'client'} - {date.today():%Y-%m-%d}.{fmt}"
    return _deliver(content, filename, mime, body)


@app.get("/api/import/template")
def import_template():
    """The blank standard Excel import template."""
    return Response(make_template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="Cashflow import template.xlsx"'})


@app.post("/api/import")
async def import_pdf(file: UploadFile = File(...)):
    store()  # must be unlocked
    # The PDF is written to a private temporary file and deleted straight after reading.
    fd, tmp = tempfile.mkstemp(suffix=".xlsx" if (file.filename or "").lower().endswith(".xlsx") else ".pdf")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(await file.read())
        ff = read_fact_find(tmp)
    except UnknownFormat as e:
        raise HTTPException(400, str(e))
    finally:
        os.unlink(tmp)
    return {"fact_find": to_dict(ff), "defaults": to_dict(store().get_defaults())}


@app.post("/api/import/confirm")
def confirm_import(body: dict = Body(...)):
    ff = from_dict(FactFind, body["fact_find"])
    defaults = from_dict(FirmDefaults, body["defaults"]) if body.get("defaults") else store().get_defaults()
    try:
        plan = to_plan(ff, start_date=date.fromisoformat(body["start_date"]),
                       date_of_birth=date.fromisoformat(body["date_of_birth"]) if body.get("date_of_birth") else None,
                       defaults=defaults, atr=body.get("atr"), basis=body.get("basis"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    warnings = [w for w in ff.warnings if not (body.get("date_of_birth") and "date of birth" in w)]
    s = store()
    cid = s.create_client(client_names(plan), {
        "source": ff.source, "atr": body.get("atr") or defaults.default_atr, "completed_on": str(ff.completed_on or ""),
        "objectives": ff.objectives, "notes": ff.notes,
        "other_assets": to_dict(ff.other_assets), "warnings": warnings,
    })
    s.save_plan(cid, plan, "Imported from the Excel import template" if ff.source == "template"
                else f"Imported from {ff.source} fact find")
    return {"id": cid}
