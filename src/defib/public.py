"""The files a validator publishes for everybody to read: state.json holds the ward and the last
verdicts, alive.json says who revived which test, tasks/ holds the repair exercises."""
import json
import os
import urllib.request
from pathlib import Path


def write(path: Path, data):
    """Readers never see half a file."""
    new = path.with_suffix(".new")
    new.write_text(json.dumps(data, indent=1), "utf8")
    os.replace(new, path)


def read(where: str) -> dict:
    """From a web page or from this disk. Empty if there is nothing to read."""
    try:
        if where.startswith("https://"):
            with urllib.request.urlopen(where, timeout=30) as r:
                return json.load(r)
        return json.loads(Path(where).read_text("utf8"))
    except (OSError, ValueError):
        return {}


def cases(state: dict) -> dict[str, dict]:
    return {c["id"]: c for c in state.get("cases", [])}
