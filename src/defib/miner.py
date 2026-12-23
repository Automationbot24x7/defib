"""The reference miner: pick a patient, find a recipe, seal it, send it."""
import asyncio
import json
import random
import urllib.request
from pathlib import Path

import bittensor as bt

from . import ward
from .chain import CHANNELS, Chain
from .exam import exam
from .recipe import Recipe
from .score import DISCHARGED
from .solve import solve


def public_state(where: str) -> dict:
    """What a validator last published, from its web page or from a file: {patient id: case}."""
    try:
        if where.startswith("https://"):
            with urllib.request.urlopen(where, timeout=30) as r:
                state = json.load(r)
        else:
            state = json.loads(Path(where).read_text("utf8"))
        return {c["id"]: c for c in state["cases"]}
    except (OSError, ValueError):
        return {}


def waiting(ward_file: Path, state: str) -> list[tuple]:
    """Open cases, the best paid first: (patient, tests already alive)."""
    everyone, known = ward.load(ward_file), public_state(state)
    open_cases = [(p, alive) for id, (p, alive) in everyone.items() if known.get(id, {}).get("share", 0) < DISCHARGED]
    worth = lambda case: known.get(case[0].id, {}).get("price", 1) * (1 - known.get(case[0].id, {}).get("share", 0))
    random.shuffle(open_cases)
    return sorted(open_cases, key=worth, reverse=True)


async def mine(network: str, netuid: int, wallet, home: Path, ward_file: Path, state: str = "",
               minutes: float = 5, say=print):
    channel, tried = 0, set()
    while True:
        todo = [(p, alive) for p, alive in waiting(ward_file, state) if p.id not in tried]
        if not todo:
            tried.clear()
            await asyncio.sleep(60)
            continue
        patient, alive = todo[0]
        tried.add(patient.id)
        room = home / "rooms" / wallet.hotkey.ss58_address[:8]
        say(f"{patient.id}: looking for a recipe")
        best = await asyncio.to_thread(solve, patient, home / "cache", room, 60 * minutes, say)
        if not best or not best.passed:
            say(f"{patient.id}: no pulse")
            continue
        # Sit the whole exam at home first. Sending a recipe that fails wastes a turn.
        result = await asyncio.to_thread(exam, patient, Recipe.parse(best.recipe), home / "cache", room)
        fresh = result.proven - set(alive)
        if not fresh:
            say(f"{patient.id}: nothing new")
            continue
        try:
            async with bt.Subtensor(network) as client:
                round = await Chain(client, netuid, network).commit(wallet, channel, patient.id, best.recipe)
        except (OSError, RuntimeError, bt.BittensorError) as e:
            say(f"{patient.id}: not sent, will come back to it: {e!r}"[:300])
            tried.discard(patient.id)
            await asyncio.sleep(60)
            continue
        channel = (channel + 1) % CHANNELS
        say(f"{patient.id}: {len(fresh)} tests alive, sealed for round {round}")
