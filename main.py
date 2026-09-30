"""Run the app from a source checkout: ``python main.py``.

Also the entry script for PyInstaller builds. When the package is installed
(``pip install -e .``) this is equivalent to the ``pdf-data-converter`` command.
"""

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from pdf_data_converter.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
