# RAY-01: Raydium's exact-out quote in Crust

How much must go into a constant-product pool to receive exactly `out`? Raydium's cp-swap answers with
`swap_base_output`. [`docs/raydium-quote.md`](../../docs/raydium-quote.md) covers the opposite question,
exact-in, and listed exact-out as not covered. This folder adds it, on the same pinned Raydium commit.
Issue: [#654](https://github.com/Solizardking/Crust/issues/654).

**Result:** 416,448 synthetic cases, 0 mismatches with Raydium's own Rust code, in native code, in the
interpreter and in generated Python. Six versions that are wrong on purpose are all caught.

**The two quotes agree.** Lean proves it for every `u64` pool, amount and rate: selling `g` for at least
`out` is accepted exactly when buying `out` for at most `g` is. So the quoted input is always enough, and
one unit less never is.

## What is here

| File | What it is |
| --- | --- |
| [`exact_out.crust`](exact_out.crust) | The quote, with every refusal. One function, so it also compiles to a native Solana program |
| [`exact_out_fees.crust`](exact_out_fees.crust) | The trade, protocol, fund and creator fees and the output reserve after the swap |
| [`controls/`](controls) | Six versions with one mistake each |
| [`reference.rs`](reference.rs) | Calls Raydium's crate: `swap_base_output`, then `swap_base_input` for the way back |
| [`host.rs`](host.rs), [`run.py`](run.py), [`results.json`](results.json) | The comparison and its result |
| [`QuotesAgree.lean`](QuotesAgree.lean), [`prove.py`](prove.py) | The generated Lean model, the proof and its check |
| [`binary.py`](binary.py), [`binary.json`](binary.json) | The compiled program: Z3 proof and a LiteSVM replay |

## Run it

From the repository root, with Python 3.10+, `git`, `cargo` and `rustc`:

```bash
export CARGO_TARGET_DIR=/tmp/ray01-target             # keeps Raydium's build between runs
python3 -B evidence/ray01-exact-out/run.py            # about a minute after the first build
CRUST_LEAN=/path/to/lean-4.36.0/bin/lean python3 -B evidence/ray01-exact-out/prove.py
python3 -m pip install solders==0.29.0 z3-solver==5.5.0
python3 -B evidence/ray01-exact-out/binary.py         # about a minute
```

The first build downloads Raydium's crate and its locked dependencies and takes several minutes. After
that nothing uses the network. There are no keys, accounts, transactions or real pool data.

## Pinned

| What | Revision |
| --- | --- |
| Raydium | [raydium-cp-swap `3d69122`](https://github.com/raydium-io/raydium-cp-swap/tree/3d69122790e97cd6aff24e8ba95940793773f58c), Apache-2.0, with the lock file and toolchain (Rust 1.97.1) in `sdk/raydium-cpmm-reference` |
| Crust | `6e54092e6` |
| Tools | rustc 1.100.0 for the port, Python 3.12.3, Lean 4.36.0, z3-solver 5.5.0, solders 0.29.0, x86-64 Linux |
| `exact_out.crust` | SHA-256 `201d7b77ef5eea61d31d0ad404d1af2e34c813a464ead868dddedd7e6db4bf16` |
| The compiled program, 2,472 bytes | SHA-256 `ddf2945e38423ebaf96d34c16ee1230f342f8f05d2e6fb81b88946e8fe0fe497` |

`results.json` also has the hashes of the generated Rust, of all the inputs and of all of Raydium's answers.

## Comparison

| Inputs | Cases |
| --- | ---: |
| Every pool with reserves 0 to 20, every output up to one past the reserve, 8 rate pairs, both creator-fee modes | 84,672 |
| Limits of `u64` and of the rate scale | 16,128 |
| Rates of 100% and more | 110 |
| Random, everyday sizes | 100,000 |
| Random bit lengths and rates | 100,000 |
| Every fourth accepted case again, with the maximum one below the quote and equal to it | 115,538 |

The seed is 20261226, and 416,387 of the cases are different. The expected answers come only from Raydium's
code. It accepts 288,843 cases. There the input, the four fees and the output reserve all match. It refuses
or panics on 127,605, and the port refuses each of them.

| Wrong on purpose | Mismatches |
| --- | ---: |
| The fee is added on top of the net input instead of grossing it up | 293,853 |
| The gross-up for the input fee rounds down | 313,621 |
| The swap rounds down | 308,711 |
| The gross-up for a creator fee on the output rounds down | 86,007 |
| The swap always adds one to the floor, as Uniswap v2 does, even when the division is exact | 31,906 |
| Both rates zero with the creator fee on the input is accepted | 4,391 |

`results.json` has the smallest case that catches each one.

## The way back

`reference.rs` feeds every accepted quote back into Raydium's own `swap_base_input`:

| On 288,843 accepted quotes | Cases |
| --- | ---: |
| The swap pays less than was asked for | 0 |
| One unit less input would have been enough | 0 |
| The swap pays exactly what was asked for | 209,340 |
| It pays more, because one unit of input is worth more than one unit of output | 79,503 |

`quotes_agree` in `QuotesAgree.lean` proves the same for the Crust versions, with no limit on the cases. It
is about `raydium_exact_in.crust` and `exact_out.crust` as the compiler translates them to Lean, refusals
included. Its conditions are `out > 0`, trade plus creator rate below 100%, and `x + g` within `u64`.
`prove.py` makes the Lean model from the two Crust files again and checks all 20 theorems with a kernel
replay and an axiom check.

## The compiled program

`exact_out.crust` compiles with `compiler/sbpf_wide_expr.py`. The existing byte checker,
`verify/wide_expr.py`, proves with Z3 that the bytes give the source's answer for every input, on all 496
paths. In LiteSVM the program gives Raydium's answer on 90,490 cases (50,252 accepted), and costs 181
compute units on average and 350 at most when it accepts. That is the pricing alone, not a swap.

## Limits

- The link to Raydium is a comparison on the cases above, not a proof about Raydium's Rust.
- The zero-output, zero-input and maximum checks are private to Raydium's instruction, so `reference.rs`
  repeats them around Raydium's curve.
- Raydium's curve accepts 1,051 of these cases where the input reserve would then pass `u64`. The port accepts
  them too. No token vault can hold that much, so the transfer that follows would fail.
- The Z3 proof assumes the sBPF semantics it implements, the loader, the input layout and the 128-bit division
  subroutine. `binary.py` tests that subroutine on 21,872 cases.
- The fee file runs in native Rust, the interpreter and Python. It is not in the compiled program or the proof.
- "Native" in the comparison is Crust to Rust to x86-64, through `compiler/codegen_rust.py`.
- Not covered: Token-2022 transfer fees, pool accounts, status, open time, token transfers, and Raydium's
  deployed program.
- The numbers above come from one Linux machine. On GitHub's clean machines `run.py` gave the same
  `results.json` on Linux x86-64, Linux ARM64 and Windows, and `prove.py` and `binary.py` passed on Linux
  x86-64 with the same `binary.json` ([run](https://github.com/mmajjd926-netizen/Crust/actions/runs/51900163716)).
- Synthetic numbers only. This is not a security audit, and Raydium has not reviewed or endorsed it.

## License and AI use

`reference.rs` calls Raydium's crate (Apache-2.0) and copies none of its source. Everything here is new and
under this repository's Apache 2.0 license.

The code, the proof and this text were written with an AI model (Claude), which also ran the commands.
