/* Hand-tuned widening and auto-vectorized C controls for apples-to-apples comparison. */
#include <immintrin.h>
#include <stddef.h>
#include <stdint.h>

#if defined(CTRL_PREFIX_CLANG)
#define CTRL(name) clang_##name
#else
#define CTRL(name) gcc_##name
#endif

#if defined(__AVX2__)
__attribute__((noinline))
uint64_t CTRL(widen_avx2)(const uint32_t *p, size_t n) {
    __m256i a = _mm256_setzero_si256();
    __m256i b = _mm256_setzero_si256();
    size_t i = 0;
    for (; n - i >= 8; i += 8) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(p + i));
        a = _mm256_add_epi64(a, _mm256_cvtepu32_epi64(_mm256_castsi256_si128(v)));
        b = _mm256_add_epi64(b, _mm256_cvtepu32_epi64(_mm256_extracti128_si256(v, 1)));
    }
    uint64_t q[4];
    _mm256_storeu_si256((__m256i *)q, _mm256_add_epi64(a, b));
    uint64_t s = q[0] + q[1] + q[2] + q[3];
    for (; i < n; i++) s += (uint64_t)p[i];
    return s;
}

__attribute__((noinline))
uint64_t CTRL(widen_avx2_u2)(const uint32_t *p, size_t n) {
    __m256i a0 = _mm256_setzero_si256();
    __m256i b0 = _mm256_setzero_si256();
    __m256i a1 = _mm256_setzero_si256();
    __m256i b1 = _mm256_setzero_si256();
    size_t i = 0;
    for (; n - i >= 16; i += 16) {
        __m256i v0 = _mm256_loadu_si256((const __m256i *)(p + i));
        __m256i v1 = _mm256_loadu_si256((const __m256i *)(p + i + 8));
        a0 = _mm256_add_epi64(a0, _mm256_cvtepu32_epi64(_mm256_castsi256_si128(v0)));
        b0 = _mm256_add_epi64(b0, _mm256_cvtepu32_epi64(_mm256_extracti128_si256(v0, 1)));
        a1 = _mm256_add_epi64(a1, _mm256_cvtepu32_epi64(_mm256_castsi256_si128(v1)));
        b1 = _mm256_add_epi64(b1, _mm256_cvtepu32_epi64(_mm256_extracti128_si256(v1, 1)));
    }
    __m256i sum = _mm256_add_epi64(_mm256_add_epi64(a0, b0), _mm256_add_epi64(a1, b1));
    uint64_t q[4];
    _mm256_storeu_si256((__m256i *)q, sum);
    uint64_t s = q[0] + q[1] + q[2] + q[3];
    for (; i < n; i++) s += (uint64_t)p[i];
    return s;
}

__attribute__((noinline))
uint64_t CTRL(auto_avx2)(const uint32_t *p, size_t n) {
    uint64_t s = 0;
    for (size_t i = 0; i < n; i++) s += (uint64_t)p[i];
    return s;
}
#endif

#if defined(__AVX512F__)
__attribute__((noinline))
uint64_t CTRL(widen_avx512)(const uint32_t *p, size_t n) {
    __m512i a = _mm512_setzero_si512();
    __m512i b = _mm512_setzero_si512();
    size_t i = 0;
    for (; n - i >= 16; i += 16) {
        __m512i v = _mm512_loadu_si512((const __m512i *)(p + i));
        a = _mm512_add_epi64(a, _mm512_cvtepu32_epi64(_mm512_castsi512_si256(v)));
        b = _mm512_add_epi64(b, _mm512_cvtepu32_epi64(_mm512_extracti64x4_epi64(v, 1)));
    }
    uint64_t s = (uint64_t)_mm512_reduce_add_epi64(_mm512_add_epi64(a, b));
    for (; i < n; i++) s += (uint64_t)p[i];
    return s;
}

__attribute__((noinline))
uint64_t CTRL(auto_avx512)(const uint32_t *p, size_t n) {
    uint64_t s = 0;
    for (size_t i = 0; i < n; i++) s += (uint64_t)p[i];
    return s;
}
#endif
