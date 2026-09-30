"""Allow ``python -m pdf_data_converter``."""

from pdf_data_converter.app import main

if __name__ == "__main__":  # guard required: the worker process re-imports __main__
    raise SystemExit(main())
