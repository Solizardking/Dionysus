#include <cstdint>
#include <cstdlib>
#include <iostream>
extern "C" int crust_checked_add(std::uint64_t, std::uint64_t, std::uint64_t*);
extern "C" std::uint64_t zig_twice(std::uint32_t);
int main(int argc, char** argv) {
    std::uint64_t result = 0;
    auto expected = argc == 2 ? std::strtoull(argv[1], nullptr, 10) : 50;
    if (crust_checked_add(zig_twice(21), 8, &result)) return 1;
    if (result != expected) return 2;
    if (crust_checked_add(UINT64_MAX, 1, &result) != 1 || result != expected) return 3;
    std::cout << "C++ x Zig x Crust: " << result << '\n';
}
