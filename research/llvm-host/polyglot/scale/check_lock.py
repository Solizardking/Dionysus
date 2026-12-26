"""Check locally supplied, official tool artifacts before experiments; no download or install."""
import argparse, hashlib, json
from pathlib import Path

p=argparse.ArgumentParser()
for flag in ('zig-archive','zig-binary','bazel-binary','compiler-archive'):
    p.add_argument('--'+flag,required=True,type=Path)
a=p.parse_args()
lock=json.loads(Path(__file__).with_name('toolchain-lock.json').read_text())
for name,path in vars(a).items():
    with path.open('rb') as f: actual=hashlib.file_digest(f,'sha256').hexdigest()
    expected=lock[name+'_sha256']
    if actual!=expected: raise SystemExit(f'{name}: mismatch')
    print(f'{name}: SHA-256 matches')
print('Artifact pins pass; host runtime closure remains partial.')
