"""The validator: after each round, open the seals, hold the exams, keep the ledger, pay.

It needs one Linux machine and no GPU. Every step is repeatable: another validator, or
anybody who wants to check us, gets the same result from the same round.
"""
import asyncio
import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import bittensor as bt

from . import ward
from .chain import MARGIN, Chain
from .exam import exam, seeded_cut
from .public import write
from .recipe import BadRecipe, Recipe
from .score import INSTALMENTS, Ledger

MEMORY = 2  # rounds. Public nodes forget older state, and the exam needs it


class Validator:
    def __init__(self, home: Path, ward_file: Path, workers: int = 3):
        self.home, self.workers = home, workers
        self.ward = ward.load(ward_file)
        self.complaints = {f"{r['name']}-{r['version']}": r.get("complaint", "") for r in json.loads(ward_file.read_text("utf8"))}
        home.mkdir(parents=True, exist_ok=True)
        book = home / "ledger.json"
        saved = json.loads(book.read_text("utf8")) if book.exists() else None
        self.ledger = Ledger.load(saved["ledger"]) if saved else Ledger()
        self.next_round = saved["next_round"] if saved else None

    def save(self):
        write(self.home / "ledger.json", {"next_round": self.next_round, "ledger": self.ledger.dump()})

    def admit_all(self, round: int):
        for id, (patient, alive) in self.ward.items():
            self.ledger.admit(id, patient.tests, alive, round)

    def judge(self, entries, round: int, seed: str):
        """Hold every exam of a round, then settle in the order the recipes were sealed."""
        work = {}
        for e in self.ledger.queue(entries, round):
            try:
                recipe = Recipe.parse(e.recipe)
            except BadRecipe:
                continue
            work[e.patient, recipe.key] = recipe

        def sit(item):
            (id, key), recipe = item
            room = self.home / "rooms" / f"{id}-{key}"
            patient = self.ward[id][0]
            try:
                result = exam(patient, recipe, self.home / "cache", room)
                fresh = result.proven - self.ledger.cases[id].alive.keys()
                task = seeded_cut(patient, result, seed, self.home / "cache", room) if fresh else None
            finally:
                shutil.rmtree(room, ignore_errors=True)
            return (id, key), result, task

        with ThreadPoolExecutor(self.workers) as pool:
            done = {key: (result, task) for key, result, task in pool.map(sit, work.items())}

        def proven(id, recipe):
            result, _ = done[id, recipe.key]
            return result.proven if result.finished else None

        credits = self.ledger.settle(entries, round, proven)
        for v in self.ledger.verdicts:
            if v["round"] == round and v["verdict"] in ("still dead", "too slow"):
                v["why"] = done[v["patient"], Recipe.parse(v["recipe"]).key][0].why
        for c in credits:
            task = done[c.patient, Recipe.parse(c.recipe).key][1]
            if task:
                (self.home / "tasks").mkdir(exist_ok=True)
                write(self.home / "tasks" / f"{c.patient}-r{round}.json", task)
        return credits

    def report(self, round: int, weights: dict, block: int, netuid: int, network: str):
        """Everything the public page shows. Nothing in here is private."""
        tasks = [json.loads(f.read_text("utf8")) for f in sorted((self.home / "tasks").glob("*.json"))]
        cases = []
        for id, case in self.ledger.cases.items():
            patient = self.ward[id][0]
            history = [v for v in self.ledger.verdicts if v["patient"] == id]
            cases.append({"id": id, "name": patient.name, "version": patient.version, "released": patient.released,
                          "complaint": self.complaints[id], "tests": case.tests, "baseline": sum(v == "baseline" for v in case.alive.values()),
                          "alive": len(case.alive), "share": round_(case.share), "price": round_(self.ledger.price(id, round)),
                          "history": history[-6:]})
        write(self.home / "state.json", {
            "network": network, "netuid": netuid, "round": round, "block": block, "time": int(time.time()),
            "instalments": INSTALMENTS, "weights": weights, "cases": cases, "verdicts": self.ledger.verdicts[-50:],
            "tasks": [{"patient": t["patient"], "removed": t["removed"], "notice": len(t["must_pass_again"]),
                       "keep": len(t["must_keep_passing"])} for t in tasks]})
        write(self.home / "alive.json", {"round": round, "revived": self.ledger.revived()})

    async def one_round(self, network: str, netuid: int, wallet, round: int, say):
        async with bt.Subtensor(network) as client:
            chain = Chain(client, netuid, network)
            entries, seed = await chain.entries(round), await chain.seed(round)
        self.admit_all(round)  # new patients join when the ward file grows
        say(f"round {round}: {len(entries)} recipes opened")
        for c in await asyncio.to_thread(self.judge, entries, round, seed):
            say(f"  revived {c.patient}: {c.tests} tests by {c.hotkey[:8]}, worth {c.amount:.3f}  ({c.recipe})")
        shares = self.ledger.weights(round)
        self.next_round = round + 1
        self.save()
        async with bt.Subtensor(network) as client:
            chain = Chain(client, netuid, network)
            self.report(round, shares, await chain.block(), netuid, network)
            wait = await chain.until_weights(wallet.hotkey.ss58_address)
        if wait:
            say(f"  the chain takes new weights in {wait} blocks")
            await asyncio.sleep(12 * wait)
        async with bt.Subtensor(network) as client:
            weights, result = await Chain(client, netuid, network).pay(wallet, shares)
            say(f"  weights {weights}: {'set' if result.success else result.message}")

    async def run(self, network: str, netuid: int, wallet, say=print, rounds: int | None = None):
        while rounds is None or rounds > 0:
            try:
                async with bt.Subtensor(network) as client:
                    clock, now = Chain(client, netuid, network).clock, await client.block()
                due = self.next_round if self.next_round is not None else clock.round(now) - 1
                if clock.round(now) - due > MEMORY:
                    say(f"away for too long: skipping rounds {due} to {clock.round(now) - MEMORY - 1}")
                    due = clock.round(now) - MEMORY
                ready = clock.closes(due) + MARGIN + 7  # the chain opens the seals a few blocks after the beacon
                if now < ready:
                    await asyncio.sleep(min(60, 12 * (ready - now)))
                    continue
                await self.one_round(network, netuid, wallet, due, say)
                rounds = rounds and rounds - 1
            except (OSError, asyncio.TimeoutError, bt.BittensorError) as e:
                say(f"trouble on our side, trying again: {e!r}"[:300])
                await asyncio.sleep(15)


def round_(x: float) -> float:
    return round(x, 4)
