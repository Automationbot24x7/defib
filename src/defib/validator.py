"""The validator: after each round, open the seals, hold the exams, keep the ledger, pay, admit new patients.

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

MEMORY = 2   # rounds. Public nodes forget older state, and the exam needs it
LATEST = 24  # revivals that stay on the public page after the patient has left


class Validator:
    def __init__(self, home: Path, rows: list[dict], names: list[str], workers: int = 3):
        """`rows` is the ward on the first day, `names` the list from which new patients are drawn."""
        self.home, self.names, self.workers, self.draw = home, names, workers, {}
        home.mkdir(parents=True, exist_ok=True)
        beds = home / "ward.json"
        self.rows = json.loads(beds.read_text("utf8")) if beds.exists() else rows
        self.ward = ward.load(self.rows)
        book = home / "ledger.json"
        saved = json.loads(book.read_text("utf8")) if book.exists() else None
        self.ledger = Ledger.load(saved["ledger"]) if saved else Ledger()
        self.next_round = saved["next_round"] if saved else None

    def save(self):
        write(self.home / "ledger.json", {"next_round": self.next_round, "ledger": self.ledger.dump()})

    def admit_all(self, round: int):
        for id, (patient, alive) in self.ward.items():
            self.ledger.admit(id, patient.tests, alive, round)

    def arrivals(self, round: int, seed: str, say):
        """While there is a free bed, the randomness that closed the round also draws new patients."""
        drawn, new = [], []
        if sum(self.ledger.open(id, round) for id in self.ledger.cases) < ward.BEDS:
            drawn = ward.lot(self.names, seed)
            say(f"drew {', '.join(drawn)}")
            new = [r for r in ward.build(drawn, self.home, self.workers, seed, say) if ward.id(r) not in self.ward]
        self.draw = {"round": round, "seed": seed, "drawn": drawn, "admitted": [ward.id(r) for r in new]}
        self.rows = self.rows + new
        write(self.home / "ward.json", self.rows)
        self.ward = ward.load(self.rows)
        self.admit_all(round + 1)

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
        tasks = sorted((self.home / "tasks").glob("*.json"), key=lambda f: f.stat().st_mtime)
        everyone, cases = self.ledger.cases, []
        paid = {v["patient"]: v["round"] for v in self.ledger.verdicts if v["verdict"] == "paid"}
        open_, latest = {id for id in everyone if self.ledger.open(id, round)}, sorted(paid, key=paid.get)[-LATEST:]
        complaints = {ward.id(r): r.get("complaint", "") for r in self.rows}
        for id, case in everyone.items():
            if id not in open_ and id not in latest:
                continue
            patient = self.ward[id][0]
            history = [v for v in self.ledger.verdicts if v["patient"] == id]
            cases.append({"id": id, "name": patient.name, "version": patient.version, "released": patient.released,
                          "complaint": complaints[id], "tests": case.tests, "baseline": first_aid(case),
                          "open": id in open_, "admitted": case.admitted,
                          "alive": len(case.alive), "share": round_(case.share), "price": round_(self.ledger.price(id, round)),
                          "history": history[-6:]})
        write(self.home / "state.json", {
            "network": network, "netuid": netuid, "round": round, "block": block, "time": int(time.time()),
            "instalments": INSTALMENTS, "weights": weights, "draw": self.draw,
            "totals": {"patients": len(everyone), "revived": len(paid), "tests": sum(c.tests for c in everyone.values()),
                       "first_aid": sum(map(first_aid, everyone.values())), "alive": sum(len(c.alive) for c in everyone.values()),
                       "exercises": len(tasks)},
            "cases": cases, "verdicts": self.ledger.verdicts[-50:],
            "tasks": [{"patient": t["patient"], "removed": t["removed"], "notice": len(t["must_pass_again"]),
                       "keep": len(t["must_keep_passing"])} for t in (json.loads(f.read_text("utf8")) for f in tasks[-12:])]})
        write(self.home / "alive.json", {"round": round, "revived": {c["id"]: self.ledger.revived(c["id"]) for c in cases}})

    async def one_round(self, network: str, netuid: int, wallet, round: int, say):
        async with bt.Subtensor(network) as client:
            chain = Chain(client, netuid, network)
            entries, seed = await chain.entries(round), await chain.seed(round)
        self.admit_all(round)
        say(f"round {round}: {len(entries)} recipes opened")
        for c in await asyncio.to_thread(self.judge, entries, round, seed):
            say(f"  revived {c.patient}: {c.tests} tests by {c.hotkey[:8]}, worth {c.amount:.3f}  ({c.recipe})")
        shares = self.ledger.weights(round)
        self.next_round = round + 1
        self.save()
        async with bt.Subtensor(network) as client:
            chain = Chain(client, netuid, network)
            block = await chain.block()
            self.report(round, shares, block, netuid, network)
            wait = await chain.until_weights(wallet.hotkey.ss58_address)
        if wait:
            say(f"  the chain takes new weights in {wait} blocks")
            await asyncio.sleep(12 * wait)
        async with bt.Subtensor(network) as client:
            weights, result = await Chain(client, netuid, network).pay(wallet, shares)
            say(f"  weights {weights}: {'set' if result.success else result.message}")
        await asyncio.to_thread(self.arrivals, round, seed, lambda s: say(f"  {s}"))
        self.save()
        self.report(round, shares, block, netuid, network)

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


def first_aid(case) -> int:
    return sum(who == "baseline" for who in case.alive.values())


def round_(x: float) -> float:
    return round(x, 4)
