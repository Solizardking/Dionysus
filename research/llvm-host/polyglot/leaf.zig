export fn zig_twice(x: u32) u64 {
    return @as(u64, x) * 2;
}
