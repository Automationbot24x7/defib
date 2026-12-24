"""Whose fault is it when an installation fails? A stand-in installer plays every case."""
import json
import re
import subprocess

import pytest

from defib import exam, sandbox
from defib.recipe import Recipe

RECIPE = Recipe.parse("3.8 | 2020-01-01 | mock")
FAKE = """#!/bin/bash
echo "$*" >> {log}
case "$1 $2" in
  "cache size") echo {kept};;
  "cache clean") ;;
  "venv -q") mkdir -p "${{@: -1}}/bin" "${{@: -1}}/lib/python3.8/site-packages" && ln -s /usr/bin/python3 "${{@: -1}}/bin/python" && echo "home = /usr/bin" > "${{@: -1}}/pyvenv.cfg";;
  "pip compile") {resolve}
    while [ "$1" != -o ]; do shift; done
    printf '[[packages]]\\nname = "x"\\nversion = "1"\\nwheels = [{{ url = "https://x", size = {size} }}]\\n' > "$2";;
  "pip sync") env=$(dirname "$(dirname "$5")"); {download};;
  "pip install") ;;
esac
"""


@pytest.fixture
def installer(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox.time, "sleep", lambda s: None)
    monkeypatch.setattr(sandbox.urllib.request, "urlopen", lambda *a, **k: open("/dev/null"))  # the index can be reached

    def make(resolve=":", download=":", size=1000, kept=0):
        fake, log = tmp_path / "uv", tmp_path / "log"
        fake.write_text(FAKE.format(log=log, resolve=resolve, download=download, size=size, kept=kept))
        fake.chmod(0o755)
        monkeypatch.setattr(sandbox, "UV", str(fake))
        parts = sandbox.install(RECIPE, "x", "1", tmp_path / "room/env", tmp_path / "cache")
        return parts, log.read_text()
    return make


def says(text):
    return f"echo '{text}' >&2; exit 1"


def test_parts_come_from_the_list(installer):
    assert installer()[0] == ["x==1"]


def test_impossible_recipe_is_the_miners_fault(installer):
    with pytest.raises(sandbox.InstallFailed, match="No solution"):
        installer(resolve=says("No solution found"))


def test_slow_line_or_full_disk_is_ours(installer):
    for trouble in ("error sending request for url", "operation timed out", "No space left on device (os error 28)"):
        with pytest.raises(OSError):
            installer(download=says(trouble))


def test_line_that_comes_back_is_no_trouble(installer, tmp_path):
    once = f"[ -e {tmp_path}/tried ] || {{ touch {tmp_path}/tried; {says('dns error')}; }}"
    assert installer(download=once)[0] == ["x==1"]


def test_missing_python_is_ours(installer, tmp_path, monkeypatch):
    fake = tmp_path / "none"
    fake.write_text("#!/bin/bash\n[ $1 = cache ] && echo 0 || { echo 'No download found' >&2; exit 1; }\n")
    fake.chmod(0o755)
    monkeypatch.setattr(sandbox, "UV", str(fake))
    with pytest.raises(OSError, match="no Python 3.8"):
        sandbox.install(RECIPE, "x", "1", tmp_path / "room/env", tmp_path / "cache")


def ships(part, contents):
    """The stand-in installs a part that brings tests/__init__.py with these contents."""
    folder = f'"$env"/lib/python3.8/site-packages/{part}-1.dist-info'
    return f"mkdir -p {folder}; printf 'tests/__init__.py,sha256={contents},0\\n{part}.py,sha256={part},1\\n' > {folder}/RECORD; "


def test_parts_that_ship_the_same_file_are_put_back_in_a_fixed_order(installer):
    log = installer(download=ships("zebra", "one") + ships("x", "two") + ships("adagio", "three") + ships("other", "four").replace("tests/", "o/"))[1]
    assert re.findall("--reinstall-package (\\S+)", log) == ["adagio", "zebra", "x"]  # x is the patient: always last


def test_equal_files_are_no_clash(installer):
    assert "--reinstall-package" not in installer(download=ships("zebra", "same") + ships("x", "same"))[1]


def test_giant_recipe_is_refused_before_the_download(installer, tmp_path):
    with pytest.raises(sandbox.InstallFailed, match="too big: 400 MB"):
        installer(size=400_000_000)
    assert "sync" not in (tmp_path / "log").read_text()


def test_kept_parts_have_a_limit(installer):
    assert "cache clean" not in installer(kept=sandbox.MAX_KEPT)[1]
    assert "cache clean" in installer(kept=sandbox.MAX_KEPT + 1)[1]


@pytest.mark.parametrize("cut", ["pulse", "flat", "again", None])
def test_a_run_that_was_cut_off_proves_nothing(monkeypatch, tmp_path, cut):
    """How far it gets depends on the machine, and two validators must agree."""
    runs = iter(("pulse", "flat", "again"))

    def run(*args, **kwargs):
        now = next(runs)
        failing = now == "flat"
        return sandbox.Run({"t1": {"failed" if failing else "passed"}}, {"t1": {"f"}}, {"t1": 0.1}, 1, "", finished=now != cut)
    monkeypatch.setattr(exam, "fetch", lambda *a: tmp_path)
    monkeypatch.setattr(sandbox, "install", lambda *a: [])
    monkeypatch.setattr(sandbox, "changed_files", lambda *a: [])
    monkeypatch.setattr(sandbox, "patient_files", lambda *a: [])
    monkeypatch.setattr(sandbox, "run", run)
    result = exam.exam(exam.Patient("x", "1", "", "", "", (), 1), RECIPE, tmp_path, tmp_path)
    assert result.proven == (set() if cut else {"t1"})
    assert ("did not finish" in result.why) == bool(cut)


@pytest.mark.parametrize("last, finished", [(["", "end", "", 0], True), (["a.py::t2", "setup", "passed", 1], False)])
def test_a_run_is_finished_when_its_last_test_is(monkeypatch, tmp_path, last, finished):
    """The program itself may hang afterwards, and then the clock stops it."""
    (tmp_path / "source").mkdir()
    plain = sandbox.subprocess.run

    def run(command, **kwargs):
        if command[0] != "timeout":
            return plain(command, **kwargs)
        lines = [["a.py::t1", "call", "passed", 0.1], last]
        (tmp_path / "out/tests.jsonl").write_text("\n".join(map(json.dumps, lines)))
        return subprocess.CompletedProcess(command, 124)
    monkeypatch.setattr(sandbox.subprocess, "run", run)
    result = sandbox.run(tmp_path / "env", tmp_path / "source", ["./tests"], tmp_path)
    assert result.passed() == {"a.py::t1"} and result.finished == finished
