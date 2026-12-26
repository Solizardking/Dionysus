"""IR lowering: typed AST -> JSON-serializable IR dict.

Policy IR mirrors core.py's shapes (Policy/Amount plus the PROFILES table
keys); function IR is a typed expression tree. The IR is deterministic:
serializing the same module twice yields identical bytes.
"""
import json

from . import ast_nodes as A

PROFILES = {
    "solana.edgenet": {"asset": "sol", "evidence": "finalized", "executes": True},
    "bitcoin.fixture": {"asset": "btc", "evidence": "depth_fixture", "executes": False},
    "ethereum.fixture": {"asset": "eth", "evidence": "finalized_fixture", "executes": False},
    "zcash.fixture": {"asset": "zec", "evidence": "transparent_depth_fixture",
                      "executes": False},
}


def lower_module(module: A.Module, protections: dict, *,
                 include_reductions: bool = False) -> dict:
    policies = []
    functions = []
    for item in module.items:
        if isinstance(item, A.PolicyDecl):
            policies.append({
                "kind": "policy",
                "name": item.name,
                "amount": {"atoms": item.amount},
                "target": "solana.edgenet",
                "profile": "solana.edgenet.fixture",
                "protections": protections[item.name],
            })
        elif isinstance(item, A.FnDecl):
            functions.append({
                "kind": "fn",
                "name": item.name,
                "params": [{"name": n, "type": t} for n, t in item.params],
                "returns": item.ret_type,
                "body": _block(item.body),
            })
    ir = {"schema": "crust/ir/v1", "policies": policies, "functions": functions}
    if include_reductions:
        from .reduction_ir import extract_reductions
        ir["reductions"] = extract_reductions(ir)
    return ir


def dumps(ir: dict) -> str:
    return json.dumps(ir, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def _block(block: A.Block) -> dict:
    stmts = []
    for stmt in block.stmts:
        if isinstance(stmt, A.Let):
            stmts.append({"kind": "let", "name": stmt.name,
                          "type": stmt.type_ann or stmt.expr.typ,
                          "expr": _expr(stmt.expr)})
        elif isinstance(stmt, A.Return):
            stmts.append({"kind": "return", "expr": _expr(stmt.expr)})
        elif isinstance(stmt, A.ExprStmt):
            stmts.append({"kind": "expr", "expr": _expr(stmt.expr)})
    return {"kind": "block", "stmts": stmts,
            "tail": _expr(block.tail) if block.tail is not None else None}


def _expr(node) -> dict:
    base = {"type": node.typ}
    if isinstance(node, A.IntLit):
        return {**base, "kind": "int", "value": node.value}
    if isinstance(node, A.StrLit):
        return {**base, "kind": "str", "value": node.value}
    if isinstance(node, A.BoolLit):
        return {**base, "kind": "bool", "value": node.value}
    if isinstance(node, A.Ident):
        return {**base, "kind": "ident", "name": node.name}
    if isinstance(node, A.Unary):
        return {**base, "kind": "unary", "op": node.op, "expr": _expr(node.expr)}
    if isinstance(node, A.BinOp):
        return {**base, "kind": "binop", "op": node.op,
                "left": _expr(node.left), "right": _expr(node.right)}
    if isinstance(node, A.Compare):
        return {**base, "kind": "compare", "first": _expr(node.first),
                "ops": [{"op": op, "rhs": _expr(rhs)} for op, rhs in node.ops]}
    if isinstance(node, A.If):
        if node.otherwise is None:
            otherwise = None
        elif isinstance(node.otherwise, A.Block):
            otherwise = _block(node.otherwise)
        else:
            otherwise = _expr(node.otherwise)
        return {**base, "kind": "if", "cond": _expr(node.cond),
                "then": _block(node.then), "else": otherwise}
    if isinstance(node, A.Match):
        return {**base, "kind": "match", "scrut": _expr(node.scrut),
                "arms": [{"pattern": {"kind": p.kind, "value": p.value,
                                      "name": p.name},
                          "expr": _expr(e)} for p, e in node.arms]}
    if isinstance(node, A.Call):
        return {**base, "kind": "call", "name": node.name,
                "args": [_expr(a) for a in node.args]}
    raise TypeError(f"cannot lower {type(node).__name__}")
