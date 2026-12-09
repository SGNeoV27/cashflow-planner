"""The firm's standard Excel import template: make a blank one, and read a filled one.

Client spreadsheets come in every layout, so they are first copied into this
fixed template (by an adviser, or by Claude reading the client's workbook) and
the template is imported. A filled template becomes a ``FactFind`` and goes
through the same review screen as a CashCalc PDF.

Sheets (one row per item, headings in row 3, data from row 4):
People, Income, Expenditure, Accounts, Property & assets, Gifts, Assumptions.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .factfind import FactFind, FFAsset, FFGift, FFHolding, FFItem, FFPerson

TEMPLATE_VERSION = "1"
OWNERS = ["Client", "Partner", "Joint"]
FREQS = ["Weekly", "Monthly", "Quarterly", "Annual", "One-off"]
YES_NO = ["Yes", "No"]
INCOME_TYPES = ["Employment", "Self-employment", "State Pension", "DB pension", "Rental", "Investment", "Other"]
ACCOUNT_TYPES = ["Pension", "ISA", "GIA", "Cash", "Other"]
ASSET_TYPES = ["Main residence", "Second home", "Buy to let", "Commercial property", "Land", "Business",
               "Chattels", "Other"]
ACCOUNT_IHT = ["Residual estate", "Exempt", "Outside estate"]
ASSET_IHT = ["Home to direct descendants (RNRB)", "Residual estate", "Exempt", "Outside estate"]
LEFT_TO_CHOICES = ["As the will", "Spouse / civil partner", "Children / grandchildren", "Other people", "Charity",
                   "Discretionary trust"]
LEFT_TO_KEYS = dict(zip(LEFT_TO_CHOICES, ["", "partner", "children", "family", "charity", "trust"]))
GIFT_TYPES = ["PET", "CLT"]

# sheet -> (title, help, [(heading, width, choices or None, help)])
SHEETS: dict[str, tuple[str, str, list[tuple[str, int, list[str] | None, str]]]] = {
    "People": ("People", "One column per person. Leave Partner blank for a single client.", []),
    "Income": ("Income", "Every regular or one-off income. Amounts in pounds.", [
        ("Owner", 10, OWNERS, ""), ("Description", 34, None, ""), ("Type", 16, INCOME_TYPES, ""),
        ("Amount £", 12, None, ""), ("Frequency", 12, FREQS, ""), ("Gross or net", 10, ["Gross", "Net"], ""),
        ("From age", 9, None, "Owner's age; blank = now"), ("To age", 9, None, "blank = for life"),
        ("Increase %", 10, None, "blank = with inflation"), ("Tied to asset", 26, None, "Property it comes from, e.g. rent")]),
    "Expenditure": ("Expenditure", "Household spending, one line per item (or one total).", [
        ("Owner", 10, OWNERS, ""), ("Description", 34, None, ""), ("Category", 16, None, ""),
        ("Essential or discretionary", 14, ["Essential", "Discretionary"], ""), ("Amount £", 12, None, ""),
        ("Frequency", 12, FREQS, ""), ("From age", 9, None, ""), ("To age", 9, None, ""),
        ("Increase %", 10, None, "blank = with inflation"), ("Tied to asset", 26, None, "")]),
    "Accounts": ("Pensions, savings and investments", "One line per plan or account.", [
        ("Owner", 10, OWNERS, ""), ("Name", 30, None, ""), ("Provider", 18, None, ""),
        ("Type", 10, ACCOUNT_TYPES, ""), ("Value £", 13, None, ""), ("Valuation date", 13, None, ""),
        ("Current charges %", 11, None, "Ongoing charges a year"), ("ATR (1-10)", 9, None, "blank = client's ATR"),
        ("Policy number", 16, None, ""), ("Managed by us", 10, YES_NO, ""), ("IHT", 16, ACCOUNT_IHT, ""),
        ("Notes", 40, None, ""), ("Left to (IHT)", 22, LEFT_TO_CHOICES, "blank = as the will")]),
    "Property": ("Property & assets", "Homes, rental property, business interests and other assets.", [
        ("Owner", 10, OWNERS, ""), ("Description", 34, None, ""), ("Type", 18, ASSET_TYPES, ""),
        ("Value £ (whole)", 14, None, "The whole property's value"), ("Share owned %", 10, None, "blank = 100"),
        ("Mortgage outstanding £", 14, None, "Clients' share"), ("Mortgage repaid by age", 12, None, "blank = interest-only"),
        ("Growth %", 9, None, "blank = with inflation"), ("Purchase price £", 13, None, "For CGT"),
        ("IHT", 26, ASSET_IHT, ""), ("Notes", 40, None, ""),
        ("Left to (IHT)", 22, LEFT_TO_CHOICES, "blank = as the will")]),
    "Gifts": ("Gifts in the last 7 years", "Gifts already made, for the inheritance tax 7-year rule.", [
        ("Given by", 10, OWNERS, ""), ("Description", 34, None, ""), ("Amount £", 12, None, ""),
        ("Date", 12, None, ""), ("Type", 8, GIFT_TYPES, "PET = to a person or bare trust; CLT = discretionary trust")]),
    "Assumptions": ("Assumptions", "Optional. Blank values use the firm's default assumptions.", []),
}
PEOPLE_ROWS = ["Full name", "Date of birth", "Retirement age", "State Pension age", "State Pension £ a week",
               "Scottish taxpayer", "Life expectancy", "Employment status"]
ASSUMPTION_ROWS = ["Forecast start date", "Attitude to risk (1-10)", "Inflation %", "Forecast basis (Gross/Net)",
                   "Plan to age", "Return scenario (Lower/Central/Upper)"]

HEAD_FILL = PatternFill("solid", fgColor="8A1C3D")
INPUT_FILL = PatternFill("solid", fgColor="F4F0E6")
WHITE_BOLD = Font(bold=True, color="FFFFFF")


def make_template() -> bytes:
    """A blank import template with headings, drop-down lists and notes."""
    wb = Workbook()
    readme = wb.active
    readme.title = "Read me"
    lines = [
        "Footes Financial Planning - cashflow import template (version " + TEMPLATE_VERSION + ")",
        "",
        "Fill in one sheet per kind of information. Don't rename sheets or move the headings in row 3.",
        "Leave anything you don't know blank: the review screen flags missing details before anything is saved.",
        "Owner is Client, Partner or Joint. Percentages are typed as numbers, e.g. 1.05 for 1.05%.",
        "Ages are the owner's age. Amounts are in pounds today.",
        "Import it on the Clients page (Import a fact find), then check the review screen.",
    ]
    for i, t in enumerate(lines, start=1):
        readme.cell(row=i, column=1, value=t)
    readme["A1"].font = Font(bold=True, size=13, color="8A1C3D")
    readme.column_dimensions["A"].width = 110
    readme["H1"] = TEMPLATE_VERSION  # version marker, read back by the importer
    readme["H1"].font = Font(color="FFFFFF")

    for key, (title, help_, cols) in SHEETS.items():
        ws = wb.create_sheet(key)
        ws["A1"] = title
        ws["A1"].font = Font(bold=True, size=12, color="8A1C3D")
        ws["A2"] = help_
        if key in ("People", "Assumptions"):
            rows = PEOPLE_ROWS if key == "People" else ASSUMPTION_ROWS
            heads = ["", "Client", "Partner"] if key == "People" else ["Setting", "Value"]
            for j, h in enumerate(heads, start=1):
                c = ws.cell(row=3, column=j, value=h)
                c.font, c.fill = WHITE_BOLD, HEAD_FILL
            for i, r in enumerate(rows, start=4):
                ws.cell(row=i, column=1, value=r).font = Font(bold=True)
                for j in range(2, len(heads) + 1):
                    ws.cell(row=i, column=j).fill = INPUT_FILL
            ws.column_dimensions["A"].width = 38
            ws.column_dimensions["B"].width = 26
            ws.column_dimensions["C"].width = 26
            if key == "People":
                dv = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True)
                ws.add_data_validation(dv)
                dv.add("B9:C9")
            continue
        for j, (h, w, choices, note) in enumerate(cols, start=1):
            c = ws.cell(row=3, column=j, value=h)
            c.font, c.fill = WHITE_BOLD, HEAD_FILL
            c.alignment = Alignment(wrap_text=True, vertical="center")
            ws.column_dimensions[get_column_letter(j)].width = w
            if note:
                ws.cell(row=2, column=j).value = None
            if choices:
                dv = DataValidation(type="list", formula1='"' + ",".join(choices) + '"', allow_blank=True)
                ws.add_data_validation(dv)
                col = get_column_letter(j)
                dv.add(f"{col}4:{col}200")
        ws.row_dimensions[3].height = 32
        notes = [f"{h}: {n}" for h, _, _, n in cols if n]
        if notes:
            ws["A2"] = help_ + "  " + "  ·  ".join(notes)
        ws.freeze_panes = "A4"
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------- reading
def looks_like_template(wb) -> bool:
    return {"People", "Accounts"} <= set(wb.sheetnames)


def _s(v) -> str | None:
    if v is None:
        return None
    t = str(v).strip()
    return t or None


def _num(v, what: str, ff: FactFind) -> float | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?[\d,]+(?:\.\d+)?", str(v))
    if not m:
        ff.warn(f"{what}: couldn't read the number {v!r}")
        return None
    return float(m.group().replace(",", ""))


def _pct(v, what: str, ff: FactFind) -> float | None:
    """1.05 or '1.05%' -> 0.0105. A value under 1 typed with a % format (0.0105) is kept."""
    if isinstance(v, float) and 0 < v < 0.2 and not isinstance(v, bool):
        # Excel percentage cells hold 0.0105 for 1.05%.
        return v
    n = _num(v, what, ff)
    return None if n is None else n / 100


def _int(v, what, ff) -> int | None:
    n = _num(v, what, ff)
    return None if n is None else int(round(n))


def _date(v, what: str, ff: FactFind) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = str(v).strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    ff.warn(f"{what}: couldn't read the date {v!r}")
    return None


def _choice(v, options: list[str]) -> str | None:
    t = (_s(v) or "").lower()
    for o in options:
        if t and (t == o.lower() or o.lower().startswith(t)):
            return o
    return None


def _owner(v, ff: FactFind) -> str | None:
    """Template owners (Client / Partner / Joint) as the fact find's first names / "Joint"."""
    o = _choice(v, OWNERS)
    if o == "Joint":
        return "Joint"
    if o == "Partner" and len(ff.clients) > 1:
        return ff.clients[1].name
    if o == "Client" and ff.clients:
        return ff.clients[0].name
    return None


def _rows(ws, ncols: int):
    for row in ws.iter_rows(min_row=4, max_col=ncols, values_only=True):
        if any(v not in (None, "") for v in row):
            yield row


FREQ_KEYS = {"Weekly": "weekly", "Monthly": "monthly", "Quarterly": "quarterly", "Annual": "annual", "One-off": "one_off"}
INCOME_KEYS = dict(zip(INCOME_TYPES, ["employment", "self_employment", "state_pension", "db_pension", "rental",
                                      "investment", "other"]))
TAXED_KINDS = {"employment", "self_employment", "state_pension", "db_pension", "rental"}
ASSET_KEYS = dict(zip(ASSET_TYPES, ["main_residence", "second_home", "buy_to_let", "commercial", "land", "business",
                                    "chattels", "other"]))
ACCOUNT_IHT_KEYS = dict(zip(ACCOUNT_IHT, ["estate", "exempt", "outside"]))
ASSET_IHT_KEYS = dict(zip(ASSET_IHT, ["rnrb", "estate", "exempt", "outside"]))


def read_template(source) -> FactFind:
    """Read a filled import template (a path, bytes or a file object)."""
    if isinstance(source, (bytes, bytearray)):
        source = BytesIO(source)
    wb = load_workbook(source, data_only=True)
    if not looks_like_template(wb):
        raise ValueError("This workbook isn't the cashflow import template")
    ff = FactFind(source="template")

    ws = wb["People"]
    people = {r[0].value: (r[1].value, r[2].value) for r in ws.iter_rows(min_row=4, max_col=3) if r[0].value}
    for col in (0, 1):
        get = lambda k: (people.get(k) or (None, None))[col]
        name = _s(get("Full name"))
        if not name:
            continue
        who = "Client" if col == 0 else "Partner"
        ff.clients.append(FFPerson(
            name=name, date_of_birth=_date(get("Date of birth"), f"{who} date of birth", ff),
            retirement_age=_int(get("Retirement age"), f"{who} retirement age", ff),
            state_pension_age=_int(get("State Pension age"), f"{who} State Pension age", ff),
            state_pension_weekly=_num(get("State Pension £ a week"), f"{who} State Pension", ff),
            scottish_taxpayer=(_choice(get("Scottish taxpayer"), YES_NO) == "Yes") if get("Scottish taxpayer") else None,
            life_expectancy=_int(get("Life expectancy"), f"{who} life expectancy", ff),
            employment_status=_s(get("Employment status"))))
    if not ff.clients:
        ff.warn("People: no client name given")

    def freq(v, what):
        f = FREQ_KEYS.get(_choice(v, FREQS) or "")
        if f is None:
            ff.warn(f"{what}: no frequency given, so it was taken as annual")
        return f or "annual"

    for r in _rows(wb["Income"], 10):
        name = _s(r[1]) or "Income"
        amount = _num(r[3], f"Income: {name}", ff)
        if amount is None:
            ff.warn(f"Income: {name} has no amount and was left out")
            continue
        kind = INCOME_KEYS.get(_choice(r[2], INCOME_TYPES) or "", "other")
        ff.incomes.append(FFItem(name, amount, freq(r[4], f"Income: {name}"), owner=_owner(r[0], ff), kind=kind,
                                 # Blank = gross for incomes that are normally taxed.
                                 net=(_choice(r[5], ["Gross", "Net"]) == "Net") if r[5]
                                 else (False if kind in TAXED_KINDS else None),
                                 start_age=_int(r[6], name, ff), end_age=_int(r[7], name, ff),
                                 increase=_pct(r[8], name, ff), asset=_s(r[9])))
    for r in _rows(wb["Expenditure"], 10):
        name = _s(r[1]) or "Expense"
        amount = _num(r[4], f"Expenditure: {name}", ff)
        if amount is None:
            ff.warn(f"Expenditure: {name} has no amount and was left out")
            continue
        pr = _choice(r[3], ["Essential", "Discretionary"])
        ff.expenses.append(FFItem(name, amount, freq(r[5], f"Expenditure: {name}"), owner=_owner(r[0], ff),
                                  category=_s(r[2]), priority=pr.lower() if pr else None,
                                  start_age=_int(r[6], name, ff), end_age=_int(r[7], name, ff),
                                  increase=_pct(r[8], name, ff), asset=_s(r[9])))
    for r in _rows(wb["Accounts"], 13):
        name = _s(r[1]) or _s(r[2]) or "Account"
        value = _num(r[4], f"Accounts: {name}", ff)
        if value is None:
            ff.warn(f"Accounts: {name} has no value and was left out")
            continue
        t = (_choice(r[3], ACCOUNT_TYPES) or "Other").lower()
        if not r[3]:
            ff.warn(f"Accounts: {name} has no type, so it was imported as Other")
        atr = _int(r[7], name, ff)
        ff.holdings.append(FFHolding(kind=t, name=name, value=value, provider=_s(r[2]), owner=_owner(r[0], ff),
                                     reference=_s(r[8]), valuation_date=_date(r[5], f"Accounts: {name}", ff),
                                     charge=_pct(r[6], name, ff), atr=atr if atr and 1 <= atr <= 10 else None,
                                     managed=(_choice(r[9], YES_NO) == "Yes") if r[9] else None,
                                     iht=ACCOUNT_IHT_KEYS.get(_choice(r[10], ACCOUNT_IHT) or ""), notes=_s(r[11]),
                                     left_to=LEFT_TO_KEYS.get(_choice(r[12], LEFT_TO_CHOICES) or "") or None))
    for r in _rows(wb["Property"], 12):
        name = _s(r[1]) or "Asset"
        value = _num(r[3], f"Property: {name}", ff)
        if value is None:
            ff.warn(f"Property: {name} has no value and was left out")
            continue
        share = _num(r[4], name, ff)
        ff.other_assets.append(FFAsset(
            name, value, original_value=_num(r[8], name, ff), owner=_owner(r[0], ff),
            kind=ASSET_KEYS.get(_choice(r[2], ASSET_TYPES) or ""), share=None if share is None else share / 100,
            mortgage=_num(r[5], name, ff), mortgage_end_age=_int(r[6], name, ff), growth=_pct(r[7], name, ff),
            iht=ASSET_IHT_KEYS.get(_choice(r[9], ASSET_IHT) or ""), notes=_s(r[10]),
            left_to=LEFT_TO_KEYS.get(_choice(r[11], LEFT_TO_CHOICES) or "") or None))
    if "Gifts" in wb.sheetnames:
        for r in _rows(wb["Gifts"], 5):
            name = _s(r[1]) or "Gift"
            amount, when = _num(r[2], f"Gifts: {name}", ff), _date(r[3], f"Gifts: {name}", ff)
            if amount is None or when is None:
                ff.warn(f"Gifts: {name} needs an amount and a date, so it was left out")
                continue
            ff.gifts.append(FFGift(name, amount, when, "clt" if _choice(r[4], GIFT_TYPES) == "CLT" else "pet",
                                   owner=_owner(r[0], ff)))
    if "Assumptions" in wb.sheetnames:
        vals = {r[0].value: r[1].value for r in wb["Assumptions"].iter_rows(min_row=4, max_col=2) if r[0].value}
        a = {}
        if vals.get("Forecast start date"):
            a["start_date"] = _date(vals["Forecast start date"], "Assumptions: start date", ff)
        if vals.get("Attitude to risk (1-10)"):
            a["atr"] = _int(vals["Attitude to risk (1-10)"], "Assumptions: ATR", ff)
        if vals.get("Inflation %") not in (None, ""):
            a["inflation"] = _pct(vals["Inflation %"], "Assumptions: inflation", ff)
        if vals.get("Forecast basis (Gross/Net)"):
            a["basis"] = (_choice(vals["Forecast basis (Gross/Net)"], ["Gross", "Net"]) or "Gross").lower()
        if vals.get("Plan to age"):
            a["end_age"] = _int(vals["Plan to age"], "Assumptions: plan to age", ff)
        if vals.get("Return scenario (Lower/Central/Upper)"):
            a["return_scenario"] = (_choice(vals["Return scenario (Lower/Central/Upper)"],
                                            ["Lower", "Central", "Upper"]) or "Central").lower()
        ff.assumptions = {k: v for k, v in a.items() if v is not None}
    for c in ff.clients:
        if c.date_of_birth is None:
            ff.warn(f"{c.name}: no date of birth")
    if not ff.holdings:
        ff.warn("No pensions, savings or investments found")
    return ff


def read_template_file(path: str | Path) -> FactFind:
    return read_template(Path(path).read_bytes())
