from pathlib import Path

import pytest

from pdf_data_converter.core.errors import InvalidInputError
from pdf_data_converter.utils.paths import (
    config_dir,
    finalize_no_overwrite,
    log_dir,
    temp_dir_for,
    temp_file_for,
    unique_path,
)
from pdf_data_converter.utils.validation import (
    safe_base_name,
    validate_base_name,
    validate_output_dir,
)


class TestUniquePath:
    def test_unused_path_is_returned_unchanged(self, tmp_path: Path) -> None:
        assert unique_path(tmp_path / "report.xlsx") == tmp_path / "report.xlsx"

    def test_numbered_suffixes(self, tmp_path: Path) -> None:
        (tmp_path / "report.xlsx").touch()
        (tmp_path / "report (1).xlsx").touch()
        assert unique_path(tmp_path / "report.xlsx").name == "report (2).xlsx"

    def test_directories_keep_dotted_names_intact(self, tmp_path: Path) -> None:
        (tmp_path / "v1.2_export").mkdir()
        assert unique_path(tmp_path / "v1.2_export", is_dir=True).name == "v1.2_export (1)"


class TestFinalize:
    def test_file_is_moved_without_overwriting(self, tmp_path: Path) -> None:
        target = tmp_path / "out.csv"
        target.write_text("original")
        temp = temp_file_for(target)
        temp.write_text("new")
        final = finalize_no_overwrite(temp, target)
        assert final.name == "out (1).csv"
        assert final.read_text() == "new"
        assert target.read_text() == "original"
        assert not temp.exists()

    def test_directory_is_moved(self, tmp_path: Path) -> None:
        target = tmp_path / "bundle"
        temp = temp_dir_for(target)
        (temp / "a.csv").write_text("x")
        final = finalize_no_overwrite(temp, target)
        assert final == target
        assert (final / "a.csv").read_text() == "x"

    def test_temp_names_are_hidden_partials(self, tmp_path: Path) -> None:
        temp = temp_file_for(tmp_path / "report.xlsx")
        assert temp.name.startswith(".report.")
        assert temp.suffix == ".partial"


class TestBaseNameValidation:
    @pytest.mark.parametrize("name", ["report", "  Q3 overview ", "data.v2", "rapport été"])
    def test_valid_names(self, name: str) -> None:
        assert validate_base_name(name) == name.strip()

    def test_known_extension_is_stripped(self) -> None:
        assert validate_base_name("report.xlsx") == "report"
        assert validate_base_name("report.CSV") == "report"

    @pytest.mark.parametrize(
        "name", ["", "   ", "a/b", "a:b", "what?", "CON", "nul.txt", "x.", "a" * 200]
    )
    def test_invalid_names(self, name: str) -> None:
        with pytest.raises(InvalidInputError):
            validate_base_name(name)

    def test_safe_base_name(self) -> None:
        assert safe_base_name('inv:oice/"9"') == "inv_oice__9_"
        assert safe_base_name("CON") == "_CON"
        assert safe_base_name("...") == "export"


def test_output_dir_validation(tmp_path: Path) -> None:
    assert validate_output_dir(tmp_path) == tmp_path
    with pytest.raises(InvalidInputError):
        validate_output_dir(tmp_path / "missing")
    file_path = tmp_path / "file.txt"
    file_path.touch()
    with pytest.raises(InvalidInputError):
        validate_output_dir(file_path)


def test_app_dirs_respect_override(tmp_path: Path) -> None:
    assert config_dir() == tmp_path / "app-home" / "config"
    assert log_dir() == tmp_path / "app-home" / "logs"
