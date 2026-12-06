from array import array
from io import BytesIO
from struct import pack
from unittest import TestCase, skipUnless

try:
    from bz3.backends import cffi, cython
except ModuleNotFoundError as exc:
    if exc.name not in ("bz3.backends.cffi._bz3", "bz3.backends.cython._bz3", "_cffi_backend"):
        raise
    cffi = cython = None


@skipUnless(cffi and cython, "both extensions required for differential tests")
class TestBackendParity(TestCase):
    block_size = 65 * 1024

    def test_incremental_calls(self):
        for count in (1, 2, 17):
            with self.subTest(count=count):
                encoders, decoders = [], []
                for backend in (cython, cffi):
                    if count == 1:
                        encoders.append(backend.BZ3Compressor(self.block_size))
                        decoders.append(backend.BZ3Decompressor())
                    else:
                        encoders.append(backend.BZ3OmpCompressor(self.block_size, count))
                        decoders.append(backend.BZ3OmpDecompressor(count))
                self.assertEqual(decoders[0].error(), decoders[1].error())
                source = (bytes(range(251)) * (self.block_size * (count + 1) // 251 + 1))
                encoded = bytearray()
                for chunk in (b"", source[:17], source[17:self.block_size], source[self.block_size:]):
                    a, b = [encoder.compress(chunk) for encoder in encoders]
                    self.assertEqual(a, b)
                    encoded.extend(a)
                for _ in range(2):
                    a, b = [encoder.flush() for encoder in encoders]
                    self.assertEqual(a, b)
                    encoded.extend(a)
                output = bytearray()
                for start, end in ((0, 8), (8, 10), (10, 17), (17, len(encoded))):
                    a, b = [decoder.decompress(encoded[start:end]) for decoder in decoders]
                    self.assertEqual(a, b)
                    self.assertEqual(decoders[0].unused_data, decoders[1].unused_data)
                    output.extend(a)
                self.assertEqual(output, source)

    def test_unsigned_fields_and_recovery(self):
        header = b"BZ3v1" + pack("<I", self.block_size)
        for value in (0x80000000, 0xffffffff):
            for stream in (b"BZ3v1" + pack("<I", value),
                           header + pack("<II", value, 1), header + pack("<II", 1, value)):
                messages = []
                for backend in (cython, cffi):
                    self.assertFalse(backend.test_file(BytesIO(stream)))
                    with self.assertRaises(ValueError) as exc:
                        backend.decompress_file(BytesIO(stream), BytesIO())
                    messages.append(str(exc.exception))
                self.assertEqual(*messages)

        # A shorter malformed payload must not expose bytes from a prior block.
        good = BytesIO()
        cython.compress_file(BytesIO(b"previous block"), good, self.block_size)
        stream = good.getvalue() + pack("<II", 3, 12) + b"bad"
        for backend in (cython, cffi):
            output = BytesIO()
            backend.recover_file(BytesIO(stream), output)
            self.assertEqual(output.getvalue(), b"previous blockbad" + bytes(9))
            for decoder in (backend.BZ3Decompressor(True), backend.BZ3OmpDecompressor(2, True)):
                self.assertEqual(decoder.decompress(stream), output.getvalue())

    def test_into_and_buffers(self):
        source = bytes(range(251)) * 800
        self.assertEqual(cython.libversion(), cffi.libversion())
        self.assertEqual(cython.min_memory_needed(self.block_size), cffi.min_memory_needed(self.block_size))
        frames = []
        for backend in (cython, cffi):
            out = bytearray(backend.bound(len(source)))
            n = backend.compress_into(memoryview(source).cast("c"), out, self.block_size)
            frames.append(out[:n])
            with self.assertRaises(BufferError):
                backend.compress_into(source, bytes(len(out)))
            with self.assertRaises(ValueError):
                backend.compress_into(array("H", [1, 2]), out)
            with self.assertRaises(BufferError):
                backend.compress_into(memoryview(source)[::2], out)
        self.assertEqual(*frames)
        for backend, frame in zip((cython, cffi), reversed(frames)):
            out = bytearray(len(source))
            self.assertEqual(backend.decompress_into(frame, out), len(source))
            self.assertEqual(out, source)
