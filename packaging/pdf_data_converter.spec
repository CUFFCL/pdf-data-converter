# PyInstaller build specification for PDF Data Converter.
#
# Build (from the repository root, inside the virtual environment):
#     pip install -e ".[build]"
#     pyinstaller packaging/pdf_data_converter.spec --noconfirm
#
# Result: dist/PDFDataConverter.exe (single file, no console window).
import shutil
from importlib.metadata import PackageNotFoundError
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

ROOT = Path(SPECPATH).parent  # noqa: F821 - SPECPATH is injected by PyInstaller
RESOURCES = ROOT / "src" / "pdf_data_converter" / "resources"

datas = [
    *collect_data_files("customtkinter"),  # themes and fonts
    *collect_data_files("tkinterdnd2"),  # native tkdnd drag-and-drop library
    (str(RESOURCES / "app.ico"), "pdf_data_converter/resources"),
    (str(RESOURCES / "app.png"), "pdf_data_converter/resources"),
    # Licence notices of everything bundled into the executable.
    (str(ROOT / "LICENSE"), "licenses"),
    (str(ROOT / "THIRD_PARTY_LICENSES.md"), "licenses"),
    *[
        (str(path), "licenses")
        for path in (ROOT / "packaging" / "licenses").iterdir()
        if path.is_file()
    ],
]
# Installed package metadata includes each dependency's licence files.
# Some entries are only pulled in on certain Python versions (typing_extensions,
# for example); a package that is not installed is not bundled either, so its
# notice is not needed.
for _package in (
    "customtkinter", "darkdetect", "packaging", "typing_extensions", "tkinterdnd2",
    "pdfplumber", "pdfminer.six", "charset-normalizer", "cryptography", "pypdfium2",
    "pillow", "openpyxl", "et_xmlfile", "platformdirs",
):  # fmt: skip
    try:
        datas += copy_metadata(_package)
    except PackageNotFoundError:
        print(f"Skipping licence metadata for {_package}: not installed, so not bundled")

a = Analysis(  # noqa: F821
    [str(ROOT / "main.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=["pdf_data_converter.services.conversion"],  # imported by the worker process
    excludes=["reportlab", "pytest", "mypy", "ruff", "numpy", "pandas", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="PDFDataConverter",
    icon=str(RESOURCES / "app.ico"),
    console=False,
    upx=False,
)

# Keep notices readable beside the one-file executable, not only in its
# temporary extraction directory. Preserve package paths to avoid collisions.
notice_dir = Path(DISTPATH) / "THIRD_PARTY_NOTICES"  # noqa: F821
for destination, source, _kind in a.datas:
    name = destination.lower()
    if any(word in name for word in ("license", "licence", "copying", "notice", "authors")):
        target = notice_dir / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
