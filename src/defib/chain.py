"""Everything that touches the Bittensor chain.

Miners run no server. A recipe is sealed with a public time lock and stored on chain, so
nobody can read it, the validators included, until the round has closed. After that the
chain itself opens it, and every validator reads the same recipe from the same place.
"""
from dataclasses import dataclass

import bittensor as bt

from .score import Entry

BLOCK_SECONDS = 12
ROUND_BLOCKS = {"test": 120, "finney": 360}  # weights can be set once per 100 blocks
CHANNELS = 4   # sealed recipes a miner can have open at the same time
MARGIN = 3     # blocks between the close of a round and the opening of its seals
MARK = "defib1"
PAD = 256


def seal_text(hotkey: str, patient: str, recipe: str) -> str:
    """What goes into the envelope. The miner's own key is inside, so a stolen envelope opens
    with the wrong name in it. Padding hides how long the recipe is."""
    text = f"{MARK} {hotkey} {patient} {recipe}"
    return text.ljust(-(-len(text) // PAD) * PAD)


def open_text(hotkey: str, text: str) -> tuple[str, str] | None:
    """The patient and the recipe, or None if this envelope is not this miner's own."""
    fields = text.strip().split(" ", 3)
    if len(fields) != 4 or fields[0] != MARK or fields[1] != hotkey:
        return None
    return fields[2], fields[3]


@dataclass(frozen=True)
class Clock:
    """Rounds are cut from the block number, so everybody agrees on them."""
    length: int

    def round(self, block: int) -> int:
        return block // self.length

    def closes(self, round: int) -> int:
        """First block that no longer belongs to the round."""
        return (round + 1) * self.length


def _text(value) -> str:
    if isinstance(value, str):
        value = bytes.fromhex(value[2:]) if value.startswith("0x") else value.encode()
    return bytes(value).decode("utf8", "replace")


class Chain:
    def __init__(self, client, netuid: int, network: str):
        self.client, self.netuid = client, netuid
        self.clock = Clock(ROUND_BLOCKS.get(network, ROUND_BLOCKS["test"]))

    async def block(self) -> int:
        return int(await self.client.block())

    async def commit(self, wallet, channel: int, patient: str, recipe: str) -> int:
        """Seal a recipe until this round has closed. Returns the round it takes part in."""
        now = await self.block()
        round = self.clock.round(now)
        if self.clock.closes(round) - now < 2:
            round += 1  # too late for this one
        wait = (self.clock.closes(round) + MARGIN - now) * BLOCK_SECONDS
        reveal = bt.timelock.current_round() + wait // 3  # the beacon ticks every 3 seconds
        result = await self.client.execute(bt.SetChannelCommitment(
            netuid=self.netuid, channel=channel, reveal_round=reveal,
            data=seal_text(wallet.hotkey.ss58_address, patient, recipe)), wallet)
        if not result.success:
            raise RuntimeError(f"commit failed: {result.message}")
        return round

    async def _map(self, item: str, block: int | None = None) -> dict:
        """A whole channel table of this subnet: {(hotkey, channel): value}."""
        rows = await self.client.query_map(("Commitments", item), [self.netuid], block=block)
        return {(str(key[0]), int(key[1])): value for key, value in rows}

    async def entries(self, round: int) -> list[Entry]:
        """The recipes whose seal the chain opened after this round closed."""
        first, last = self.clock.closes(round), self.clock.closes(round + 1)
        opened = []
        for (hotkey, channel), reveals in (await self._map("ChannelRevealedCommitments")).items():
            for data, block in reveals:
                if first <= int(block) < last:
                    opened.append((hotkey, channel, _text(data), int(block)))
        sealed = {b: await self._map("ChannelCommitmentOf", b - 1) for b in {o[3] for o in opened}}
        found = []
        for hotkey, channel, text, block in opened:
            inside, before = open_text(hotkey, text), sealed[block].get((hotkey, channel))
            if inside and before and int(before["block"]) < first:
                found.append(Entry(hotkey, *inside, int(before["block"])))
        return found

    async def seed(self, round: int) -> str:
        """Public randomness from the drand beacon. Nobody knew it while the round was open."""
        block = self.clock.closes(round) + MARGIN
        tick = int(await self.client.query(("Drand", "LastStoredRound"), [], block=block))
        pulse = await self.client.query(("Drand", "Pulses"), [tick], block=block)
        return f"{tick}:{pulse['randomness']}"

    async def uids(self) -> dict[str, int]:
        graph = await self.client.subnets.metagraph(netuid=self.netuid)
        return {n.hotkey: int(n.uid) for n in graph.neurons}

    async def until_weights(self, hotkey: str) -> int:
        """Blocks to wait before this validator may set weights again."""
        uid = (await self.uids())[hotkey]
        last = (await self.client.query(("SubtensorModule", "LastUpdate"), [self.netuid]))[uid]
        limit = await self.client.query(("SubtensorModule", "WeightsSetRateLimit"), [self.netuid])
        return max(0, int(last) + int(limit) + 1 - await self.block())

    async def pay(self, wallet, shares: dict[str, float]):
        """Set weights. What nobody earned goes to UID 0, whose miner emission the chain burns."""
        uids = await self.uids()
        weights = {uids[h]: s for h, s in shares.items() if uids.get(h)}
        weights[0] = max(0.0, 1.0 - sum(weights.values()))
        result = await self.client.execute(bt.SetWeights(
            netuid=self.netuid, weights={u: w for u, w in weights.items() if w > 0}), wallet)
        return weights, result
