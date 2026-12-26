# SPDX-License-Identifier: Apache-2.0
"""Local drivers for the unedited Crust Rust and checked Lean output."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

RUST = """
fn main() {
    for line in std::io::stdin().lines() {
        let [s,t,q,r,x,p,c]: [u64; 7] = line.unwrap().split_whitespace()
            .map(|n| n.parse::<u64>().unwrap()).collect::<Vec<_>>().try_into().unwrap();
        if !admitted(s,t,q,r,p,c).unwrap() {
            println!("domain");
        } else {
            match quote(s,t,q,r,x,p,c) {
                Some(n) => println!("{n}"),
                None => println!("trap"),
            }
        }
    }
}
"""

LEAN = """
def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let [s,t,q,r,x,p,c] := (line.trimAscii.toString.splitOn " ").map String.toNat!
      | throw (IO.userError "bad fixture")
    match Pump.admitted s t q r p c with
    | none => throw (IO.userError "non-u64 input")
    | some false => IO.println "domain"
    | some true =>
      match Pump.quote s t q r x p c with
      | some n => IO.println n
      | none => IO.println "trap"
"""


def replay(rust, lean, inputs):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        rs, model, exe = root / "bench.rs", root / "Bench.lean", root / "bench.exe"
        rs.write_text(rust + RUST, encoding="utf-8", newline="\n")
        model.write_text(lean + LEAN, encoding="utf-8", newline="\n")
        subprocess.run(["rustc", "--edition=2021", "-O", "-Dwarnings", str(rs),
                        "-o", str(exe)], check=True, timeout=90, cwd=root)
        for name, cmd in [("rust", [str(exe)]), ("lean", ["lean", "--run", str(model)])]:
            yield name, subprocess.check_output(cmd, input=inputs, text=True,
                                                cwd=root, timeout=90).splitlines()
