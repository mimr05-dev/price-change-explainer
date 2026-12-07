# PyInstaller spec: python -m PyInstaller installer/pce.spec  (run on Windows, from the repository root)
# Bundles Python, the libraries, the prompts and the small sample data. No key, no .env, no company data.
from pathlib import Path

root = Path(SPECPATH).parent
datas = [
    (str(root / "prompts"), "prompts"),
    (str(root / "sample_data" / "exports"), "sample_data/exports"),
    (str(root / "sample_data" / "company_files"), "sample_data/company_files"),
]

a = Analysis([str(root / "installer" / "launcher.py")], pathex=[str(root / "src")], datas=datas,
             hiddenimports=["waitress", "openpyxl", "tkinter"], excludes=["pytest"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PriceChangeExplainer", console=True,
          icon=None)
coll = COLLECT(exe, a.binaries, a.datas, name="PriceChangeExplainer")
