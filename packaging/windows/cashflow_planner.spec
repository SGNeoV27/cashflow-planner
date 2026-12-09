# PyInstaller build file for the Windows program.
# Build from the repository root:  pyinstaller packaging/windows/cashflow_planner.spec
# Output: dist/Footes Cashflow Forecast and IHT/Footes Cashflow Forecast and IHT.exe (with its support files beside it)

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent.parent
HERE = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "webapp" / "static"), "webapp/static"),
    (str(ROOT / "reporting" / "fonts"), "reporting/fonts"),
    (str(ROOT / "reporting" / "assets"), "reporting/assets"),
    # A made-up sample plan, used only by the --check self-test.
    (str(ROOT / "examples" / "voyant_baseline.json"), "examples"),
]

hiddenimports = (
    collect_submodules("cashflow_engine")
    + collect_submodules("fact_find_import")
    + collect_submodules("client_store")
    + collect_submodules("reporting")
    + collect_submodules("webapp")
    + collect_submodules("uvicorn")
    + collect_submodules("reportlab.graphics.barcode")
)

a = Analysis(
    [str(HERE / "launcher.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "IPython", "matplotlib", "numpy", "pandas"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Footes Cashflow Forecast and IHT",
    icon=str(HERE / "icon.ico"),
    version=str(HERE / "version_info.txt"),
    console=False,  # a window, not a black command prompt
    upx=False,
)

coll = COLLECT(exe, a.binaries, a.datas, name="Footes Cashflow Forecast and IHT", upx=False)
