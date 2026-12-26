# The Crust linker

`crust link` compiles Crust modules one at a time and links them into one sBPF v3 program. It is a prototype for u64 arithmetic,
tested in a local VM only. The other Crust build commands do not use it.

![Two Crust modules, payout and fees, become one 2,000-byte program. A duplicate and an unused function are removed, saving 224 bytes. The program is proved, compared with sbpf-linker on 1,120 inputs, and given a receipt. Median compute units: 62 for one function, 118 linked, 211 for Rust with sbpf-linker.](assets/linker.svg)

```sh
crust link examples/link/payout.crust examples/link/fees.crust --entry payout \
  --out payout.so --check examples/link/payout.link.json
```

A module is a file of functions. Any module can call a function in another, with no import line. A linked program reads up to five
u64 arguments and writes one u64, with the [account layout](../compiler/sbpf_wide_expr.py) of `sbpf-wide-expr`.

- **Supported:** `let`, calls, `muldiv` and checked `+ - * / %`. Anything else is refused, and so are functions that call themselves.
- **Shared:** functions with the same code are kept once, and `muldiv` is always kept once.
- **Left out:** functions the entry never reaches.

## The proof and the receipt

Crust writes the program only if a proof on the finished bytes succeeds. The proof runs those bytes for every modelled input,
through the calls, and compares them with the source of all the modules. It does not trust the linker.

It assumes the 128-bit `muldiv` helper is exact. That helper is tested against big integers, not proved. A refusal can be a false
alarm on correct code, usually with nested multiplication or division.

The [receipt](../examples/link/payout.link.json) names the SHA-256 of the final ELF, every source and every object, and lists where
each function landed. It has no times or paths. `--check` fails unless a new build gives the same receipt.

## Compared with sbpf-linker

[Blueshift's sbpf-linker](https://github.com/blueshift-gg/sbpf-linker) is a second opinion, not a dependency. The script turns the
same modules into one Rust crate each, links them with sbpf-linker 0.3.0, and runs both programs on the same 1,120 inputs. Both
gave the source's answer every time, including 425 refusals.

| The same payout | Program bytes | Compute units (median) |
| --- | ---: | ---: |
| Crust, one hand-written function, no linker | 1,784 | 62 |
| Crust, two modules linked | 2,000 | 118 |
| Rust, two crates, sbpf-linker | 5,480 | 211 |

Modules are not free: calls cost 56 compute units and 216 bytes here against one hand-written function. Sharing saved 224 bytes
of the linked program, 104 from a duplicate and 120 from an unused function. It does not lower compute units.

The Rust row is one small example of generated code, with the `solana-compiler-builtins` library that sbpf-linker recommends. It
says nothing about sbpf-linker on other programs. [Full result](../examples/link/results/comparison.json).

```sh
rustup toolchain install nightly-2026-12-24 --component rust-src
cargo +nightly-2026-12-24 install sbpf-linker --version 0.3.0 --locked
python3 scripts/link_compare.py --reference build-reference
```

The first build downloads crates. CI checks the saved receipt on Linux and macOS. It does not build the reference.
