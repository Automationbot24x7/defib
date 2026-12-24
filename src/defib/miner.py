"""The reference miner: pick a patient, find a recipe, seal it, send it."""
import asyncio
import random
from pathlib import Path

import bittensor as bt

from . import public, ward
from .chain import CHANNELS, Chain
from .exam import Patient, exam
from .recipe import Recipe
from .solve import solve

SENDS = 3  # a find that still earns nothing after this many rounds is let go


def waiting(everyone: dict, state: dict) -> list[tuple]:
    """Open cases, the best paid first: (patient, tests that first aid revives)."""
    known = public.cases(state)
    open_cases = [(p, alive) for id, (p, alive) in everyone.items() if not known or known.get(id, {}).get("open")]
    worth = lambda case: known.get(case[0].id, {}).get("price", 1) * (1 - known.get(case[0].id, {}).get("share", 0))
    random.shuffle(open_cases)
    return sorted(open_cases, key=worth, reverse=True)


def search(patient: Patient, cache: Path, room: Path, minutes: float, say) -> dict:
    """Look for a recipe, then sit the whole exam at home. Sending one that fails wastes a turn."""
    best = solve(patient, cache, room, 60 * minutes, say)
    proven = exam(patient, Recipe.parse(best.recipe), cache, room).proven if best and best.passed else ()
    return {"minutes": minutes, "recipe": best.recipe if proven else "", "proven": sorted(proven), "sent": []}


def next_job(cases: list[tuple], finds: dict, alive: dict, minutes: float):
    """The first patient there is something to do for, and what: ("search", patient) or ("send", patient, new tests)."""
    revived, round = alive.get("revived", {}), alive.get("round", -1)
    for patient, first_aid in cases:
        find = finds.get(patient.id)
        if not find or find["minutes"] < minutes:
            return "search", patient
        new = set(find["proven"]) - set(first_aid) - {t for tests in revived.get(patient.id, {}).values() for t in tests}
        judged = not find["sent"] or find["sent"][-1] <= round
        if new and judged and len(find["sent"]) < SENDS:
            return "send", patient, new
    return None


async def mine(network: str, netuid: int, wallet, home: Path, ward_file: str, state: str = "",
               minutes: float = 5, say=print):
    """Search every open patient once and seal what nobody has revived yet. Finds are kept in `home`:
    after a restart nothing is searched twice, and a seal that got lost is sent again."""
    home.mkdir(parents=True, exist_ok=True)
    book, room, channel = home / "finds.json", home / "rooms" / wallet.hotkey.ss58_address[:8], 0
    finds, everyone = public.read(str(book)), {}
    while True:
        known, alive = public.read(state), public.read(state.replace("state.json", "alive.json"))
        if not everyone or public.cases(known).keys() - everyone.keys():  # somebody new has come in
            everyone = ward.load(public.read(ward_file)) or everyone
        job = next_job(waiting(everyone, known), finds, alive, minutes)
        if not job or (state and not known):  # without the validator's page we would send old news
            await asyncio.sleep(180)  # the page changes twice a round
            continue
        patient = job[1]
        try:
            if job[0] == "search":
                say(f"{patient.id}: looking for a recipe")
                finds[patient.id] = await asyncio.to_thread(search, patient, home / "cache", room, minutes, say)
                say(f"{patient.id}: {len(finds[patient.id]['proven'])} tests proven alive at home")
            else:
                async with bt.Subtensor(network) as client:
                    round = await Chain(client, netuid, network).commit(wallet, channel, patient.id, finds[patient.id]["recipe"])
                channel = (channel + 1) % CHANNELS
                finds[patient.id]["sent"].append(round)
                say(f"{patient.id}: {len(job[2])} new tests, sealed for round {round}")
        except (OSError, RuntimeError, bt.BittensorError) as e:  # the internet, the chain or a full disk
            say(f"{patient.id}: will come back to it: {e!r}"[:300])
            await asyncio.sleep(60)
            continue
        public.write(book, finds)
