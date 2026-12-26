#include <cstdint>
#include <iostream>
extern "C" int crust_checked_add(std::uint64_t, std::uint64_t, std::uint64_t*);
int main() {
    std::uint64_t value = 17;
    if (crust_checked_add(20, 22, &value) != 0 || value != 42) return 1;
    if (crust_checked_add(UINT64_MAX, 1, &value) != 1 || value != 42) return 2;
    std::cout << "checked-add host ABI: pass\n";
}
