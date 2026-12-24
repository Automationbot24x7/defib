# Defib

**A Bittensor subnet that brings dead software back to life.**

[![check](https://github.com/Automationbot24x7/defib/actions/workflows/check.yml/badge.svg)](https://github.com/Automationbot24x7/defib/actions/workflows/check.yml)

Most old software no longer runs. Nobody broke it. The parts it was built on moved, and the
list of parts that once worked was never written down.

Defib pays miners to find that list. The proof is not an opinion: it is the software's own
test suite, written by its authors years before this subnet existed. Tests that were dead
pass again, or they do not.

Every revival is then turned into a product: a repair exercise with a working environment and
a trusted answer key, the raw material that teams who train and grade coding agents pay for.

- Live on the Bittensor test network: **NetUID 766**
- Live ward: https://automationbot24x7.github.io/defib/
- Film, two minutes: https://automationbot24x7.github.io/defib/film.mp4
- Track: Build a Subnet, 2026 Bittensor Global Hackathon

## The problem, measured

We drew 51 random packages from the 4,000 most downloaded on PyPI and picked one old release
of each. Then we ran each release's own tests.

| How it is installed | Releases with not one passing test | Tests that pass, on average |
|---|---|---|
| Today's Python and today's parts | 30 of 51 | 30% |
| Parts from the week it was released | 28 of 51 | 32% |
| The same, plus the test tools the project lists | 26 of 51 | 41% |
| The small example miner in this repo | 13 of 51 | 61% |

The second and third rows are free and automatic, so Defib calls them first aid and never pays
for them. Miners are paid for what lies beyond. The last row shows that there is a lot beyond,
and that an example miner of about 200 lines does not reach the end of it.

## A recipe is one line

```
3.8 | 2021-05-13 | mock
```

Python 3.8, every part as it was on that day, plus one missing part named `mock`. This line took
google-cloud-os-login 0.3.0 from 0 to 12 of its 12 tests. A recipe holds no code, no links, no
file paths and no installer options, and it may ask for at most 300 MB of parts. The validator
refuses anything else.

Before anything is downloaded, the line becomes a standard lock file: every part with its exact
version, size and fingerprint. That file is what the software's authors never wrote down.

## One round

1. **Seal.** The miner puts a recipe on chain in an envelope with a public time lock
   (a commitment sealed to a future drand beacon). Nobody can read it, validators included.
   Miners run no server.
2. **Open.** The round closes and the chain itself opens every envelope. Everybody reads the
   same recipes from the same place.
3. **Exam.** Each validator installs the parts and runs the patient's own tests in a room with
   no network and no view of the machine:
   - *Pulse:* the tests run on the untouched release.
   - *Flatline:* every function of the patient is switched off and the tests run again.
   - *Recovery:* the switches go back on and the tests must pass once more.

   A test counts only if it passes, fails without the patient, and passes again. A test that is
   happy without the patient proves nothing. A run that does not finish proves nothing either:
   how far it got would depend on the machine, and two validators have to agree.
4. **Pay.** Each newly proven test is credited once, to the recipe that was sealed first.
5. **Seeded cut.** Public randomness picks one function and removes it. The tests that notice
   become the answer key of a new repair exercise.
6. **Draw.** The same randomness draws two packages from a list of the 4,000 most downloaded, and
   one old release of each. A release that first aid cannot wake gets a bed in the ward and a price.
   Nobody picks the patients, and nobody can plant one: only releases from 2015 to 2022 are drawn.

## Who gets paid

For a patient with `T` tests, a recipe that proves `n` tests nobody proved before earns

```
amount = price x n / T          (1.0 is one whole round of miner emission)
price  = 1.05 ^ rounds waiting  (up to 8)
```

- **Each test pays once, to the first sealed recipe that proves it.** So any group of accounts
  earns exactly what its recipes add together. Copies, extra accounts and split-up recipes add
  nothing.
- **The price rises until somebody revives the patient.** Easy cases go cheaply, hard ones wait
  until they are worth the effort. Nobody has to guess the difficulty.
- **A revival is paid in 20 instalments,** so there is a reason to stay.
- **What nobody earned is burned.** It goes to UID 0, whose miner emission the chain destroys.
- **A bed is not for ever.** A patient leaves when 95% of its tests are alive, or when nobody has
  brought back another one for 200 rounds. There are 64 beds, and new patients are drawn as long as
  one is free. So the work never runs out, and it never piles up on the validators either.
- **Junk cannot flood the validators.** A new miner gets one exam a round, a miner with a recent
  revival gets four, and all new miners together never get more than 16. Whoever sends a recipe
  whose tests never finish gets no exam for 20 rounds.

All of it is in [score.py](src/defib/score.py), about 160 lines with no chain and no sandbox in it.

## Attacks

`python attacks/attacks.py` tries each of these against the real exam or the real ledger, in
about 20 seconds. It exits with an error if any of them earns anything, or if the honest recipe
stops earning.

| Attack | Why it earns nothing |
|---|---|
| Copy a recipe after it is public | Its tests are already credited |
| Copy a sealed envelope into your own slot | The first miner's key is inside |
| Send one good recipe from nine accounts | Nine accounts earn exactly what one earns |
| Send what first aid already does | Those tests were alive before |
| Flood the round with junk | One account sends 50, 1 is examined; 200 accounts together get 16 |
| Hide a link, path, option or command in a recipe | The format has no room for it |
| Publish a rigged package and name it | Every part must be older than the subnet |
| Bring a test plugin that marks everything as passed | It also passes with the patient switched off |
| Bring a test plugin that skips what would fail | A skipped test is not a pass |
| Add a part that overwrites the patient | The patient's files must match its authors' fingerprints |
| Read the validator's files, reach the internet | The room has neither |
| Never finish | The room closes on time, and the sender sits out 20 rounds |

For the last five we assume the attacker already got past the birth-date rule and their files are
installed. A validator that copies weights is handled by the chain: commit-reveal is on.

## Try it

You need Linux (or WSL) with Python 3.11 or newer and [bubblewrap](https://github.com/containers/bubblewrap).
No GPU.

```bash
sudo apt install bubblewrap
git clone https://github.com/Automationbot24x7/defib && cd defib
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

defib ward                                                            # the patients
defib exam google-cloud-os-login-0.3.0 "3.8 | 2021-05-13 | mock"      # hold an exam
defib solve pastedeploy-3.0.1                                         # look for a recipe
pytest && python attacks/attacks.py                                   # try to cheat
defib audit                                                           # repeat every exam we paid for
defib triage --seed "<seed>"                                          # repeat the draw of a round
```

The seed of the latest draw is in [state.json](https://raw.githubusercontent.com/Automationbot24x7/defib/live/state.json).
`defib audit` reads what our validator published, holds the same exams on your machine and compares
the results. You do not have to trust us, and neither does another validator. Our own last audit, on
December 24 from an empty cache on a busy machine: 21 of 23 revivals came out identical, the other
two were off by one test, out of 23 and out of 558.

### Mine

```bash
btcli wallet create --wallet me --wallet-hotkey miner
btcli subnet register --netuid 766 --network test --wallet me --wallet-hotkey miner
defib mine --wallet me --hotkey miner
```

Joining costs about 0.0005 test TAO. Test TAO is free from the
[faucet](https://taoswap.org/testnet-faucet). The miner opens no port and needs no public address.

This starts the example miner. It searches each patient once, remembers what it found, and seals
only what nobody has revived yet: the validator publishes that list in
[alive.json](https://raw.githubusercontent.com/Automationbot24x7/defib/live/alive.json). It is the
floor, not the goal. Better search, better reading of error messages and better knowledge of old
software all pay directly.

### Validate

```bash
defib validate --wallet me --hotkey validator
```

It starts with the ward our validator publishes and keeps its own from then on. One small machine is
enough. Most exams take less than a minute, the slowest so far ten minutes,
and the downloads kept for later stay around 1 GB. A slow line or a full disk on the validator's
side does not count against a miner: that exam is held again. New patients are cheap too: in a test on
December 24 one PC examined 120 drawn packages in nine minutes and found 23 dead ones. Our round draws
only two because it runs on a shared PC; a busier subnet would draw more. Every exam can be repeated by
anybody, because the release, the date, the Python build, the recipe and the inside of the sealed
room are all fixed.

## Who buys this

Teams that train or grade coding agents need real programs that run, with a fault in them and a
check that cannot be fooled. Building the running environment is the slow part. Researchers who
do it automatically report that most attempts fail.

Defib produces that environment as its proof of work, and the seeded cut adds the fault and the
answer key. Nobody could have seen the fault before: public randomness picks it after the round.

- **First buyers:** coding-agent subnets on Bittensor (for example 62 Ridges and 74 Gittensor),
  which need fresh problems that are not in any training set.
- **Then:** labs and vendors that buy training environments, and companies with software they
  can no longer build.

## What is where

| Path | What it does |
|---|---|
| [recipe.py](src/defib/recipe.py) | The one-line format and everything it refuses |
| [exam.py](src/defib/exam.py) | Pulse, flatline, recovery, seeded cut |
| [probe/](src/defib/probe) | Runs inside the sealed room: the off switches and the result writer |
| [sandbox.py](src/defib/sandbox.py) | Installs the parts, builds the room |
| [score.py](src/defib/score.py) | The ledger: prices, credits, instalments, weights |
| [chain.py](src/defib/chain.py) | Rounds, sealed envelopes, public randomness, weights |
| [validator.py](src/defib/validator.py) | One round after another |
| [public.py](src/defib/public.py) | The files a validator publishes for everybody |
| [miner.py](src/defib/miner.py), [solve.py](src/defib/solve.py), [clues.py](src/defib/clues.py) | The example miner |
| [ward.py](src/defib/ward.py) | How patients are drawn and admitted |
| [attacks.py](attacks/attacks.py) | Twelve attempts to cheat |

## Known limits

- Only ready-made parts (wheels) are installed. Releases that need a compiler are not admitted yet.
- Only Python packages with a licence that allows reuse are drawn.
- We run the only validator today. Two machines can disagree on a test that depends on speed;
  the recovery run removes most of those.
- A validator that was away for more than two rounds misses what happened in them, recipes and draws.
- The sealed room shares the host's kernel. A validator should run on a machine of its own.

## Hackathon disclosure

Everything in this repository was built during the 2026 Bittensor Global Hackathon. There is no
earlier project behind it. It uses the public `bittensor` SDK, `uv`, `pytest` and `bubblewrap`,
and was written with the help of AI coding tools.

MIT licence.
