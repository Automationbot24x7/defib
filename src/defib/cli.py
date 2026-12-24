"""defib: hold an exam, look for a recipe, mine, validate, or check a validator's work."""
import argparse
import asyncio
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import public, ward
from .exam import exam, seeded_cut
from .recipe import BadRecipe, Recipe
from .solve import first_aid, solve

HERE = Path(__file__).resolve().parents[2]
LIVE = "https://raw.githubusercontent.com/Automationbot24x7/defib/live/"  # what our validator publishes


def _rows(args) -> list[dict]:
    """The ward as it is published. If that cannot be read, the patients of the first day."""
    return public.read(args.ward) or public.read(str(HERE / "data/ward.json"))


def _names(args) -> list[str]:
    return args.names.read_text("utf8").split()


def _patient(args):
    everyone = ward.load(_rows(args))
    if args.patient not in everyone:
        sys.exit(f"{args.patient} is not in the ward. See: defib ward")
    return everyone[args.patient]


def cmd_ward(args):
    for id, (p, alive) in ward.load(_rows(args)).items():
        print(f"{id:40} released {p.released}  {p.tests:5} tests  {len(alive):4} alive after first aid")


def cmd_triage(args):
    names = ward.lot(_names(args), args.seed) if args.seed else _names(args)[args.skip:args.skip + args.count]
    entries = ward.build(names, args.home, args.workers, args.seed, lambda s: print(s, flush=True))
    args.out.write_text(json.dumps(entries, indent=1) + "\n", "utf8")
    print(f"{len(entries)} of {len(names)} admitted, written to {args.out}")


def cmd_exam(args):
    patient, already = _patient(args)
    try:
        recipe = Recipe.parse(args.recipe)
    except BadRecipe as e:
        sys.exit(f"refused: {e}")
    room = args.home / "rooms" / "exam"
    result = exam(patient, recipe, args.home / "cache", room)
    if result.error:
        sys.exit(f"nothing proven:\n{result.error.strip()}")
    print(f"pulse     {len(result.passed):5} of {patient.tests} tests pass on the untouched release")
    print(f"flatline  {len(result.proven):5} of them fail once the patient is switched off: these are proven")
    print(f"new       {len(result.proven - set(already)):5} were dead before")
    task = seeded_cut(patient, result, args.seed, args.home / "cache", room) if result.proven else None
    if task:
        print(f"cut       {task['removed']}\n          {len(task['must_pass_again'])} tests notice, {len(task['must_keep_passing'])} do not")
        if args.save:
            args.save.write_text(json.dumps(task, indent=1), "utf8")
    shutil.rmtree(room, ignore_errors=True)


def cmd_firstaid(args):
    from .exam import fetch
    patient, _ = _patient(args)
    for r in first_aid(patient, fetch(patient, args.home / "cache")):
        print(r)


def cmd_solve(args):
    patient, _ = _patient(args)
    best = solve(patient, args.home / "cache", args.home / "rooms" / "solve", 60 * args.minutes, print)
    print(f"best: {best.recipe}" if best and best.passed else "no pulse")


def _wallet(args):
    import bittensor as bt
    return bt.Wallet(name=args.wallet, hotkey=args.hotkey)


def cmd_commit(args):
    import bittensor as bt

    from .chain import Chain
    patient, _ = _patient(args)
    recipe = str(Recipe.parse(args.recipe))

    async def send():
        async with bt.Subtensor(args.network) as client:
            return await Chain(client, args.netuid, args.network).commit(_wallet(args), args.channel, patient.id, recipe)
    print(f"sealed for round {asyncio.run(send())}")


def cmd_mine(args):
    from .miner import mine
    say = lambda s: print(s, flush=True)
    asyncio.run(mine(args.network, args.netuid, _wallet(args), args.home, args.ward, args.state, args.minutes, say))


def cmd_validate(args):
    from .validator import Validator
    say = lambda s: print(s, flush=True)
    asyncio.run(Validator(args.home, _rows(args), _names(args), args.workers).run(args.network, args.netuid, _wallet(args), say, args.rounds))


def cmd_audit(args):
    everyone = ward.load(_rows(args))
    exams = [v for id, case in public.cases(public.read(args.state)).items() if args.patient in id
             for v in case["history"] if v["verdict"] in ("paid", "nothing new", "still dead", "too slow")]  # the others were not held
    paid = {(v["patient"], v["recipe"]) for v in exams if v["verdict"] == "paid"}
    latest = {k: v for v in exams if (k := (v["patient"], v["recipe"])) in paid}  # a recipe may have been examined again

    def again(v):
        room = args.home / "rooms" / f"audit-{v['patient']}-{v['round']}"
        result = exam(everyone[v["patient"]][0], Recipe.parse(v["recipe"]), args.home / "cache", room)
        shutil.rmtree(room, ignore_errors=True)
        off = abs(len(result.proven) - v["proven"])  # one test may flip when it depends on speed
        word = "agrees" if not off else "close" if off <= max(1, v["proven"] / 20) else "DIFFERS"
        print(f"{word:8} round {v['round']}  {v['patient']}: they proved {v['proven']} tests, we prove {len(result.proven)}"
              + (f"  ({result.why})" if result.error else ""), flush=True)
        return word
    with ThreadPoolExecutor(args.workers) as pool:
        words = list(pool.map(again, latest.values()))
    print(", ".join(f"{words.count(w)} {w}" for w in ("agrees", "close", "DIFFERS")))
    sys.exit(not words or "DIFFERS" in words)


def main():
    p = argparse.ArgumentParser(prog="defib", description=__doc__)
    p.add_argument("--home", type=Path, default=Path.home() / ".defib", help="where rooms, downloads and the ledger live")
    p.add_argument("--ward", default=LIVE + "ward.json", help="a validator's ward.json, file or https address")
    sub = p.add_subparsers(required=True)

    def command(name, run, help, *args):
        c = sub.add_parser(name, help=help)
        c.set_defaults(run=run)
        for flags, options in args:
            c.add_argument(*flags, **options)

    patient, recipe = (["patient"], {}), (["recipe"], {})
    minutes = (["--minutes"], {"type": float, "default": 5})
    state = (["--state"], {"default": LIVE + "state.json", "help": "a validator's state.json, file or https address"})
    workers = (["--workers"], {"type": int, "default": 3})
    chain = [(["--network"], {"default": "test"}), (["--netuid"], {"type": int, "default": 766}),
             (["--wallet"], {"default": "default"}), (["--hotkey"], {"default": "default"})]
    command("ward", cmd_ward, "list the patients")
    names = (["--names"], {"type": Path, "default": HERE / "data/names.txt", "help": "the list that patients are drawn from"})
    command("triage", cmd_triage, "repeat the draw of a round, or examine a part of the list", names,
            (["--seed"], {"default": "", "help": "the seed of a round, from state.json"}),
            (["--skip"], {"type": int, "default": 0}), (["--count"], {"type": int, "default": 20}),
            workers, (["--out"], {"type": Path, "default": Path("ward-new.json")}))
    command("exam", cmd_exam, "hold the full exam for one recipe", patient, recipe,
            (["--seed"], {"default": "demo"}), (["--save"], {"type": Path}))
    command("first-aid", cmd_firstaid, "show the free baseline recipes", patient)
    command("solve", cmd_solve, "look for a recipe", patient, minutes)
    command("commit", cmd_commit, "seal a recipe and send it", patient, recipe, (["--channel"], {"type": int, "default": 0}), *chain)
    command("mine", cmd_mine, "run the reference miner", minutes, state, *chain)
    command("audit", cmd_audit, "repeat the paid exams of a validator and compare", (["patient"], {"nargs": "?", "default": ""}),
            state, workers)
    command("validate", cmd_validate, "run a validator", names, workers, (["--rounds"], {"type": int}), *chain)
    args = p.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
