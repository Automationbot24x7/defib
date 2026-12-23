"""A recipe is one line of text:  Python version | date | parts

    3.8 | 2021-06-10 | mock pytest-xdist pytest==5.4.2

The date rebuilds the package index as it was on that day. Parts are extra packages, or
versions to use instead of the ones the date would give. There is no room for code,
links, file paths or command options.
"""
import datetime as dt
import hashlib
import re
from dataclasses import dataclass

from . import GENESIS

# One exact build per version, so all validators hold the exam with the same Python.
PYTHONS = {"3.8": "3.8.20", "3.9": "3.9.25", "3.10": "3.10.22", "3.11": "3.11.18", "3.12": "3.12.16",
           "3.13": "3.13.18", "3.14": "3.14.9"}
OLDEST = dt.date(2008, 1, 1)
MAX_BYTES = 400
MAX_PARTS = 24
PART = re.compile(
    r"(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)"
    r"(?P<extras>\[[A-Za-z0-9._-]+(?:,[A-Za-z0-9._-]+)*\])?"
    r"(?P<version>(?:==|<=|>=|<|>|~=|!=)[A-Za-z0-9.*+!_-]+(?:,(?:==|<=|>=|<|>|~=|!=)[A-Za-z0-9.*+!_-]+)*)?")


class BadRecipe(ValueError):
    """The line breaks a rule. The message says which one."""


def normal(name: str) -> str:
    """PyPI treats Foo_Bar, foo-bar and foo.bar as one name."""
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass(frozen=True)
class Recipe:
    python: str
    date: str
    parts: tuple[str, ...] = ()

    @classmethod
    def parse(cls, line: str) -> "Recipe":
        if len(line.encode()) > MAX_BYTES:
            raise BadRecipe(f"longer than {MAX_BYTES} bytes")
        if not line.isascii() or not line.isprintable():
            raise BadRecipe("only plain printable text is allowed")
        fields = [f.strip() for f in line.split("|")]
        if len(fields) != 3:
            raise BadRecipe("expected: python | date | parts")
        python, date, rest = fields
        if python not in PYTHONS:
            raise BadRecipe(f"unknown Python {python!r}")
        try:
            day = dt.datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError:
            raise BadRecipe(f"bad date {date!r}") from None
        if date != day.isoformat() or not OLDEST <= day <= dt.date.fromisoformat(GENESIS[:10]):
            raise BadRecipe(f"date must be between {OLDEST} and {GENESIS[:10]}")
        found = {}
        for word in rest.split():
            m = PART.fullmatch(word)
            if not m:
                raise BadRecipe(f"bad part {word!r}")
            name = normal(m["name"])
            if name in found:
                raise BadRecipe(f"{name} is listed twice")
            extras = ",".join(sorted(x.lower() for x in m["extras"][1:-1].split(","))) if m["extras"] else ""
            found[name] = name + (f"[{extras}]" if extras else "") + (m["version"] or "")
        if len(found) > MAX_PARTS:
            raise BadRecipe(f"more than {MAX_PARTS} parts")
        return cls(python, date, tuple(found[k] for k in sorted(found)))

    def __str__(self) -> str:
        return " | ".join((self.python, self.date, " ".join(self.parts))).rstrip()

    @property
    def key(self) -> str:
        """Two recipes that mean the same have the same key."""
        return hashlib.sha256(str(self).encode()).hexdigest()[:16]

    def names(self) -> dict[str, str]:
        return {re.match(r"[a-z0-9-]+", p)[0]: p for p in self.parts}
