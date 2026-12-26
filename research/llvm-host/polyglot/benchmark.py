"""Run from a freshly staged disposable workspace with Makefile and all inputs."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

root = Path.cwd()
leaf = root / 'leaf.zig'
original = leaf.read_bytes()
if b'* 2' not in original: raise ValueError('unexpected fixture')
outputs = ('crust.o','zig.o','cpp.o','polyglot.bin')
if any((root / o).exists() for o in outputs): raise ValueError('stage a fresh workspace')
result = {}

def build(label, expected):
    start = time.perf_counter()
    log = subprocess.run(['make','-j3'],check=True,capture_output=True,text=True)
    elapsed = time.perf_counter()-start
    text = subprocess.check_output(['./polyglot.bin',str(expected)],text=True).strip()
    result[label] = {'seconds':round(elapsed,4),'output':text,'objects':{o:hashlib.sha256((root/o).read_bytes()).hexdigest() for o in outputs},'make_lines':len(log.stdout.splitlines())}

try:
    build('cold',50)
    build('warm',50)
    leaf.write_bytes(original.replace(b'* 2',b'* 3'))
    build('leaf_edit',71)
finally:
    leaf.write_bytes(original)
build('restored',50)
assert result['cold']['objects']==result['warm']['objects']==result['restored']['objects']
for o in ('crust.o','cpp.o'): assert result['cold']['objects'][o]==result['leaf_edit']['objects'][o]
assert result['cold']['objects']['zig.o']!=result['leaf_edit']['objects']['zig.o']
print(json.dumps(result,indent=2))
