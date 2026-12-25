"""Offline replay of pinned sources. Supply an existing Lean reference checkout."""
import hashlib
import itertools
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PIN = "01de75c4e38da754983e1436c971552eda28b238"
TREE = "c8152a5c2c660a5be1d07236c2960c6a608246ef"
SMOKE = {
    ("royalty", "111"): (27, 1), ("royalty", "110"): (29, 0),
    ("metadata", "011"): (33, 1), ("metadata", "010"): (35, 3),
    ("identity", "0110"): (44, 1), ("identity", "1110"): (45, 2),
    ("identity", "0100"): (51, 4),
}


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args],
                                   env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})


def native():
    if git(ROOT, "rev-parse", "HEAD:compiler").decode().strip() != TREE:
        raise ValueError("use the pinned compiler checkout")
    if git(ROOT, "status", "--porcelain", "--", "compiler"):
        raise ValueError("dirty compiler")
    sys.path.insert(0, str(ROOT))
    from compiler.interp import call, load_module
    module = load_module((HERE / "slice.crust").read_text(encoding="utf8"))
    outputs = {}
    for name, widths in [("royalty", (4, 4, 2)), ("metadata", (2, 2, 2)),
                         ("identity", (2, 2, 2, 2))]:
        for digits in itertools.product(*map(range, widths)):
            args = [bool(n) if width == 2 else n for n, width in zip(digits, widths)]
            outputs[name, "".join(map(str, digits))] = call(module, name, *args)
    return outputs


def reference(repo, folder):
    lean = shutil.which("lean")
    if not lean:
        raise RuntimeError("Lean 4.36.0 required on PATH")
    env = {**os.environ, "LEAN_PATH": str(folder), "ELAN_TOOLCHAIN": "leanprover/lean4:v4.36.0"}

    def run(*args):
        p = subprocess.run([lean, *args], cwd=folder, env=env, capture_output=True,
                           encoding="utf8", timeout=120)
        if p.returncode:
            raise RuntimeError(p.stdout + p.stderr)
        return p.stdout

    if "version 4.36.0," not in run("--version"):
        raise ValueError("expected Lean 4.36.0")
    (folder / "Metaplex").mkdir()
    for name in ["Core", "Registry", "Smoke"]:
        path = f"Metaplex/{name}.lean"
        raw = git(repo, "show", f"{PIN}:{path}")
        print(hashlib.sha256(raw).hexdigest(), path, file=sys.stderr)
        if name == "Smoke":
            lines = raw.decode().splitlines()
            # Only import Core and Registry. Keep the namespace, helper and seven examples.
            subset = lines[:3] + lines[13:21] + lines[25:53] + ["end Metaplex.Smoke"]
            (folder / "Selected.lean").write_text("\n".join(subset)+"\n", encoding="utf8")
            run("Selected.lean")
        else:
            (folder / path).write_bytes(raw)
            run("-o", f"Metaplex/{name}.olean", path)
    shutil.copyfile(HERE / "Replay.lean", folder / "Replay.lean")
    out = {}
    for line in run("Replay.lean").splitlines():
        if line.startswith(("royalty,", "identity,", "metadata,")):
            name, digits, result = line.split(",")
            if (name, digits) in out:
                raise ValueError("duplicate result: " + line)
            out[name, digits] = int(result)
    return out


def compare(left, right):
    if len(left) != 56 or left.keys() != right.keys():
        raise ValueError("unexpected coverage", left.keys() ^ right.keys())
    rows = ["family,input,smoke_line,lean,crust"]
    for key in sorted(left):
        line, expected = SMOKE.get(key, ("", left[key]))
        if left[key] == 99 or left[key] != expected or left[key] != right[key]:
            raise ValueError(key, expected, left[key], right[key])
        rows.append(f"{key[0]},{key[1]},{line},{left[key]},{right[key]}")
    return ("\n".join(rows)+"\n").encode()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        rows = compare(reference(Path(sys.argv[1]).resolve(), Path(tmp)), native())
    if sys.argv[2:] == ["--emit"]:
        sys.stdout.buffer.write(rows)
    elif (HERE / "observed.csv").read_bytes() != rows:
        raise ValueError("observations differ from receipt")
    else:
        print("7 selected Lean examples checked; 7 fixture pairs + 49 extensions matched")
