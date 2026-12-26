# Raydium exact-in quote in Crust

One question from a Raydium swap: how much comes out, and is it at least the minimum?
[`raydium_exact_in.crust`](../native/examples/raydium_exact_in.crust) answers it as a native Solana program, and
this page's command compares it with Raydium's own code. It is the second replay in the format started with
Percolator withdrawals.

```sh
python3 -m pip install solders==0.29.0 z3-solver==5.5.0
python3 -m native.raydium_quote --out-dir /tmp/raydium-quote
```

You also need `git`, `cargo` and `lean`. The first run compiles Raydium's crate, which takes a few minutes;
after that the command takes about a minute. It uses no wallet, RPC, pool or token account.

## What is checked

| Step | Claim | How |
| --- | --- | --- |
| Raydium's code to Lean | Same answers on 2,007 swaps | Tested. The Lean version was written by hand |
| Lean to Crust source | Equal on every pool and rate in the domain, refusals included | Proved, `kernel_eq_raydium` |
| Crust source to program bytes | Equal for every input | Proved by Z3 on all 293 paths, except the 128-bit division |
| 128-bit division | Exact quotient or a refusal | Tested on 21,872 cases against big integers |
| Raydium's code to the program | Same answer on 44,136 swaps | Tested in LiteSVM |

**The reference** is [raydium-cp-swap at `3d69122`](https://github.com/raydium-io/raydium-cp-swap/tree/3d69122790e97cd6aff24e8ba95940793773f58c),
built with its own locked dependencies. The harness in `sdk/raydium-cpmm-reference` calls
`CurveCalculator::swap_base_input` directly. The two checks that follow it, zero output and minimum output, are
private to Raydium's instruction, so the harness repeats them.

**The domain** is what a pool can hold: both reserves above zero, `x + gross` within u64, trade plus creator
rate below 100%, and protocol and fund rates at most 100%. Raydium's config instructions enforce the rates. The
program refuses anything outside the reserve, input and trade or creator rate limits.

## Rounding and the minimum

- The fee on the input rounds up, so a one-unit swap with any fee pays out nothing and is refused.
- The swap rounds down.
- A creator fee on the output rounds up, after the swap.
- With the creator fee on the input and both rates zero, Raydium divides by zero and the swap fails. The program
  refuses it too.
- The minimum is exact. `minimum_boundary` proves that a swap paying `n` is accepted for every minimum up to `n`
  and refused for `n + 1`. The replay tries `n - 1`, `n` and `n + 1` on every accepted swap.

[`raydium_exact_in_fees.crust`](../native/examples/raydium_exact_in_fees.crust) gives the trade, protocol, fund and
creator fees and both reserves after the swap. They match Raydium on all 31,752 accepted swaps. They run in the
interpreter and as generated Python, not in the native program.

## Cost

The program uses 167 CU on average for everyday amounts (231 at most) and 279 for very large ones (374 at most).
That covers the pricing and its input checks only. For a same-VM LiteSVM CU comparison against `raydium-cp-swap`
`CurveCalculator::swap_base_input` (`3d69122`) and a stripped quote-only Rust `u128` baseline compiled to sBPF v3,
see [`docs/raydium-same-vm-benchmark.md`](./raydium-same-vm-benchmark.md).

## The byte checker

`verify/wide_expr.py` is not specific to Raydium. It checks any `sbpf-wide-expr` program against its source:

```python
from compiler.sbpf_wide_expr import compile_wide_expr
from verify.wide_expr import prove
prove(source, compile_wide_expr(source))   # raises Unproved if any input could differ
```

It assumes the sBPF semantics it implements, the loader, the account layout, and the division subroutine above. In a
one-time test, 293 single-instruction edits were made to this program. The checker refused 255. The other 38 gave the
same results as the source on 12,764 cases chosen for the limits, so they appear to be harmless edits.

## Not covered

- Raydium's deployed program, or its code compiled to sBPF.
- Exact-out swaps, which have [their own comparison](../evidence/ray01-exact-out/README.md), and mints with a
  Token-2022 transfer fee.
- Pool accounts, pool status, open time and token transfers. No pool was forked and no liquidity is involved.
- This is not a security audit, and Raydium has not reviewed or endorsed it.
