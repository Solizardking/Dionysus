"""Independent integer reference for MET-02 fee allocation (issue #653).

Written separately from fee_allocation.crust: every documented formula is
evaluated with exact rational arithmetic (fractions.Fraction) and explicit
floor/ceil, instead of the Crust source's integer multiply-then-divide.
Agreement between the two is therefore a real cross-check of rounding
direction and remainder ownership, not the same code run twice.

Source of the formulas: public Meteora DLMM formulas page, "Fee Split"
section, https://docs.meteora.ag/core-products/dlmm/formulas
(retrieved 2026-12-26). No Meteora code or text is copied here; only the
published arithmetic rules are re-implemented. All inputs are fictional.
"""

from fractions import Fraction
import math

BPS_DENOMINATOR = 10_000
HOST_FEE_BPS = 2_000
LIMIT_ORDER_FEE_SHARE_BPS = 5_000
MAX_PROTOCOL_SHARE_BPS = 2_500


def _floor_share(amount: int, bps: int) -> int:
    return math.floor(Fraction(amount * bps, BPS_DENOMINATOR))


def protocol_fee(trading_fee: int, protocol_share_bps: int) -> int:
    assert 0 <= protocol_share_bps <= MAX_PROTOCOL_SHARE_BPS
    return _floor_share(trading_fee, protocol_share_bps)


def lp_fee(trading_fee: int, protocol_share_bps: int) -> int:
    return trading_fee - protocol_fee(trading_fee, protocol_share_bps)


def host_fee(protocol_fee_amount: int) -> int:
    return _floor_share(protocol_fee_amount, HOST_FEE_BPS)


def protocol_remainder(protocol_fee_amount: int) -> int:
    return protocol_fee_amount - host_fee(protocol_fee_amount)


def total_mm_fee(trading_fee: int, mm_amount_in: int, total_amount_in: int) -> int:
    assert total_amount_in > 0
    assert 0 <= mm_amount_in <= total_amount_in
    return math.ceil(Fraction(trading_fee * mm_amount_in, total_amount_in))


def total_limit_order_fee(trading_fee: int, mm_amount_in: int, total_amount_in: int) -> int:
    return trading_fee - total_mm_fee(trading_fee, mm_amount_in, total_amount_in)


def limit_order_participant_fee(limit_order_fee: int) -> int:
    return _floor_share(limit_order_fee, LIMIT_ORDER_FEE_SHARE_BPS)


def limit_order_protocol_fee(limit_order_fee: int) -> int:
    return limit_order_fee - limit_order_participant_fee(limit_order_fee)


def host_fee_on_limit_order(limit_order_fee: int, protocol_share_bps: int) -> int:
    assert 0 <= protocol_share_bps <= MAX_PROTOCOL_SHARE_BPS
    uncapped = _floor_share(
        _floor_share(limit_order_fee, protocol_share_bps), HOST_FEE_BPS
    )
    return min(uncapped, limit_order_protocol_fee(limit_order_fee))


def mixed_host_fee(mm_protocol_fee: int, limit_order_fee: int, protocol_share_bps: int) -> int:
    return host_fee(mm_protocol_fee) + host_fee_on_limit_order(
        limit_order_fee, protocol_share_bps
    )


def mixed_protocol_remainder(
    mm_protocol_fee: int, limit_order_fee: int, protocol_share_bps: int
) -> int:
    return (
        mm_protocol_fee
        + limit_order_protocol_fee(limit_order_fee)
        - mixed_host_fee(mm_protocol_fee, limit_order_fee, protocol_share_bps)
    )


def position_fee_floor(total: int, weight: int, weight_sum: int) -> int:
    assert weight_sum > 0
    assert 0 <= weight <= weight_sum
    return math.floor(Fraction(total * weight, weight_sum))
