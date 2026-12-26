"""Synthetic host-only shared ThinLTO experiment. Requires pinned Zig 0.15.2."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
HOST = HERE.parent.parent
REPO = HOST.parents[1]
MAX = (1 << 64) - 1
TARGET = 'x86_64-linux-gnu'

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verify(path, factor):
    # Each check runs in a fresh process so dlopen cannot reuse a previous build.
    lib = C.CDLL(str(path.resolve()))
    f = lib.compose
    f.argtypes = [C.c_uint32, C.c_uint64, C.POINTER(C.c_uint64)]
    f.restype = C.c_int
    pairs = [(x, y) for x in (0, 1, 21, (1 << 32)-1)
             for y in (0, 1, 8, MAX, MAX - factor*x, max(0, MAX-factor*x+1)) if y <= MAX]
    rng = random.Random(20261225)
    for _ in range(10000):
        x = rng.getrandbits(32)
        y = rng.choice([rng.getrandbits(64), MAX-rng.randrange(1 << 35)])
        pairs.append((x,y))
    traps = 0
    for x,y in pairs:
        output = C.c_uint64(0xA5A5A5A5A5A5A5A5)
        value = factor*x+y
        expected = (1, output.value) if value > MAX else (0, value)
        actual = f(x,y,C.byref(output))
        assert (actual,output.value) == expected, (x,y,actual,output.value,expected)
        traps += actual
    return {'cases':len(pairs),'traps':traps}

def run(zig, root, opt):
    root.mkdir()
    for name, source in [('leaf.zig', HERE.parent/'leaf.zig'), ('combine.cc', HERE/'combine.cc')]:
        shutil.copyfile(source,root/name)
    env = dict(os.environ, PYTHONPATH=str(REPO), ZIG_GLOBAL_CACHE_DIR=str(root/'global'),
               ZIG_LOCAL_CACHE_DIR=str(root/'local'))
    def cmd(*args):
        subprocess.run([str(x) for x in args], cwd=root, env=env, check=True, capture_output=True)
    cmd(sys.executable,HOST/'lower.py',HOST/'checked_add.crust','crust.ll')
    cache = root/'thin-cache'; cache.mkdir()
    def snapshot():
        return {p.name:digest(p) for p in sorted(cache.glob('llvmcache-*'))}
    def compile_leaf():
        cmd(zig,'build-obj','leaf.zig','-target',TARGET,'-mcpu','baseline','-O','ReleaseFast',
            '-fPIC','-fstrip','-fno-emit-bin','-femit-llvm-ir=leaf.ll')
        cmd(zig,'cc','-target',TARGET,'-O'+opt,'-flto=thin','-fPIC','-g0','-c','leaf.ll','-o','leaf.bc')
    for name, lang, src in [('crust','cc','crust.ll'),('combine','c++','combine.cc')]:
        cmd(zig,lang,'-target',TARGET,'-O'+opt,'-flto=thin','-fPIC','-g0','-c',src,'-o',name+'.bc')
    compile_leaf()
    def link(label, factor):
        before = snapshot()
        t = time.perf_counter()
        cmd(zig,'ld.lld','-m','elf_x86_64','-shared','--strip-debug','--thinlto-cache-dir=thin-cache',
            'crust.bc','leaf.bc','combine.bc','-o','shared.so')
        seconds = time.perf_counter()-t
        after = snapshot()
        receipt = json.loads(subprocess.check_output(
            [sys.executable,str(HERE/'replay.py'),'--check',str(root/'shared.so'),str(factor)],text=True))
        return {'seconds':round(seconds,6),'cache_new':len(after.keys()-before.keys()),
                'cache_retained':len(after.keys()&before.keys()),'cache_total':len(after),
                'cache_hashes':after,'artifact_hashes':{x:digest(root/x) for x in
                    ('crust.bc','leaf.bc','combine.bc','shared.so')},
                'shared_bytes':(root/'shared.so').stat().st_size, **receipt}
    out = {'first':link('first',2),'repeat':link('repeat',2)}
    source = root/'leaf.zig'; original = source.read_bytes()
    source.write_bytes(original.replace(b'* 2',b'* 3')); compile_leaf()
    out['edit'] = link('edit',3)
    source.write_bytes(original); compile_leaf()
    out['restore'] = link('restore',2)
    assert out['first']['artifact_hashes']==out['repeat']['artifact_hashes']==out['restore']['artifact_hashes']
    assert out['first']['artifact_hashes']['leaf.bc']!=out['edit']['artifact_hashes']['leaf.bc']
    assert out['first']['artifact_hashes']['crust.bc']==out['edit']['artifact_hashes']['crust.bc']
    assert out['first']['artifact_hashes']['combine.bc']==out['edit']['artifact_hashes']['combine.bc']
    assert out['repeat']['cache_new']==0 and out['restore']['cache_new']==0
    assert out['edit']['cache_new']>0
    return out

if __name__ == '__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--check':
        print(json.dumps(verify(Path(sys.argv[2]),int(sys.argv[3])))); sys.exit(0)
    p=argparse.ArgumentParser()
    p.add_argument('--zig',required=True,type=Path)
    args=p.parse_args(); zig=args.zig.resolve()
    assert subprocess.check_output([str(zig),'version'],text=True).strip()=='0.15.2'
    with tempfile.TemporaryDirectory(prefix='crust-thinlto-') as d:
        root=Path(d)
        results={}
        for opt in ('0','3'):
            a=run(zig,root/('a'+opt),opt)
            b=run(zig,root/('b'+opt),opt)
            assert a['first']['artifact_hashes']==b['first']['artifact_hashes'],opt
            results['O'+opt]={'first_workspace':a,'second_workspace':b,'cross_path_identical':True}
        print(json.dumps({'zig':'0.15.2','zig_sha256':digest(zig),'target':TARGET,
                          'clang_version':subprocess.check_output([str(zig),'cc','--version'],text=True).splitlines()[0],
                          'lld_version':subprocess.check_output([str(zig),'ld.lld','--version'],text=True).strip(),
                          'results':results},indent=2))
