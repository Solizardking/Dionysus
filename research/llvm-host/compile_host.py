"""Local LLVM 17 C API experiment; Linux x86_64 only. No third-party tools installed."""
import ctypes as C
from pathlib import Path
import sys


def compile_object(ir: bytes, destination: Path, opt: str = 'O3'):
    llvm = C.CDLL('libLLVM-17.so')
    p, s, i = C.c_void_p, C.c_char_p, C.c_int
    def api(name, result, *args):
        fn = getattr(llvm, name); fn.restype = result; fn.argtypes = list(args); return fn
    for component in ('TargetInfo','Target','TargetMC','AsmPrinter'):
        api('LLVMInitializeX86'+component, None)()
    ctx = api('LLVMContextCreate',p)()
    buf = api('LLVMCreateMemoryBufferWithMemoryRangeCopy',p,s,C.c_size_t,s)(ir,len(ir),b'crust')
    mod, err, target = p(), s(), p()
    def require(status):
        if status: raise RuntimeError(err.value.decode() if err.value else 'LLVM failure')
    require(api('LLVMParseIRInContext',i,p,p,C.POINTER(p),C.POINTER(s))(ctx,buf,C.byref(mod),C.byref(err)))
    verify = api('LLVMVerifyModule',i,p,i,C.POINTER(s)); require(verify(mod,2,C.byref(err)))
    triple = b'x86_64-pc-linux-gnu'
    require(api('LLVMGetTargetFromTriple',i,s,C.POINTER(p),C.POINTER(s))(triple,C.byref(target),C.byref(err)))
    tm = api('LLVMCreateTargetMachine',p,p,s,s,s,i,i,i)(target,triple,b'generic',b'',3 if opt=='O3' else 0,2,0)
    api('LLVMSetTarget',None,p,s)(mod,triple)
    dl=api('LLVMCreateTargetDataLayout',p,p)(tm); api('LLVMSetModuleDataLayout',None,p,p)(mod,dl)
    options=api('LLVMCreatePassBuilderOptions',p)()
    failure=api('LLVMRunPasses',p,p,s,p,p)(mod,f'default<{opt}>'.encode(),tm,options)
    if failure: raise RuntimeError('LLVM optimization failed')
    require(verify(mod,2,C.byref(err)))
    require(api('LLVMTargetMachineEmitToFile',i,p,p,s,i,C.POINTER(s))(tm,mod,str(destination).encode(),1,C.byref(err)))
    api('LLVMDisposePassBuilderOptions',None,p)(options)
    api('LLVMDisposeTargetData',None,p)(dl)
    api('LLVMDisposeTargetMachine',None,p)(tm)
    api('LLVMDisposeModule',None,p)(mod)
    api('LLVMContextDispose',None,p)(ctx)

if __name__ == '__main__':
    compile_object(Path(sys.argv[1]).read_bytes(),Path(sys.argv[2]),sys.argv[3] if len(sys.argv)>3 else 'O3')
