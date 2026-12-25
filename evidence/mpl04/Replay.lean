import Metaplex.Registry

namespace Replay
open Metaplex

def plugin (base : Core.Royalties) (tag : Nat) : Option Core.Royalties :=
  match tag with
  | 0 => none
  | 1 => some base
  | 2 => some { base with ruleSet := [] }
  | _ => some { base with creators := [] }

def royalty (a c p : Nat) : Nat :=
  let asset := { Core.assetWithRoyalties with royalties := plugin Core.assetRoyalties a }
  let col := { Core.sampleCollection with royalties := plugin Core.collectionRoyalties c }
  let program := if p == 1 then Core.allowProgram else Core.outsiderProgram
  if Core.transfer asset (some col) program == .ok then 1 else 0

def collection (m : Nat) : Core.CoreCollection :=
  if m == 1 then Core.sampleCollection
  else { Core.sampleCollection with address := Core.outsiderProgram }

def metadata (i m a : Nat) : Nat :=
  let asset := if i == 1 then { Core.assetWithRoyalties with updateAuthority := .none }
               else Core.assetWithRoyalties
  let role := if a == 1 then Core.collectionAuthority else Core.sampleOwner
  match Core.updateAsset asset (some (collection m)) role "u" with
  | .ok result => if result == { asset with uri := "u" } then 1 else 99
  | .error .immutable => 2
  | .error .notUpdateAuthority => 3
  | _ => 99

def uri := "https://example.com/agent.json"

def once := Registry.mintAndRegister Registry.RegState.empty Core.sampleAssetAddr
  Core.sampleOwner (some Core.sampleCollection) Core.collectionAuthority uri

def identity (d m a b : Nat) : Nat :=
  let role := if a == 1 then Core.collectionAuthority else Core.sampleOwner
  let text := if b == 1 then "" else uri
  let start := if d == 1 then once else Except.ok Registry.RegState.empty
  let result := start.bind fun s =>
    if m == 1 then
      Registry.mintAndRegister s Core.sampleAssetAddr Core.sampleOwner
        (some Core.sampleCollection) role text
    else
      Registry.registerIdentityV1 s Core.assetWithRoyalties (some (collection m)) role text
  match result with
  | .ok s =>
    match s.identities with
    | [row] => if row.asset == Core.sampleAssetAddr && row.owner == Core.sampleOwner &&
                   row.token.isNone && row.uri == uri then 1 else 99
    | _ => 99
  | .error .duplicateIdentity => 2
  | .error .collectionMismatch => 3
  | .error .notAuthority => 4
  | .error .emptyUri => 5
  | _ => 99

def emit : IO Unit := do
  for a in [:4] do
    for c in [:4] do
      for p in [:2] do
        IO.println s!"royalty,{a}{c}{p},{royalty a c p}"
  for i in [:2] do
    for m in [:2] do
      for a in [:2] do
        IO.println s!"metadata,{i}{m}{a},{metadata i m a}"
        for b in [:2] do
          IO.println s!"identity,{i}{m}{a}{b},{identity i m a b}"

#eval emit
end Replay
