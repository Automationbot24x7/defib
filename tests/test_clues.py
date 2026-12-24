import json
from pathlib import Path

from defib.clues import complaint, ideas, unavailable, unknown
from defib.ward import load

HERE = Path(__file__).resolve().parents[1]
LOG = """
E   ModuleNotFoundError: No module named 'mock'
E   ModuleNotFoundError: No module named 'mock'
E   AttributeError: something else
"""


def test_complaint_is_the_most_common_error():
    assert complaint(LOG) == "ModuleNotFoundError: No module named 'mock'"
    assert complaint("all good") == ""


def test_errors_turn_into_parts(tmp_path):
    assert ideas(LOG, tmp_path, "patient") == ["mock"]
    assert ideas("E  fixture 'mocker' not found", tmp_path, "patient") == ["pytest-mock"]
    assert ideas("error: unrecognized arguments: --cov=x", tmp_path, "patient") == ["pytest-cov"]
    assert ideas("No module named 'yaml'", tmp_path, "patient") == ["pyyaml"]


def test_the_patient_itself_is_never_a_missing_part(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/helper.py").touch()
    assert ideas("No module named 'patient'\nNo module named 'helper'", tmp_path, "patient") == []


def test_reading_the_installer():
    error = "Because devtools-testutils was not found in the package registry and you require devtools-testutils"
    assert unknown(error) == {"devtools-testutils"}
    assert unavailable("Wheels are required for `cx-oracle` because", ["cx-oracle", "oracle"]) == ["cx-oracle"]


def test_the_first_day_of_the_ward():
    ward = load(json.loads((HERE / "data/ward.json").read_text("utf8")))
    assert len(ward) >= 40
    for id, (patient, alive) in ward.items():
        assert id == patient.id and len(patient.sha256) == 64 and patient.roots
        assert patient.url.startswith("https://files.pythonhosted.org/")
        assert len(alive) < patient.tests / 2  # first aid was not enough
