import asyncio
from types import SimpleNamespace

import pytest

from defib import miner
from defib.exam import Patient
from defib.miner import SENDS, next_job

A, B = (Patient(n, "1", "2020-01-01", "", "", (), 10) for n in "ab")
WARD = [(A, ["t1"]), (B, [])]


def find(*proven, sent=(), minutes=5):
    return {"minutes": minutes, "recipe": "r", "proven": list(proven), "sent": list(sent)}


def job(finds, alive=None, minutes=5):
    j = next_job(WARD, finds, alive or {"round": 9, "revived": {}}, minutes)
    return j and (j[0], j[1].name, *j[2:])


def test_every_patient_is_searched_once():
    assert job({}) == ("search", "a")
    assert job({A.id: find()}) == ("search", "b")
    assert job({A.id: find(), B.id: find()}) is None
    assert job({A.id: find(), B.id: find()}, minutes=6) == ("search", "a")  # more time is a new chance


def test_only_new_tests_are_sent():
    finds = {A.id: find("t1", "t2", "t3"), B.id: find()}
    assert job(finds) == ("send", "a", {"t2", "t3"})
    assert job(finds, {"round": 9, "revived": {A.id: {"baseline": ["t1"], "somebody": ["t2"]}}}) == ("send", "a", {"t3"})
    assert job(finds, {"round": 9, "revived": {A.id: {"somebody": ["t2", "t3"]}}}) is None


def test_only_open_cases_are_waiting():
    everyone = {A.id: WARD[0], B.id: WARD[1]}
    state = {"cases": [{"id": A.id, "open": False, "share": .4, "price": 8}, {"id": B.id, "open": True, "share": .4, "price": 1}]}
    assert miner.waiting(everyone, state) == [WARD[1]]


def test_a_lost_seal_is_sent_again_but_not_for_ever():
    def after(*sent):
        return job({A.id: find("t2", sent=sent), B.id: find()})
    assert after(10) is None                         # the validator has not judged round 10 yet
    assert after(9) == ("send", "a", {"t2"})         # it has, and the test is still dead there
    assert after(*range(SENDS)) is None
    assert next_job(WARD, {A.id: find("t2", sent=[3]), B.id: find()}, {}, 5) is None  # nothing published: do not guess


def test_trouble_with_the_internet_does_not_end_the_miner(tmp_path, monkeypatch):
    class Enough(Exception):
        pass
    tries, naps = [], []

    def search(patient, *_):
        tries.append(patient.name)
        if len(tries) == 1:
            raise OSError("offline")
        return find(minutes=5)

    async def sleep(seconds):
        naps.append(seconds)
        if len(naps) == 2:
            raise Enough
    monkeypatch.setattr(miner, "search", search)
    monkeypatch.setattr(miner, "waiting", lambda *_: WARD)
    monkeypatch.setattr(miner.asyncio, "sleep", sleep)
    wallet = SimpleNamespace(hotkey=SimpleNamespace(ss58_address="5Miner"))
    with pytest.raises(Enough):
        asyncio.run(miner.mine("test", 1, wallet, tmp_path, "", "", 5, lambda s: None))
    assert tries == ["a", "a", "b"]                                      # one more try, then the next, then a rest
    assert set(miner.public.read(str(tmp_path / "finds.json"))) == {A.id, B.id}  # and nothing is forgotten
