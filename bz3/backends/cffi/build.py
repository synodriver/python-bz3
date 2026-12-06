import os
import sys
from glob import glob
from pathlib import Path

from cffi import FFI

ffibuilder = FFI()
ffibuilder.cdef(
    """
    #define BZ3_OK ...
    #define BZ3_ERR_OUT_OF_BOUNDS ...
    #define BZ3_ERR_BWT ...
    #define BZ3_ERR_CRC ...
    #define BZ3_ERR_MALFORMED_HEADER ...
    #define BZ3_ERR_TRUNCATED_DATA ...
    #define BZ3_ERR_DATA_TOO_BIG ...
    void *memset(void *dest, int value, size_t size);
    struct bz3_state;
    struct bz3_state *bz3_new(int32_t block_size);
    void bz3_free(struct bz3_state *state);
    int8_t bz3_last_error(struct bz3_state *state);
    const char *bz3_strerror(struct bz3_state *state);
    const char *bz3_version(void);
    size_t bz3_bound(size_t input_size);
    size_t bz3_min_memory_needed(int32_t block_size);
    int bz3_compress(uint32_t block_size, const uint8_t *in, uint8_t *out,
                     size_t in_size, size_t *out_size);
    int bz3_decompress(const uint8_t *in, uint8_t *out, size_t in_size, size_t *out_size);
    int32_t bz3_encode_block(struct bz3_state *state, uint8_t *buffer, int32_t size);
    int32_t bz3_decode_block(struct bz3_state *state, uint8_t *buffer, size_t buffer_size,
                             int32_t compressed_size, int32_t orig_size);
    void bz3_encode_blocks(struct bz3_state *states[], uint8_t *buffers[], int32_t sizes[],
                           int32_t n);
    void bz3_decode_blocks(struct bz3_state *states[], uint8_t *buffers[], size_t buffer_sizes[],
                           int32_t sizes[], int32_t orig_sizes[], int32_t n);
    int bz3_orig_size_sufficient_for_decode(const uint8_t *block, size_t block_size, int32_t orig_size);
    """
)

pxd_path = Path(__file__).parent.parent / "cython" / "bzip3.pxd"
pxd = pxd_path.read_text(encoding="utf-8")
# Embed the same raw C block as Cython without importing Cython at build time.
begin = "#ifdef PYBZ3_BUILD_CRC\n"
start = pxd.index(begin) + len(begin)
crc_source = pxd[start:pxd.index("#endif /* PYBZ3_BUILD_CRC */", start)]

include_dirs = ["dep/include", "dep/src", "dep/3rdparty/libsais"]
macros = [("PACKAGE_VERSION", '"1.5.5.12-56c74bf"')]
thread_flags = []
if os.name == "nt":
    macros.extend([("HAVE_THREADS", "1"), ("restrict", "")])
elif os.name == "posix" and sys.platform not in ("emscripten", "wasi"):
    macros.append(("HAVE_THREADS", "1"))
    thread_flags.append("-pthread")

ffibuilder.set_source(
    "bz3.backends.cffi._bz3",
    '#include "libbz3.h"\n' + crc_source,
    sources=["dep/src/libbz3.c"] + sorted(glob("dep/src/coder/*.c")),
    include_dirs=include_dirs,
    define_macros=macros,
    extra_compile_args=thread_flags.copy(),
    extra_link_args=thread_flags.copy(),
    depends=[pxd_path.as_posix()] + glob("dep/src/sys/crc*") + glob("dep/src/sys/cpu.*"),
)

if __name__ == "__main__":
    ffibuilder.compile()
