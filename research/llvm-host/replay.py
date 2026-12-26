"""Deterministic bounded differential plus clean reproducibility evidence."""
import ctypes
import hashlib
import json
import random
import subprocess
import tempfile
from pathlib import Path
from compiler.interp import load_module, call, CrustTrap
from importlib import import_module

lower = import_module('research.llvm-host.lower').lower
compile_object = import_module('research.llvm-host.compile_host').compile_object
ROOT=Path(__file__).resolve().parent

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def run():
    source=(ROOT/'checked_add.crust').read_text(); ir=lower(source).encode(); ref=load_module(source)
    rng=random.Random(20261225); maximum=2**64-1
    edges=[0,1,2,2**32-1,2**32,2**63-1,2**63,maximum-1,maximum]
    cases=[(a,b) for a in edges for b in edges]+[(rng.randrange(maximum+1),rng.randrange(maximum+1)) for _ in range(10000)]
    result={'schema':'crust/llvm-host-experiment/v1','scope':'local synthetic checked-add host ABI; finite differential, not proof','cases':len(cases),'source_sha256':sha(ROOT/'checked_add.crust'),'ir_sha256':hashlib.sha256(ir).hexdigest(),'optimizations':{}}
    with tempfile.TemporaryDirectory() as temp:
        temp=Path(temp)
        for opt in ['O0','O3']:
            objects=[]
            for build in range(2):
                work=temp/f'{opt}-{build}';work.mkdir(); obj=work/'checked.o';compile_object(ir,obj,opt);objects.append(obj)
            assert sha(objects[0])==sha(objects[1])
            so=temp/f'{opt}.so';subprocess.run(['gcc','-shared','-o',str(so),str(objects[0])],check=True)
            dll=ctypes.CDLL(str(so)); fn=dll.crust_checked_add;fn.argtypes=[ctypes.c_uint64,ctypes.c_uint64,ctypes.POINTER(ctypes.c_uint64)];fn.restype=ctypes.c_int
            traps=0
            for a,b in cases:
                output=ctypes.c_uint64(12345);status=fn(a,b,ctypes.byref(output))
                try: expected=call(ref,'checked_add',a,b)
                except CrustTrap:
                    traps+=1;assert status==1 and output.value==12345
                else: assert status==0 and output.value==expected
            binary=temp/f'{opt}-cpp';subprocess.run(['g++','-std=c++17','-O3',str(ROOT/'host.cc'),str(objects[0]),'-o',str(binary)],check=True)
            subprocess.run([str(binary)],check=True,capture_output=True)
            result['optimizations'][opt]={'object_sha256':sha(objects[0]),'object_bytes':objects[0].stat().st_size,'clean_builds_equal':True,'cases':len(cases),'traps':traps,'mismatches':0,'cpp_host_pass':True}
    for source in ['fn checked_add(a:u64,b:u64)->u64 { a-b }','fn checked_add(a:u64,b:u64)->u64 { a*b }']:
        try: lower(source)
        except ValueError: pass
        else: raise AssertionError('unsupported module compiled')
    result['unsupported_source_refusals']=2
    print(json.dumps(result,indent=2,sort_keys=True))

if __name__=='__main__':run()
