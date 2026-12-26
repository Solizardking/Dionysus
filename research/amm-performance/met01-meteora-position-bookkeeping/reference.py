#!/usr/bin/env python3
"""Independent integer reference for MET-01, written directly from the
pinned Meteora DLMM formulas documentation using exact Fraction arithmetic.
Deliberately shares no code with the Crust model."""
from fractions import Fraction
import math

def liquidity_value(p_num, p_den, x, y):
    return math.floor(Fraction(p_num, p_den) * x) + y if p_den else y

def mint_shares(l_in, l_bin, supply):
    if supply == 0:
        return l_in
    if l_bin == 0:
        return 0
    return math.floor(Fraction(l_in * supply, l_bin))

def withdraw_amount(share, amount, supply):
    return math.floor(Fraction(share * amount, supply)) if supply else 0

def pending_fee(scaled_share, delta, scale):
    return math.floor(Fraction(scaled_share * delta, scale)) if scale else 0

def minimum_liquidity_ok(share, minimum):
    return share == 0 or share >= minimum

def position_width(lower, upper):
    return upper - lower + 1 if upper >= lower else 0

def bin_array_slot(offset):
    return offset % 70

FIXTURES = {
    "liquidity_value": [(1,1,0,0),(1,1,100,50),(3,2,100,50),(10025,10000,1000000,7),
                        (1,3,10,5),(7,1,0,999),(0,1,12345,678),(5,0,100,42)],
    "mint_shares": [(1000,0,0),(500,1000,1000),(333,1500,1500),(1,1833,1833),
                    (7,100,99),(10**9,10**9,10**9),(999,1000,3),(1,1000000,999999),
                    (250,0,500),(0,1000,1000)],
    "withdraw_amount": [(500,2000,1000),(1,100,3),(333,1000,1000),(1000,777,1000),
                        (0,1000,1000),(5,100,0),(999999,10**9,10**6)],
    "pending_fee": [(100,1000,100),(3,7,2),(0,999,100),(1000000,123456,1000000),(5,5,0)],
    "minimum_liquidity_ok": [(0,1),(1,1),(2,1),(0,100),(99,100),(100,100),(101,100)],
    "position_width": [(0,0),(0,69),(0,70),(10,79),(100,1499),(50,49)],
    "bin_array_slot": [(0,),(69,),(70,),(71,),(139,),(140,),(1400,)],
}

if __name__ == "__main__":
    for name, cases in FIXTURES.items():
        fn = globals()[name]
        for args in cases:
            print(f"{name}{args} = {fn(*args)}")
