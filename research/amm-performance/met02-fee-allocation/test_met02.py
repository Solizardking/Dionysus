"""Hand-computed checks for the MET-02 reference (issue #653).

Run: python3 -m pytest research/amm-performance/met02-fee-allocation/test_met02.py
or:  python3 research/amm-performance/met02-fee-allocation/test_met02.py
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import reference as ref  # noqa: E402


def test_mm_split_standard_pool():
    # 101 units, 1000 bps (10%): floor(10.1) = 10 protocol, LP keeps 91.
    assert ref.protocol_fee(101, 1000) == 10
    assert ref.lp_fee(101, 1000) == 91


def test_mm_split_launch_pool():
    # 101 units, 2000 bps (20%): floor(20.2) = 20 protocol, LP keeps 81.
    assert ref.protocol_fee(101, 2000) == 20
    assert ref.lp_fee(101, 2000) == 81


def test_host_fee():
    # Host takes floor(20% of protocol fee); protocol keeps the rest.
    assert ref.host_fee(10) == 2
    assert ref.protocol_remainder(10) == 8
    assert ref.host_fee(3) == 0
    assert ref.protocol_remainder(3) == 3


def test_mixed_split_conservation():
    # Trading fee 101, MM filled 1/3: MM slice ceil(101/3) = 34 (rounding
    # favors MM), limit-order slice 67, participant floor(67/2) = 33.
    assert ref.total_mm_fee(101, 1, 3) == 34
    assert ref.total_limit_order_fee(101, 1, 3) == 67
    assert ref.limit_order_participant_fee(67) == 33
    assert ref.limit_order_protocol_fee(67) == 34
    mm_protocol = ref.protocol_fee(34, 1000)  # floor(3.4) = 3
    assert mm_protocol == 3
    host = ref.mixed_host_fee(mm_protocol, 67, 1000)
    remainder = ref.mixed_protocol_remainder(mm_protocol, 67, 1000)
    assert ref.lp_fee(34, 1000) + 33 + remainder + host == 101


def test_position_dust_is_explicit():
    credits = [ref.position_fee_floor(100, 1, 3)] * 3
    assert credits == [33, 33, 33]
    assert 100 - sum(credits) == 1  # dust reported, not silently assigned


def test_zero_fee():
    assert ref.protocol_fee(0, 1000) == 0
    assert ref.lp_fee(0, 1000) == 0
    assert ref.total_mm_fee(0, 1, 3) == 0


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")
