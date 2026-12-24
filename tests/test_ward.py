import io
import json
import tarfile

from defib import validator, ward
from defib.score import STAY, Ledger

NAMES = [f"part{i}" for i in range(100)]


def test_the_seed_alone_decides_who_is_drawn():
    assert ward.lot(NAMES, "7:ab") == ward.lot(NAMES, "7:ab") != ward.lot(NAMES, "8:ab")
    assert len(set(ward.lot(NAMES, "7:ab"))) == ward.DRAWS


def shop(monkeypatch, days):
    """A package index with one release a day."""
    def source(version):
        out, body = io.BytesIO(), "".join(f"def test_{i}(): pass\n" for i in range(12)).encode()
        with tarfile.open(fileobj=out, mode="w:gz") as t:
            info = tarfile.TarInfo(f"p-{version}/tests/test_p.py")
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
        return out.getvalue()

    def get(url, accept=""):
        if url.endswith("/simple/p/"):
            return json.dumps({"files": [{"filename": f, "upload-time": day, "size": 1000, "url": f}
                                         for v, day in days.items() for f in (f"p-{v}-py3-none-any.whl", f"p-{v}.tar.gz")]}).encode()
        return json.dumps({"info": {"license": "MIT", "classifiers": []}}).encode() if url.endswith("/json") else source(url[2:-7])
    monkeypatch.setattr(ward, "_get", get)


def test_the_seed_also_picks_the_release(monkeypatch):
    shop(monkeypatch, {f"{i}.0": f"20{15 + i % 8}-03-01" for i in range(40)})
    drawn = {ward.draw("p", str(seed)).version for seed in range(30)}
    assert len(drawn) > 10
    assert ward.draw("p", "x") == ward.draw("p", "x")


def test_nobody_can_plant_a_patient(monkeypatch):
    shop(monkeypatch, {"1.0": "2023-01-01", "2.0": "2026-12-20"})  # published by a miner who knows the cure
    assert ward.draw("p", "x") is None
    shop(monkeypatch, {"0.9": "2022-12-31", "1.0": "2023-01-01", "2.0": "2026-12-20"})
    assert {ward.draw("p", str(seed)).version for seed in range(20)} == {"0.9"}


def row(name):
    return {"name": name, "version": "1", "released": "2020-01-01", "url": "", "sha256": name, "roots": ["t"], "tests": 10,
            "already_alive": ["t::a"], "complaint": "No module named 'mock'"}


def test_a_drawn_patient_gets_a_bed_once(tmp_path, monkeypatch):
    drawn = []

    def build(names, home, workers, seed, say):
        drawn.append(names)
        return [row("new")]
    monkeypatch.setattr(ward, "build", build)
    v = validator.Validator(tmp_path, [row("old")], NAMES)
    v.admit_all(5)
    v.arrivals(5, "7:ab", lambda s: None)
    assert drawn == [ward.lot(NAMES, "7:ab")]
    assert v.draw["admitted"] == ["new-1"] and v.draw["seed"] == "7:ab"
    assert v.ledger.cases["new-1"].admitted == 6 and v.ledger.price("new-1", 6) == 1
    assert v.ledger.revived("new-1") == {"baseline": ["t::a"]}  # what first aid does is never paid

    again = validator.Validator(tmp_path, [row("old")], NAMES)  # after a restart
    assert set(again.ward) == {"old-1", "new-1"}
    again.arrivals(6, "8:ab", lambda s: None)
    assert again.draw["admitted"] == [] and len(again.rows) == 2


def test_no_draw_without_a_free_bed(tmp_path, monkeypatch):
    monkeypatch.setattr(ward, "build", lambda *_: 1 / 0)
    v = validator.Validator(tmp_path, [row(f"p{i}") for i in range(ward.BEDS)], NAMES)
    v.admit_all(5)
    v.arrivals(5, "7:ab", lambda s: None)
    assert v.draw["drawn"] == []
    monkeypatch.setattr(ward, "build", lambda *_: [row("new")])
    v.arrivals(5 + STAY + 1, "8:ab", lambda s: None)  # nobody could help them, so the beds are free again
    assert v.draw["admitted"] == ["new-1"]


def test_the_public_page_shows_open_cases_and_the_latest_revivals(tmp_path):
    v = validator.Validator(tmp_path, [row(f"p{i}") for i in range(30)], NAMES)
    v.admit_all(1)
    for i in range(28):
        id, round = f"p{i}-1", 2 + i
        v.ledger.cases[id].alive.update({f"t{n}": "miner" for n in range(10)})
        v.ledger.verdicts.append({"patient": id, "round": round, "verdict": "paid"})
    v.report(40, {}, 1, 1, "test")
    state = json.loads((tmp_path / "state.json").read_text("utf8"))
    shown = {c["id"]: c["open"] for c in state["cases"]}
    assert {id for id, open in shown.items() if open} == {"p28-1", "p29-1"}
    assert len(shown) == 2 + validator.LATEST and "p27-1" in shown and "p0-1" not in shown
    assert state["totals"]["patients"] == 30 and state["totals"]["revived"] == 28
