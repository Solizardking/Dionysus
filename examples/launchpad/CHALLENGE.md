# Beat this curve: a buy under 100

[@0sumTX](https://github.com/0sumTX) won rounds 1 and 2, the second with sBPF written by hand and a proof of its own. So we
taught the compiler to plan the way a person does by hand. From the same source file, Crust now leads round 3 in every
column, proved again: a buy takes **117** compute units, a sell **138** and a claim **78**.

Those numbers are now frozen. There are two things to do, for @0sumTX and for anyone else:

1. **[Reproduce round 3](#1-reproduce-round-3)** and tell us what you get.
2. **[Get a buy under 100](#2-get-a-buy-under-100).** Nobody has entered one yet.

The scoreboard is at [crust.trade/competition](https://crust.trade/competition).

![Five programs climb one bonding curve; Crust is just ahead of @0sumTX on the same compute](../../marketing/crust-curve-race.png)

## 1. Reproduce round 3

The exact files are listed in [`RELEASE-curve-benchmark-v3.md`](RELEASE-curve-benchmark-v3.md).
On Linux or a Mac with Python 3.10 or later, this takes a few minutes. It needs no key and no SOL:

```sh
git clone https://github.com/Solizardking/Crust && cd Crust && git checkout 26d152bd2d567aff0de93e4d538669686bcfae7f
python3 -m venv .venv && . .venv/bin/activate
pip install z3-solver==5.5.0 solders==0.29.0
./crust program examples/launchpad/launchpad.crust --optimize --no-proof --out-dir out
python3 examples/launchpad/entries/0sumTX-round2/build.py --out entry.so
python3 -m native.launchpad_replay --cases 20000 --rust entry.so --out mine.json > /dev/null
shasum -a 256 -c examples/launchpad/results/round-3.sha256
```

Four lines of `OK` mean that you got the same programs and the same numbers:

| What | Bytes | SHA-256 |
| --- | --- | --- |
| [`launchpad.crust`](launchpad.crust), the source | 15,623 | `373ea9e40ce4b67a521769716c3b74494953ae331712ce0abd355c54e13c3b15` |
| Crust, round 3 | 37,608 | `68620429657a35b72690c367733e3d878a7fce9237e57a2b3607c2e1ab3ea46a` |
| @0sumTX, round 2 | 7,240 | `014f162b9ba38573db71e74510cf3373788702dc5f9ba1ec2d838bcb075b0b2a` |
| The mainnet curve that both must agree with | 43,384 | `822da131e194151a7df013b882d0b2f8e8730081bb111f33285986e1ce8ceaec` |

Put `--jobs 2` in place of `--no-proof` to prove all 103 rules as well. We measured 25 minutes on one busy core; more cores are faster.

Then tell us what you got. The release links to the thread. We most want to hear about anything that differs.

### Check refusal codes on a compiler change

Keep the verified `out/launchpad.so` from step 1. From the checkout with your compiler change, run

```sh
python3 -m native.launchpad_replay --cases 20000 --round-3 /path/to/round-3/out/launchpad.so
```

The replay checks the reference ELF and source against [the frozen report](results/round-3.json).
It compares Crust with Round 3 on each refused trade and all 71 executions of the 52 named cases.
The 19 buy cases run a second time with a writable buyer where present. A different error stops
the run and identifies the case. The other programs keep their own error codes.

`round_3_check` groups refused trades by the returned code and shows the corresponding source
`require`. CU measure the whole program call, including work before the refusal. The totals cover
the 20,000 trades only. They exclude the payment transfer, named cases and fee claim.
Use the split between accepted and refused trades when comparing builds. This sample deliberately
includes many refusals. CU changes are reported separately and do not fail the check.

## 2. Get a buy under 100

**The goal:** the median accepted buy takes 99 compute units or less, on the same 20,000 trades.

The curve stays the same:

- A buy that `launchpad.crust` accepts leaves every account exactly as it does there.
- A buy that it refuses fails, for every input Solana can send, not only for the test's 52 bad calls.
- `sell` and `claim_fees` still work, at any speed.

**One thing is new: Solana may do a check for you.** It fails any instruction that
[changes the data of an account the program doesn't own](https://github.com/anza-xyz/agave/blob/v4.4.2/transaction-context/src/instruction_accounts.rs#L337-L348).
So an owner check can go if every accepted buy changes that account, as in the
[transfer of Solana's token program](https://github.com/solana-program/token/blob/a33cf713bb4372a7fdfd530deb43d72db6c5b939/pinocchio/program/src/processor/shared/transfer.rs#L153-L157).
List each check you leave to Solana, and say why it always fires.

We tried that on a scratch copy of our own program. Without the two owner checks a buy takes 97, and every bad call
still fails. We have not proved that version, so it isn't an entry. The spot is open.

This is where our 117 go, in the median buy:

| Part | Compute units |
| --- | --- |
| Which instruction it is, and the number, size and flags of the accounts | 20 |
| Both accounts belong to this program | 20 |
| Both are of the right type, and the curve is still trading | 8 |
| The position belongs to this curve and this buyer | 24 |
| Reading and writing the trade's numbers | 15 |
| The fee, the price and the limits | 29 |
| Exit | 1 |

With every check inside the program, we don't see a way to 99.

There are two titles, and the lowest median buy holds each one:

- **Fast.** Any language, any trick that leaves the curve the same.
- **Proved.** The same, plus a machine-checked proof about the compiled bytes, for every input. Where `launchpad.crust`
  accepts, your program leaves the same accounts. Where it refuses, your program returns an error or changes an account that
  Solana won't let it change. Use any prover.

A faster Crust compiler counts for both, as long as `launchpad.crust` is still proved.

## Write it, score it, send it in

Implement `buy`, `sell` and `claim_fees`. [Our Rust version](rust/src/lib.rs) and @0sumTX's [Rust](entries/0sumTX) and
[sBPF](entries/0sumTX-round2) are working starts: same accounts, instruction data, checks and results. Then score yours:

```sh
python3 -m native.launchpad_replay --cases 20000 --rust path/to/your_program.so --out my-result.json
```

Your numbers appear under `rust`, whatever language you used. The run stops at the first trade where your program and the
mainnet curve disagree, and at the first bad call that goes through. `left_to_solana` lists the bad calls that your program
let pass and Solana refused.

Open a pull request that adds `examples/launchpad/entries/<your-name>/` with your source and `my-result.json`. You keep the
credit, and your code stays under the license you choose, as long as it lets us publish and run it. We rebuild it, run it
again, and list it here, win or lose.

**Rules**

1. **Same curve.** All 20,000 trades match, with the default seed, and all 52 bad calls fail. They can't cover everything, so
   we also read each entry.
2. **General code.** No special cases for the test's seed, keys or amounts.
3. **Anyone can rebuild it.** Include the source, a lock file, the build command with tool versions, and the program's SHA-256.

Faster sells and claims go on the scoreboard too. The programs in rounds 1 to 3 make every check themselves, so we mark
entries that leave some to Solana. If you think the test itself is unfair, open an issue.

## Entries

Compute units per instruction: the median over the accepted trades, then the worst case.

| Round | Entry | Buy | Sell | Claim fees | ELF bytes | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 3 | **Crust** (proved) | 117 / 147 | 138 / 140 | 78 | 37,608 | **Leads every column** |
| 2 | [@0sumTX](https://github.com/0sumTX) (proved, [#346](https://github.com/Solizardking/Crust/pull/346), [`entries/0sumTX-round2`](entries/0sumTX-round2)) | 120 / 153 | 142 / 142 | 79 | 7,240 | **Won round 2** |
| 2 | **Crust** (proved) | 142 / 206 | 156 / 156 | 88 | 37,504 | |
| 1 | [@0sumTX](https://github.com/0sumTX) ([#308](https://github.com/Solizardking/Crust/pull/308), [`entries/0sumTX`](entries/0sumTX)) | 166 / 390 | 246 / 271 | 92 | 9,096 | **Won round 1** |
| 1 | **Crust** (proved) | 230 / 454 | 317 / 336 | 129 | 34,048 | |

**@0sumTX, round 2.** Hand-written sBPF v3, emitted by a Python script with no dependencies, licensed Apache-2.0. We read it and
rebuilt it to the hash above. It gives the same answer on all 20,000 trades and on 20,000 more with another seed. Its Z3 proof
covers every input to the three instructions. We ran it again with the same result, and it refused two faults that we planted.

**@0sumTX, round 1.** Zero-dependency `#![no_std]` Rust, licensed MIT OR Apache-2.0. It rebuilds to SHA-256
`ea548e2791b2d73bd36fc7cd429a782f4a0188db80741c1432015c6ec7ae4254` with
`cargo-build-sbf --arch v3 --tools-version v1.57 -- --locked`.

**Crust, round 3.** `launchpad.crust` has not changed since round 2. Only [the compiler](../../docs/write-a-program.md#fast-instructions)
has, and nothing in it knows about this curve. An early version of its new planner had bugs that thousands of random trades
did not show. The proof and random programs found them, and they are now [tests](../../tests/test_program_tight.py).

## What this does and doesn't show

- It covers three instructions of one program in a local VM. A win here, ours or yours, says nothing about every program.
- Crust's lead is small. Most of the test's buys are tiny. On buys of 0.001 SOL or more, the medians are 128 for Crust and 130 for @0sumTX.
- A refused trade costs more in Crust: 270 against 97 for a buy, and 329 against 117 for a sell. The fast code hands
  anything unusual to the ordinary code, which starts over.
- Crust's program has all 16 launchpad instructions, and the entries have the three that count. So the sizes are not comparable.
- On [two small programs written by other people](../../benchmarks/program-examples/README.md), Crust and Pinocchio are about even,
  and hand-written assembly beats Crust on the SOL transfer.
- The proof relies on Z3 and on Crust's own model of the Solana VM. Nobody outside the project has reviewed them yet.
- There is no prize. The launchpad is experimental and unaudited, so do not fund it.

Receipts: [`round-3.json`](results/round-3.json) is Crust beside @0sumTX's round 2 entry in one run. The [launchpad's own
receipts](README.md#results) have the proof and our two Rust versions.
