"""The ward: dead releases, waiting to be revived.

Nobody picks favourites. After every round public randomness draws a few packages from the
list of the most downloaded ones, and one old release of each. A release gets a bed only if
it can be installed at all, its licence allows reuse, and the free baseline leaves more than
half of its own tests dead. Every validator can repeat every draw.
"""
import hashlib
import json
import random
import re
import shutil
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from .clues import complaint
from .exam import Patient, archive_files, exam, fetch, test_roots
from .solve import first_aid

LICENCES = re.compile(r"MIT|BSD|Apache|ISC|Python Software Foundation|Zlib|Unlicense|Public Domain", re.I)
MIN_TESTS, MAX_TESTS = 10, 2000
OLDEST, NEWEST = "2015-01-01", "2022-12-31"  # all of them older than the subnet, so nobody can plant a patient
DRAWS = 4       # packages a round while there is a free bed. About one in twelve is dead and can be treated
BEDS = 64
SECONDS = 120   # a release whose tests take longer than this gets no bed: it would hold up every validator


def _get(url: str, accept: str = "*/*") -> bytes:
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "defib"})
    with urllib.request.urlopen(request, timeout=30) as r:
        return r.read(20_000_000)


def lot(names: list[str], seed: str) -> list[str]:
    """The packages that this seed draws from the list."""
    return random.Random(seed).sample(names, DRAWS)


def draw(name: str, seed: str = "") -> Patient | None:
    """One old release of this package, chosen by chance, if it has a wheel, a source archive and tests."""
    if name.startswith("pytest"):
        return None  # the exam itself runs on pytest, so its plugins cannot be patients
    index = json.loads(_get(f"https://pypi.org/simple/{name}/", "application/vnd.pypi.simple.v1+json"))
    wheels, sources = set(), {}
    for f in index["files"]:
        day = f.get("upload-time", "")[:10]
        if f.get("yanked") or not OLDEST <= day <= NEWEST:
            continue
        if f["filename"].endswith("-none-any.whl") and "py3" in f["filename"].split("-")[-3]:
            wheels.add(f["filename"].split("-")[1])
        m = re.fullmatch(r".+?-(\d+(?:\.\d+)*)\.(tar\.gz|zip)", f["filename"])
        if m and f.get("size", 0) < 2_000_000:
            sources[m[1]] = f["url"], day
    versions = sorted(wheels & sources.keys())
    if not versions:
        return None
    version = random.Random(seed + name).choice(versions)
    info = json.loads(_get(f"https://pypi.org/pypi/{name}/{version}/json"))["info"]
    words = " ".join([info.get("license") or "", *(c for c in info["classifiers"] if "License" in c)])
    if not LICENCES.search(words[:500]):
        return None
    raw = _get(sources[version][0])
    files = archive_files(raw)
    roots, tests = test_roots(files)
    if not MIN_TESTS <= tests <= MAX_TESTS or any(f.endswith((".pyx", ".c", ".cpp", ".rs")) for f in files):
        return None
    return Patient(name, version, sources[version][1], sources[version][0], hashlib.sha256(raw).hexdigest(), roots, tests)


def triage(patient: Patient, cache: Path, room: Path) -> dict | None:
    """Give first aid. If that is not enough, return the patient's ward entry."""
    alive, tried, installs, says = set(), [], 0, ""
    for recipe in first_aid(patient, fetch(patient, cache)):
        result = exam(patient, recipe, cache, room, SECONDS)
        installs += not result.error
        says = complaint(result.log) or says
        alive |= result.proven
        tried.append({"recipe": str(recipe), "alive": len(result.proven), "error": result.error[-200:]})
        if len(alive) >= patient.tests / 2 or not result.finished:
            return None
    if not installs:
        return None
    return {**asdict(patient), "complaint": says, "first_aid": tried, "already_alive": sorted(alive)}


def build(names: list[str], home: Path, workers: int, seed: str = "", say=print) -> list[dict]:
    """Triage one release of every named package. Names in, ward entries out, sorted by id."""
    def one(name):
        room = home / "rooms" / f"triage-{name}"
        try:
            patient = draw(name, seed)
            entry = triage(patient, home / "cache", room) if patient else None
        except Exception as e:  # whatever is wrong with a release from the internet, the validator goes on
            say(f"{name}: skipped, {e!r}"[:160])
            return None
        finally:
            shutil.rmtree(room, ignore_errors=True)
        if patient:
            say(f"{patient.id}: " + (f"admitted, {len(entry['already_alive'])} of {patient.tests} alive" if entry else "not admitted"))
        return entry

    with ThreadPoolExecutor(workers) as pool:
        entries = [e for e in pool.map(one, names) if e]
    return sorted(entries, key=lambda e: (e["name"], e["version"]))


def id(row: dict) -> str:
    return f"{row['name']}-{row['version']}"


def load(rows: list[dict]) -> dict[str, tuple[Patient, list[str]]]:
    """{patient id: (patient, tests the baseline already revives)}"""
    ward = {}
    for row in rows:
        p = Patient(**{k: tuple(v) if k == "roots" else v for k, v in row.items() if k in Patient.__dataclass_fields__})
        ward[p.id] = p, row["already_alive"]
    return ward
