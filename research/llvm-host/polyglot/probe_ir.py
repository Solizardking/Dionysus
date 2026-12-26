"""Check native LLVM readers against actual Zig IR/bitcode, no execution."""
import ctypes as C
import json
from pathlib import Path
import sys

def inspect(library, path, textual):
    llvm=C.CDLL(library);p,s,i=C.c_void_p,C.c_char_p,C.c_int
    def api(n,r,*args):
        f=getattr(llvm,n);f.restype=r;f.argtypes=args;return f
    ctx=api('LLVMContextCreate',p)(); raw=path.read_bytes()
    buf=api('LLVMCreateMemoryBufferWithMemoryRangeCopy',p,s,C.c_size_t,s)(raw,len(raw),b'leaf')
    module,err=p(),s()
    method='LLVMParseIRInContext' if textual else 'LLVMParseBitcodeInContext'
    status=api(method,i,p,p,C.POINTER(p),C.POINTER(s))(ctx,buf,C.byref(module),C.byref(err))
    if status: return {'parse':False,'detail':err.value.decode().splitlines()[0] if err.value else 'unknown'}
    verdict=api('LLVMVerifyModule',i,p,i,C.POINTER(s))(module,2,C.byref(err))
    return {'parse':True,'structural_verify':verdict==0}

if __name__ == '__main__':
    root=Path(sys.argv[1]); result={}
    for lib in ('libLLVM-17.so','libLLVM.so.19.1'):
        result[lib]={kind:inspect(lib,root/filename,kind=='text') for kind,filename in [('text','leaf.ll'),('bitcode','leaf.bc')]}
    print(json.dumps(result,indent=2))
