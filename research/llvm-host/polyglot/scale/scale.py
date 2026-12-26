"""Deterministic synthetic host ThinLTO scaling; not representative production code."""
import argparse, ctypes as C, hashlib, json, os, random, subprocess, sys, tempfile, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

HERE=Path(__file__).resolve().parent
HOST=HERE.parent.parent
REPO=HOST.parents[1]
MASK=(1<<64)-1
TARGET='x86_64-linux-gnu'

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def verify(lib, steps, shards, seed):
    d=C.CDLL(str(lib)); f=d.scale_fold
    f.argtypes=[C.c_uint32,C.c_uint64,C.POINTER(C.c_uint64)]
    f.restype=C.c_int
    rng=random.Random(seed)
    operations=[[(rng.getrandbits(64),rng.getrandbits(64)) for _ in range(steps)] for _ in range(shards)]
    samples=[(0,0),(1,0),(2**32-1,0),(21,MASK)]
    samples += [(rng.getrandbits(32),rng.getrandbits(64)) for _ in range(32)]
    trapped=0
    for x,y in samples:
        a=2*x+y
        out=C.c_uint64(0xA5A5A5A5A5A5A5A5)
        status=f(x,y,C.byref(out))
        if a>MASK:
            assert (status,out.value)==(1,0xA5A5A5A5A5A5A5A5)
            trapped+=1
        else:
            for shard in operations:
                for k,m in shard:
                    a=((a^k)+m)&MASK
            assert (status,out.value)==(0,a),(x,y,status,out.value,a)
    return {'cases':len(samples),'traps':trapped}

def run(root,zig,steps,shards,seed,jobs):
    root.mkdir()
    cache=root/'thin-cache'; cache.mkdir()
    env={'PATH':'/usr/bin:/bin','HOME':str(root),'LC_ALL':'C','TZ':'UTC','SOURCE_DATE_EPOCH':'0',
         'PYTHONPATH':str(REPO),'ZIG_GLOBAL_CACHE_DIR':str(root/'global'),'ZIG_LOCAL_CACHE_DIR':str(root/'local')}
    def call(*args):
        subprocess.run([str(a) for a in args],cwd=root,env=env,check=True,capture_output=True)
    call(sys.executable,HOST/'lower.py',HOST/'checked_add.crust','crust.ll')
    (root/'leaf.zig').write_bytes((HERE.parent/'leaf.zig').read_bytes())
    call(zig,'build-obj','leaf.zig','-target',TARGET,'-mcpu','baseline','-O','ReleaseFast','-fPIC','-fstrip','-fno-emit-bin','-femit-llvm-ir=leaf.ll')
    rng=random.Random(seed)
    names=[]
    for i in range(shards):
        name=f'shard_{i:03d}'; names.append(name)
        lines=[f'extern "C" unsigned long long {name}(unsigned long long x) {{']
        for _ in range(steps):
            k,m=rng.getrandbits(64),rng.getrandbits(64)
            lines.append(f'  x = (x ^ {k}ULL) + {m}ULL;')
        lines+=['  return x;', '}']
        (root/(name+'.cc')).write_text('\n'.join(lines)+'\n')
    driver=['using u64=unsigned long long;', 'extern "C" int crust_checked_add(u64,u64,u64*);','extern "C" u64 zig_twice(unsigned int);']
    driver += [f'extern "C" u64 {n}(u64);' for n in names]
    driver += ['extern "C" int scale_fold(unsigned int x,u64 y,u64* out) {','  u64 v=0;','  if (crust_checked_add(zig_twice(x),y,&v)) return 1;']
    driver += [f'  v={n}(v);' for n in names]
    driver += ['  *out=v; return 0;', '}']
    (root/'driver.cc').write_text('\n'.join(driver)+'\n')
    sources=['crust.ll','leaf.ll','driver.cc']+[n+'.cc' for n in names]
    objects=[Path(s).stem+'.bc' for s in sources]
    def compile_one(pair):
        src, obj=pair
        call(zig,'cc' if src.endswith('.ll') else 'c++','-target',TARGET,'-O3','-flto=thin','-fPIC','-g0','-c',src,'-o',obj)
    def cache_keys():
        return set(p.name for p in cache.glob('llvmcache-*'))
    def link(label,check_seed):
        before=cache_keys(); t=time.perf_counter()
        call(zig,'ld.lld','-m','elf_x86_64','-shared','--strip-debug',f'--threads={jobs}',f'--thinlto-jobs={jobs}','--thinlto-cache-dir=thin-cache',*objects,'-o','scale.so')
        elapsed=time.perf_counter()-t
        rr=json.loads(subprocess.check_output([sys.executable,str(HERE/'scale.py'),'--check',str(root/'scale.so'),str(steps),str(shards),str(check_seed)],text=True))
        return {'link_seconds':round(elapsed,4),'cache_new':len(cache_keys()-before),'cache_total':len(cache_keys()),
                'sha256':sha(root/'scale.so'),'bytes':(root/'scale.so').stat().st_size,'object_hashes':{o:sha(root/o) for o in objects},**rr}
    t=time.perf_counter()
    with ThreadPoolExecutor(max_workers=jobs) as pool:list(pool.map(compile_one,zip(sources,objects)))
    compilation=time.perf_counter()-t
    first=link('first',seed); repeat=link('repeat',seed)
    assert first['sha256']==repeat['sha256'] and repeat['cache_new']==0
    # Edit a single shard's first actual arithmetic statement, then restore it.
    # Reuse original reference through an algebraically neutral expression, so correctness can be checked identically.
    leaf=names[0]+'.cc'; original=(root/leaf).read_text()
    # Make a semantic-preserving source edit with a distinct function attribute; LLVM may optimize it identically.
    changed=original.replace('extern "C" unsigned','extern "C" __attribute__((noinline)) unsigned',1)
    (root/leaf).write_text(changed)
    t=time.perf_counter();compile_one((leaf,names[0]+'.bc')); edit_compile=time.perf_counter()-t
    edit=link('edit',seed)
    (root/leaf).write_text(original);compile_one((leaf,names[0]+'.bc'))
    restored=link('restore',seed)
    assert first['object_hashes']==restored['object_hashes'] and first['sha256']==restored['sha256']
    assert all(first['object_hashes'][o]==edit['object_hashes'][o] for o in objects if o!=names[0]+'.bc')
    return {'shards':shards,'generated_arithmetic_statements':steps*shards,
            'generated_cpp_lines':sum(len((root/s).read_text().splitlines()) for s in sources if s.endswith('.cc')),
            'compile_seconds':round(compilation,4),'edit_compile_seconds':round(edit_compile,4),
            'first':first,'repeat':repeat,'edit':edit,'restored':restored}

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--check':
        print(json.dumps(verify(Path(sys.argv[2]),*map(int,sys.argv[3:]))));sys.exit(0)
    p=argparse.ArgumentParser();p.add_argument('--zig',required=True,type=Path);p.add_argument('--steps',type=int,default=1024);p.add_argument('--shards',type=int,default=10);p.add_argument('--jobs',type=int,default=4);p.add_argument('--work-root',type=Path,default=None)
    a=p.parse_args()
    if not 1<=a.shards<=128 or not 1<=a.steps<=10000 or not 1<=a.jobs<=8: p.error('bounded synthetic workload')
    z=a.zig.resolve(); assert subprocess.check_output([str(z),'version'],text=True).strip()=='0.15.2'
    with tempfile.TemporaryDirectory(prefix='crust-lto-scale-',dir=a.work_root) as d:
        print(json.dumps({'zig_sha256':sha(z),'target':TARGET,'seed':20261225,'jobs':a.jobs, 'result':run(Path(d)/'build',z,a.steps,a.shards,20261225,a.jobs)},indent=2))
