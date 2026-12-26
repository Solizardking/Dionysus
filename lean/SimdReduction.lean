/-! Formal verification of Crust's typed host-IR SIMD reduction model.

Scope:
  This standalone Lean 4.36.0 module proves algebraic equivalence,
  tile-boundary u32 lane overflow safety (and the explicit 65,538 negative
  control), multi-tile folding + scalar tail equivalence using real
  UInt32/UInt64 arithmetic, widen_u64 exactness, and the checked u64
  fallback / host ABI contract modeled by `compiler/reduction_ir.py` and
  `compiler/codegen_llvm.py`.

Trust boundary:
  This is a model-level proof of the IR transformation, arithmetic guards,
  tile/tail partitioning, and checked entrypoint contract. It is NOT a
  machine-code / LLVM-backend refinement proof of emitted x86-64 or AArch64
  object bytes.

Zero `sorry`, zero custom axioms. Checked with `lean -DwarningAsError=true`
and `python3 tools/lean_axioms_gate.py lean/SimdReduction.lean`.
-/

namespace Crust.SimdReduction

-- ============================================================
-- 1. Constants (matching compiler/reduction_ir.py)
-- ============================================================

def U8_MAX : Nat := 255
def U16_MAX : Nat := 65535
def U32_MAX : Nat := 4294967295
def U64_MAX : Nat := 18446744073709551615
def SAFE_MAX_LEN_U32 : Nat := 4294967297
def DEFAULT_TILE_ITERS : Nat := 65536
def MAX_TILE_ITERS : Nat := 65537

-- Small private helpers for Lean 4.36.0 core compatibility.
private theorem u32_toNat_lt (x : UInt32) : x.toNat < 2 ^ 32 :=
  UInt32.toNat_lt x

private theorem u64_toNat_lt (x : UInt64) : x.toNat < 2 ^ 64 :=
  UInt64.toNat_lt x

private theorem u32_toU64_toNat (x : UInt32) : x.toUInt64.toNat = x.toNat := by
  rfl

private theorem list_sum_map_zero {α : Type} (xs : List α) :
    (xs.map (fun _ => (0 : Nat))).sum = 0 := by
  induction xs with
  | nil => rfl
  | cons _ rest ih => simp [ih]

private theorem list_sum_map_add {α : Type} (xs : List α) (f g : α → Nat) :
    (xs.map (fun a => f a + g a)).sum = (xs.map f).sum + (xs.map g).sum := by
  induction xs with
  | nil => simp
  | cons a rest ih =>
    simp only [List.map_cons, List.sum_cons, ih]
    omega

-- ============================================================
-- 2. split_u16_lanes bit decomposition on UInt32 / UInt64
-- ============================================================

/-- Low 16-bit digit extraction: `x &&& 0xFFFF`. -/
def lo16 (x : UInt32) : UInt32 := x &&& 0xFFFF

/-- High 16-bit digit extraction: `x >>> 16`. -/
def hi16 (x : UInt32) : UInt32 := x >>> 16

theorem lo16_toNat (x : UInt32) : (lo16 x).toNat = x.toNat % 65536 := by
  unfold lo16
  change (x.toNat &&& 65535) = x.toNat % 65536
  have h : (65535 : Nat) = 2 ^ 16 - 1 := by decide
  rw [h, Nat.and_two_pow_sub_one_eq_mod]

theorem hi16_toNat (x : UInt32) : (hi16 x).toNat = x.toNat / 65536 := by
  unfold hi16
  change (x.toNat >>> (16 % 32)) = x.toNat / 65536
  rw [show (16 % 32 : Nat) = 16 by decide, Nat.shiftRight_eq_div_pow]

theorem lo16_le_u16max (x : UInt32) : (lo16 x).toNat ≤ U16_MAX := by
  rw [lo16_toNat]
  unfold U16_MAX
  omega

theorem hi16_le_u16max (x : UInt32) : (hi16 x).toNat ≤ U16_MAX := by
  rw [hi16_toNat]
  unfold U16_MAX
  have hx : x.toNat < 2 ^ 32 := u32_toNat_lt x
  omega

/-- Exact Nat algebraic reconstruction for every UInt32 input. -/
theorem split_reconstruct_nat (x : UInt32) :
    (lo16 x).toNat + (hi16 x).toNat * 65536 = x.toNat := by
  rw [lo16_toNat, hi16_toNat]
  omega

/-- Exact shift reconstruction matching LLVM `shl nuw i64 ..., 16`. -/
theorem split_reconstruct_shift (x : UInt32) :
    (lo16 x).toNat + ((hi16 x).toNat <<< 16) = x.toNat := by
  rw [Nat.shiftLeft_eq]
  exact split_reconstruct_nat x

/-- Exact UInt64 reconstruction for every UInt32 input. -/
theorem split_reconstruct_u64 (x : UInt32) :
    ((lo16 x).toUInt64 + ((hi16 x).toUInt64 <<< 16)).toNat = x.toNat := by
  have hhi : (hi16 x).toNat ≤ U16_MAX := hi16_le_u16max x
  have hshl : ((hi16 x).toUInt64 <<< 16).toNat = (hi16 x).toNat * 65536 := by
    change ((hi16 x).toUInt64.toNat <<< (16 % 64)) % 2 ^ 64 = (hi16 x).toNat * 65536
    rw [u32_toU64_toNat, show (16 % 64 : Nat) = 16 by decide, Nat.shiftLeft_eq]
    exact Nat.mod_eq_of_lt (by unfold U16_MAX at hhi; omega)
  change ((lo16 x).toUInt64.toNat + ((hi16 x).toUInt64 <<< 16).toNat) % 2 ^ 64 = x.toNat
  rw [u32_toU64_toNat, hshl, split_reconstruct_nat x]
  exact Nat.mod_eq_of_lt (Nat.lt_trans (u32_toNat_lt x) (by decide))

/-- Exact mathematical sum of a list of UInt32 elements. -/
def exactSum (xs : List UInt32) : Nat :=
  (xs.map (fun x => x.toNat)).sum

/-- Exact mathematical sum of low 16-bit digits. -/
def sumLo (xs : List UInt32) : Nat :=
  (xs.map (fun x => (lo16 x).toNat)).sum

/-- Exact mathematical sum of high 16-bit digits. -/
def sumHi (xs : List UInt32) : Nat :=
  (xs.map (fun x => (hi16 x).toNat)).sum

theorem exactSum_nil : exactSum [] = 0 := rfl

theorem exactSum_append (a b : List UInt32) :
    exactSum (a ++ b) = exactSum a + exactSum b := by
  simp [exactSum, List.map_append, List.sum_append]

theorem split_list_exact_mul (xs : List UInt32) :
    sumLo xs + sumHi xs * 65536 = exactSum xs := by
  induction xs with
  | nil => simp [sumLo, sumHi, exactSum]
  | cons x rest ih =>
    simp only [sumLo, sumHi, exactSum, List.map_cons, List.sum_cons] at ih ⊢
    have hx := split_reconstruct_nat x
    omega

/-- Split summation over any list equals exact Nat sum. -/
theorem split_list_exact (xs : List UInt32) :
    sumLo xs + (sumHi xs <<< 16) = exactSum xs := by
  rw [Nat.shiftLeft_eq]
  exact split_list_exact_mul xs

private theorem sum_map_le_mul (xs : List UInt32) (f : UInt32 → Nat) (k : Nat)
    (hb : ∀ x ∈ xs, f x ≤ k) :
    (xs.map f).sum ≤ xs.length * k := by
  induction xs with
  | nil => simp
  | cons x rest ih =>
    simp only [List.map_cons, List.sum_cons, List.length_cons, Nat.add_mul, Nat.one_mul]
    have hx := hb x (by simp)
    have hr := ih (fun y hy => hb y (by simp [hy]))
    omega

theorem sumLo_le (xs : List UInt32) : sumLo xs ≤ xs.length * U16_MAX :=
  sum_map_le_mul xs (fun x => (lo16 x).toNat) U16_MAX (fun x _ => lo16_le_u16max x)

theorem sumHi_le (xs : List UInt32) : sumHi xs ≤ xs.length * U16_MAX :=
  sum_map_le_mul xs (fun x => (hi16 x).toNat) U16_MAX (fun x _ => hi16_le_u16max x)

theorem exactSum_le (xs : List UInt32) : exactSum xs ≤ xs.length * U32_MAX :=
  sum_map_le_mul xs (fun x => x.toNat) U32_MAX (fun x _ => by
    have := u32_toNat_lt x
    unfold U32_MAX
    omega)

-- ============================================================
-- 3. Tile-boundary overflow safety & negative control (65,538)
-- ============================================================

theorem max_tile_iters_exact : MAX_TILE_ITERS * U16_MAX = U32_MAX := by
  decide

theorem tile_lane_safe_iff (tileIters : Nat) :
    tileIters * U16_MAX ≤ U32_MAX ↔ tileIters ≤ MAX_TILE_ITERS := by
  unfold U16_MAX U32_MAX MAX_TILE_ITERS
  omega

theorem tile_iters_no_u32_overflow (tileIters : Nat) (h : tileIters ≤ MAX_TILE_ITERS) :
    tileIters * U16_MAX ≤ U32_MAX :=
  (tile_lane_safe_iff tileIters).mpr h

theorem default_tile_iters_safe : DEFAULT_TILE_ITERS * U16_MAX ≤ U32_MAX := by
  decide

/-- Inductive step matching the inner u32 SIMD lane loop invariant. -/
theorem u32_lane_inductive_step (k acc d : Nat)
    (hk : k < MAX_TILE_ITERS)
    (hacc : acc ≤ k * U16_MAX)
    (hd : d ≤ U16_MAX) :
    acc + d ≤ U32_MAX ∧ acc + d ≤ (k + 1) * U16_MAX := by
  have hstep : acc + d ≤ (k + 1) * U16_MAX := by
    rw [Nat.add_mul, Nat.one_mul]
    omega
  have hfit : (k + 1) * U16_MAX ≤ U32_MAX :=
    tile_iters_no_u32_overflow (k + 1) (by omega)
  exact ⟨Nat.le_trans hstep hfit, hstep⟩

/-- Explicit negative control: 65,538 iterations of 65,535 overflows UInt32. -/
theorem oversized_tile_65538_overflows : 65538 * U16_MAX > U32_MAX := by
  decide

theorem oversized_tile_negative_control :
    ∃ n : Nat, n = 65538 ∧ n * U16_MAX > U32_MAX :=
  ⟨65538, rfl, oversized_tile_65538_overflows⟩

/-- Tile reconstruction fits in u64 without shift overflow for NEON (V=4), AVX2 (V=8), AVX-512 (V=16). -/
theorem tile_reconstruction_fits_u64 (V tileIters loSum hiSum : Nat)
    (hV : V = 4 ∨ V = 8 ∨ V = 16)
    (ht : tileIters ≤ MAX_TILE_ITERS)
    (hlo : loSum ≤ tileIters * U16_MAX * V)
    (hhi : hiSum ≤ tileIters * U16_MAX * V) :
    hiSum ≤ U64_MAX >>> 16 ∧ loSum + (hiSum <<< 16) ≤ U64_MAX := by
  have hlane : tileIters * U16_MAX ≤ U32_MAX := tile_iters_no_u32_overflow tileIters ht
  have hVle : V ≤ 16 := by rcases hV with rfl | rfl | rfl <;> decide
  have hbound : tileIters * U16_MAX * V ≤ U32_MAX * 16 :=
    Nat.mul_le_mul hlane hVle
  have hlo' : loSum ≤ U32_MAX * 16 := Nat.le_trans hlo hbound
  have hhi' : hiSum ≤ U32_MAX * 16 := Nat.le_trans hhi hbound
  rw [Nat.shiftLeft_eq]
  unfold U32_MAX U64_MAX at *
  constructor <;> omega

theorem safe_max_len_u32_exact : U64_MAX / U32_MAX = SAFE_MAX_LEN_U32 := by
  decide

theorem global_sum_fits_u64 (xs : List UInt32) (h : xs.length ≤ SAFE_MAX_LEN_U32) :
    exactSum xs ≤ U64_MAX := by
  have h1 := exactSum_le xs
  have h2 : xs.length * U32_MAX ≤ SAFE_MAX_LEN_U32 * U32_MAX := Nat.mul_le_mul_right _ h
  have h3 : SAFE_MAX_LEN_U32 * U32_MAX ≤ U64_MAX := by decide
  omega

/-- Negative control: length `SAFE_MAX_LEN_U32 + 1 = 2^32 + 2` can overflow u64. -/
theorem global_sum_u32_overflow_control :
    (SAFE_MAX_LEN_U32 + 1) * U32_MAX > U64_MAX := by
  decide

-- ============================================================
-- 4. Real UInt32 lane folding, multi-tile loop, and scalar tail
-- ============================================================

theorem u32_fold_exact_aux (ds : List UInt32) (acc : UInt32)
    (hfit : acc.toNat + (ds.map (·.toNat)).sum ≤ U32_MAX) :
    (ds.foldl (· + ·) acc).toNat = acc.toNat + (ds.map (·.toNat)).sum := by
  induction ds generalizing acc with
  | nil => simp
  | cons d rest ih =>
    simp only [List.foldl_cons, List.map_cons, List.sum_cons] at hfit ⊢
    have hstep_nat : (acc + d).toNat = acc.toNat + d.toNat := by
      change (acc.toNat + d.toNat) % 2 ^ 32 = acc.toNat + d.toNat
      exact Nat.mod_eq_of_lt (by unfold U32_MAX at hfit; omega)
    have hrest : (acc + d).toNat + (rest.map (·.toNat)).sum ≤ U32_MAX := by
      rw [hstep_nat]; omega
    rw [ih (acc + d) hrest, hstep_nat]
    omega

/-- Real UInt32 lane accumulator matching `add nuw <V x i32>`. -/
def u32LaneSum (ds : List UInt32) : UInt32 :=
  ds.foldl (· + ·) 0

theorem u32LaneSum_exact (ds : List UInt32)
    (hbound : ∀ d ∈ ds, d.toNat ≤ U16_MAX)
    (hlen : ds.length ≤ MAX_TILE_ITERS) :
    (u32LaneSum ds).toNat = (ds.map (·.toNat)).sum := by
  have hsum : (ds.map (·.toNat)).sum ≤ ds.length * U16_MAX :=
    sum_map_le_mul ds (·.toNat) U16_MAX hbound
  have hfit : (0 : UInt32).toNat + (ds.map (·.toNat)).sum ≤ U32_MAX := by
    have h0 : (0 : UInt32).toNat = 0 := by decide
    have htile := tile_iters_no_u32_overflow ds.length hlen
    omega
  unfold u32LaneSum
  simpa using u32_fold_exact_aux ds 0 hfit

/-- Partition a list into contiguous SIMD vector rows of width `V`. -/
def splitRows (V : Nat) (xs : List UInt32) : List (List UInt32) :=
  if _hV : V = 0 then []
  else
    match xs with
    | [] => []
    | y :: ys =>
      (y :: ys).take V :: splitRows V ((y :: ys).drop V)
termination_by xs.length
decreasing_by
  simp only [List.length_drop, List.length_cons]
  omega

theorem splitRows_length (V : Nat) (hV : 0 < V) (xs : List UInt32) :
    (splitRows V xs).length = (xs.length + V - 1) / V := by
  have aux : ∀ n (ys : List UInt32), ys.length = n →
      (splitRows V ys).length = (n + V - 1) / V := by
    intro n
    induction n using Nat.strongRecOn with
    | ind n ih =>
      intro ys hlen
      unfold splitRows
      rw [dite_eq_right (Nat.ne_of_gt hV)]
      cases ys with
      | nil =>
        simp only [List.length_nil] at hlen
        subst hlen
        exact (Nat.div_eq_of_lt (by omega : 0 + V - 1 < V)).symm
      | cons y rest =>
        simp only [List.length_cons] at hlen ⊢
        by_cases hle : rest.length + 1 ≤ V
        · have hd : (y :: rest).drop V = [] :=
            List.eq_nil_of_length_eq_zero (by simp only [List.length_drop, List.length_cons]; omega)
          rw [hd]
          unfold splitRows
          rw [dite_eq_right (Nat.ne_of_gt hV)]
          simp only [List.length_nil]
          have h1 : (n + V - 1) / V = 1 := by
            apply Nat.le_antisymm
            · have := Nat.div_lt_of_lt_mul (show n + V - 1 < V * 2 by omega)
              omega
            · exact (Nat.le_div_iff_mul_le hV).mpr (by omega)
          exact h1.symm
        · have hlt : ((y :: rest).drop V).length < n := by
            simp only [List.length_drop, List.length_cons]; omega
          rw [ih _ hlt ((y :: rest).drop V) rfl]
          have hdrop : ((y :: rest).drop V).length + V - 1 = n - 1 := by
            simp only [List.length_drop, List.length_cons]; omega
          rw [hdrop]
          have hn : n - 1 + V = n + V - 1 := by omega
          rw [← hn, Nat.add_div_right _ hV]
  exact aux xs.length xs rfl

theorem splitRows_flatten (V : Nat) (hV : 0 < V) (xs : List UInt32) :
    (splitRows V xs).flatten = xs := by
  have aux : ∀ n (ys : List UInt32), ys.length = n →
      (splitRows V ys).flatten = ys := by
    intro n
    induction n using Nat.strongRecOn with
    | ind n ih =>
      intro ys hlen
      unfold splitRows
      rw [dite_eq_right (Nat.ne_of_gt hV)]
      cases ys with
      | nil => rfl
      | cons y rest =>
        simp only [List.flatten_cons]
        have hlt : ((y :: rest).drop V).length < n := by
          simp only [List.length_drop, List.length_cons] at hlen ⊢; omega
        rw [ih _ hlt ((y :: rest).drop V) rfl]
        exact List.take_append_drop V (y :: rest)
  exact aux xs.length xs rfl

/-- Extract element at lane `l` from one vector row (0 if past end of short row). -/
def rowLane (row : List UInt32) (l : Nat) : UInt32 :=
  row.getD l 0

theorem sum_rowLane (V : Nat) (row : List UInt32) (hrow : row.length ≤ V) (f : UInt32 → Nat)
    (hf0 : f 0 = 0) :
    ((List.range V).map (fun l => f (rowLane row l))).sum = (row.map f).sum := by
  have hlen : ∀ (r : Nat) (ys : List UInt32), ys.length ≤ r →
      ((List.range r).map (fun l => f (ys.getD l 0))).sum = (ys.map f).sum := by
    intro r
    induction r with
    | zero =>
      intro ys hys
      cases ys with
      | nil => simp
      | cons _ _ => simp at hys
    | succ r ihr =>
      intro ys hys
      rw [List.range_succ_eq_map, List.map_cons, List.sum_cons, List.map_map]
      cases ys with
      | nil =>
        simp only [List.getD_nil, hf0, List.map_nil, List.sum_nil, Nat.zero_add]
        exact list_sum_map_zero (List.range r)
      | cons y rest =>
        have hrest : rest.length ≤ r := by simp at hys; omega
        have hsub := ihr rest hrest
        simp only [Function.comp_def, List.getD_cons_zero, List.getD_cons_succ, List.map_cons, List.sum_cons]
        rw [hsub]
  exact hlen V row hrow

theorem splitRows_elem_len_le (V : Nat) (hV : 0 < V) (xs : List UInt32) :
    ∀ row ∈ splitRows V xs, row.length ≤ V := by
  have aux : ∀ n (ys : List UInt32), ys.length = n →
      ∀ row ∈ splitRows V ys, row.length ≤ V := by
    intro n
    induction n using Nat.strongRecOn with
    | ind n ih =>
      intro ys hlen row hmem
      unfold splitRows at hmem
      rw [dite_eq_right (Nat.ne_of_gt hV)] at hmem
      cases ys with
      | nil => simp at hmem
      | cons y rest =>
        simp only [List.mem_cons] at hmem
        rcases hmem with rfl | hrest
        · exact List.length_take_le V (y :: rest)
        · have hlt : ((y :: rest).drop V).length < n := by
            simp only [List.length_drop, List.length_cons] at hlen ⊢; omega
          exact ih _ hlt ((y :: rest).drop V) rfl row hrest
  exact aux xs.length xs rfl

/-- Real UInt32 SIMD lane sum for one digit function (`lo16` or `hi16`) across vector rows. -/
def laneVecSum (rows : List (List UInt32)) (digit : UInt32 → UInt32) (l : Nat) : UInt32 :=
  u32LaneSum (rows.map (fun row => digit (rowLane row l)))

/-- Horizontal reduction of `V` UInt32 lane accumulators widened to UInt64. -/
def hreduceWidenU64 (lanes : List UInt32) : UInt64 :=
  lanes.foldl (fun acc v => acc + v.toUInt64) 0

theorem hreduceWidenU64_exact (lanes : List UInt32) (acc : UInt64)
    (hfit : acc.toNat + (lanes.map (·.toNat)).sum ≤ U64_MAX) :
    (lanes.foldl (fun a v => a + v.toUInt64) acc).toNat = acc.toNat + (lanes.map (·.toNat)).sum := by
  induction lanes generalizing acc with
  | nil => simp
  | cons v rest ih =>
    simp only [List.foldl_cons, List.map_cons, List.sum_cons] at hfit ⊢
    have hv : v.toUInt64.toNat = v.toNat := u32_toU64_toNat v
    have hstep : (acc + v.toUInt64).toNat = acc.toNat + v.toNat := by
      change (acc.toNat + v.toUInt64.toNat) % 2 ^ 64 = acc.toNat + v.toNat
      rw [hv]
      exact Nat.mod_eq_of_lt (by unfold U64_MAX at hfit; omega)
    have hrest : (acc + v.toUInt64).toNat + (rest.map (·.toNat)).sum ≤ U64_MAX := by
      rw [hstep]; omega
    rw [ih (acc + v.toUInt64) hrest, hstep]
    omega

/-- One `split_u16_lanes` SIMD tile executing real UInt32 lane adds across `V` lanes,
    widening to UInt64, horizontal reduction, and shift-add reconstruction `lo + (hi <<< 16)`. -/
def splitTileOnce (V : Nat) (tile : List UInt32) : UInt64 :=
  let rows := splitRows V tile
  let loLanes : List UInt32 := (List.range V).map (fun l => laneVecSum rows lo16 l)
  let hiLanes : List UInt32 := (List.range V).map (fun l => laneVecSum rows hi16 l)
  let loSum := hreduceWidenU64 loLanes
  let hiSum := hreduceWidenU64 hiLanes
  loSum + (hiSum <<< 16)

private theorem sum_swap_range_rows (V : Nat) (rows : List (List UInt32)) (f : UInt32 → Nat)
    (hrows : ∀ r ∈ rows, r.length ≤ V) (hf0 : f 0 = 0) :
    ((List.range V).map (fun l => (rows.map (fun row => f (rowLane row l))).sum)).sum
      = (rows.flatten.map f).sum := by
  induction rows with
  | nil =>
    simp only [List.map_nil, List.sum_nil, List.flatten_nil]
    exact list_sum_map_zero (List.range V)
  | cons row rest ih =>
    have hr := hrows row (by simp)
    have hrest : ∀ r ∈ rest, r.length ≤ V := fun r hm => hrows r (by simp [hm])
    simp only [List.map_cons, List.sum_cons, List.flatten_cons, List.map_append, List.sum_append]
    rw [list_sum_map_add]
    rw [sum_rowLane V row hr f hf0, ih hrest]

private theorem tile_rows_le_of_len_le (V tileIters : Nat) (hV : 0 < V) (tile : List UInt32)
    (ht : tile.length ≤ tileIters * V) :
    (splitRows V tile).length ≤ tileIters := by
  rw [splitRows_length V hV tile]
  have hlt : tile.length + V - 1 < V * (tileIters + 1) := by
    rw [Nat.mul_comm V (tileIters + 1), Nat.succ_mul]
    omega
  have := Nat.div_lt_of_lt_mul hlt
  omega

private theorem splitTileOnce_digit_sum (V tileIters : Nat)
    (hV : V = 4 ∨ V = 8 ∨ V = 16) (ht : tileIters ≤ MAX_TILE_ITERS)
    (tile : List UInt32) (hlen : tile.length ≤ tileIters * V)
    (digit : UInt32 → UInt32)
    (hd_bound : ∀ x, (digit x).toNat ≤ U16_MAX)
    (hd0 : (digit 0).toNat = 0) :
    let rows := splitRows V tile
    let lanes := (List.range V).map (fun l => laneVecSum rows digit l)
    (hreduceWidenU64 lanes).toNat = (tile.map (fun x => (digit x).toNat)).sum ∧
      (tile.map (fun x => (digit x).toNat)).sum ≤ tileIters * U16_MAX * V := by
  have hVpos : 0 < V := by rcases hV with rfl | rfl | rfl <;> decide
  have hrows_le : (splitRows V tile).length ≤ tileIters :=
    tile_rows_le_of_len_le V tileIters hVpos tile hlen
  have hrows_fit : (splitRows V tile).length ≤ MAX_TILE_ITERS := Nat.le_trans hrows_le ht
  have hlane_eq : ∀ l,
      (laneVecSum (splitRows V tile) digit l).toNat =
        ((splitRows V tile).map (fun row => (digit (rowLane row l)).toNat)).sum := by
    intro l
    unfold laneVecSum
    have hb : ∀ d ∈ (splitRows V tile).map (fun row => digit (rowLane row l)), d.toNat ≤ U16_MAX := by
      intro d hd
      obtain ⟨row, _, rfl⟩ := List.mem_map.mp hd
      exact hd_bound _
    have hl : ((splitRows V tile).map (fun row => digit (rowLane row l))).length ≤ MAX_TILE_ITERS := by
      simpa using hrows_fit
    rw [u32LaneSum_exact _ hb hl, List.map_map]
    rfl
  have hsum_eq :
      (((List.range V).map (fun l => laneVecSum (splitRows V tile) digit l)).map (·.toNat)).sum
        = (tile.map (fun x => (digit x).toNat)).sum := by
    rw [List.map_map]
    have hcongr :
        (List.range V).map ((fun v => v.toNat) ∘ fun l => laneVecSum (splitRows V tile) digit l)
          = (List.range V).map (fun l => ((splitRows V tile).map (fun row => (digit (rowLane row l)).toNat)).sum) := by
      apply List.map_congr_left
      intro l _
      exact hlane_eq l
    rw [hcongr]
    rw [sum_swap_range_rows V (splitRows V tile) (fun x => (digit x).toNat)
          (splitRows_elem_len_le V hVpos tile) hd0]
    rw [splitRows_flatten V hVpos tile]
  have hdigit_bound : (tile.map (fun x => (digit x).toNat)).sum ≤ tileIters * U16_MAX * V := by
    have hs : (tile.map (fun x => (digit x).toNat)).sum ≤ tile.length * U16_MAX :=
      sum_map_le_mul tile (fun x => (digit x).toNat) U16_MAX (fun x _ => hd_bound x)
    have hm : tile.length * U16_MAX ≤ (tileIters * V) * U16_MAX := Nat.mul_le_mul_right _ hlen
    have hcomm : (tileIters * V) * U16_MAX = tileIters * U16_MAX * V :=
      Nat.mul_right_comm tileIters V U16_MAX
    omega
  have hu64_fit : (0 : UInt64).toNat +
      (((List.range V).map (fun l => laneVecSum (splitRows V tile) digit l)).map (·.toNat)).sum ≤ U64_MAX := by
    rw [hsum_eq]
    have h0 : (0 : UInt64).toNat = 0 := by decide
    have hVle : V ≤ 16 := by rcases hV with rfl | rfl | rfl <;> decide
    have hlane : tileIters * U16_MAX ≤ U32_MAX := tile_iters_no_u32_overflow tileIters ht
    have hb : tileIters * U16_MAX * V ≤ U32_MAX * 16 := Nat.mul_le_mul hlane hVle
    unfold U32_MAX U64_MAX at *
    omega
  constructor
  · unfold hreduceWidenU64
    have h := hreduceWidenU64_exact ((List.range V).map (fun l => laneVecSum (splitRows V tile) digit l)) 0 hu64_fit
    have h0 : (0 : UInt64).toNat = 0 := by decide
    rw [h0, Nat.zero_add, hsum_eq] at h
    exact h
  · exact hdigit_bound

/-- Main single-tile equivalence theorem: real UInt32/UInt64 `split_u16_lanes` equals exact Nat sum
    for NEON (V=4), AVX2 (V=8), and AVX-512 (V=16) whenever `tile.length ≤ tileIters * V`
    and `tileIters ≤ MAX_TILE_ITERS`. -/
theorem split_tile_once_exact (V tileIters : Nat)
    (hV : V = 4 ∨ V = 8 ∨ V = 16) (ht : tileIters ≤ MAX_TILE_ITERS)
    (tile : List UInt32) (hlen : tile.length ≤ tileIters * V) :
    (splitTileOnce V tile).toNat = exactSum tile := by
  have hlo := splitTileOnce_digit_sum V tileIters hV ht tile hlen lo16 lo16_le_u16max (by decide)
  have hhi := splitTileOnce_digit_sum V tileIters hV ht tile hlen hi16 hi16_le_u16max (by decide)
  have hfit := tile_reconstruction_fits_u64 V tileIters (sumLo tile) (sumHi tile) hV ht hlo.2 hhi.2
  unfold splitTileOnce
  dsimp only
  have hlo_eq : (hreduceWidenU64 ((List.range V).map (fun l => laneVecSum (splitRows V tile) lo16 l))).toNat
      = sumLo tile := hlo.1
  have hhi_eq : (hreduceWidenU64 ((List.range V).map (fun l => laneVecSum (splitRows V tile) hi16 l))).toNat
      = sumHi tile := hhi.1
  have hshl : ((hreduceWidenU64 ((List.range V).map (fun l => laneVecSum (splitRows V tile) hi16 l))) <<< 16).toNat
      = sumHi tile <<< 16 := by
    change (((hreduceWidenU64 _).toNat) <<< (16 % 64)) % 2 ^ 64 = sumHi tile <<< 16
    rw [show (16 % 64 : Nat) = 16 by decide, hhi_eq, Nat.shiftLeft_eq]
    have hb := hfit.2
    rw [Nat.shiftLeft_eq] at hb
    exact Nat.mod_eq_of_lt (by unfold U64_MAX at hb; omega)
  change ((hreduceWidenU64 _).toNat + ((hreduceWidenU64 _) <<< 16).toNat) % 2 ^ 64 = exactSum tile
  rw [hlo_eq, hshl, split_list_exact tile]
  have hx : exactSum tile ≤ U64_MAX := by
    rw [← split_list_exact tile]; exact hfit.2
  exact Nat.mod_eq_of_lt (by unfold U64_MAX at hx; omega)

/-- Multi-tile loop + scalar tail matching `_emit_split_u16_fast` in `compiler/codegen_llvm.py`. -/
def scalarTailU64 (acc : UInt64) (tail : List UInt32) : UInt64 :=
  tail.foldl (fun s x => s + x.toUInt64) acc

theorem scalarTailU64_exact (acc : UInt64) (tail : List UInt32)
    (hfit : acc.toNat + exactSum tail ≤ U64_MAX) :
    (scalarTailU64 acc tail).toNat = acc.toNat + exactSum tail := by
  unfold scalarTailU64 exactSum at *
  exact hreduceWidenU64_exact tail acc hfit

def splitTiledLoop (V tileIters : Nat) (acc : UInt64) (xs : List UInt32) : UInt64 :=
  let tileElems := tileIters * V
  if _h : tileElems = 0 ∨ xs.length < V then
    scalarTailU64 acc xs
  else
    let chunkLen := min xs.length tileElems
    let vecLen := (chunkLen / V) * V
    let tile := xs.take vecLen
    let rest := xs.drop vecLen
    splitTiledLoop V tileIters (acc + splitTileOnce V tile) rest
termination_by xs.length
decreasing_by
  have hposV : 0 < V := by
    cases V with
    | zero => exact absurd (Or.inl (Nat.mul_zero tileIters)) _h
    | succ _ => omega
  have hposT : 0 < tileIters := by
    cases tileIters with
    | zero => exact absurd (Or.inl (Nat.zero_mul V)) _h
    | succ _ => omega
  have hgeV : V ≤ min xs.length (tileIters * V) :=
    Nat.le_min.mpr ⟨by omega, Nat.le_mul_of_pos_left V hposT⟩
  have hq : 1 ≤ min xs.length (tileIters * V) / V :=
    (Nat.le_div_iff_mul_le hposV).mpr (by omega)
  have hvec_pos : 0 < min xs.length (tileIters * V) / V * V :=
    Nat.mul_pos (by omega) hposV
  simp only [List.length_drop]
  omega

def splitTiledWithTail (V tileIters : Nat) (xs : List UInt32) : UInt64 :=
  splitTiledLoop V tileIters 0 xs

private theorem splitTiledLoop_exact (V tileIters : Nat)
    (hV : V = 4 ∨ V = 8 ∨ V = 16)
    (ht : 1 ≤ tileIters ∧ tileIters ≤ MAX_TILE_ITERS)
    (acc : UInt64) (xs : List UInt32)
    (hfit : acc.toNat + exactSum xs ≤ U64_MAX) :
    (splitTiledLoop V tileIters acc xs).toNat = acc.toNat + exactSum xs := by
  have aux : ∀ n (a : UInt64) (ys : List UInt32), ys.length = n →
      a.toNat + exactSum ys ≤ U64_MAX →
      (splitTiledLoop V tileIters a ys).toNat = a.toNat + exactSum ys := by
    intro n
    induction n using Nat.strongRecOn with
    | ind n ih =>
      intro a ys hlen hfit_y
      unfold splitTiledLoop
      have hVpos : 0 < V := by rcases hV with rfl | rfl | rfl <;> decide
      have htile_pos : 0 < tileIters * V := Nat.mul_pos (by omega) hVpos
      by_cases hstop : tileIters * V = 0 ∨ ys.length < V
      · rw [dite_eq_left hstop]
        exact scalarTailU64_exact a ys hfit_y
      · rw [dite_eq_right hstop]
        dsimp only
        let chunkLen := min ys.length (tileIters * V)
        let vecLen := (chunkLen / V) * V
        let tile := ys.take vecLen
        let rest := ys.drop vecLen
        have hvec_le_tile : tile.length ≤ tileIters * V := by
          have h1 : vecLen ≤ chunkLen := Nat.div_mul_le_self chunkLen V
          have h2 : chunkLen ≤ tileIters * V := Nat.min_le_right _ _
          have h3 : tile.length ≤ vecLen := List.length_take_le _ _
          omega
        have htile_eq : (splitTileOnce V tile).toNat = exactSum tile :=
          split_tile_once_exact V tileIters hV ht.2 tile hvec_le_tile
        have happ : exactSum tile + exactSum rest = exactSum ys := by
          rw [← exactSum_append, List.take_append_drop]
        have hacc_step : (a + splitTileOnce V tile).toNat = a.toNat + exactSum tile := by
          change (a.toNat + (splitTileOnce V tile).toNat) % 2 ^ 64 = a.toNat + exactSum tile
          rw [htile_eq]
          exact Nat.mod_eq_of_lt (by unfold U64_MAX at hfit_y; omega)
        have hrest_fit : (a + splitTileOnce V tile).toNat + exactSum rest ≤ U64_MAX := by
          rw [hacc_step]; omega
        have hgeV : V ≤ chunkLen :=
          Nat.le_min.mpr ⟨by omega, Nat.le_mul_of_pos_left V (by omega)⟩
        have hvec_pos : 0 < vecLen :=
          Nat.mul_pos (Nat.lt_of_lt_of_le (by decide : 0 < 1) ((Nat.le_div_iff_mul_le hVpos).mpr (by change 1 * V ≤ chunkLen; omega))) hVpos
        have hdec : rest.length < n := by
          simp only [rest, List.length_drop]; omega
        rw [ih rest.length hdec (a + splitTileOnce V tile) rest rfl hrest_fit, hacc_step]
        omega
  exact aux xs.length acc xs rfl hfit

/-- Multi-tile `split_u16_lanes` + scalar tail matches exact Nat sum for every
    target width (NEON V=4, AVX2 V=8, AVX-512 V=16), every safe tile size `1..65537`,
    and every length `n ≤ 2^32 + 1`. -/
theorem split_tiled_with_tail_exact (V tileIters : Nat)
    (hV : V = 4 ∨ V = 8 ∨ V = 16)
    (ht : 1 ≤ tileIters ∧ tileIters ≤ MAX_TILE_ITERS)
    (xs : List UInt32) (hn : xs.length ≤ SAFE_MAX_LEN_U32) :
    (splitTiledWithTail V tileIters xs).toNat = exactSum xs := by
  unfold splitTiledWithTail
  have hfit : (0 : UInt64).toNat + exactSum xs ≤ U64_MAX := by
    have h0 : (0 : UInt64).toNat = 0 := by decide
    have hg := global_sum_fits_u64 xs hn
    omega
  simpa using splitTiledLoop_exact V tileIters hV ht 0 xs hfit

-- ============================================================
-- 5. widen_u64 exactness (u8 / u16 / u32)
-- ============================================================

/-- Widening accumulation for any bounded element type (`elemMax ≤ U32_MAX`)
    matches exact Nat sum whenever `xs.length ≤ U64_MAX / elemMax`. -/
theorem widen_u64_exact (elemMax : Nat) (xs : List UInt32)
    (_hmax : elemMax ≤ U32_MAX)
    (hbound : ∀ x ∈ xs, x.toNat ≤ elemMax)
    (hlen : elemMax = 0 ∨ xs.length ≤ U64_MAX / elemMax) :
    (scalarTailU64 0 xs).toNat = exactSum xs := by
  have hsum_le : exactSum xs ≤ U64_MAX := by
    have h1 : exactSum xs ≤ xs.length * elemMax :=
      sum_map_le_mul xs (fun x => x.toNat) elemMax hbound
    rcases hlen with rfl | hdiv
    · simp at h1
      change exactSum xs ≤ U64_MAX
      omega
    · have hmul : xs.length * elemMax ≤ (U64_MAX / elemMax) * elemMax :=
        Nat.mul_le_mul_right elemMax hdiv
      have hdm : (U64_MAX / elemMax) * elemMax ≤ U64_MAX := Nat.div_mul_le_self _ _
      omega
  have h0 : (0 : UInt64).toNat = 0 := by decide
  simpa [h0] using scalarTailU64_exact 0 xs (by omega)

-- ============================================================
-- 6. Checked u64 fallback & host ABI contract (codegen_llvm.py)
-- ============================================================

/-- Matches LLVM `@llvm.uadd.with.overflow.i64`. -/
def checkedAddU64 (a b : UInt64) : Option UInt64 :=
  if a.toNat + b.toNat ≤ U64_MAX then some (a + b) else none

theorem checkedAddU64_spec (a b : UInt64) :
    (checkedAddU64 a b).map (·.toNat) =
      if a.toNat + b.toNat ≤ U64_MAX then some (a.toNat + b.toNat) else none := by
  unfold checkedAddU64
  split
  · rename_i h
    simp only [Option.map_some]
    congr 1
    change (a.toNat + b.toNat) % 2 ^ 64 = a.toNat + b.toNat
    exact Nat.mod_eq_of_lt (by unfold U64_MAX at h; omega)
  · rfl

/-- Checked u64 scalar fallback loop (matches `fallback.loop` in `compiler/codegen_llvm.py`). -/
def checkedScalarAux (acc : UInt64) : List Nat → Option UInt64
  | [] => some acc
  | x :: rest =>
    if acc.toNat + x ≤ U64_MAX then
      checkedScalarAux (acc + x.toUInt64) rest
    else
      none

def checkedScalarSum (xs : List Nat) : Option UInt64 :=
  checkedScalarAux 0 xs

theorem checkedScalarAux_exact (acc : UInt64) (xs : List Nat) :
    (checkedScalarAux acc xs).map (·.toNat) =
      if acc.toNat + xs.sum ≤ U64_MAX then some (acc.toNat + xs.sum) else none := by
  induction xs generalizing acc with
  | nil =>
    simp only [checkedScalarAux, List.sum_nil, Nat.add_zero, Option.map_some]
    have hacc : acc.toNat ≤ U64_MAX := by
      have := u64_toNat_lt acc
      unfold U64_MAX; omega
    simp [hacc]
  | cons x rest ih =>
    simp only [checkedScalarAux, List.sum_cons]
    by_cases h1 : acc.toNat + x ≤ U64_MAX
    · rw [ite_eq_left h1, ih]
      have hx : x < 2 ^ 64 := by unfold U64_MAX at h1; omega
      have hstep : (acc + x.toUInt64).toNat = acc.toNat + x := by
        have hxu : x.toUInt64.toNat = x := Nat.mod_eq_of_lt hx
        change (acc.toNat + x.toUInt64.toNat) % 2 ^ 64 = acc.toNat + x
        rw [hxu]
        exact Nat.mod_eq_of_lt (by unfold U64_MAX at h1; omega)
      rw [hstep, Nat.add_assoc]
      by_cases h2 : acc.toNat + (x + rest.sum) ≤ U64_MAX <;> simp [h2]
    · rw [ite_eq_right h1]
      have h2 : ¬ (acc.toNat + (x + rest.sum) ≤ U64_MAX) := by omega
      simp [h2]

/-- Checked scalar fallback returns `some exact_sum` iff exact sum fits in u64, else `none`. -/
theorem checkedScalarSum_exact (xs : List Nat) :
    (checkedScalarSum xs).map (·.toNat) =
      if xs.sum ≤ U64_MAX then some xs.sum else none := by
  unfold checkedScalarSum
  have h := checkedScalarAux_exact 0 xs
  have h0 : (0 : UInt64).toNat = 0 := by decide
  rw [h0, Nat.zero_add] at h
  exact h

/-- Return codes of `@crust_reduce_<name>_<strategy>_checked` in `compiler/codegen_llvm.py`. -/
inductive HostResult where
  | ok (val : UInt64)   -- status code 0
  | overflow            -- status code 1
  | nullPtr             -- status code 2
  deriving DecidableEq, Repr

/-- Exact model of `@crust_reduce_<name>_split_u16_lanes_checked`. -/
def reduceCheckedU32 (V tileIters : Nat) (ptrNonNull outNonNull : Bool)
    (xs : List UInt32) : HostResult :=
  if !outNonNull then .nullPtr
  else if xs.isEmpty then .ok 0
  else if !ptrNonNull then .nullPtr
  else if xs.length > SAFE_MAX_LEN_U32 then
    match checkedScalarSum (xs.map (·.toNat)) with
    | some s => .ok s
    | none => .overflow
  else
    .ok (splitTiledWithTail V tileIters xs)

theorem reduceCheckedU32_null_out (V tileIters : Nat) (p : Bool) (xs : List UInt32) :
    reduceCheckedU32 V tileIters p false xs = .nullPtr := by
  simp [reduceCheckedU32]

theorem reduceCheckedU32_null_empty (V tileIters : Nat) :
    reduceCheckedU32 V tileIters false true [] = .ok 0 := by
  simp [reduceCheckedU32]

theorem reduceCheckedU32_null_nonempty (V tileIters : Nat) (xs : List UInt32) (hne : xs ≠ []) :
    reduceCheckedU32 V tileIters false true xs = .nullPtr := by
  cases xs with
  | nil => contradiction
  | cons _ _ => simp [reduceCheckedU32]

/-- End-to-end checked entrypoint equivalence: for valid pointers and safe tile parameters,
    `reduceCheckedU32` returns `ok exactSum` iff `exactSum ≤ U64_MAX`, and `overflow` iff
    `exactSum > U64_MAX`. -/
theorem reduceCheckedU32_spec (V tileIters : Nat)
    (hV : V = 4 ∨ V = 8 ∨ V = 16)
    (ht : 1 ≤ tileIters ∧ tileIters ≤ MAX_TILE_ITERS)
    (ptrNonNull : Bool) (xs : List UInt32)
    (hptr : xs.isEmpty = true ∨ ptrNonNull = true) :
    (exactSum xs ≤ U64_MAX →
      ∃ s, reduceCheckedU32 V tileIters ptrNonNull true xs = .ok s ∧ s.toNat = exactSum xs) ∧
    (exactSum xs > U64_MAX →
      reduceCheckedU32 V tileIters ptrNonNull true xs = .overflow) := by
  cases xs with
  | nil =>
    constructor
    · intro _; exact ⟨0, rfl, rfl⟩
    · intro hgt; simp [exactSum, U64_MAX] at hgt
  | cons x rest =>
    have hp : ptrNonNull = true := by
      cases hptr with
      | inl h => simp at h
      | inr h => exact h
    unfold reduceCheckedU32
    rw [hp]
    simp only [List.isEmpty_cons, Bool.not_true, Bool.false_eq_true, ↓reduceIte]
    by_cases hlen : (x :: rest).length > SAFE_MAX_LEN_U32
    · simp only [hlen, ↓reduceIte]
      have hchk := checkedScalarSum_exact ((x :: rest).map (·.toNat))
      change (checkedScalarSum ((x :: rest).map (·.toNat))).map (·.toNat) =
        if exactSum (x :: rest) ≤ U64_MAX then some (exactSum (x :: rest)) else none at hchk
      constructor
      · intro hle
        simp only [hle, ↓reduceIte] at hchk
        cases hc : checkedScalarSum ((x :: rest).map (·.toNat)) with
        | none => simp only [List.map_cons] at hc; simp [hc] at hchk
        | some s =>
          simp only [hc, Option.map_some, Option.some.injEq] at hchk
          exact ⟨s, rfl, hchk⟩
      · intro hgt
        have hnot : ¬ (exactSum (x :: rest) ≤ U64_MAX) := by omega
        simp only [hnot, ↓reduceIte] at hchk
        cases hc : checkedScalarSum ((x :: rest).map (·.toNat)) with
        | none => rfl
        | some s => simp only [List.map_cons] at hc; simp [hc] at hchk
    · simp only [hlen, ↓reduceIte]
      have hle_len : (x :: rest).length ≤ SAFE_MAX_LEN_U32 := by omega
      have hfit := global_sum_fits_u64 (x :: rest) hle_len
      have hfast := split_tiled_with_tail_exact V tileIters hV ht (x :: rest) hle_len
      constructor
      · intro _; exact ⟨splitTiledWithTail V tileIters (x :: rest), rfl, hfast⟩
      · intro hgt; omega

end Crust.SimdReduction
