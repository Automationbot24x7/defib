"""Installs a recipe's parts and runs the patient's own tests in a sealed room.

Installing never runs third-party code: only ready-made wheels are accepted and nothing
from them is imported. All of it runs for the first time inside bubblewrap, which has no
network, no view of the host's files and hard limits on time, memory and disk. The room
looks the same on every machine: Python is in /python, the parts in /env, the tests in /work.

A recipe first becomes an exact list of files with their sizes and fingerprints. Only then is
anything downloaded, so no recipe can fill a validator's disk.
"""
import base64
import csv
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import time
import tomllib
import urllib.request
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import GENESIS
from .recipe import PYTHONS, Recipe, normal

PROBE = Path(__file__).parent / "probe"
UV = os.environ.get("DEFIB_UV") or shutil.which("uv") or "uv"
RUN_SECONDS = 600   # for the whole test suite, once
TEST_SECONDS = 20
MAX_RESULT_BYTES = 50_000_000
MAX_DOWNLOAD = 300_000_000  # bytes of parts one recipe may ask for
MAX_KEPT = 1_000_000_000    # bytes of parts kept on disk for the next exams


class InstallFailed(Exception):
    """This recipe's parts cannot be installed. The message is the installer's own."""


INDEX = "https://pypi.org/simple"
# The exam needs pytest 3 or newer, so with an older date pytest and its own parts still come from this day.
PYTEST_FROM, PYTEST = "2018-01-01", ("pytest", "py", "pluggy", "attrs", "six", "colorama")
OURS = re.compile(r"error sending request|Failed to fetch|dns error|Connection re|timed out|50[0234] |No space left", re.I)


def _uv(cache: Path, *args, seconds: int, tries: int = 3) -> str:
    """Run the installer. A slow line, an index that is down or a full disk is our trouble and not
    the miner's. It raises OSError, and the exam is held again later."""
    env = {**os.environ, "UV_NO_CONFIG": "1", "UV_NO_PROGRESS": "1", "UV_PYTHON_PREFERENCE": "only-managed",
           "UV_CACHE_DIR": str(cache / "parts")}
    for left in reversed(range(tries)):
        try:
            r = subprocess.run([UV, *args], capture_output=True, text=True, env=env, timeout=seconds)
        except subprocess.TimeoutExpired:
            trouble = f"the installer took longer than {seconds} s"  # the next try goes on where this one stopped
        else:
            if not r.returncode:
                return r.stdout
            trouble = r.stderr[-4000:]
            if not OURS.search(trouble):
                raise InstallFailed(trouble)
        if left:
            time.sleep(5)
    raise OSError(trouble)


def tidy(cache: Path):
    """Throw the kept parts away once they outgrow their limit, so a validator can run for years on a
    small disk. Safe at any time: a room holds its own links to its files, and uv waits for its neighbours."""
    if int(_uv(cache, "cache", "size", "--output-format", "machine", seconds=120)) > MAX_KEPT:
        _uv(cache, "cache", "clean", "-q", seconds=600)


def install(recipe: Recipe, name: str, version: str, env: Path, cache: Path) -> list[str]:
    """Build a fresh environment for the patient. Returns the exact parts that went in."""
    shutil.rmtree(env, ignore_errors=True)
    env.parent.mkdir(parents=True, exist_ok=True)
    tidy(cache)
    try:
        _uv(cache, "venv", "-q", "--relocatable", "--python", PYTHONS[recipe.python], str(env), seconds=300)
    except InstallFailed as e:
        raise OSError(f"no Python {recipe.python} on this machine: {e}") from None  # not the recipe's fault
    lock = _list_parts(recipe, name, version, env, cache)
    listed = tomllib.loads(lock.read_text("utf8"))["packages"]
    size = sum(max((w.get("size", 0) for w in p.get("wheels", [])), default=0) for p in listed)
    if size > MAX_DOWNLOAD:
        raise InstallFailed(f"too big: {size / 1e6:.0f} MB of parts, and a recipe may ask for {MAX_DOWNLOAD / 1e6:.0f} MB")
    # The files are links into the kept parts. The room sees them read-only, like the system's own.
    into = ("-q", "--python", str(env / "bin/python"), "--only-binary", ":all:")
    _uv(cache, "pip", "sync", *into, str(lock), seconds=300)
    for part in clashing(env, name):
        _uv(cache, "pip", "install", *into, "--reinstall-package", part, "-r", str(lock), seconds=300)
    _move_in(env)
    return [f"{p['name']}=={p['version']}" for p in listed]


def _list_parts(recipe: Recipe, name: str, version: str, env: Path, cache: Path) -> Path:
    """Work out every file the recipe leads to, as a standard lock file (PEP 751)."""
    parts = recipe.names()
    me = parts.pop(normal(name), name)
    extras = me[me.index("["):me.index("]") + 1] if "[" in me else ""
    parts.setdefault("pytest", "pytest")
    chosen = [normal(name), *(n for n, p in parts.items() if p not in (n, "pytest"))]
    wanted, lock = env.with_name("wanted.txt"), env.with_name("pylock.toml")
    wanted.write_text("\n".join([f"{name}{extras}=={version}", *parts.values()]), "utf8")
    lock.unlink(missing_ok=True)  # or the installer would lean towards the versions of the last recipe
    try:
        _uv(cache, "pip", "compile", "-q", "--python", str(env / "bin/python"), "--only-binary", ":all:",
            "--default-index", INDEX, "--exclude-newer", recipe.date,
            *(x for n in chosen for x in ("--exclude-newer-package", f"{n}={GENESIS}")),
            *(x for n in PYTEST if n not in chosen and recipe.date < PYTEST_FROM
              for x in ("--exclude-newer-package", f"{n}={PYTEST_FROM}")),
            "--no-header", "--format", "pylock.toml", "-o", str(lock), str(wanted), seconds=80)
    except OSError as e:
        urllib.request.urlopen(f"{INDEX}/pip/", timeout=30).close()  # OSError again if we are offline
        raise InstallFailed(str(e)) from None  # the index is fine, so the recipe is a puzzle without end
    return lock


def _move_in(env: Path):
    """Point the environment at /python, and remember next to it where this machine keeps that Python."""
    link, real = env / "bin/python", Path(os.readlink(env / "bin/python"))
    home = env.with_name("python")
    home.unlink(missing_ok=True)
    home.symlink_to(real.parent.parent)
    link.unlink()
    link.symlink_to(f"/python/bin/{real.name}")
    config = env / "pyvenv.cfg"
    config.write_text(re.sub(r"(?m)^home = .*$", "home = /python/bin", config.read_text("utf8")), "utf8")


def site_packages(env: Path) -> Path:
    return next((env / "lib").glob("python3*/site-packages"))


def _packing_lists(env: Path) -> dict[str, dict[str, str]]:
    """What every part says it brought: {part: {file: fingerprint}}."""
    lists = {}
    for record in site_packages(env).glob("*.dist-info/RECORD"):
        with open(record, encoding="utf8", newline="") as f:
            part = normal(record.parent.name.removesuffix(".dist-info").rsplit("-", 1)[0])
            lists[part] = {row[0]: row[1] for row in csv.reader(f) if len(row) == 3}
    return lists


def clashing(env: Path, name: str) -> list[str]:
    """Parts that ship the same file with different contents. The installer works on many parts at once,
    so chance would decide whose file stays. Put back in this order it is always the same, and the
    patient, being last, always keeps its own."""
    owners = defaultdict(dict)
    for part, files in _packing_lists(env).items():
        for file, mark in files.items():
            if mark:
                owners[file][part] = mark
    parts = {p for marks in owners.values() if len(set(marks.values())) > 1 for p in marks}
    return sorted(parts, key=lambda p: (p == normal(name), p))


def patient_files(env: Path, name: str) -> list[str]:
    """The Python files the patient itself installs, without its tests."""
    return [f for f in _packing_lists(env).get(normal(name), {}) if f.endswith(".py") and not _is_test(f)]


def changed_files(env: Path, name: str) -> list[str]:
    """Patient files that are not what its authors published, because another part overwrote them.

    Without this check a recipe could add a modern fork that takes the patient's place."""
    changed = []
    for file, mark in _packing_lists(env).get(normal(name), {}).items():
        kind, _, expected = mark.partition("=")
        if kind != "sha256" or not file.endswith(".py"):
            continue
        try:
            found = hashlib.sha256((site_packages(env) / file).read_bytes()).digest()
        except OSError:
            found = b""
        if base64.urlsafe_b64encode(found).rstrip(b"=").decode() != expected:
            changed.append(file)
    return changed


def _is_test(path: str) -> bool:
    *folders, file = path.split("/")
    return (bool({"test", "tests", "testing"} & set(folders)) or file.startswith("test_")
            or file.endswith("_test.py") or file == "conftest.py")


@dataclass
class Run:
    """What happened in one run, per test function (all its parameter sets together)."""
    outcomes: dict[str, set[str]] = field(default_factory=dict)
    calls: dict[str, set[str]] = field(default_factory=dict)  # which patient functions it reached
    slowest: dict[str, float] = field(default_factory=dict)
    seconds: float = 0
    log: str = ""
    finished: bool = True  # False: the time was up first. How far it got depends on the machine, so it proves nothing

    def passed(self) -> set[str]:
        """Test functions with at least one pass and not a single failure."""
        return {t for t, o in self.outcomes.items() if "passed" in o and "failed" not in o}

    def failed(self) -> set[str]:
        return {t for t, o in self.outcomes.items() if "failed" in o}


def function(nodeid: str) -> str:
    return nodeid.split("[", 1)[0]


def _lines(path: Path):
    """Read a file the sandbox wrote. It may be a link, a pipe or nonsense, so trust nothing."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return
        for line in f.read(MAX_RESULT_BYTES).splitlines():
            try:
                yield json.loads(line)
            except ValueError:
                continue


def run(env: Path, source: Path, roots: list[str], room: Path, plan: dict | None = None,
        seconds: int | None = None) -> Run:
    """Run the patient's tests once. Without a plan nothing is touched: that is the honest run."""
    out, work = room / "out", room / "work"
    for d in (out, work):
        shutil.rmtree(d, ignore_errors=True)
    out.mkdir(parents=True)
    if shutil.disk_usage(out).free < 2 * MAX_RESULT_BYTES:
        raise OSError("the disk is full")  # a cut-off result must not count against the recipe
    shutil.copytree(source, work)
    subprocess.run(["chmod", "-R", "a+rwX", str(out), str(work)], check=True)
    setenv = {
        "HOME": "/tmp", "USER": "tester", "PATH": "/env/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "TZ": "UTC",
        "PYTHONPATH": "/probe", "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": "/tmp/pycache", "DEFIB_TEST_SECONDS": str(TEST_SECONDS),
    }
    binds = [(PROBE, "/probe"), (env.with_name("python").resolve(), "/python"), (env, "/env"),
             ("/etc/ld.so.cache", "/etc/ld.so.cache"),
             *((f, f"/etc/{f.name}") for f in sorted((PROBE / "etc").iterdir()))]
    if plan:
        (room / "plan.json").write_text(json.dumps(plan))
        binds.append((room / "plan.json", "/plan.json"))
        setenv["DEFIB_PLAN"] = "/plan.json"
    command = [
        "timeout", "-k", "2", str(seconds or RUN_SECONDS),
        "prlimit", "--as=3000000000", "--nproc=400", f"--fsize={MAX_RESULT_BYTES}", "--core=0",
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--uid", "1000", "--gid", "1000",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--symlink", "usr/bin", "/bin", "--proc", "/proc", "--dev", "/dev", "--size", "1000000000", "--tmpfs", "/tmp",
        *(str(x) for a, b in binds for x in ("--ro-bind", a, b)),
        "--bind", str(out), "/out", "--bind", str(work), "/work", "--chdir", "/work", "--clearenv",
        *(x for k, v in setenv.items() for x in ("--setenv", k, v)),
        "/env/bin/python", "-m", "pytest", "-q", "-p", "defib_probe", "-p", "no:cacheprovider",
        "-p", "no:randomly", "--continue-on-collection-errors", "--maxfail=0", *roots]
    start = time.monotonic()
    with open(room / "log.txt", "w+b") as log:
        ended = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
        size = log.seek(0, os.SEEK_END)
        log.seek(max(0, size - 20_000))
        text = log.read().decode("utf8", "replace")
    outcomes, calls, slowest, finished = defaultdict(set), defaultdict(set), defaultdict(float), ended not in (124, 137)
    for node, when, outcome, took in _lines(out / "tests.jsonl"):
        if when == "end":
            finished = True
            continue
        if when == "call" or outcome != "passed":
            outcomes[function(node)].add(outcome)
        slowest[function(node)] = max(slowest[function(node)], took)
    for test, name in _lines(out / "calls.jsonl"):
        calls[function(test)].add(name)
    return Run(dict(outcomes), dict(calls), dict(slowest), round(time.monotonic() - start, 1), text, finished)
