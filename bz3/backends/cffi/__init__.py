import sys
from struct import Struct
from typing import IO

from bz3.backends.cffi._bz3 import ffi, lib

if sys.version_info >= (3, 12):
    from collections.abc import Buffer as _Buffer
else:
    from array import array
    from mmap import mmap

    _Buffer = bytes | bytearray | memoryview | array | mmap

_U32 = Struct("<I")
_SIZES = Struct("<II")
_MAGIC = b"BZ3v1"
_BAD_SIZES = "Failed to decode a block: Inconsistent headers."


def KiB(x: int) -> int:
    return x * 1024


def MiB(x: int) -> int:
    return x * 1024 * 1024


_MIN_BLOCK = KiB(65)
_MAX_BLOCK = MiB(511)


def _integer(value: int, bits: int, signed: bool = True) -> int:
    # Match the range check at the Cython entry point before calling C.
    if not hasattr(type(value), "__int__") and not hasattr(type(value), "__index__"):
        raise TypeError("an integer is required")
    value = int(value)
    if not signed and value < 0:
        raise OverflowError("can't convert negative value to unsigned integer")
    minimum = -(1 << (bits - 1)) if signed else 0
    maximum = (1 << (bits - 1 if signed else bits)) - 1
    if not minimum <= value <= maximum:
        raise OverflowError("Python int too large to convert to C integer")
    return value


def _byte_view(data: _Buffer | None, writable: bool = False) -> memoryview:
    if data is None:
        data = bytearray() if writable else b""
    view = memoryview(data)
    if writable and view.readonly:
        raise BufferError("Object is not writable.")
    if not view.c_contiguous:
        raise BufferError("memoryview: underlying buffer is not C-contiguous")
    if view.ndim != 1:
        raise ValueError(f"Buffer has wrong number of dimensions (expected 1, got {view.ndim})")
    if view.format == "B":
        return view
    if sys.byteorder == "little" and view.format.startswith((">", "!")):
        raise ValueError("Big-endian buffer not supported on little-endian compiler")
    if sys.byteorder == "big" and view.format.startswith("<"):
        raise ValueError("Little-endian buffer not supported on big-endian compiler")
    if view.format.lstrip("@^=<>!") not in ("B", "c"):
        raise ValueError("expected an unsigned byte buffer")
    return view.cast("B")


def check_file(file: object) -> bool:
    return hasattr(file, "read") and hasattr(file, "write")


def _check_file(file: object, name: str) -> None:
    if not check_file(file):
        raise TypeError("%s except a file-like object, got %s" % (name, type(file).__name__))


def _header_error(header: bytes | bytearray) -> str | None:
    if len(header) < 9:
        return "Invalid file. Reason: Smaller than magic header"
    if header[:5] != _MAGIC:
        return "Invalid signature"
    if not _MIN_BLOCK <= _U32.unpack_from(header, 5)[0] <= _MAX_BLOCK:
        return "The input file is corrupted. Reason: Invalid block size in the header"
    return None


def _read_bytes(file: IO[bytes], size: int) -> bytes | None:
    data = file.read(size)
    if data is not None and not isinstance(data, bytes):
        raise TypeError("Expected bytes, got %s" % type(data).__name__)
    return data


def _read_file_data(file: IO[bytes], size: int) -> bytes:
    chunk = _read_bytes(file, size)
    if chunk is None:
        raise BlockingIOError("read() would block")
    if len(chunk) == size or not chunk:
        return chunk
    data = bytearray()
    while chunk:
        if len(chunk) > size - len(data):
            raise ValueError("read() returned more bytes than requested")
        data.extend(chunk)
        if len(data) == size:
            break
        chunk = _read_bytes(file, size - len(data))
        if chunk is None:
            raise BlockingIOError("read() would block")
    return bytes(data)


class _Blocks:
    """One native state and scratch buffer per block in a batch."""

    def __init__(self, block_size: int, count: int) -> None:
        if not _MIN_BLOCK <= block_size <= _MAX_BLOCK:
            raise MemoryError("Failed to create a block encoder state")
        self.states: list[ffi.CData] = []
        self.buffers: list[ffi.CData] = []
        self.capacity = lib.bz3_bound(block_size)
        try:
            for _ in range(count):
                state = lib.bz3_new(block_size)
                if state == ffi.NULL:
                    raise MemoryError("Failed to create a block encoder state")
                try:
                    owner = ffi.gc(state, lib.bz3_free, lib.bz3_min_memory_needed(block_size))
                except BaseException:
                    lib.bz3_free(state)
                    raise
                self.states.append(owner)
                self.buffers.append(ffi.new("uint8_t[]", self.capacity))
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        for state in self.states:
            ffi.release(state)
        self.states.clear()
        self.buffers.clear()

    def encode(self, sizes: list[int]) -> list[int] | ffi.CData:
        if len(sizes) == 1:
            encoded = [lib.bz3_encode_block(self.states[0], self.buffers[0], sizes[0])]
        else:
            encoded = ffi.new("int32_t[]", sizes)
            # Upstream documents at most 16 blocks per native call.
            for first in range(0, len(sizes), 16):
                end = min(first + 16, len(sizes))
                lib.bz3_encode_blocks(self.states[first:end], self.buffers[first:end],
                                      encoded + first, end - first)
        for i, size in enumerate(encoded):
            if size == -1:
                raise ValueError("Failed to encode a block: %s" % ffi.string(lib.bz3_strerror(self.states[i])))
        return encoded

    def load(self, i: int, source: bytes | ffi.CData, size: int, original: int,
             recover: bool) -> None:
        ffi.memmove(self.buffers[i], source, size)
        if recover and original > size:
            lib.memset(self.buffers[i] + size, 0, original - size)

    def decode(self, sizes: list[int], originals: list[int]) -> None:
        if len(sizes) == 1:
            lib.bz3_decode_block(self.states[0], self.buffers[0], self.capacity, sizes[0], originals[0])
        else:
            for first in range(0, len(sizes), 16):
                end = min(first + 16, len(sizes))
                lib.bz3_decode_blocks(self.states[first:end], self.buffers[first:end],
                                      [self.capacity] * (end - first), sizes[first:end],
                                      originals[first:end], end - first)

    def error(self, i: int) -> bytes | None:
        state = self.states[i]
        if lib.bz3_last_error(state) != lib.BZ3_OK:
            return ffi.string(lib.bz3_strerror(state))
        return None


class _Compressor:
    def _init(self, block_size: int, count: int) -> None:
        if not _MIN_BLOCK <= block_size <= _MAX_BLOCK:
            raise ValueError("Block size must be between 65 KiB and 511 MiB")
        self._block_size = block_size
        self._count = count
        self._blocks = _Blocks(block_size, count)
        self._pending = bytearray()
        self._have_header = False

    @property
    def block_size(self) -> int:
        return self._block_size

    def _encode(self, flush: bool) -> bytes:
        result = bytearray()
        batch_size = self.block_size * self._count
        limit = len(self._pending)
        if not flush:
            limit -= limit % batch_size
        offset = 0
        try:
            with ffi.from_buffer(self._pending) as source:
                while offset < limit:
                    end = min(offset + batch_size, limit)
                    sizes = []
                    for i, start in enumerate(range(offset, end, self.block_size)):
                        size = min(end - start, self.block_size)
                        ffi.memmove(self._blocks.buffers[i], source + start, size)
                        sizes.append(size)
                    for i, size in enumerate(self._blocks.encode(sizes)):
                        result.extend(_SIZES.pack(size, sizes[i]))
                        result.extend(ffi.buffer(self._blocks.buffers[i], size))
                    offset = end
        finally:
            if offset:
                del self._pending[:offset]
        return bytes(result)

    def compress(self, data: _Buffer) -> bytes:
        self._pending.extend(_byte_view(data))
        header = b""
        if not self._have_header:
            header = _MAGIC + _U32.pack(self.block_size)
            self._have_header = True
        if len(self._pending) < self.block_size * self._count:
            return header
        return header + self._encode(False)

    def flush(self) -> bytes:
        return self._encode(True) if self._pending else b""


class BZ3Compressor(_Compressor):
    def __init__(self, block_size: int) -> None:
        self._init(_integer(block_size, 32, signed=False), 1)

    def error(self) -> str | None:
        error = self._blocks.error(0)
        return error.decode() if error else None


def _thread_count(numthreads: int) -> int:
    count = _integer(numthreads, 32)
    if count < 1:
        raise ValueError("numthreads must be positive")
    return count


class BZ3OmpCompressor(_Compressor):
    def __init__(self, block_size: int, numthreads: int) -> None:
        self._init(_integer(block_size, 32), _thread_count(numthreads))

    @property
    def numthreads(self) -> int:
        return self._count

    def error(self) -> list[str]:
        return [error.decode() for error in map(self._blocks.error, range(self._count)) if error]


class _Decompressor:
    _error_message: str

    def _init(self, count: int, ignore_error: bool) -> None:
        self._count = count
        self._ignore_error = bool(ignore_error)
        self._pending = bytearray()
        self._block_size = 0
        self._blocks: _Blocks | None = None

    @property
    def block_size(self) -> int:
        return self._block_size

    @property
    def ignore_error(self) -> bool:
        return self._ignore_error

    @property
    def unused_data(self) -> bytes:
        return bytes(self._pending)

    def decompress(self, data: _Buffer) -> bytes:
        view = _byte_view(data)
        if not view:
            return b""
        self._pending.extend(view)
        if self._blocks is None:
            if len(self._pending) < 9:
                return b""
            header_error = _header_error(self._pending)
            if header_error:
                raise ValueError(header_error)
            block_size = _U32.unpack_from(self._pending, 5)[0]
            self._blocks = _Blocks(block_size, self._count)
            self._block_size = block_size
            del self._pending[:9]

        result = bytearray()
        offset = consumed = 0
        try:
            with ffi.from_buffer(self._pending) as source:
                while offset + 8 <= len(self._pending):
                    sizes, originals = [], []
                    for i in range(self._count):
                        if offset + 8 > len(self._pending):
                            break
                        size, original = _SIZES.unpack_from(self._pending, offset)
                        if original > self.block_size or size > self._blocks.capacity:
                            raise ValueError(_BAD_SIZES)
                        end = offset + 8 + size
                        if end > len(self._pending):
                            break
                        self._blocks.load(i, source + offset + 8, size, original, self.ignore_error)
                        offset = end
                        sizes.append(size)
                        originals.append(original)
                    if sizes:
                        self._blocks.decode(sizes, originals)
                    for i, original in enumerate(originals):
                        error = self._blocks.error(i)
                        if error:
                            if not self.ignore_error:
                                raise ValueError(self._error_message % error)
                            print("Writing invalid block: " + error.decode(), file=sys.stderr)
                        result.extend(ffi.buffer(self._blocks.buffers[i], original))
                    if isinstance(self, BZ3Decompressor):
                        # The scalar decoder consumes each completed block immediately.
                        # The parallel decoder commits the input after the whole call.
                        consumed = offset
                    if len(sizes) < self._count:
                        break
                consumed = offset
        finally:
            if consumed:
                del self._pending[:consumed]
        return bytes(result)


class BZ3Decompressor(_Decompressor):
    _error_message = "Failed to decode a block: %s"

    def __init__(self, ignore_error: bool = False) -> None:
        self._init(1, ignore_error)

    def error(self) -> str | None:
        error = self._blocks.error(0) if self._blocks else None
        return error.decode() if error else None


class BZ3OmpDecompressor(_Decompressor):
    _error_message = "Failed to decode data: %s"

    def __init__(self, numthreads: int, ignore_error: bool = False) -> None:
        self._init(_thread_count(numthreads), ignore_error)

    @property
    def numthreads(self) -> int:
        return self._count

    def error(self) -> list[str]:
        if self._blocks is None:
            return []
        return [error.decode() for error in map(self._blocks.error, range(self._count)) if error]


def compress_file(input: IO[bytes], output: IO[bytes], block_size: int) -> None:
    block_size = _integer(block_size, 32)
    _check_file(input, "input")
    _check_file(output, "output")
    blocks = _Blocks(block_size, 1)
    try:
        output.write(_MAGIC)
        output.write(_U32.pack(block_size))
        while True:
            data = _read_bytes(input, block_size)
            if not data:
                break
            if len(data) > block_size:
                raise ValueError("read() returned more bytes than requested")
            ffi.memmove(blocks.buffers[0], data, len(data))
            size = blocks.encode([len(data)])[0]
            output.write(_U32.pack(size))
            output.write(_U32.pack(len(data)))
            output.write(ffi.buffer(blocks.buffers[0], size)[:])
            output.flush()
    finally:
        blocks.close()
        output.flush()


def _invalid(message: str, should_raise: bool) -> bool:
    if should_raise:
        raise ValueError(message)
    return False


def _decode_file(input: IO[bytes], output: IO[bytes] | None, recover: bool, should_raise: bool) -> bool:
    header = _read_file_data(input, 9)
    header_error = _header_error(header)
    if header_error:
        return _invalid(header_error, should_raise)
    block_size = _U32.unpack_from(header, 5)[0]
    blocks = _Blocks(block_size, 1)
    try:
        while True:
            header = _read_file_data(input, 8)
            if not header:
                return True
            if len(header) < 8:
                return _invalid("Truncated block header", should_raise)
            size, original = _SIZES.unpack(header)
            if original > block_size or size > blocks.capacity:
                return _invalid(_BAD_SIZES, should_raise)
            data = _read_file_data(input, size)
            if len(data) != size:
                return _invalid("Truncated block data", should_raise)
            blocks.load(0, data, size, original, recover)
            blocks.decode([size], [original])
            error = blocks.error(0)
            if error:
                if not recover:
                    return _invalid("Failed to decode a block: %r" % error, should_raise)
                print("Writing invalid block: " + error.decode(), file=sys.stderr)
            if output is not None:
                output.write(ffi.buffer(blocks.buffers[0], original)[:])
                output.flush()
    finally:
        blocks.close()
        if output is not None:
            output.flush()


def decompress_file(input: IO[bytes], output: IO[bytes]) -> None:
    _check_file(input, "input")
    _check_file(output, "output")
    _decode_file(input, output, False, True)


def recover_file(input: IO[bytes], output: IO[bytes]) -> None:
    _check_file(input, "input")
    _check_file(output, "output")
    _decode_file(input, output, True, True)


def test_file(input: IO[bytes], should_raise: bool = False) -> bool:
    _check_file(input, "input")
    return _decode_file(input, None, False, should_raise)


def bound(input_size: int) -> int:
    return lib.bz3_bound(_integer(input_size, ffi.sizeof("size_t") * 8, signed=False))


def compress_into(data: _Buffer, out: _Buffer, block_size: int = 1000000) -> int:
    """Compress data into a writable contiguous byte buffer."""
    data, out = _byte_view(data), _byte_view(out, writable=True)
    out_size = ffi.new("size_t *", len(out))
    bzerr = lib.bz3_compress(_integer(block_size, 32, signed=False), ffi.from_buffer(data),
                             ffi.from_buffer(out, require_writable=True), len(data), out_size)
    if bzerr != lib.BZ3_OK:
        raise ValueError(f"bz3_compress() failed with error code {bzerr}")
    return out_size[0]


def decompress_into(data: _Buffer, out: _Buffer) -> int:
    """Decompress data into a writable contiguous byte buffer."""
    data, out = _byte_view(data), _byte_view(out, writable=True)
    out_size = ffi.new("size_t *", len(out))
    bzerr = lib.bz3_decompress(ffi.from_buffer(data), ffi.from_buffer(out, require_writable=True),
                               len(data), out_size)
    if bzerr != lib.BZ3_OK:
        raise ValueError(f"bz3_decompress() failed with error code {bzerr}")
    return out_size[0]


def min_memory_needed(block_size: int) -> int:
    return lib.bz3_min_memory_needed(_integer(block_size, 32))


def orig_size_sufficient_for_decode(block: _Buffer, orig_size: int) -> int:
    block = _byte_view(block)
    return lib.bz3_orig_size_sufficient_for_decode(
        ffi.from_buffer(block), len(block), _integer(orig_size, 32)
    )


def libversion() -> str:
    return ffi.string(lib.bz3_version()).decode()
