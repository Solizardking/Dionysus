# SPDX-License-Identifier: Apache-2.0
"""Run only the pinned public SDK arithmetic, locally, from supplied archives."""
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory

# 1-indexed, inclusive ranges in the exact npm tarballs. No source rewriting.
BN = "6c776e2fc33ea1eb38dd3d03cb532d27b4abcedc527c7f67961a323d0054cede"
VERSIONS = {
    "4.1.0": (
        "5c0af15764468ac4c6fa6aaada9653d97eff1ea3532b62bc60da451354faacfb",
        {"fees": [(8, 8), (57, 89), (104, 141), (144, 180), (254, 260)],
         "bondingCurve": [(444, 485), (499, 575), (587, 691)]}),
    "4.3.2": (
        "4460d9df557ffd509eb41470264605ba1f7ab5f5253b1401ba3837f0a32de0ad",
        {"fees": [(13, 15), (64, 95), (110, 147), (150, 186), (260, 266)],
         "transferFee": [(25, 25), (32, 52), (60, 76)],
         "bondingCurve": [(449, 490), (508, 588), (603, 669), (676, 719)]}),
}

# The only identity test reached is "is the creator absent?". A local
# marker selects the present branch. Rates, including zero, are inputs.
PREAMBLE = """
import BN from "./bn.cjs";
import {readFileSync} from "node:fs";
const PublicKey = {default: {equals: value => value === null}};
"""
RUN = r"""
const paths = [getBuyTokenAmountFromSolAmount, getBuySolAmountFromTokenAmount,
               getSellSolAmountFromTokenAmount];
for (const line of readFileSync(0, "utf8").trim().split("\n")) {
  const [side, t, q, r, x, p, c] = line.trim().split(" ");
  const result = paths[side]({
    global: {feeBasisPoints: new BN(p), creatorFeeBasisPoints: new BN(c),
             creatorFeeConfigurable: false},
    feeConfig: null, mintSupply: new BN(t), amount: new BN(x), quoteTransferFee: null,
    bondingCurve: {virtualTokenReserves: new BN(t), virtualQuoteReserves: new BN(q),
                   realTokenReserves: new BN(r), creator: "present", isMayhemMode: false}
  });
  console.log(result.toString(10));
}
"""


def archive(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"archive hash mismatch: {path.name}")
    return tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")


def replay(directory, inputs):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        with archive(directory / "bn.js-5.2.2.tgz", BN) as bn:
            (root / "bn.cjs").write_bytes(bn.extractfile("package/lib/bn.js").read())
        for version, (digest, ranges) in VERSIONS.items():
            parts = [PREAMBLE]
            with archive(directory / f"pump-sdk-{version}.tgz", digest) as package:
                for file, segments in ranges.items():
                    text = package.extractfile(f"package/src/{file}.ts").read().decode()
                    lines = text.splitlines()
                    for start, end in segments:
                        parts.extend(lines[start-1:end])
            script = root / "offline.mts"
            script.write_text("\n".join([*parts, RUN]), encoding="utf-8", newline="\n")
            yield version, subprocess.check_output(
                ["node", "--permission", f"--allow-fs-read={root}", str(script)],
                input=inputs, cwd=root, text=True, timeout=30).splitlines()
