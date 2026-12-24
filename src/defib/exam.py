"""The exam: does this recipe really bring the patient back?

1. Pulse.     The patient's own tests run on the untouched release.
2. Flatline.  They run again with every function of the patient switched off.
3. Recovery.  The switches go back on and the tests that failed must pass again.

A test counts only if it passes, reaches the patient, fails without it and passes once
more. A test that is happy without the patient proves nothing and pays nothing. All three
runs must finish: what a slow machine gets done before the bell must not decide who is paid.

For a revival that earned something there is one more step:

4. Seeded cut. Public randomness picks one function. Only that one is switched off, and the
               tests that notice become a ready-made repair task for whoever trains or
               grades coding agents.
"""
import hashlib
import io
import re
import shutil
import tarfile
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import sandbox
from .recipe import Recipe


@dataclass(frozen=True)
class Patient:
    """One frozen release, exactly as its authors published it."""
    name: str
    version: str
    released: str
    url: str
    sha256: str
    roots: tuple[str, ...]
    tests: int

    @property
    def id(self) -> str:
        return f"{self.name}-{self.version}"


@dataclass
class Exam:
    patient: str
    recipe: str
    error: str = ""
    parts: list[str] = field(default_factory=list)
    passed: set[str] = field(default_factory=set)
    proven: set[str] = field(default_factory=set)
    reached: dict[str, set[str]] = field(default_factory=dict)  # proven test -> patient functions it runs
    seconds: float = 0
    log: str = ""
    patience: dict[str, float] = field(default_factory=dict)
    finished: bool = True

    @property
    def why(self) -> str:
        """What stopped it, in one line."""
        return self.error.strip().splitlines()[-1].strip()[:160] if self.error.strip() else ""


def fetch(patient: Patient, cache: Path) -> Path:
    """Download the release once, check its fingerprint and unpack it."""
    home = cache / "patients" / patient.sha256[:16]
    if (home / "ok").exists():
        return home / "source"
    with urllib.request.urlopen(patient.url, timeout=60) as r:
        raw = r.read(20_000_000)
    if hashlib.sha256(raw).hexdigest() != patient.sha256:
        raise ValueError(f"{patient.id}: the archive does not match its fingerprint")
    shutil.rmtree(home, ignore_errors=True)
    for name, data in archive_files(raw).items():
        path = home / "source" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (home / "ok").touch()
    return home / "source"


def archive_files(raw: bytes) -> dict[str, bytes]:
    """Plain files only: links, devices and paths that climb out are dropped."""
    if raw[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(raw))
        found = {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    else:
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            found = {i.name: t.extractfile(i).read() for i in t if i.isfile()}
    files = {}
    for name, data in found.items():
        parts = name.replace("\\", "/").split("/")[1:]  # drop the top folder
        if parts and not {"", ".", ".."} & set(parts):
            files["/".join(parts)] = data
    return files


def test_roots(files) -> tuple[tuple[str, ...], int]:
    """Where the tests live, and how many test functions the source holds."""
    tests = [f for f in files if re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$", f)]
    roots = set()
    for f in tests:
        parts = f.split("/")
        at = next((i for i, p in enumerate(parts[:-1]) if p in ("tests", "test", "testing")), None)
        roots.add("./" + (f if at is None else "/".join(parts[:at + 1])))
    count = sum(len(re.findall(rb"^\s*(?:async\s+)?def test", files[f], re.M)) for f in tests)
    return tuple(sorted(roots)), count


def pulse(patient: Patient, recipe: Recipe, cache: Path, room: Path, seconds: int | None = None) -> Exam:
    """First third of the exam. Miners use it alone while they search, with less time if they like."""
    result = Exam(patient.id, str(recipe))
    source = fetch(patient, cache)
    try:
        result.parts = sandbox.install(recipe, patient.name, patient.version, room / "env", cache)
    except sandbox.InstallFailed as e:
        result.error = str(e)
        return result
    changed = sandbox.changed_files(room / "env", patient.name)
    if changed:
        result.error = f"another part replaced the patient's own files: {', '.join(changed[:3])}"
        return result
    seen = sandbox.run(room / "env", source, list(patient.roots), room, seconds=seconds)
    result.passed, result.seconds, result.log, result.finished = seen.passed(), seen.seconds, seen.log, seen.finished
    # Switched-off code can loop for ever, but a test is only cut short well past its normal time.
    result.patience = {t: 2 + 3 * seen.slowest[t] for t in result.passed}
    return result


def _with_switches(patient, cache, room, only, off=(), everything=False, seconds=None) -> sandbox.Run:
    plan = {"files": sandbox.patient_files(room / "env", patient.name), "only": only,
            "off": list(off), "everything": everything}
    return sandbox.run(room / "env", fetch(patient, cache), list(patient.roots), room, plan, seconds=seconds)


def exam(patient: Patient, recipe: Recipe, cache: Path, room: Path, seconds: int | None = None) -> Exam:
    result = pulse(patient, recipe, cache, room, seconds)
    if result.passed and result.finished:
        flat = _with_switches(patient, cache, room, result.patience, everything=True, seconds=seconds)
        result.seconds, result.finished = result.seconds + flat.seconds, flat.finished
        noticed = {t for t in result.passed & flat.failed() if flat.calls.get(t)}
        if noticed and flat.finished:  # nothing should hang now, so a busy machine gets more patience
            again = _with_switches(patient, cache, room, {t: 4 * result.patience[t] for t in noticed}, seconds=seconds)
            result.seconds, result.finished = result.seconds + again.seconds, again.finished
            result.proven = noticed & again.passed() if again.finished else set()
            result.reached = {t: again.calls.get(t, set()) for t in result.proven}
    if not result.finished:
        result.error = f"the tests did not finish in {seconds or sandbox.RUN_SECONDS} seconds"
    return result


def seeded_cut(patient: Patient, result: Exam, seed: str, cache: Path, room: Path) -> dict | None:
    """Turn a proven revival into a repair task. Needs the environment `exam` left in the room."""
    names = {name for reached in result.reached.values() for name in reached}
    draw = sorted(names, key=lambda name: hashlib.sha256(f"{seed}/{patient.id}/{name}".encode()).digest())
    for name in draw[:5]:
        near = {t: result.patience[t] for t, reached in result.reached.items() if name in reached}
        noticed = _with_switches(patient, cache, room, near, off=[name]).failed() & set(near)
        if noticed:
            return {"patient": patient.id, "url": patient.url, "sha256": patient.sha256, "recipe": result.recipe,
                    "parts": result.parts, "seed": seed, "removed": name, "must_pass_again": sorted(noticed),
                    "must_keep_passing": sorted(result.proven - noticed)}
    return None
