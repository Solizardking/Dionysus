#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

extern uint64_t ir_split_avx2_u1(const uint32_t *p, size_t n);
extern uint64_t ir_split_avx2_u2(const uint32_t *p, size_t n);
extern uint64_t ir_widen_avx2_u1(const uint32_t *p, size_t n);
extern uint64_t ir_widen_avx2_u2(const uint32_t *p, size_t n);
extern uint64_t ir_split_avx512_u1(const uint32_t *p, size_t n);
extern uint64_t ir_split_avx512_u2(const uint32_t *p, size_t n);
extern uint64_t ir_widen_avx512_u1(const uint32_t *p, size_t n);
extern uint64_t ir_widen_avx512_u2(const uint32_t *p, size_t n);

extern uint64_t clang_widen_avx2(const uint32_t *p, size_t n);
extern uint64_t clang_widen_avx2_u2(const uint32_t *p, size_t n);
extern uint64_t clang_auto_avx2(const uint32_t *p, size_t n);
extern uint64_t clang_widen_avx512(const uint32_t *p, size_t n);
extern uint64_t clang_auto_avx512(const uint32_t *p, size_t n);

extern uint64_t gcc_widen_avx2(const uint32_t *p, size_t n);
extern uint64_t gcc_auto_avx2(const uint32_t *p, size_t n);

typedef uint64_t (*fn_t)(const uint32_t *, size_t);
typedef struct { const char *name; fn_t fn; } algo_t;

static uint64_t rng = 1729;
static uint32_t next32(void) { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return (uint32_t)rng; }
static uint64_t now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t);
    return (uint64_t)t.tv_sec * 1000000000ULL + (uint64_t)t.tv_nsec;
}
static volatile uint64_t sink;

int main(void) {
    const algo_t algos[] = {
        {"ir_split_avx2_u1", ir_split_avx2_u1},
        {"ir_split_avx2_u2", ir_split_avx2_u2},
        {"ir_widen_avx2_u1", ir_widen_avx2_u1},
        {"ir_widen_avx2_u2", ir_widen_avx2_u2},
        {"ir_split_avx512_u1", ir_split_avx512_u1},
        {"ir_split_avx512_u2", ir_split_avx512_u2},
        {"ir_widen_avx512_u1", ir_widen_avx512_u1},
        {"ir_widen_avx512_u2", ir_widen_avx512_u2},
        {"clang_widen_avx2", clang_widen_avx2},
        {"clang_widen_avx2_u2", clang_widen_avx2_u2},
        {"clang_auto_avx2", clang_auto_avx2},
        {"clang_widen_avx512", clang_widen_avx512},
        {"clang_auto_avx512", clang_auto_avx512},
        {"gcc_widen_avx2", gcc_widen_avx2},
        {"gcc_auto_avx2", gcc_auto_avx2},
    };
    const size_t nalgos = sizeof(algos) / sizeof(algos[0]);
    const size_t max_n = 1u << 22;
    const size_t tile = (size_t)65536 * 8;
    uint32_t *p = aligned_alloc(64, max_n * sizeof(uint32_t));
    if (!p) return 2;

    const size_t verify_sizes[] = {0, 1, 7, 8, 9, 15, 16, 17, 63, 64, 65, 65535, 65536, tile - 1, tile, tile + 1, max_n};
    unsigned cases = 0;
    for (int mode = 0; mode < 5; mode++) {
        for (size_t i = 0; i < max_n; i++) {
            p[i] = (mode == 0 ? 0u : mode == 1 ? UINT32_MAX : mode == 2 ? ((i & 1) ? UINT32_MAX : 0u) : mode == 3 ? 65535u : next32());
        }
        for (size_t z = 0; z < sizeof(verify_sizes) / sizeof(verify_sizes[0]); z++) {
            size_t n = verify_sizes[z];
            uint64_t ref = 0;
            for (size_t i = 0; i < n; i++) ref += (uint64_t)p[i];
            for (size_t a = 0; a < nalgos; a++) {
                uint64_t got = algos[a].fn(p, n);
                if (got != ref) {
                    fprintf(stderr, "MISMATCH %s mode=%d n=%zu got=%llu ref=%llu\n",
                            algos[a].name, mode, n, (unsigned long long)got, (unsigned long long)ref);
                    return 3;
                }
            }
            cases++;
        }
    }

    for (size_t i = 0; i < max_n; i++) p[i] = next32();
    printf("cases,%u\n", cases);
    printf("size,round,algo,cpu_ns,checksum\n");
    const size_t work[] = {1024, 65536, 1048576, max_n};
    for (size_t z = 0; z < 4; z++) {
        size_t n = work[z], reps = max_n / n;
        for (int round = 0; round < 21; round++) {
            size_t order[32];
            for (size_t a = 0; a < nalgos; a++) order[a] = a;
            for (size_t j = nalgos - 1; j > 0; j--) {
                size_t k = next32() % (j + 1);
                size_t t = order[j]; order[j] = order[k]; order[k] = t;
            }
            for (size_t j = 0; j < nalgos; j++) {
                size_t q = order[j];
                uint64_t t0 = now_ns(), s = 0;
                for (size_t k = 0; k < reps; k++) {
                    asm volatile("" ::: "memory");
                    s += algos[q].fn(p, n);
                }
                uint64_t elapsed = now_ns() - t0;
                sink = s;
                printf("%zu,%d,%s,%llu,%llu\n", n, round, algos[q].name,
                       (unsigned long long)elapsed, (unsigned long long)s);
            }
        }
    }
    free(p);
    return 0;
}
