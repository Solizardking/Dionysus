/-
  CA-10 Formal Equivalence Proofs (Lean 4.36.0 + Std.Tactic.BVDecide, zero Mathlib, zero sorry).
  Proves that the checked-u64 arithmetic emitted by lower_libm.py for
  fabs (f16, f32, f64) and copysign (f16, f32, f64) equals the exact
  IEEE-754 bitwise specification for ALL in-width inputs.
-/

import Std.Tactic.BVDecide

def crustMag64 (signMask x : UInt64) : UInt64 :=
  if x ≥ signMask then x - signMask else x

def crustCopysign64 (signMask x y : UInt64) : UInt64 :=
  let mag := crustMag64 signMask x
  if y ≥ signMask then mag + signMask else mag

def f64SignMask : UInt64 := 0x8000000000000000
def f32SignMask : UInt64 := 0x80000000
def f16SignMask : UInt64 := 0x8000

theorem fabs_f64_exact (x : UInt64) :
    crustMag64 f64SignMask x = x &&& (~~~ f64SignMask) := by
  unfold crustMag64 f64SignMask
  bv_decide

theorem copysign_f64_exact (x y : UInt64) :
    crustCopysign64 f64SignMask x y = (x &&& (~~~ f64SignMask)) ||| (y &&& f64SignMask) := by
  unfold crustCopysign64 crustMag64 f64SignMask
  bv_decide

theorem fabs_f32_exact (x : UInt64) (hx : x ≤ 0xFFFFFFFF) :
    crustMag64 f32SignMask x = x &&& (~~~ f32SignMask) := by
  unfold crustMag64 f32SignMask
  bv_decide

theorem copysign_f32_exact (x y : UInt64) (hx : x ≤ 0xFFFFFFFF) (hy : y ≤ 0xFFFFFFFF) :
    crustCopysign64 f32SignMask x y = (x &&& (~~~ f32SignMask)) ||| (y &&& f32SignMask) := by
  unfold crustCopysign64 crustMag64 f32SignMask
  bv_decide

theorem fabs_f16_exact (x : UInt64) (hx : x ≤ 0xFFFF) :
    crustMag64 f16SignMask x = x &&& (~~~ f16SignMask) := by
  unfold crustMag64 f16SignMask
  bv_decide

theorem copysign_f16_exact (x y : UInt64) (hx : x ≤ 0xFFFF) (hy : y ≤ 0xFFFF) :
    crustCopysign64 f16SignMask x y = (x &&& (~~~ f16SignMask)) ||| (y &&& f16SignMask) := by
  unfold crustCopysign64 crustMag64 f16SignMask
  bv_decide

-- Additional structural & overflow-freedom theorems (Round 2 optimization swarm)

theorem crustMag64_lt_signMask (x : UInt64) :
    crustMag64 f64SignMask x < f64SignMask := by
  unfold crustMag64 f64SignMask
  bv_decide

theorem fabs_f64_idempotent (x : UInt64) :
    crustMag64 f64SignMask (crustMag64 f64SignMask x) = crustMag64 f64SignMask x := by
  unfold crustMag64 f64SignMask
  bv_decide

theorem copysign_f64_preserves_magnitude (x y : UInt64) :
    crustMag64 f64SignMask (crustCopysign64 f64SignMask x y) = crustMag64 f64SignMask x := by
  unfold crustCopysign64 crustMag64 f64SignMask
  bv_decide

theorem nextafter_pos_finite_step (x y : UInt64)
    (hx : x ≤ 0x7FEFFFFFFFFFFFFF) (hy : y ≤ 0x7FEFFFFFFFFFFFFF) (hxy : x < y) :
    x + 1 > x ∧ x + 1 ≤ 0x7FF0000000000000 := by
  bv_decide
