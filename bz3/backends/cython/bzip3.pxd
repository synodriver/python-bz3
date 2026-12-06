# cython: language_level=3
# cython: cdivision=True
from libc.stdint cimport (int8_t, int16_t, int32_t, uint8_t, uint16_t,
                          uint32_t, uint64_t)


cdef extern from "sys/common.h" nogil:
    int32_t KiB(int32_t x)
    int32_t MiB(int32_t x)
    ctypedef uint8_t u8
    ctypedef uint16_t u16
    ctypedef uint32_t u32
    ctypedef uint64_t u64

    ctypedef int8_t s8
    ctypedef int16_t s16
    ctypedef int32_t s32

    # s32 read_neutral_s32(const u8 * data)
    # void write_neutral_s32(u8 * data, s32 value)
    u32 rd32le(const u8 * p)
    void wr32le(u8 * p, u32 v)

cdef extern from "libbz3.h" nogil:
    int8_t BZ3_OK
    int8_t BZ3_ERR_OUT_OF_BOUNDS
    int8_t BZ3_ERR_BWT
    int8_t BZ3_ERR_CRC
    int8_t BZ3_ERR_MALFORMED_HEADER
    int8_t BZ3_ERR_TRUNCATED_DATA
    int8_t BZ3_ERR_DATA_TOO_BIG

    struct bz3_state:
        pass

    int8_t bz3_last_error(bz3_state * state)
    const char * bz3_strerror(bz3_state * state)
    bz3_state * bz3_new(int32_t block_size)
    void bz3_free(bz3_state * state)
    size_t bz3_bound(size_t input_size)
    int bz3_compress(uint32_t block_size, const uint8_t * in_, uint8_t * out, size_t in_size, size_t * out_size)
    int bz3_decompress(const uint8_t * in_, uint8_t * out, size_t in_size, size_t * out_size)
    size_t bz3_min_memory_needed(int32_t block_size)
    int32_t bz3_encode_block(bz3_state * state, uint8_t * buffer, int32_t size)
    int32_t bz3_decode_block(bz3_state * state, uint8_t * buffer, size_t buffer_size, int32_t compressed_size, int32_t orig_size)
    void bz3_encode_blocks(bz3_state * states[], uint8_t * buffers[], int32_t sizes[], int32_t n)
    void bz3_decode_blocks(bz3_state * states[], uint8_t * buffers[], size_t buffer_sizes[], int32_t sizes[], int32_t orig_sizes[],
                           int32_t n)
    int bz3_orig_size_sufficient_for_decode(const uint8_t * block, size_t block_size, int32_t orig_size)
    const char * bz3_version()

cdef extern from "<stdio.h>" nogil:
    """
#ifdef MEMDEBUG
    #define MEMLOG_ENABLED 1
    #define MEMLOG(...) fprintf(stderr, __VA_ARGS__)
#else
    #define MEMLOG_ENABLED 0
    #define MEMLOG(...)
#endif
    """
    enum: MEMLOG_ENABLED
    void MEMLOG(const char* fmt, ...)

# CFFI also embeds the C source inside this guard (see cffi/build.py).
cdef extern from * nogil:
    """
#ifdef PYBZ3_BUILD_CRC
/* Select per compiler target, including each slice of a macOS universal build. */
#if defined(_M_ARM64) && defined(_MSC_VER) && !defined(__clang__)
#define HAVE_ARM_CRC32 1
#elif defined(__has_include)
#if (defined(__aarch64__) || defined(_M_ARM64)) && !defined(__AARCH64EB__) && \
    __has_include(<arm_acle.h>)
#define HAVE_ARM_CRC32 1
#elif !defined(_M_ARM64EC) && (defined(__i386__) || defined(__x86_64__) || \
      defined(_M_IX86) || defined(_M_X64)) && __has_include(<nmmintrin.h>) && \
      (defined(_MSC_VER) || __has_include(<cpuid.h>))
#define HAVE_SSE42 1
#endif
#endif

/* Keep CPU detection and the portable fallback at the baseline ISA. */
#if defined(HAVE_SSE42) && defined(_MSC_VER)
#include <intrin.h>
#include "sys/cpu.h"
int bz3_cpu_crc(void) {
    int regs[4];
    __cpuid(regs, 1);
    return (regs[2] & (1 << 20)) != 0;
}
#elif defined(HAVE_ARM_CRC32) && defined(_WIN32)
#include <windows.h>
#include "sys/cpu.h"
int bz3_cpu_crc(void) {
    return IsProcessorFeaturePresent(PF_ARM_V8_CRC32_INSTRUCTIONS_AVAILABLE);
}
#else
#if defined(HAVE_ARM_CRC32) && defined(__linux__)
#if __has_include(<sys/auxv.h>)
#define HAVE_SYS_AUXV_H 1
#define HAVE_GETAUXVAL 1
#endif
#endif
#include "sys/cpu.c"
#endif
#include "sys/crc.c"

/* Enable the optional instructions only inside the upstream hardware kernel. */
#if defined(HAVE_SSE42)
#include <nmmintrin.h>
#if defined(__clang__)
#pragma clang attribute push(__attribute__((target("sse4.2"))), apply_to=function)
#elif defined(__GNUC__)
#pragma GCC push_options
#pragma GCC target("sse4.2")
#endif
#include "sys/crcx86.c"
#elif defined(HAVE_ARM_CRC32)
#if defined(__clang__)
#include <arm_acle.h>
#pragma clang attribute push(__attribute__((target("crc"))), apply_to=function)
#elif defined(__GNUC__)
#pragma GCC push_options
#pragma GCC target("arch=armv8-a+crc")
#endif
/* MSVC provides the CRC intrinsics in intrin.h. Its SDK has no arm_acle.h
   for crcarm.c, so supply the same two operations to the upstream kernel. */
#if defined(_MSC_VER) && !defined(__clang__)
#include <intrin.h>
typedef u32 crc_w;
#define CRC_W 8
static INLINE crc_w step(crc_w c, const u8 *p) {
    uint64_t word;
    memcpy(&word, p, sizeof word);
    return __crc32cd(c, word);
}
#define CRC_BYTE __crc32cb
#define CRC_FN bz3_crc32c_arm
#include "sys/crchw.h"
#else
#include "sys/crcarm.c"
#endif
#endif
#if defined(HAVE_SSE42) || defined(HAVE_ARM_CRC32)
#if defined(__clang__)
#pragma clang attribute pop
#elif defined(__GNUC__)
#pragma GCC pop_options
#endif
#endif
#endif /* PYBZ3_BUILD_CRC */
    """
