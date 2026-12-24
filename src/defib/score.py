"""Who gets paid, and how much. No chain and no sandbox in here, so it is easy to check.

Every test pays once, to the recipe that was sealed first among those that prove it alive.
That one rule makes copies, extra accounts and split-up recipes worthless: any set of
accounts earns exactly what its recipes add together, never more.

The price of a patient rises every round until somebody revives it, so the market finds
out what each case is worth. A revival is paid in instalments. Whatever is not earned in
a round goes to UID 0, where the chain burns it.
"""
import hashlib
from collections import defaultdict
from dataclasses import asdict, dataclass, field

from .recipe import BadRecipe, Recipe

INSTALMENTS = 20    # a revival is paid over this many rounds
RISE = 1.05         # an open patient's price grows 5% a round
CAP = 8.0           # and stops here
DISCHARGED = 0.95   # with this share of its tests alive a patient leaves the ward
STAY = 200          # and after this many rounds in which nobody brought back another of its tests
EXAMS_PER_ROUND = 64
EXAMS_PROVEN = 4    # exams a round for a miner with a recent revival
EXAMS_NEW = 1       # and for everybody else
NEWCOMERS = 16      # and that is all the others get together, so no crowd of accounts can keep a validator busy
TIME_OUT = 20       # rounds without an exam after a recipe that never finished


@dataclass(frozen=True)
class Entry:
    """One recipe, opened after the round closed."""
    hotkey: str
    patient: str
    recipe: str
    committed: int  # the block in which it was sealed

    @property
    def order(self):
        return self.committed, hashlib.sha256(f"{self.hotkey}/{self.patient}/{self.recipe}".encode()).digest()


@dataclass(frozen=True)
class Credit:
    hotkey: str
    patient: str
    recipe: str
    tests: int
    amount: float  # 1.0 is one whole round of miner emission
    round: int


@dataclass
class Case:
    """The ledger's page for one patient."""
    tests: int
    admitted: int
    alive: dict[str, str] = field(default_factory=dict)  # test function -> who revived it

    @property
    def share(self) -> float:
        return min(1.0, len(self.alive) / self.tests)


class Ledger:
    def __init__(self):
        self.cases: dict[str, Case] = {}
        self.credits: list[Credit] = []
        self.verdicts: list[dict] = []  # one line per exam: the public record

    def admit(self, patient: str, tests: int, already_alive, round: int):
        """`already_alive` is what the free baseline revives. Nobody is paid for that."""
        if patient not in self.cases:
            self.cases[patient] = Case(tests, round, {t: "baseline" for t in already_alive})

    def open(self, patient: str, round: int) -> bool:
        """Is there a bed with this patient in it, and money for its tests?"""
        case = self.cases[patient]
        news = max([case.admitted, *(c.round for c in self.credits if c.patient == patient)])
        return case.share < DISCHARGED and round - news <= STAY

    def price(self, patient: str, round: int) -> float:
        return min(CAP, RISE ** max(0, round - self.cases[patient].admitted))

    def allowance(self, hotkey: str, round: int) -> int:
        recent = any(c.hotkey == hotkey and round - c.round <= INSTALMENTS for c in self.credits)
        return EXAMS_PROVEN if recent else EXAMS_NEW

    def queue(self, entries, round: int) -> list[Entry]:
        """The entries that get an exam this round, first sealed first."""
        out = {v["hotkey"] for v in self.verdicts if v["verdict"] == "too slow" and round - v["round"] <= TIME_OUT}
        used, proven, new = defaultdict(int), [], []
        for e in sorted(set(entries), key=lambda e: e.order):
            allowed = self.allowance(e.hotkey, round)
            if e.patient not in self.cases or not self.open(e.patient, round) or e.hotkey in out or used[e.hotkey] >= allowed:
                continue
            used[e.hotkey] += 1
            (new if allowed == EXAMS_NEW else proven).append(e)
        return sorted(proven[:EXAMS_PER_ROUND - NEWCOMERS] + new[:NEWCOMERS], key=lambda e: e.order)

    def settle(self, entries, round: int, examine) -> list[Credit]:
        """`examine(patient, recipe)` returns the set of test functions proven alive, or None if it never finished."""
        done, new = {}, []
        queue, late = self.queue(entries, round), {}
        for e in sorted(set(entries) - set(queue), key=lambda e: e.order):
            if e.patient in self.cases and not self.open(e.patient, round):
                late.setdefault(e.hotkey, e)  # one line per miner, so nobody can flood the public record
        for e in queue:
            case, proven, why = self.cases[e.patient], set(), ""
            try:
                recipe = Recipe.parse(e.recipe)
            except BadRecipe as bad:
                why = f"refused: {bad}"
            else:
                key = e.patient, recipe.key
                if key not in done:
                    done[key] = examine(e.patient, recipe)
                proven, why = set(done[key] or ()), "too slow" if done[key] is None else ""
            fresh = proven - case.alive.keys()
            room = max(0.0, 1 - case.share)
            share = min(room, len(fresh) / case.tests)
            case.alive.update(dict.fromkeys(sorted(fresh), e.hotkey))
            credit = Credit(e.hotkey, e.patient, e.recipe, len(fresh), round_amount(self.price(e.patient, round) * share), round)
            if credit.amount:
                self.credits.append(credit)
                new.append(credit)
            self.verdicts.append({**asdict(credit), "committed": e.committed, "proven": len(proven),
                                  "verdict": why or ("paid" if credit.amount else "nothing new" if proven else "still dead")})
        for e in late.values():
            self.verdicts.append({**asdict(Credit(e.hotkey, e.patient, e.recipe, 0, 0.0, round)),
                                  "committed": e.committed, "proven": 0, "verdict": "too late"})
        return new

    def weights(self, round: int) -> dict[str, float]:
        """Share of this round's miner emission per hotkey. Together never more than 1; the rest is burned."""
        owed = defaultdict(float)
        for c in self.credits:
            if 0 <= round - c.round < INSTALMENTS:
                owed[c.hotkey] += c.amount / INSTALMENTS
        total = max(1.0, sum(owed.values()))
        return {hotkey: amount / total for hotkey, amount in owed.items()}

    def revived(self, patient: str) -> dict[str, list[str]]:
        """{who revived them: tests}. Miners read here what is left to do."""
        out = defaultdict(list)
        for test, who in sorted(self.cases[patient].alive.items()):
            out[who].append(test)
        return out

    def dump(self) -> dict:
        return {"cases": {k: asdict(c) for k, c in self.cases.items()}, "credits": [asdict(c) for c in self.credits],
                "verdicts": self.verdicts}

    @classmethod
    def load(cls, data: dict) -> "Ledger":
        ledger = cls()
        ledger.cases = {k: Case(**c) for k, c in data["cases"].items()}
        ledger.credits = [Credit(**c) for c in data["credits"]]
        ledger.verdicts = data["verdicts"]
        return ledger


def round_amount(x: float) -> float:
    return round(x, 9)
