"""What a project says about its own tests, and what the errors say about a recipe."""
import configparser
import re
import tomllib
from pathlib import Path

from .recipe import PART, normal

# Import name -> package name, where they differ.
PACKAGE = {
    "attr": "attrs", "bs4": "beautifulsoup4", "cv2": "opencv-python-headless", "Crypto": "pycryptodome",
    "dateutil": "python-dateutil", "distutils": "setuptools", "git": "gitpython", "google": "protobuf",
    "hamcrest": "pyhamcrest", "jwt": "pyjwt", "magic": "python-magic", "OpenSSL": "pyopenssl", "past": "future",
    "PIL": "pillow", "pkg_resources": "setuptools", "psycopg2": "psycopg2-binary", "ruamel": "ruamel.yaml",
    "serial": "pyserial", "sklearn": "scikit-learn", "yaml": "pyyaml", "zmq": "pyzmq",
}
FIXTURE = {
    "aiohttp_client": "pytest-aiohttp", "benchmark": "pytest-benchmark", "cov": "pytest-cov",
    "datadir": "pytest-datadir", "event_loop": "pytest-asyncio", "freezer": "pytest-freezegun",
    "httpserver": "pytest-httpserver", "mocker": "pytest-mock", "requests_mock": "requests-mock",
    "script_runner": "pytest-console-scripts", "snapshot": "snapshottest", "testapp": "webtest",
}
OPTION = {
    "asyncio": "pytest-asyncio", "benchmark": "pytest-benchmark", "cov": "pytest-cov", "flake8": "pytest-flake8",
    "mypy": "pytest-mypy", "numprocesses": "pytest-xdist", "pep8": "pytest-pep8", "timeout": "pytest-timeout",
}
# Known breaks: a sentence in the log -> parts worth trying.
KNOWN = [
    (r"cannot import name '?(soft_unicode|Markup)", ["markupsafe<2.1"]),
    (r"cannot import name '?(escape|contextfilter|environmentfilter|evalcontextfilter)'? from '?jinja2", ["jinja2<3.1"]),
    (r"cannot import name '?(url_quote|url_encode|BaseResponse|cached_property)'? from '?werkzeug", ["werkzeug<2.1"]),
    (r"module 'numpy' has no attribute '?(int|float|bool|object|asscalar)", ["numpy<1.24"]),
    (r"unrecognized arguments: .*--continue-on-collection-errors|no such option|defib_probe", ["pytest>=3.0,<5"]),
    (r"'MarkDecorator' object|pytest\.config|py\.test|Fixture .* called directly", ["pytest<4", "pytest<5"]),
    (r"has no attribute '(tempdir|setUp|setup)'|nose", ["pytest>=3.0,<8 nose", "nose"]),
    (r"PytestRemovedIn|PytestDeprecationWarning|PytestUnknownMarkWarning", ["pytest<6", "pytest<7"]),
    (r"use_2to3|setuptools.*deprecat", ["setuptools<58"]),
    (r"async def functions are not natively supported", ["pytest-asyncio"]),
]
NOT_FOR_TESTS = re.compile(
    r"black|flake8.*|mypy|pylint|isort|tox.*|twine|wheel|pre-commit|coveralls|codecov|bump.*version|"
    r"check-manifest|setuptools|pip|detox|nox|readme-renderer|sphinx-rtd-theme|python|pytest")


def declared(source: Path) -> dict[str, str]:
    """The test tools a project itself asks for, wherever projects write that down."""
    found = {}

    def add(line):
        line = re.sub(r"^[\w{},!.-]+:\s+", "", line.split("#")[0].split(";")[0].strip()).replace(" ", "")
        m = PART.fullmatch(line)
        if m and not NOT_FOR_TESTS.fullmatch(normal(m["name"])):
            found.setdefault(normal(m["name"]), line)

    for path in sorted(p for p in source.rglob("*") if p.is_file() and p.stat().st_size < 200_000):
        name = path.relative_to(source).as_posix().lower()
        try:
            text = path.read_text("utf8", errors="replace")
            if "require" in name and re.search(r"(test|dev)[^/]*\.(txt|in|pip)$", name):
                lines = text.splitlines()
            elif name == "setup.py":
                blocks = re.findall(r"tests?_requires?\s*=\s*[\[(]([^\])]*)[\])]", text)
                lines = [s for b in blocks for s in re.findall(r"['\"]([^'\"]+)['\"]", b)]
            elif name in ("tox.ini", "setup.cfg"):
                ini = configparser.ConfigParser(interpolation=None, strict=False)
                ini.read_string(text)
                lines = [x for sec, key in (("testenv", "deps"), ("options", "tests_require"))
                         for x in ini.get(sec, key, fallback="").splitlines()]
            elif name == "pyproject.toml":
                lines = list(tomllib.loads(text).get("tool", {}).get("poetry", {}).get("dev-dependencies", {}))
            else:
                continue
        except (configparser.Error, tomllib.TOMLDecodeError):
            continue
        for line in lines:
            add(line)
    return found


def complaint(log: str) -> str:
    """The error that shows up most often: what the patient says is wrong."""
    said = re.findall(r"^E\s+((?:[\w.]*(?:Error|Exception|Warning))\b.*|fixture '.*' not found)", log, re.M)
    said = said or re.findall(r"((?:\w+Error|error|unrecognized arguments): .*)", log) or [""]
    return re.sub(r" \(/.*", "", max(said, key=said.count).strip())[:160]  # without our own file paths


def unknown(error: str) -> set[str]:
    """Parts the package index has never heard of."""
    return {normal(n) for n in re.findall(r"Because ([\w.-]+) was not found in the package registry", error)}


def unavailable(error: str, names) -> list[str]:
    """Which of these parts the installer complains about."""
    flat = re.sub(r"[-_.]+", "-", error.lower())
    return [n for n in names if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", flat)]


def ideas(log: str, source: Path, own: str) -> list[str]:
    """Parts the errors ask for, most direct first. Each idea may hold several parts."""
    asked = []
    for module in re.findall(r"No module named '?([A-Za-z_]\w*)", log):
        local = any((source / d / module).exists() or (source / d / f"{module}.py").exists() for d in ("", "src", "tests", "test"))
        if normal(module) != normal(own) and not local:
            asked.append(PACKAGE.get(module, module.replace("_", "-")))
    asked += [FIXTURE[f] for f in re.findall(r"fixture '(\w+)' not found", log) if f in FIXTURE]
    asked += [OPTION[o] for o in re.findall(r"--(\w+)", " ".join(re.findall(r"unrecognized arguments: (.*)", log))) if o in OPTION]
    together = " ".join(dict.fromkeys(normal(a) for a in asked))
    known = [p for pattern, parts in KNOWN if re.search(pattern, log) for p in parts]
    return list(dict.fromkeys(([together] if together else []) + known))
