"""Experimental host LLVM lowering for exactly one checked u64 add function.
Not a general backend. A status/value result is the host ABI for CrustTrap.
"""
from pathlib import Path
import sys
from compiler.parser import parse_source
from compiler.typecheck import check_module
from compiler.ir import lower_module


def lower(source: str) -> str:
    ast = parse_source(source)
    ir = lower_module(ast, check_module(ast))
    fns = ir['functions']
    if ir['policies'] or len(fns) != 1:
        raise ValueError('unsupported module')
    fn = fns[0]
    if fn['returns'] != 'u64' or len(fn['params']) != 2 or any(p['type'] != 'u64' for p in fn['params']):
        raise ValueError('expected two u64 parameters and u64 result')
    a, b = (p['name'] for p in fn['params'])
    body = fn['body']; t = body['tail']
    if body['stmts'] or t != {'type':'u64','kind':'binop','op':'+','left':{'type':'u64','kind':'ident','name':a},'right':{'type':'u64','kind':'ident','name':b}}:
        raise ValueError('unsupported function body')
    if fn['name'] != 'checked_add':
        raise ValueError('unsupported export')
    return '''; experimental host ABI: 0 success, 1 CrustTrap; output unchanged on trap
source_filename = "checked_add.crust"
declare { i64, i1 } @llvm.uadd.with.overflow.i64(i64, i64)
define i32 @crust_checked_add(i64 %a, i64 %b, ptr %out) {
entry:
  %pair = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %a, i64 %b)
  %overflow = extractvalue { i64, i1 } %pair, 1
  br i1 %overflow, label %trap, label %ok
ok:
  %value = extractvalue { i64, i1 } %pair, 0
  store i64 %value, ptr %out, align 8
  ret i32 0
trap:
  ret i32 1
}
'''

if __name__ == '__main__':
    Path(sys.argv[2]).write_text(lower(Path(sys.argv[1]).read_text()), encoding='utf-8', newline='\n')
