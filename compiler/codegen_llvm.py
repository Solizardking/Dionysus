"""Direct LLVM IR SIMD emitter for typed Crust reduction IR nodes.

Consumes a validated crust/reduction-ir/v1 dict (never a C intrinsic template)
and emits portable opaque-pointer LLVM IR (compatible with LLVM 22) for:
  - split_u16_lanes: <V x i32> split low/high 16-bit digit lanes with
    tile-boundary widening to <V x i64> and horizontal reduction
  - widen_u64: <V x iW> -> <V x i64> widening vector accumulation
  - checked_scalar: scalar loop with llvm.uadd.with.overflow.i64

Every emitted module exports two symbols:
  - @crust_reduce_<name>_<strategy>(ptr readonly %p, i64 %n) -> i64
    Exact-contract entry (handles n == 0, n < V, partial tiles, and arbitrary
    scalar tails). For checked_scalar calls @llvm.trap() on overflow.
  - @crust_reduce_<name>_<strategy>_checked(ptr readonly %p, i64 %n, ptr %out) -> i32
    Safe host ABI returning 0 (ok, writes *out), 1 (checked u64 overflow), or
    2 (null pointer with n > 0, or null out). When n > max_safe_len it bypasses
    SIMD and runs the checked u64 scalar fallback loop, never silently wrapping.
"""
from __future__ import annotations

from .reduction_ir import ELEM_TYPES, SIMD_TARGETS, validate_reduction_ir


def _splat(ty: str, lanes: int, val: int) -> str:
    if lanes == 1:
        return f"{ty} {val}"
    items = ", ".join(f"{ty} {val}" for _ in range(lanes))
    return f"<{items}>"


def _fn_symbol(red: dict) -> str:
    return f"crust_reduce_{red['name']}_{red['strategy']}"


def _target_attrs(red: dict) -> str:
    tinfo = SIMD_TARGETS[red["target"]]
    feats = tinfo["features"]
    parts = [f'"target-features"="{feats}"'] if feats else []
    parts.append("nounwind")
    return " ".join(parts)


def emit_llvm_ir(red: dict) -> str:
    """Emit complete LLVM IR text for a validated reduction IR node."""
    validate_reduction_ir(red)
    tinfo = SIMD_TARGETS[red["target"]]
    triple = tinfo["triple"]
    elem_type = red["elem_type"]
    elem_bits = ELEM_TYPES[elem_type]["bits"]
    elem_ty = f"i{elem_bits}"
    elem_align = ELEM_TYPES[elem_type]["align"]
    strategy = red["strategy"]
    vec_lanes = int(red["vector_lanes"])
    max_safe_len = int(red["overflow_guard"]["max_safe_len"])
    sym = _fn_symbol(red)
    attr_str = _target_attrs(red)
    unroll = int(red.get("unroll", 1))

    lines: list[str] = [
        f"; Generated directly from Crust typed reduction IR ({red['schema']})",
        f"; fn={red['name']} target={red['target']} strategy={strategy} "
        f"elem={elem_type} elem_max={red['elem_max']} lanes={vec_lanes} "
        f"tile_iters={red.get('tile_iters')} unroll={unroll} max_safe_len={max_safe_len}",
        f"; source_fn_ir_sha256={red['source']['fn_ir_sha256']}",
        f'source_filename = "crust_reduce_{red["name"]}.crust"',
        f'target triple = "{triple}"',
        "",
    ]

    decls: list[str] = [
        "declare { i64, i1 } @llvm.uadd.with.overflow.i64(i64, i64) #1",
        "declare void @llvm.trap() #2",
    ]
    if strategy in ("split_u16_lanes", "widen_u64"):
        decls.append(f"declare i64 @llvm.vector.reduce.add.v{vec_lanes}i64(<{vec_lanes} x i64>) #1")
    lines.extend(decls)
    lines.append("")

    if strategy == "split_u16_lanes":
        lines.extend(_emit_split_u16_fast(sym, elem_align, vec_lanes, int(red["tile_iters"]), unroll))
    elif strategy == "widen_u64":
        lines.extend(_emit_widen_u64_fast(sym, elem_ty, elem_align, vec_lanes, unroll))
    else:
        lines.extend(_emit_checked_scalar_fast(sym, elem_ty, elem_align))

    lines.append("")
    lines.extend(_emit_checked_wrapper(sym, elem_ty, elem_align, max_safe_len))
    lines.append("")
    lines.append(f"attributes #0 = {{ {attr_str} }}")
    lines.append("attributes #1 = { nocallback nofree nosync nounwind speculatable willreturn memory(none) }")
    lines.append("attributes #2 = { cold noreturn nounwind memory(inaccessiblemem: write) }")
    lines.append("")
    return "\n".join(lines)


def _emit_split_u16_fast(sym: str, align: int, vec_lanes: int, tile_iters: int, unroll: int) -> list[str]:
    v32 = f"<{vec_lanes} x i32>"
    v64 = f"<{vec_lanes} x i64>"
    mask_vec = _splat("i32", vec_lanes, 0xFFFF)
    shift_vec = _splat("i32", vec_lanes, 16)
    tile_elems = tile_iters * vec_lanes
    step = vec_lanes * unroll

    out = [
        f"define i64 @{sym}(ptr readonly %p, i64 %n) #0 {{",
        "entry:",
        "  %is_zero = icmp eq i64 %n, 0",
        "  br i1 %is_zero, label %ret_zero, label %outer.check",
        "",
        "ret_zero:",
        "  ret i64 0",
        "",
        "outer.check:",
        f"  %has_vec0 = icmp uge i64 %n, {vec_lanes}",
        "  br i1 %has_vec0, label %tile.header, label %tail.pre",
        "",
        "tile.header:",
        "  %base = phi i64 [ 0, %outer.check ], [ %tile.next, %tile.latch ]",
        "  %sum.outer = phi i64 [ 0, %outer.check ], [ %sum.updated, %tile.latch ]",
        "  %rem = sub i64 %n, %base",
        f"  %rem_lt_tile = icmp ult i64 %rem, {tile_elems}",
        f"  %chunk_raw = select i1 %rem_lt_tile, i64 %rem, i64 {tile_elems}",
        f"  %chunk = and i64 %chunk_raw, -{vec_lanes}",
        "  %stop = add i64 %base, %chunk",
    ]

    if unroll == 1:
        out += [
            "  br label %vec.loop",
            "",
            "vec.loop:",
            "  %i = phi i64 [ %base, %tile.header ], [ %i.next, %vec.loop ]",
            f"  %lo.acc = phi {v32} [ zeroinitializer, %tile.header ], [ %lo.next, %vec.loop ]",
            f"  %hi.acc = phi {v32} [ zeroinitializer, %tile.header ], [ %hi.next, %vec.loop ]",
            "  %ptr = getelementptr inbounds i32, ptr %p, i64 %i",
            f"  %v = load {v32}, ptr %ptr, align {align}",
            f"  %lo.d = and {v32} %v, {mask_vec}",
            f"  %hi.d = lshr {v32} %v, {shift_vec}",
            f"  %lo.next = add nuw {v32} %lo.acc, %lo.d",
            f"  %hi.next = add nuw {v32} %hi.acc, %hi.d",
            f"  %i.next = add i64 %i, {vec_lanes}",
            "  %more = icmp ult i64 %i.next, %stop",
            "  br i1 %more, label %vec.loop, label %tile.latch",
            "",
            "tile.latch:",
            f"  %lo.w = zext {v32} %lo.next to {v64}",
            f"  %hi.w = zext {v32} %hi.next to {v64}",
        ]
    else:
        out += [
            f"  %has_u2 = icmp uge i64 %chunk, {step}",
            f"  %stop_u2_raw = and i64 %chunk, -{step}",
            "  %stop_u2 = add i64 %base, %stop_u2_raw",
            "  br i1 %has_u2, label %vec.u2, label %vec.u1.pre",
            "",
            "vec.u2:",
            "  %i2 = phi i64 [ %base, %tile.header ], [ %i2.next, %vec.u2 ]",
            f"  %lo.a = phi {v32} [ zeroinitializer, %tile.header ], [ %lo.a.next, %vec.u2 ]",
            f"  %hi.a = phi {v32} [ zeroinitializer, %tile.header ], [ %hi.a.next, %vec.u2 ]",
            f"  %lo.b = phi {v32} [ zeroinitializer, %tile.header ], [ %lo.b.next, %vec.u2 ]",
            f"  %hi.b = phi {v32} [ zeroinitializer, %tile.header ], [ %hi.b.next, %vec.u2 ]",
            "  %ptr.a = getelementptr inbounds i32, ptr %p, i64 %i2",
            f"  %v.a = load {v32}, ptr %ptr.a, align {align}",
            f"  %i2.mid = add i64 %i2, {vec_lanes}",
            "  %ptr.b = getelementptr inbounds i32, ptr %p, i64 %i2.mid",
            f"  %v.b = load {v32}, ptr %ptr.b, align {align}",
            f"  %lo.da = and {v32} %v.a, {mask_vec}",
            f"  %hi.da = lshr {v32} %v.a, {shift_vec}",
            f"  %lo.db = and {v32} %v.b, {mask_vec}",
            f"  %hi.db = lshr {v32} %v.b, {shift_vec}",
            f"  %lo.a.next = add nuw {v32} %lo.a, %lo.da",
            f"  %hi.a.next = add nuw {v32} %hi.a, %hi.da",
            f"  %lo.b.next = add nuw {v32} %lo.b, %lo.db",
            f"  %hi.b.next = add nuw {v32} %hi.b, %hi.db",
            f"  %i2.next = add i64 %i2, {step}",
            "  %more2 = icmp ult i64 %i2.next, %stop_u2",
            "  br i1 %more2, label %vec.u2, label %vec.u1.pre",
            "",
            "vec.u1.pre:",
            "  %i1.start = phi i64 [ %base, %tile.header ], [ %i2.next, %vec.u2 ]",
            f"  %lo.s0 = phi {v32} [ zeroinitializer, %tile.header ], [ %lo.a.next, %vec.u2 ]",
            f"  %hi.s0 = phi {v32} [ zeroinitializer, %tile.header ], [ %hi.a.next, %vec.u2 ]",
            f"  %lo.s1 = phi {v32} [ zeroinitializer, %tile.header ], [ %lo.b.next, %vec.u2 ]",
            f"  %hi.s1 = phi {v32} [ zeroinitializer, %tile.header ], [ %hi.b.next, %vec.u2 ]",
            "  %need_u1 = icmp ult i64 %i1.start, %stop",
            "  br i1 %need_u1, label %vec.u1, label %tile.latch",
            "",
            "vec.u1:",
            "  %ptr.1 = getelementptr inbounds i32, ptr %p, i64 %i1.start",
            f"  %v.1 = load {v32}, ptr %ptr.1, align {align}",
            f"  %lo.d1 = and {v32} %v.1, {mask_vec}",
            f"  %hi.d1 = lshr {v32} %v.1, {shift_vec}",
            f"  %lo.s0.1 = add nuw {v32} %lo.s0, %lo.d1",
            f"  %hi.s0.1 = add nuw {v32} %hi.s0, %hi.d1",
            "  br label %tile.latch",
            "",
            "tile.latch:",
            f"  %lo.f0 = phi {v32} [ %lo.s0, %vec.u1.pre ], [ %lo.s0.1, %vec.u1 ]",
            f"  %hi.f0 = phi {v32} [ %hi.s0, %vec.u1.pre ], [ %hi.s0.1, %vec.u1 ]",
            f"  %lo.w0 = zext {v32} %lo.f0 to {v64}",
            f"  %lo.w1 = zext {v32} %lo.s1 to {v64}",
            f"  %lo.w = add nuw {v64} %lo.w0, %lo.w1",
            f"  %hi.w0 = zext {v32} %hi.f0 to {v64}",
            f"  %hi.w1 = zext {v32} %hi.s1 to {v64}",
            f"  %hi.w = add nuw {v64} %hi.w0, %hi.w1",
        ]

    out += [
        f"  %lo.sum = call i64 @llvm.vector.reduce.add.v{vec_lanes}i64({v64} %lo.w)",
        f"  %hi.sum = call i64 @llvm.vector.reduce.add.v{vec_lanes}i64({v64} %hi.w)",
        "  %hi.shifted = shl nuw i64 %hi.sum, 16",
        "  %tile.sum = add nuw i64 %lo.sum, %hi.shifted",
        "  %sum.updated = add nuw i64 %sum.outer, %tile.sum",
        "  %tile.next = add i64 %stop, 0",
        "  %rem.after = sub i64 %n, %tile.next",
        f"  %another.tile = icmp uge i64 %rem.after, {vec_lanes}",
        "  br i1 %another.tile, label %tile.header, label %tail.pre",
        "",
        "tail.pre:",
        "  %tail.start = phi i64 [ 0, %outer.check ], [ %tile.next, %tile.latch ]",
        "  %sum.base = phi i64 [ 0, %outer.check ], [ %sum.updated, %tile.latch ]",
        "  %has.tail = icmp ult i64 %tail.start, %n",
        "  br i1 %has.tail, label %tail.loop, label %done",
        "",
        "tail.loop:",
        "  %ti = phi i64 [ %tail.start, %tail.pre ], [ %ti.next, %tail.loop ]",
        "  %tsum = phi i64 [ %sum.base, %tail.pre ], [ %tsum.next, %tail.loop ]",
        "  %tptr = getelementptr inbounds i32, ptr %p, i64 %ti",
        f"  %tx = load i32, ptr %tptr, align {align}",
        "  %tx64 = zext i32 %tx to i64",
        "  %tsum.next = add nuw i64 %tsum, %tx64",
        "  %ti.next = add i64 %ti, 1",
        "  %tmore = icmp ult i64 %ti.next, %n",
        "  br i1 %tmore, label %tail.loop, label %done",
        "",
        "done:",
        "  %final = phi i64 [ %sum.base, %tail.pre ], [ %tsum.next, %tail.loop ]",
        "  ret i64 %final",
        "}",
    ]
    return out


def _emit_widen_u64_fast(sym: str, elem_ty: str, align: int, vec_lanes: int, unroll: int) -> list[str]:
    v_in = f"<{vec_lanes} x {elem_ty}>"
    v64 = f"<{vec_lanes} x i64>"
    step = vec_lanes * unroll

    out = [
        f"define i64 @{sym}(ptr readonly %p, i64 %n) #0 {{",
        "entry:",
        "  %is_zero = icmp eq i64 %n, 0",
        "  br i1 %is_zero, label %ret_zero, label %vec.check",
        "",
        "ret_zero:",
        "  ret i64 0",
        "",
        "vec.check:",
        f"  %stop = and i64 %n, -{step}",
        f"  %has_vec = icmp uge i64 %n, {step}",
        "  br i1 %has_vec, label %vec.loop, label %vec.done",
        "",
        "vec.loop:",
        "  %i = phi i64 [ 0, %vec.check ], [ %i.next, %vec.loop ]",
        f"  %acc0 = phi {v64} [ zeroinitializer, %vec.check ], [ %acc0.next, %vec.loop ]",
    ]
    if unroll == 2:
        out.append(f"  %acc1 = phi {v64} [ zeroinitializer, %vec.check ], [ %acc1.next, %vec.loop ]")
    out += [
        f"  %ptr0 = getelementptr inbounds {elem_ty}, ptr %p, i64 %i",
        f"  %v0 = load {v_in}, ptr %ptr0, align {align}",
        f"  %w0 = zext {v_in} %v0 to {v64}",
        f"  %acc0.next = add nuw {v64} %acc0, %w0",
    ]
    if unroll == 2:
        out += [
            f"  %i.mid = add i64 %i, {vec_lanes}",
            f"  %ptr1 = getelementptr inbounds {elem_ty}, ptr %p, i64 %i.mid",
            f"  %v1 = load {v_in}, ptr %ptr1, align {align}",
            f"  %w1 = zext {v_in} %v1 to {v64}",
            f"  %acc1.next = add nuw {v64} %acc1, %w1",
        ]
    out += [
        f"  %i.next = add i64 %i, {step}",
        "  %more = icmp ult i64 %i.next, %stop",
        "  br i1 %more, label %vec.loop, label %vec.reduce",
        "",
        "vec.reduce:",
    ]
    if unroll == 2:
        out.append(f"  %acc.merged = add nuw {v64} %acc0.next, %acc1.next")
        out.append(f"  %vec.sum = call i64 @llvm.vector.reduce.add.v{vec_lanes}i64({v64} %acc.merged)")
    else:
        out.append(f"  %vec.sum = call i64 @llvm.vector.reduce.add.v{vec_lanes}i64({v64} %acc0.next)")
    out += [
        "  br label %vec.done",
        "",
        "vec.done:",
        "  %tail.start = phi i64 [ 0, %vec.check ], [ %stop, %vec.reduce ]",
        "  %sum.base = phi i64 [ 0, %vec.check ], [ %vec.sum, %vec.reduce ]",
        "  %has.tail = icmp ult i64 %tail.start, %n",
        "  br i1 %has.tail, label %tail.loop, label %done",
        "",
        "tail.loop:",
        "  %ti = phi i64 [ %tail.start, %vec.done ], [ %ti.next, %tail.loop ]",
        "  %tsum = phi i64 [ %sum.base, %vec.done ], [ %tsum.next, %tail.loop ]",
        f"  %tptr = getelementptr inbounds {elem_ty}, ptr %p, i64 %ti",
        f"  %tx = load {elem_ty}, ptr %tptr, align {align}",
        f"  %tx64 = zext {elem_ty} %tx to i64" if elem_ty != "i64" else "  %tx64 = add i64 %tx, 0",
        "  %tsum.next = add nuw i64 %tsum, %tx64",
        "  %ti.next = add i64 %ti, 1",
        "  %tmore = icmp ult i64 %ti.next, %n",
        "  br i1 %tmore, label %tail.loop, label %done",
        "",
        "done:",
        "  %final = phi i64 [ %sum.base, %vec.done ], [ %tsum.next, %tail.loop ]",
        "  ret i64 %final",
        "}",
    ]
    return out


def _emit_checked_scalar_fast(sym: str, elem_ty: str, align: int) -> list[str]:
    ext_line = f"  %x64 = zext {elem_ty} %x to i64" if elem_ty != "i64" else "  %x64 = add i64 %x, 0"
    return [
        f"define i64 @{sym}(ptr readonly %p, i64 %n) #0 {{",
        "entry:",
        "  %is_zero = icmp eq i64 %n, 0",
        "  br i1 %is_zero, label %ret_zero, label %loop",
        "",
        "ret_zero:",
        "  ret i64 0",
        "",
        "loop:",
        "  %i = phi i64 [ 0, %entry ], [ %i.next, %ok ]",
        "  %sum = phi i64 [ 0, %entry ], [ %sum.next, %ok ]",
        f"  %ptr = getelementptr inbounds {elem_ty}, ptr %p, i64 %i",
        f"  %x = load {elem_ty}, ptr %ptr, align {align}",
        ext_line,
        "  %ov.pair = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %sum, i64 %x64)",
        "  %sum.next = extractvalue { i64, i1 } %ov.pair, 0",
        "  %ov = extractvalue { i64, i1 } %ov.pair, 1",
        "  br i1 %ov, label %trap, label %ok",
        "",
        "trap:",
        "  call void @llvm.trap()",
        "  unreachable",
        "",
        "ok:",
        "  %i.next = add i64 %i, 1",
        "  %more = icmp ult i64 %i.next, %n",
        "  br i1 %more, label %loop, label %done",
        "",
        "done:",
        "  ret i64 %sum.next",
        "}",
    ]


def _emit_checked_wrapper(sym: str, elem_ty: str, align: int, max_safe_len: int) -> list[str]:
    ext_line = f"  %fx64 = zext {elem_ty} %fx to i64" if elem_ty != "i64" else "  %fx64 = add i64 %fx, 0"
    return [
        f"define i32 @{sym}_checked(ptr readonly %p, i64 %n, ptr writeonly %out) #0 {{",
        "entry:",
        "  %out_null = icmp eq ptr %out, null",
        "  br i1 %out_null, label %ret_null, label %check_zero",
        "",
        "ret_null:",
        "  ret i32 2",
        "",
        "check_zero:",
        "  %is_zero = icmp eq i64 %n, 0",
        "  br i1 %is_zero, label %ret_zero, label %check_ptr",
        "",
        "ret_zero:",
        "  store i64 0, ptr %out, align 8",
        "  ret i32 0",
        "",
        "check_ptr:",
        "  %p_null = icmp eq ptr %p, null",
        "  br i1 %p_null, label %ret_null, label %check_bound",
        "",
        "check_bound:",
        f"  %exceeds = icmp ugt i64 %n, {max_safe_len}",
        "  br i1 %exceeds, label %fallback.loop, label %fast",
        "",
        "fast:",
        f"  %res = call i64 @{sym}(ptr readonly %p, i64 %n)",
        "  store i64 %res, ptr %out, align 8",
        "  ret i32 0",
        "",
        "fallback.loop:",
        "  %fi = phi i64 [ 0, %check_bound ], [ %fi.next, %fallback.ok ]",
        "  %fsum = phi i64 [ 0, %check_bound ], [ %fsum.next, %fallback.ok ]",
        f"  %fptr = getelementptr inbounds {elem_ty}, ptr %p, i64 %fi",
        f"  %fx = load {elem_ty}, ptr %fptr, align {align}",
        ext_line,
        "  %fov.pair = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %fsum, i64 %fx64)",
        "  %fsum.next = extractvalue { i64, i1 } %fov.pair, 0",
        "  %fov = extractvalue { i64, i1 } %fov.pair, 1",
        "  br i1 %fov, label %ret_overflow, label %fallback.ok",
        "",
        "ret_overflow:",
        "  ret i32 1",
        "",
        "fallback.ok:",
        "  %fi.next = add i64 %fi, 1",
        "  %fmore = icmp ult i64 %fi.next, %n",
        "  br i1 %fmore, label %fallback.loop, label %fallback.done",
        "",
        "fallback.done:",
        "  store i64 %fsum.next, ptr %out, align 8",
        "  ret i32 0",
        "}",
    ]
