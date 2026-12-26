/-
Crust Net P1 — Lean 4.36.0 model proof of the P1 accounting functions in
`p1/net_h2_account.crust` (and, by inclusion, the P0 accounting model is
unchanged in `NetAccountProof.lean`).

SCOPE: MODEL proof of the P1 multiplexing / reuse / batch-budget accounting
functions only. NOT a proof of the Crust compiler or interpreter, NOT an
exact-artifact proof, and NOT HTTP/2, HTTP or TLS verification. Model-to-source
correspondence is checked only by finite differential testing.

No Mathlib. No `sorry`.
-/

namespace CrustNetP1

def U64_MAX : Nat := 18446744073709551615

def addFits (a b : Nat) : Bool := decide (b ≤ U64_MAX - a)

def h2Confirmed (observed : Nat) (authorized : Bool) : Bool :=
  if observed = 2 then authorized else false

theorem h2Confirmed_iff (o : Nat) (a : Bool) : h2Confirmed o a = true ↔ o = 2 ∧ a = true := by
  unfold h2Confirmed
  by_cases h : o = 2
  · subst h; cases a <;> simp
  · cases a <;> simp [h]

/-- HTTP/1.1 observations are never confirmed as h2. -/
theorem http1_not_h2 (a : Bool) : h2Confirmed 1 a = false := by
  simp [h2Confirmed]

def streamAllowed (inFlight limit : Nat) : Bool := decide (inFlight < limit)

theorem stream_limit_enforced (f l : Nat) (h : streamAllowed f l = true) : f + 1 ≤ l := by
  simp [streamAllowed] at h; omega

def concurrencyRespected (peak limit : Nat) (hasServer : Bool) (server : Nat) : Bool :=
  if peak > limit then false
  else if hasServer then decide (peak ≤ server)
  else true

theorem concurrency_bounded (peak limit : Nat) (hs : Bool) (server : Nat)
    (h : concurrencyRespected peak limit hs server = true) :
    peak ≤ limit ∧ (hs = true → peak ≤ server) := by
  unfold concurrencyRespected at h
  by_cases h1 : peak > limit
  · simp [h1] at h
  · rw [ite_eq_right h1] at h
    cases hs
    · simp at h ⊢; omega
    · simp only [↓reduceIte, decide_eq_true_eq] at h
      exact ⟨by omega, fun _ => h⟩

def reuseObserved (conns completed : Nat) : Bool :=
  if conns = 1 then decide (completed > 1) else false

theorem reuse_requires_single_connection (c r : Nat) (h : reuseObserved c r = true) :
    c = 1 ∧ r > 1 := by
  unfold reuseObserved at h
  by_cases h1 : c = 1
  · simp [h1] at h; exact ⟨h1, h⟩
  · simp [h1] at h

def batchOverflows (total body : Nat) : Bool := !(addFits total body)

def batchAdd (total body : Nat) : Nat := if addFits total body then total + body else U64_MAX

theorem batchAdd_exact (t b : Nat) (h : batchOverflows t b = false) : batchAdd t b = t + b := by
  unfold batchOverflows at h
  unfold batchAdd
  cases hf : addFits t b <;> simp_all

theorem batchAdd_le_max (t b : Nat) (ht : t ≤ U64_MAX) : batchAdd t b ≤ U64_MAX := by
  unfold batchAdd addFits U64_MAX at *; split <;> simp_all <;> omega

theorem batchAdd_monotone (t b b' : Nat) (h : b ≤ b') (ht : t ≤ U64_MAX) : batchAdd t b ≤ batchAdd t b' := by
  unfold batchAdd addFits U64_MAX at *; split <;> split <;> simp_all <;> omega

def batchWithinBudget (ov : Bool) (total budget : Nat) : Bool :=
  if ov then false else decide (total ≤ budget)

theorem budget_overflow_rejected (total budget : Nat) : batchWithinBudget true total budget = false := by
  simp [batchWithinBudget]

theorem budget_respected (ov : Bool) (total budget : Nat)
    (h : batchWithinBudget ov total budget = true) : ov = false ∧ total ≤ budget := by
  unfold batchWithinBudget at h
  cases ov
  · simp at h; exact ⟨rfl, h⟩
  · simp at h

def admittedCount (requested maxRequests : Nat) : Nat :=
  if requested < maxRequests then requested else maxRequests

theorem admitted_bounded (r m : Nat) : admittedCount r m ≤ r ∧ admittedCount r m ≤ m := by
  unfold admittedCount; split <;> omega

def classifyBatch (observed : Nat) (authorized : Bool) (admitted ok refused peak limit : Nat)
    (hasServer : Bool) (server : Nat) (ov : Bool) (total budget : Nat) : Nat :=
  if !(h2Confirmed observed authorized) then 1
  else if admitted = 0 then 6
  else if !(concurrencyRespected peak limit hasServer server) then 2
  else if !(batchWithinBudget ov total budget) then 5
  else if ok ≠ admitted then 4
  else if refused ≠ 0 then 3
  else 0

/-- An "ok" batch implies confirmed h2 over an authorized connection, a nonempty
    admitted set, respected concurrency limits, budget respected without overflow,
    every admitted request ok, and no request refused by the request limit. -/
theorem ok_batch_sound (observed : Nat) (authorized : Bool) (admitted ok refused peak limit : Nat)
    (hasServer : Bool) (server : Nat) (ov : Bool) (total budget : Nat)
    (h : classifyBatch observed authorized admitted ok refused peak limit hasServer server ov total budget = 0) :
    observed = 2 ∧ authorized = true ∧ admitted ≠ 0 ∧ peak ≤ limit ∧
      (hasServer = true → peak ≤ server) ∧ ov = false ∧ total ≤ budget ∧
      ok = admitted ∧ refused = 0 := by
  unfold classifyBatch at h
  by_cases hp : h2Confirmed observed authorized = true
  · simp only [hp, Bool.not_true, Bool.false_eq_true, ↓reduceIte] at h
    have hpc := (h2Confirmed_iff observed authorized).1 hp
    by_cases h0 : admitted = 0
    · rw [ite_eq_left h0] at h; omega
    rw [ite_eq_right h0] at h
    by_cases hc : concurrencyRespected peak limit hasServer server = true
    · simp only [hc, Bool.not_true, Bool.false_eq_true, ↓reduceIte] at h
      have hcb := concurrency_bounded peak limit hasServer server hc
      by_cases hb : batchWithinBudget ov total budget = true
      · simp only [hb, Bool.not_true, Bool.false_eq_true, ↓reduceIte] at h
        have hbb := budget_respected ov total budget hb
        by_cases hok : ok = admitted
        · rw [ite_eq_right (by simp [hok])] at h
          by_cases hr : refused = 0
          · exact ⟨hpc.1, hpc.2, h0, hcb.1, hcb.2, hbb.1, hbb.2, hok, hr⟩
          · rw [ite_eq_left hr] at h; omega
        · rw [ite_eq_left hok] at h; omega
      · simp only [hb, Bool.not_false, ↓reduceIte] at h; omega
    · simp only [hc, Bool.not_false, ↓reduceIte] at h; omega
  · simp only [hp, Bool.not_false, ↓reduceIte] at h; omega

/-- A batch observed as HTTP/1.1 is classified protocol_not_h2. -/
theorem http1_batch_rejected (authorized : Bool) (admitted ok refused peak limit : Nat)
    (hasServer : Bool) (server : Nat) (ov : Bool) (total budget : Nat) :
    classifyBatch 1 authorized admitted ok refused peak limit hasServer server ov total budget = 1 := by
  simp [classifyBatch, h2Confirmed]

end CrustNetP1
