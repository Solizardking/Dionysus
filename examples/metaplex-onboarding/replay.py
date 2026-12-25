# SPDX-License-Identifier: Apache-2.0
"""Show a fictional profile and a two-field local receipt side by side."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # Use the compiler in this checkout.

from compiler import interp


def replay(name):
    module = interp.load_module((HERE / "profile.crust").read_text(encoding="utf-8"))
    label = interp.call(module, "profile_name", name == "Moss")
    original = (label, interp.call(module, "capability", False))
    edited = (label, interp.call(module, "capability", True))

    # Tuples are immutable. Editing the profile leaves the old receipt intact.
    rows = [
        ("create", original, original),
        ("edit", edited, original),
        ("refresh", edited, edited),
    ]
    for step, profile, receipt in rows:
        match = interp.call(module, "matches", *profile, *receipt)
        if match is not (profile == receipt):
            raise ValueError(f"{step}: Crust disagrees with the local tuple comparison")
        result = "MATCH" if match else "MISMATCH"
        yield (f"{step}: profile={profile[0]}/{profile[1]} "
               f"receipt={receipt[0]}/{receipt[1]} -> {result}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", choices=("Pip", "Moss"), default="Pip")
    for row in replay(parser.parse_args().name):
        print(row)
