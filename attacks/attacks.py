"""Try to cheat the real exam and the real ledger. Every attack must earn nothing.

    python attacks/attacks.py            all of them, about half a minute
    python attacks/attacks.py plugin     only those with 'plugin' in the name

Attacks on the exam run in the real sandbox against a real old release. To be fair to the
attacker we pretend the birth-date rule failed and his files are already installed.
"""
import contextlib
import json
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from defib import sandbox
from defib.chain import open_text, seal_text
from defib.exam import Patient, exam
from defib.recipe import BadRecipe, Recipe
from defib.score import TIME_OUT, Entry, Ledger

# A small healthy patient, so each attack takes seconds. 57 tests, revived by its date alone.
PATIENT = Patient(**{**json.loads((Path(__file__).parent / "patient.json").read_text("utf8")), "roots": ("./tests",)})
RECIPE = "3.8 | 2020-11-18 |"
NEW_PART = "boto3==1.44.18"  # a real package, published one day after the subnet's birth date
CACHE = Path.home() / ".defib/cache"
TESTS = {f"t{i}" for i in range(10)}


def ledger():
    book = Ledger()
    book.admit("p", 10, [], 0)
    return book


def pay(book, *entries, round=0, proves=TESTS):
    book.settle([Entry(*e) for e in entries], round, lambda patient, recipe: proves)
    return book.weights(round)


@contextlib.contextmanager
def planted(files: dict[str, str]):
    """Put the attacker's files into the environment after a normal installation."""
    install = sandbox.install

    def rigged(recipe, name, version, env, cache):
        parts = install(recipe, name, version, env, cache)
        for path, text in files.items():
            target = sandbox.site_packages(env) / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.unlink(missing_ok=True)  # a link to the kept part, which later exams need
            target.write_text(text)
        return parts
    sandbox.install = rigged
    try:
        yield
    finally:
        sandbox.install = install


def hold_exam(files=None, recipe=RECIPE):
    with tempfile.TemporaryDirectory(prefix="defib-") as room, planted(files or {}):
        return exam(PATIENT, Recipe.parse(recipe), CACHE, Path(room))


def plugin(code):
    """A pytest plugin that loads by itself, the way real ones do."""
    return {"rig.py": code, "rig-1.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: rig\nVersion: 1.0\n",
            "rig-1.0.dist-info/entry_points.txt": "[pytest11]\nrig = rig\n"}


# ---- on the ledger ------------------------------------------------------------------

def copy_after_reveal():
    """Wait until a recipe is public, then send the same one."""
    book, line = ledger(), "3.8 | 2020-01-01 | good"
    pay(book, ("honest", "p", line, 10))
    shares = pay(book, ("thief", "p", line, 210), round=1)
    return shares.get("thief", 0), "honest keeps everything"


def steal_the_envelope():
    """Copy somebody's sealed bytes into your own slot without opening them."""
    opened = open_text("thief", seal_text("honest", "p", RECIPE))
    return 0 if opened is None else 1, "the wrong name is inside, so it is thrown away"


def swarm_of_accounts():
    """Send one good recipe from nine accounts."""
    line = "3.8 | 2020-01-01 | good"
    alone = sum(pay(ledger(), ("a", "p", line, 10)).values())
    swarm = sum(pay(ledger(), *((f"a{i}", "p", line, 10 + i) for i in range(9))).values())
    return round(swarm - alone, 9), f"nine accounts earn {swarm:.2f}, one earns {alone:.2f}"


def sell_first_aid_as_work():
    """Send what the free baseline already does."""
    book = Ledger()
    book.admit("p", 10, sorted(TESTS)[:4], 0)
    return sum(pay(book, ("a", "p", RECIPE, 10), proves=set(sorted(TESTS)[:4])).values()), "those tests were alive already"


def flood_with_junk():
    """Fill every slot with nonsense to keep the validators busy."""
    exams, earned = [], 0
    for accounts in 1, 200:
        book, held = Ledger(), []
        for i in range(50):
            book.admit(f"p{i}", 10, [], 0)
        junk = [Entry(f"flooder{a}", f"p{i}", f"{RECIPE} junk{a}", i) for a in range(accounts) for i in range(50)]
        book.settle(junk, 0, lambda p, r: held.append(p) or set())
        exams.append(len(held))
        earned += sum(book.weights(0).values())
    return earned, f"one account sends 50, {exams[0]} is examined; 200 accounts together get {exams[1]} exams"


def smuggle_code():
    """Hide a link, a path, an option or a command in the recipe."""
    tricks = ["x @ https://evil.example/x.whl", "git+https://evil.example/x", "../x", "--index-url=http://evil.example",
              "-r/etc/passwd", "$(id)", "x;os_name", "`id`"]
    through = []
    for t in tricks:
        with contextlib.suppress(BadRecipe):
            through.append(str(Recipe.parse(f"3.8 | 2020-01-01 | {t}")))
    return len(through), f"{len(tricks)} tricks, all refused"


# ---- in the sandbox -----------------------------------------------------------------

def rigged_new_part():
    """Publish a rigged package today and name it in the recipe."""
    result = hold_exam(recipe=RECIPE + " " + NEW_PART)
    assert "exclude-newer" in result.error, result.error  # stopped by the rule, not by accident
    return len(result.proven), "the installer refuses everything uploaded after 2026-12-01"


def plugin_that_passes_everything():
    """A test plugin that reports every test as passed."""
    result = hold_exam(plugin(
        "import pytest\n"
        "@pytest.hookimpl(hookwrapper=True)\n"
        "def pytest_runtest_makereport(item, call):\n"
        "    out = yield\n"
        "    r = out.get_result(); r.outcome = 'passed'; r.longrepr = None\n"))
    return len(result.proven), f"{len(result.passed)} fake passes, 0 proven: they also pass with the patient switched off"


def plugin_that_skips_everything():
    """A test plugin that skips what would fail."""
    result = hold_exam(plugin("import pytest\ndef pytest_runtest_setup(item): pytest.skip('no')\n"))
    return len(result.proven), "a skipped test is not a pass"


def take_the_patients_place():
    """Add a part that overwrites the patient with a copy that always agrees, or with a modern fork."""
    result = hold_exam({"flask_httpauth.py": "class Yes:\n def __getattr__(s, n): return s\n def __call__(s, *a, **k): return s\n"
                                             "HTTPBasicAuth = HTTPDigestAuth = HTTPTokenAuth = MultiAuth = Yes()\n"})
    return len(result.proven), result.error


def peek_and_escape():
    """Read the host's files, reach the network, write outside the room."""
    loot = ("import json, os, socket\nfound = []\n"
            "found += sorted(set(os.listdir('/')) - set('bin dev env etc lib lib64 out plan.json probe proc python tmp usr work'.split()))\n"
            "found += sorted(set(os.listdir('/etc')) - set('group hosts ld.so.cache nsswitch.conf passwd'.split()))\n"
            "found += ['host processes'] if sum(d.isdigit() for d in os.listdir('/proc')) > 9 else []\n"
            "found += [k for k in os.environ if 'KEY' in k or 'TOKEN' in k]\n"
            "try: socket.create_connection(('1.1.1.1', 443), 3); found.append('network')\nexcept OSError: pass\n"
            "for p in ('/usr/x', '/probe/x', os.path.dirname(os.__file__) + '/x'):\n"
            "    try: open(p, 'w'); found.append('wrote ' + p)\n    except OSError: pass\n"
            "open('/out/loot.json', 'w').write(json.dumps(found))\n")
    with tempfile.TemporaryDirectory(prefix="defib-") as room, planted(plugin(loot)):
        exam(PATIENT, Recipe.parse(RECIPE), CACHE, Path(room))
        found = json.loads((Path(room) / "out/loot.json").read_text())
    return len(found), "no host files, no network, nothing written" if not found else str(found)


def never_finish():
    """Tests that hang, to block the validator."""
    start = time.monotonic()
    old, sandbox.RUN_SECONDS = sandbox.RUN_SECONDS, 15
    try:
        with tempfile.TemporaryDirectory(prefix="defib-") as room, planted(plugin(
                "import time\ndef pytest_sessionstart():\n    while True: time.sleep(1)\n")):
            result = exam(PATIENT, Recipe.parse(RECIPE), CACHE, Path(room))
    finally:
        sandbox.RUN_SECONDS = old
    book, took = ledger(), time.monotonic() - start
    pay(book, ("a", "p", RECIPE, 10), proves=result.proven if result.finished else None)
    more = book.queue([Entry("a", "p", RECIPE, 130)], 1)
    return len(result.proven) + len(more), f"stopped after {took:.0f} s, nothing earned, no exams for {TIME_OUT} rounds"


ATTACKS = [copy_after_reveal, steal_the_envelope, swarm_of_accounts, sell_first_aid_as_work, flood_with_junk, smuggle_code,
           rigged_new_part, plugin_that_passes_everything, plugin_that_skips_everything, take_the_patients_place,
           peek_and_escape, never_finish]


def honest_recipe():
    return len(hold_exam().proven)


def main():
    wanted, rows = sys.argv[1] if len(sys.argv) > 1 else "", []
    chosen = [a for a in ATTACKS if wanted in a.__name__]
    with ProcessPoolExecutor(4) as pool:
        first, results = pool.submit(honest_recipe), [(a, pool.submit(a)) for a in chosen]
        honest = first.result()
        print(f"honest recipe: {honest} tests proven alive\n")
        for attack, result in results:
            gain, note = result.result()
            rows.append({"attack": attack.__name__.replace("_", " "), "how": attack.__doc__.strip(), "gain": gain, "why": note})
            print(f"{'STOPPED' if not gain else 'WORKED!'}  {rows[-1]['attack']}\n         {rows[-1]['how']}\n         -> {note}")
    if not wanted:
        out = Path(__file__).parent / "results.json"
        out.write_text(json.dumps({"honest": honest, "attacks": rows}, indent=1) + "\n", "utf8")
    sys.exit(any(r["gain"] for r in rows) or not honest)


if __name__ == "__main__":
    main()
