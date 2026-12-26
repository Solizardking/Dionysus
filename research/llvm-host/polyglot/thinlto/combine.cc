using u64=unsigned long long;
using u32=unsigned int;
extern "C" int crust_checked_add(u64,u64,u64*);
extern "C" u64 zig_twice(u32);
extern "C" int compose(u32 input,u64 addend,u64* output) {
    return crust_checked_add(zig_twice(input),addend,output);
}
