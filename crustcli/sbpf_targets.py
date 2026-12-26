"""Catalog of the 14 experimental native sBPF v3 targets.

Each entry records the accepted source shape so `crust build --list-targets`
and the language docs can stay aligned. These are not a general Solana
compiler: unsupported source is a compile error.
"""
from __future__ import annotations

SBPF_FAMILY = "sbpf"

# kind:
#   fixed-lowering     — source must match an audited profile; the ELF is the
#                        reviewed image (parameter order may still affect loads).
#   source-literal     — fixed ABI/image; a seed or greeting is taken from source.
#   source-driven      — a bounded Crust subset is lowered from the typed AST.
SBPF_TARGETS: tuple[dict, ...] = (
    {
        "name": "sbpf-canary",
        "kernel": "canary",
        "kind": "fixed-lowering",
        "source_shape": (
            "one function of three u64 arguments returning bool: "
            "if balance < amount { false } else { balance - amount == expected }"
        ),
        "example_source": "native/examples/checked_debit.crust",
        "notes": "Guarded checked-debit canary. Parameter order selects ABI loads.",
    },
    {
        "name": "sbpf-hello",
        "kernel": "hello",
        "kind": "source-literal",
        "source_shape": (
            "one zero-argument function returning a 1–64 byte printable ASCII string literal"
        ),
        "example_source": "native/examples/hello.crust",
        "notes": "Logs the source greeting with sol_log_. No accounts.",
    },
    {
        "name": "sbpf-counter",
        "kernel": "counter",
        "kind": "fixed-lowering",
        "source_shape": "one function `fn increment(value: u64) -> u64 { value + 1 }`",
        "example_source": "native/examples/counter.crust",
        "notes": "One writable signer account; checked increment of the first u64.",
    },
    {
        "name": "sbpf-anton",
        "kernel": "anton",
        "kind": "fixed-lowering",
        "source_shape": (
            "exactly one Anton accounting predicate with the ten named u64 operands"
        ),
        "example_source": "native/examples/anton_trade.crust",
        "notes": "No-account transition check. Not an Anchor vault or general backend.",
    },
    {
        "name": "sbpf-token",
        "kernel": "token",
        "kind": "fixed-lowering",
        "source_shape": "the CTC1 transfer profile in stdlib/token.crust (four checked helpers)",
        "example_source": "stdlib/token.crust",
        "notes": "Classical CTC1 transfer. Not SPL Token or Token-2022.",
    },
    {
        "name": "sbpf-token-supply",
        "kernel": "token-supply",
        "kind": "fixed-lowering",
        "source_shape": "the CTC1 mint/burn profile in stdlib/token_supply.crust",
        "example_source": "stdlib/token_supply.crust",
        "notes": "Mint and burn against CTC1 cells. Local fixture accounts.",
    },
    {
        "name": "sbpf-lifecycle",
        "kernel": "lifecycle",
        "kind": "fixed-lowering",
        "source_shape": (
            "stdlib/token.crust; the compiler also loads stdlib/token_supply.crust"
        ),
        "example_source": "stdlib/token.crust",
        "notes": "Composed CTC1 initialize, mint, transfer and burn. Offline only.",
    },
    {
        "name": "sbpf-pda-cpi",
        "kernel": "pda-cpi",
        "kind": "source-literal",
        "source_shape": "one `pda_seed() -> str` literal of 1–32 UTF-8 bytes",
        "example_source": "native/examples/pda_cpi.crust",
        "notes": "Fixed PDA + CPI probe. Not general PDA/CPI syntax.",
    },
    {
        "name": "sbpf-wide-expr",
        "kernel": "wide-expr",
        "kind": "source-driven",
        "source_shape": (
            "one function of up to ten u64 arguments returning u64; "
            "literals, lets, muldiv, and checked + - * / %"
        ),
        "example_source": "native/examples/wide_expr.crust",
        "notes": "Straight-line expressions only. No control flow or ceildiv.",
    },
    {
        "name": "sbpf-finance",
        "kernel": "finance",
        "kind": "fixed-lowering",
        "source_shape": (
            "required `available` plus optional audited profiles: "
            "block_fit, vested, rent_minimum/rent_allowed, compute_budget, priority_score"
        ),
        "example_source": "native/examples/finance.crust",
        "notes": "Six-op finance image (opcodes 9–14). Fixed profiles, not general compilation.",
    },
    {
        "name": "sbpf-finance-full",
        "kernel": "finance-full",
        "kind": "fixed-lowering",
        "source_shape": "the exact opcodes 3–8 AMM profile in native/examples/finance_amm.crust",
        "example_source": "native/examples/finance_amm.crust",
        "notes": "One 14-op finance ELF. Source must match the audited AMM profile.",
    },
    {
        "name": "sbpf-payment",
        "kernel": "payment",
        "kind": "source-literal",
        "source_shape": "one `payout_seed() -> str` literal of 1–32 UTF-8 bytes",
        "example_source": "native/examples/vault.crust",
        "notes": "Local payment-vault fixture. Do not deploy or fund.",
    },
    {
        "name": "sbpf-ctc1-vault",
        "kernel": "ctc1-vault",
        "kind": "source-literal",
        "source_shape": "one `vault_seed() -> str` literal of 1–32 UTF-8 bytes",
        "example_source": "native/examples/token_vault.crust",
        "notes": "PDA-signed CPI into the unchanged CTC1 transfer program. Local fixture.",
    },
    {
        "name": "sbpf-draft-amm",
        "kernel": "draft-amm",
        "kind": "source-driven",
        "source_shape": (
            "the named draft-AMM kernels in native/examples/draft_amm.crust "
            "(init_error, init_kind, init_x, init_y, net_in, quote, "
            "swap_pre_error, swap_quote_error, next_in, next_out)"
        ),
        "example_source": "native/examples/draft_amm.crust",
        "notes": "Source-driven swap kernels with a fixed 0tx ABI adapter. Local fixture.",
    },
    {
        "name": "sbpf-arena-amm",
        "kernel": "arena-amm",
        "kind": "source-driven",
        "source_shape": (
            "the named AMM Arena kernels in native/examples/arena_amm.crust "
            "(init_error, init_flag, init_x, init_y, uninit_error, zero_error, "
            "net_in, quote, quote_error, next_in, next_out)"
        ),
        "example_source": "native/examples/arena_amm.crust",
        "notes": "Source-driven swap kernels with the frozen upstream benchmark ABI adapter (benchmarks/amm-arena). Local fixture.",
    },
)

SBPF_TARGET_NAMES: tuple[str, ...] = tuple(item["name"] for item in SBPF_TARGETS)
SBPF_KERNELS: tuple[str, ...] = tuple(item["kernel"] for item in SBPF_TARGETS)

_BY_NAME = {item["name"]: item for item in SBPF_TARGETS}
_BY_KERNEL = {item["kernel"]: item for item in SBPF_TARGETS}


def list_sbpf_targets() -> list[dict]:
    return [dict(item) for item in SBPF_TARGETS]


def resolve_sbpf_target(target: str | None, kernel: str | None = None) -> str:
    """Map --target/--kernel onto one of the 14 sbpf-* names."""
    if target in (None, SBPF_FAMILY):
        if not kernel:
            raise ValueError(
                "crust build --target sbpf requires --kernel "
                f"({', '.join(SBPF_KERNELS)}) or a specific --target sbpf-*"
            )
        key = kernel[5:] if kernel.startswith("sbpf-") else kernel
        item = _BY_KERNEL.get(key) or _BY_NAME.get(kernel)
        if item is None:
            raise ValueError(
                f"unknown sBPF kernel {kernel!r}; "
                f"run `crust build --list-targets`"
            )
        return item["name"]
    if target in _BY_NAME:
        if kernel:
            resolved = resolve_sbpf_target(SBPF_FAMILY, kernel)
            if resolved != target:
                raise ValueError(
                    f"--kernel {kernel} does not match --target {target}"
                )
        return target
    raise ValueError(
        f"crust build accepts --target sbpf or one of: {', '.join(SBPF_TARGET_NAMES)}"
    )
