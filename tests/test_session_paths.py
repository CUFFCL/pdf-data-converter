from pathlib import Path

import pytest

from pdf_data_converter.services.session import DocumentQueue


def test_relative_paths_become_absolute(
    pdfs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(pdfs["invoice"].parent)
    (entry,) = DocumentQueue().add([Path(pdfs["invoice"].name)]).added
    assert entry.path.is_absolute()
    assert entry.path == pdfs["invoice"]
