"""The reference miner's brain: try a recipe, read what went wrong, try a better one.

Nothing in here is secret. It is the floor that every serious miner has to beat.
"""
import datetime as dt
import heapq
import itertools
import time
from pathlib import Path

from . import GENESIS
from .clues import declared, ideas, unavailable, unknown
from .exam import Exam, Patient, fetch, pulse
from .recipe import BadRecipe, Recipe, normal


def day_after(released: str, days: int) -> str:
    day = dt.date.fromisoformat(released) + dt.timedelta(days=days)
    return min(day.isoformat(), GENESIS[:10])


def python_for(released: str) -> str:
    """The newest Python that was out, and usual, when the patient was released."""
    return next((v for v, since in (("3.12", "2024-04"), ("3.11", "2023-04"), ("3.10", "2022-04"), ("3.9", "2021-04"))
                 if released >= since), "3.8")


def first_aid(patient: Patient, source: Path) -> list[Recipe]:
    """What anybody can do for free in a minute. This is the baseline nobody gets paid for."""
    then, python = day_after(patient.released, 2), python_for(patient.released)
    listed = [p for n, p in declared(source).items() if n != normal(patient.name)]
    return [Recipe("3.14", GENESIS[:10]), Recipe(python, then), *_recipes(python, then, listed)]


def _recipes(python, date, parts) -> list[Recipe]:
    try:
        return [Recipe.parse(f"{python} | {date} | {' '.join(parts)}")]
    except BadRecipe:
        return []


def merge(recipe: Recipe, idea: str) -> Recipe | None:
    """Add an idea's parts, replacing older versions of the same parts."""
    parts = recipe.names()
    for part in idea.split():
        parts[normal(part.split("<")[0].split(">")[0].split("=")[0].split("[")[0])] = part
    return next(iter(_recipes(recipe.python, recipe.date, parts.values())), None)


def solve(patient: Patient, cache: Path, room: Path, seconds: float = 600, say=lambda *_: None) -> Exam | None:
    """Best-first search over recipes. Returns the best pulse found, or None."""
    source, end = fetch(patient, cache), time.monotonic() + seconds
    order, seen, nonsense, best, todo = itertools.count(), set(), set(), None, []

    def push(recipe, score, depth):
        if recipe and recipe.key not in seen and not nonsense & recipe.names().keys():
            seen.add(recipe.key)
            heapq.heappush(todo, (-score, depth, next(order), recipe))

    _, plain, *listed = first_aid(patient, source)
    push(listed[0] if listed else plain, 1, 0)
    push(plain, 0, 0)
    while todo and time.monotonic() < end:
        _, depth, _, recipe = heapq.heappop(todo)
        if nonsense & recipe.names().keys():
            continue
        result = pulse(patient, recipe, cache, room, seconds=max(60, int(seconds / 3)))
        nonsense |= unknown(result.error)
        alive = len(result.passed)
        say(f"{alive:5} alive  {recipe}" + (f"  ({result.why[:90]})" if result.error else ""))
        if best is None or alive > len(best.passed):
            best = result
        if alive >= 0.98 * patient.tests:
            break
        if depth > 6:
            continue
        names = recipe.names()
        if result.error:
            for bad in unavailable(result.error, names):  # drop it, or take it from any day before the birth date
                push(next(iter(_recipes(recipe.python, recipe.date, [p for n, p in names.items() if n != bad])), None), 0, depth + 1)
                push(merge(recipe, f"{bad}>=0"), 0, depth + 1)
        for idea in ideas(result.log, source, patient.name):
            push(merge(recipe, idea), alive + 1, depth + 1)
        for days in (365, 900, 1500):
            push(Recipe(recipe.python, day_after(patient.released, days), recipe.parts), alive, depth + 2)
        for python in ("3.8", "3.9", "3.10", "3.11"):
            push(Recipe(python, recipe.date, recipe.parts), alive - 1, depth + 3)
    return best
