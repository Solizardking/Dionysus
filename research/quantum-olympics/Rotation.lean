/-
Rotation of an account's signing key, with a waiting period and a recovery key.

A model with numbers in place of keys. It says nothing about any signature scheme, any deployed
program, or how keys are stored. "Signed by k" is an assumption the caller supplies.
-/
namespace QuantumOlympics

structure State where
  active : Nat
  retired : List Nat
  version : Nat
  pending : Option (Nat × Nat)   -- the next key, and when it may take over
  now : Nat
deriving DecidableEq, Repr

inductive Op where
  | act (signer version : Nat)      -- use the account
  | propose (signer next : Nat)     -- ask for a new key: the active or the recovery key may
  | cancel (signer : Nat)           -- only the active key may
  | finalize                        -- anyone, once the wait is over
  | tick (by_ : Nat)                -- time passes

/-- `recovery` and `delay` are fixed when the account is made. `none` means refused. -/
def step (recovery delay : Nat) (s : State) : Op → Option State
  | .act k v => if k = s.active ∧ v = s.version then some s else none
  | .propose k next =>
      if (k = s.active ∨ k = recovery) ∧ s.pending = none ∧ next ≠ s.active ∧ next ∉ s.retired then
        some { s with pending := some (next, s.now + delay) }
      else none
  | .cancel k => if k = s.active then some { s with pending := none } else none
  | .finalize =>
      match s.pending with
      | some (next, ready) =>
          if ready ≤ s.now then
            some { s with active := next, retired := s.active :: s.retired,
                          version := s.version + 1, pending := none }
          else none
      | none => none
  | .tick n => some { s with now := s.now + n }

/-- Any number of accepted steps. -/
inductive Reach (recovery delay : Nat) (s : State) : State → Prop where
  | refl : Reach recovery delay s s
  | next {t u op} : Reach recovery delay s t → step recovery delay t op = some u → Reach recovery delay s u

/-- The active key and the waiting key are never retired ones. -/
def Good (s : State) : Prop :=
  s.active ∉ s.retired ∧ ∀ k r, s.pending = some (k, r) → k ≠ s.active ∧ k ∉ s.retired

/-- Only the active key uses the account, and only with the current version. -/
theorem act_needs_active_key {r d k v s t} (h : step r d s (.act k v) = some t) :
    k = s.active ∧ v = s.version := by
  simp only [step] at h; split at h
  · assumption
  · cases h

/-- The recovery key cannot use the account while another key is active. -/
theorem recovery_key_cannot_act {r d v s} (h : r ≠ s.active) : step r d s (.act r v) = none := by
  simp [step, h]

/-- The active key can always stop a change that has not taken effect. -/
theorem active_key_can_cancel {r d s} :
    step r d s (.cancel s.active) = some { s with pending := none } := by simp [step]

/-- What one accepted step can do. -/
theorem step_effect {r d op s t} (h : step r d s op = some t) (g : Good s) :
    Good t ∧ s.now ≤ t.now ∧
    ((t.active = s.active ∧ t.retired = s.retired ∧ t.version = s.version ∧
        (t.pending = s.pending ∨ t.pending = none ∨ ∃ k, t.pending = some (k, s.now + d))) ∨
     (∃ k q, s.pending = some (k, q) ∧ q ≤ s.now ∧ t.active = k ∧ t.now = s.now ∧
        t.retired = s.active :: s.retired ∧ t.version = s.version + 1 ∧ t.pending = none)) := by
  obtain ⟨ga, gp⟩ := g
  cases op with
  | act k v =>
      simp only [step] at h; split at h
      · cases h; exact ⟨⟨ga, gp⟩, Nat.le_refl _, .inl ⟨rfl, rfl, rfl, .inl rfl⟩⟩
      · cases h
  | propose k next =>
      simp only [step] at h; split at h
      · rename_i c; cases h
        refine ⟨⟨ga, ?_⟩, Nat.le_refl _, .inl ⟨rfl, rfl, rfl, .inr (.inr ⟨next, rfl⟩)⟩⟩
        intro k' r' e; cases e; exact ⟨c.2.2.1, c.2.2.2⟩
      · cases h
  | cancel k =>
      simp only [step] at h; split at h
      · cases h
        exact ⟨⟨ga, by intro _ _ e; cases e⟩, Nat.le_refl _, .inl ⟨rfl, rfl, rfl, .inr (.inl rfl)⟩⟩
      · cases h
  | finalize =>
      simp only [step] at h; split at h
      · rename_i next ready e
        split at h
        · rename_i due; cases h
          have w := gp next ready e
          refine ⟨⟨?_, by intro _ _ e'; cases e'⟩, Nat.le_refl _,
            .inr ⟨next, ready, e, due, rfl, rfl, rfl, rfl, rfl⟩⟩
          simp [w.1, w.2]
        · cases h
      · cases h
  | tick n =>
      simp only [step] at h; cases h
      exact ⟨⟨ga, gp⟩, Nat.le_add_right _ _, .inl ⟨rfl, rfl, rfl, .inl rfl⟩⟩

theorem reach_good {r d s t} (h : Reach r d s t) (g : Good s) : Good t := by
  induction h with
  | refl => exact g
  | next _ e ih => exact (step_effect e ih).1

theorem retired_stays {r d s t k} (h : Reach r d s t) (g : Good s) (m : k ∈ s.retired) : k ∈ t.retired := by
  induction h with
  | refl => exact m
  | next p e ih =>
      rcases (step_effect e (reach_good p g)).2.2 with ⟨_, q, _⟩ | ⟨_, _, _, _, _, _, q, _⟩
      · rw [q]; exact ih
      · rw [q]; exact List.mem_cons_of_mem _ ih

/-- A retired key never uses the account again, whatever happens next. -/
theorem retired_key_never_acts {r d s t k v} (h : Reach r d s t) (g : Good s) (m : k ∈ s.retired) :
    step r d t (.act k v) = none := by
  have n : k ≠ t.active := fun e => (reach_good h g).1 (e ▸ retired_stays h g m)
  simp [step, n]

theorem version_grows {r d s t} (h : Reach r d s t) (g : Good s) :
    s.version ≤ t.version ∧ (t.active ≠ s.active → s.version < t.version) := by
  induction h with
  | refl => exact ⟨Nat.le_refl _, fun n => absurd rfl n⟩
  | next p e ih =>
      rcases (step_effect e (reach_good p g)).2.2 with ⟨a, _, v, _⟩ | ⟨_, _, _, _, _, _, _, v, _⟩
      · rw [a, v]; exact ih
      · exact ⟨by omega, fun _ => by omega⟩

/-- An approval made before a key change is refused after it, for every signer. -/
theorem old_approval_refused {r d s t k} (h : Reach r d s t) (g : Good s) (c : t.active ≠ s.active) :
    step r d t (.act k s.version) = none := by
  have := (version_grows h g).2 c
  simp only [step]; split
  · omega
  · rfl

/-- From a state with nothing pending, no key change lands before the full wait has passed. -/
theorem change_waits {r d s t} (h : Reach r d s t) (g : Good s) (p0 : s.pending = none)
    (c : t.active ≠ s.active) : s.now + d ≤ t.now := by
  have key : s.now ≤ t.now ∧ (∀ k q, t.pending = some (k, q) → s.now + d ≤ q) ∧
      (t.active ≠ s.active → s.now + d ≤ t.now) := by
    clear c
    induction h with
    | refl => exact ⟨Nat.le_refl _, by simp [p0], fun n => absurd rfl n⟩
    | next p e ih =>
        obtain ⟨i1, i2, i3⟩ := ih
        have ⟨_, m, w⟩ := step_effect e (reach_good p g)
        rcases w with ⟨a, _, _, q⟩ | ⟨k, q, e1, due, _, n, _, _, z⟩
        · refine ⟨by omega, ?_, fun n => by have := i3 (a ▸ n); omega⟩
          intro k' q' e'
          rcases q with q | q | ⟨_, q⟩
          · exact i2 k' q' (q ▸ e')
          · rw [q] at e'; cases e'
          · rw [q] at e'; cases e'; omega
        · have := i2 k q e1
          exact ⟨by omega, by simp [z], fun _ => by omega⟩
  exact key.2.2 c

/-! ## Broken variants: each missing rule breaks a result above -/

def start : State := { active := 1, retired := [], version := 0, pending := none, now := 0 }

def run (f : State → Op → Option State) (s : State) (ops : List Op) : Option State := ops.foldlM f s

/-- Without the check on retired keys. -/
def noRetiredCheck (recovery delay : Nat) (s : State) : Op → Option State
  | .propose k next =>
      if (k = s.active ∨ k = recovery) ∧ s.pending = none then
        some { s with pending := some (next, s.now + delay) } else none
  | op => step recovery delay s op

/-- Without the wait. -/
def noWait (recovery delay : Nat) (s : State) : Op → Option State
  | .finalize => step recovery delay { s with now := s.now + delay } .finalize
  | op => step recovery delay s op

def comeback : List Op := [.propose 1 2, .tick 10, .finalize, .propose 9 1, .tick 10, .finalize, .act 1 2]
def rush : List Op := [.propose 9 2, .finalize, .act 2 1]

example : (run (noRetiredCheck 9 10) start comeback).isSome = true := by decide
example : run (step 9 10) start comeback = none := by decide
example : (run (noWait 9 10) start rush).isSome = true := by decide
example : run (step 9 10) start rush = none := by decide
/-- The rules still allow an honest change of key. -/
example : (run (step 9 10) start [.propose 1 2, .tick 10, .finalize, .act 2 1]).isSome = true := by decide

#print axioms act_needs_active_key
#print axioms recovery_key_cannot_act
#print axioms active_key_can_cancel
#print axioms retired_key_never_acts
#print axioms old_approval_refused
#print axioms change_waits
end QuantumOlympics
