import pytest

from defib.score import CAP, EXAMS_PROVEN, INSTALMENTS, NEWCOMERS, STAY, TIME_OUT, Entry, Ledger

FULL = {f"t{i}" for i in range(10)}
RECIPES = {  # what each recipe proves
    "3.8 | 2020-01-01 | half": {f"t{i}" for i in range(5)},
    "3.8 | 2020-01-01 | other": {f"t{i}" for i in range(3, 8)},
    "3.8 | 2020-01-01 | full": FULL,
    "3.8 | 2020-01-01 | junk": set(),
}
HALF, OTHER, WHOLE, JUNK = RECIPES


def examine(patient, recipe):
    return RECIPES[str(recipe)]


def ledger(*already, patients=("p",)):
    book = Ledger()
    for p in patients:
        book.admit(p, 10, already, 0)
    return book


def earned(book, *entries, round=0):
    book.settle([Entry(*e) for e in entries], round, examine)
    return {k: pytest.approx(v * INSTALMENTS) for k, v in book.weights(round).items()}


def test_first_sealed_wins_and_a_copy_gets_nothing():
    assert earned(ledger(), ("copycat", "p", WHOLE, 11), ("miner", "p", WHOLE, 10)) == {"miner": 1.0}


def test_better_recipe_is_paid_for_what_it_adds():
    assert earned(ledger(), ("a", "p", HALF, 10), ("b", "p", WHOLE, 11)) == {"a": .5, "b": .5}


def test_extra_accounts_earn_nothing_extra():
    alone = earned(ledger(), ("a", "p", WHOLE, 10))
    swarm = earned(ledger(), *((f"s{i}", "p", WHOLE, 10 + i) for i in range(9)))
    assert sum(v.expected for v in alone.values()) == pytest.approx(sum(v.expected for v in swarm.values()))


def test_splitting_a_recipe_earns_nothing_extra():
    parts = earned(ledger(), ("a", "p", HALF, 10), ("b", "p", OTHER, 11), ("c", "p", WHOLE, 12))
    assert sum(v.expected for v in parts.values()) == pytest.approx(1.0)


def test_the_free_baseline_is_never_paid():
    assert earned(ledger(*(f"t{i}" for i in range(5))), ("a", "p", HALF, 10)) == {}
    assert earned(ledger(*(f"t{i}" for i in range(5))), ("a", "p", WHOLE, 10)) == {"a": .5}


def test_yesterdays_recipe_is_worthless_today():
    book = ledger()
    earned(book, ("a", "p", WHOLE, 10))
    book.settle([Entry("thief", "p", WHOLE, 400)], 1, examine)
    assert set(book.weights(1)) == {"a"}


def test_a_late_copy_is_on_the_record_once_and_costs_no_exam():
    book = ledger()
    earned(book, ("a", "p", WHOLE, 10))
    late = [Entry("copycat", "p", WHOLE, 130 + i) for i in range(5)]
    assert book.settle(late, 1, None) == []  # nobody calls the examiner
    assert [(v["hotkey"], v["verdict"], v["amount"]) for v in book.verdicts] == [("a", "paid", 1.0), ("copycat", "too late", 0)]


def test_price_rises_until_the_cap():
    book = ledger()
    assert book.price("p", 0) == 1 < book.price("p", 10) < book.price("p", 40)
    assert book.price("p", 1000) == CAP


def test_instalments_end():
    book = ledger()
    earned(book, ("a", "p", WHOLE, 10))
    assert book.weights(INSTALMENTS - 1) and not book.weights(INSTALMENTS)


def test_emission_never_exceeds_the_whole():
    book = ledger(patients=[f"p{i}" for i in range(40)])
    book.settle([Entry(f"m{i}", f"p{i}", WHOLE, i) for i in range(40)], 100, examine)
    assert sum(book.weights(100).values()) == pytest.approx(1.0)


def test_junk_gets_one_exam_a_round():
    book, seen = ledger(patients=["p", "q", "r"]), []
    look = lambda p, r: seen.append(p) or RECIPES[str(r)]
    book.settle([Entry("spammer", p, JUNK, i) for i, p in enumerate("pqr")], 0, look)
    assert seen == ["p"]
    assert book.allowance("spammer", 1) == 1


def test_a_proven_miner_may_send_more():
    book = ledger(patients=["p", "q"])
    earned(book, ("a", "p", WHOLE, 10))
    assert book.allowance("a", 1) == EXAMS_PROVEN


def test_a_crowd_of_new_accounts_cannot_push_a_proven_miner_out():
    book = ledger(patients=["p", "q"])
    earned(book, ("a", "p", HALF, 10))
    crowd = [Entry(f"new{i}", "q", JUNK, i) for i in range(100)]
    taken = book.queue([*crowd, Entry("a", "q", WHOLE, 999)], 1)
    assert len(taken) == NEWCOMERS + 1 and taken[-1].hotkey == "a"
    assert taken[:-1] == crowd[:NEWCOMERS]


def test_an_endless_recipe_costs_twenty_rounds():
    book, line = ledger(patients=["p", "q"]), Entry("a", "q", WHOLE, 1)
    assert book.settle([Entry("a", "p", JUNK, 1)], 5, lambda p, r: None) == []
    assert book.verdicts[-1]["verdict"] == "too slow"
    assert not book.queue([line], 6) and not book.queue([line], 5 + TIME_OUT)
    assert book.queue([line], 6 + TIME_OUT) == [line]


def test_same_recipe_is_examined_once():
    book, seen = ledger(), []
    look = lambda p, r: seen.append(p) or set()
    book.settle([Entry(f"m{i}", "p", JUNK.replace(" | ", "|"), i) for i in range(5)], 0, look)
    assert len(seen) == 1


def test_bad_recipe_is_refused_not_fatal():
    book = ledger()
    book.settle([Entry("a", "p", "rm -rf /", 1), Entry("b", "p", WHOLE, 2)], 0, examine)
    assert set(book.weights(0)) == {"b"}
    assert book.verdicts[0]["verdict"].startswith("refused")


def test_dump_and_load():
    book = ledger()
    earned(book, ("a", "p", HALF, 10))
    assert Ledger.load(book.dump()).weights(3) == book.weights(3)


def test_a_patient_nobody_can_help_gives_up_the_bed():
    book = ledger()
    assert book.open("p", STAY) and not book.open("p", STAY + 1)
    book.settle([Entry("a", "p", HALF, 1)], 10, examine)
    assert book.open("p", 10 + STAY) and not book.open("p", 11 + STAY)  # good news buys time
    assert book.settle([Entry("b", "p", WHOLE, 2)], 11 + STAY, examine) == []
    assert book.verdicts[-1]["verdict"] == "too late"
