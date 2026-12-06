"""
Copyright (c) 2008-2023 synodriver <diguohuangjiajinweijun@gmail.com>
"""

import os
import platform

if os.getenv("BZ3_USE_CFFI") is not None or platform.python_implementation() != "CPython":
    from bz3.backends import cffi as _backend
else:
    try:
        from bz3.backends import cython as _backend
    except ModuleNotFoundError as exc:
        if exc.name != "bz3.backends.cython._bz3":
            raise
        from bz3.backends import cffi as _backend


BZ3Compressor = _backend.BZ3Compressor
BZ3Decompressor = _backend.BZ3Decompressor
BZ3OmpCompressor = _backend.BZ3OmpCompressor
BZ3OmpDecompressor = _backend.BZ3OmpDecompressor
bound = _backend.bound
compress_file = _backend.compress_file
compress_into = _backend.compress_into
decompress_file = _backend.decompress_file
decompress_into = _backend.decompress_into
libversion = _backend.libversion
min_memory_needed = _backend.min_memory_needed
orig_size_sufficient_for_decode = _backend.orig_size_sufficient_for_decode
recover_file = _backend.recover_file
test_file = _backend.test_file
