# Footes Cashflow Forecast & IHT

A lifetime cashflow forecasting tool for UK financial planning, built for
Footes Financial Planning UK. It is in early development.

The code is in four separate parts, so the calculations can be tested on
their own:

| Part | What it does |
|---|---|
| `cashflow_engine` | The forecast calculations. It has no user interface. |
| `fact_find_import` | Reads CashCalc fact-find PDFs into a draft plan. |
| `client_store` | Encrypted client records, with saved versions and an audit trail. |
| `webapp` | The adviser's screens. It runs in the browser, on this computer only. |

## Starting the app

You need Python 3.11 or later. Install it once, from the project folder:

```bash
python -m pip install -e .
```

Then start the app each time with:

```bash
python -m webapp
```

The app opens at http://127.0.0.1:8765. The first time, you choose a
passphrase. It encrypts every client record. Records are kept in
`~/CashflowPlanner/clients.db`, which you can change with the `CASHFLOW_DB`
environment variable. The app only accepts connections from this computer.
Nothing about a client is sent anywhere.

What the app does:
- **Import a fact find:** upload a CashCalc PDF, then check what was read and
  fill in anything that was missing, such as the date of birth. You also set
  the starting growth and charge assumptions.
- **Edit a plan:** change pots, income, expenditure, contributions, planned
  withdrawals, one-off charges and the withdrawal order. The forecast,
  charts and year-by-year table update as you type. Sliders change inflation
  and all growth rates. Click a year to see each pot's figures for that year.
- **Scenarios:** save any edited plan as a named scenario. There are also
  one-click scenarios for care costs, inflation at 4% and returns 2% lower.
  A scenario never changes the baseline.
- **Compare scenarios:** see every scenario's total savings on one chart.
- **Audit trail:** every save is kept as a new version. Each entry records
  what changed, your note, and the effect on savings at the end of the plan.

## The Windows program

The app can also run as an ordinary Windows program, in its own window
instead of a browser. It needs no Python install. Client records are the same
encrypted file, `%USERPROFILE%\CashflowPlanner\clients.db`, and the program
only listens on this computer (127.0.0.1).

**Installing it**

1. On GitHub, open **Actions → Windows app**, pick the latest green run and
   download the `Footes-Cashflow-Forecast-IHT-Windows-…` file under **Artifacts**. (For a
   tagged version, use the **Releases** page instead.)
2. Unzip it and double-click `Footes-Cashflow-Forecast-IHT-Setup-<version>.exe`. It installs
   for your Windows user only, so it does not need administrator rights.
3. The program is not code-signed yet, so Windows may say *"Windows protected
   your PC"*. Click **More info → Run anyway**.
4. Start it from the Start menu or the desktop shortcut. Reports and the import
   template open a *Save As* box.

Uninstalling (Settings → Apps) removes the program but never the client
records. The portable `.zip` in the same download runs without installing:
unzip it and double-click `Footes Cashflow Forecast and IHT.exe`. If something goes wrong,
the log is in `%USERPROFILE%\CashflowPlanner\logs\desktop.log`.

**Building it** happens automatically on GitHub (`.github/workflows/windows-app.yml`)
for every change to `main`, and on a version tag such as `v0.2.0`, which also
publishes a Release. To build by hand on a Windows PC with Python 3.12:

```bat
python -m pip install .[desktop] pyinstaller
pyinstaller --noconfirm packaging\windows\cashflow_planner.spec
"dist\Footes Cashflow Forecast and IHT\Footes Cashflow Forecast and IHT.exe" --check
```

The last line is a self-test: it starts the app without a window, fetches the
pages and renders a sample report from the made-up plan in `examples/`.
Then `iscc packaging\windows\installer.iss` (Inno Setup 6) makes the installer.
You can also open the window from source with `python -m webapp.desktop`.

## The calculation engine

> Forecasts are illustrations based on assumptions, not guarantees.

`cashflow_engine.project(plan)` turns a client plan into a year-by-year forecast
in today's terms. Each year runs from one birthday to the next, and the first
year is the part-year up to the next birthday.

Each year, in this order:

1. Ongoing charges come off each pot, based on its opening value. One-off
   charges, such as an initial advice fee, come off too.
2. Contributions go in. They come either from the client's cashflow or from
   outside it, for example from an employer.
3. Planned withdrawals come out. Each pot has a tax rate, and withdrawals are
   grossed up for it.
4. Income minus expenses gives a surplus or a shortfall. A shortfall is drawn
   from pots in the plan's **withdrawal order**, and anything left unfunded
   becomes an overdraft. A surplus first pays off any overdraft, and a chosen
   share of the rest is saved.
5. Pots grow at their real rate, which is the growth rate minus inflation.

The forecast reports, for each year and each pot: opening value, charges,
contributions, withdrawals, tax, growth and closing value. It also reports when
each pot runs out and when total assets run out.

Scenarios (`Scenario`, `long_term_care`) work on a copy of the baseline plan,
so the baseline is never changed. A scenario can override assumptions or pot
rates, add or remove items, or change the withdrawal order.

## Property and inheritance tax

Property and other non-liquid assets (`Plan.assets`) are shown beside the
savings as net worth. They have a share owned, growth, a mortgage, and an
optional purchase or sale (proceeds into an account after costs, the mortgage
and CGT). They are not drawn on to fund spending.

`cashflow_engine.iht.iht_valuation(plan)` values the estate now or at an
assumed age at death and works out inheritance tax: second-death or single
basis, nil rate and residence nil rate bands with the £2m taper, pensions in
the estate from 6 April 2027, PETs and CLTs under the 7-year rule with taper
relief, annuity purchases (no value on death), exempt items, business relief
and mortgages. The app's "Inheritance tax" page compares the Baseline with the
client's IHT scenarios and makes the IHT scenario report
(`reporting.render_iht_pdf`). IHT scenarios (`Plan.iht_scenarios`, kept on
the Baseline) are separate from the cashflow scenarios: each one only changes
how the estate is handled (gifts, a bond in trust, annuities, selling a
property, who inherits) on top of the Baseline
(`cashflow_engine.iht_scenarios`). Suggested scenarios, sized from the
client's own figures, can be added with one click and then edited.

In the desktop program, reports are saved to `Documents\Footes reports` and
opened in the computer's PDF viewer, rather than downloaded from the window. Each figure reproduces the firm's example IHT
report to the penny.

Each account and property can be left to someone ("Left to (IHT)" in the plan
editor): the spouse, children or grandchildren, other people, charity or a
discretionary trust, or else it follows the will's residue (set on the
Inheritance tax page, with who dies first). On the second-death basis anything
the first to die leaves to someone other than the spouse is taxed on the first
death against their own bands, and only the unused share of their bands passes
to the survivor. Only a home left to direct descendants gets the residence
band, and leaving at least 10% to charity brings the rate down to 36%.

## Importing client data

The Clients page imports a CashCalc fact-find PDF or the firm's standard Excel
import template (`fact_find_import/template.py`; download the blank one from
the Clients page). Client spreadsheets in any other layout are copied into the
template first. Every import goes through the review screen. "Data and
assumptions (PDF)" in the plan editor prints everything entered for checking.

## Checked against Voyant

`tests/test_voyant_baseline.py` rebuilds a real Voyant "Current Situation"
forecast, anonymised. The engine matches every one of its 44 yearly rows to
within £1. The behaviour this confirmed:

- Real rates are additive. For example, 5% growth with 2% inflation gives 3%.
- Charges are taken on the opening value, before withdrawals and growth.
- In the part-year, amounts and growth are scaled by the fraction of the year.
- Pension withdrawals are grossed up at the pot's flat tax rate.
- Once every pot is empty, the shortfall builds up as an interest-free
  overdraft. In real terms it shrinks by the rate of inflation each year.

## Running it

```bash
pip install -e ".[dev]"
pytest
python -m cashflow_engine examples/voyant_baseline.json          # print the table
python -m cashflow_engine examples/voyant_baseline.json --csv out.csv
```

## Client data

Real client data must never be committed. The `data/` and `clients/` folders
and `*.db` files are git-ignored. Test cases use anonymised figures only.

## Not done yet

- Tax using UK bands (personal allowance, income bands, 25% tax-free cash
  rules, CGT on GIAs, ISA allowances). At the moment each pot has a flat tax
  rate, as Voyant's default does.
- Monthly calculation steps. The engine is annual for now, which matches
  Voyant's year-by-year table.
- Returns that vary year to year, such as a fund's model returns.
- Reading Intelligent Office fact finds.
- Changes to the baseline aren't carried into existing scenarios. Each
  scenario is a separate copy.
- PDF and Excel reports (step 3).
