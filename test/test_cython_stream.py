from io import BytesIO
from struct import pack
from unittest import TestCase
from unittest.mock import patch

import bz3
from bz3 import backends


class ShortReader(BytesIO):
    def read(self, size):
        return super().read(min(7, size))


class TestCythonStream(TestCase):
    block_size = 65 * 1024

    def test_compress_file_output_errors(self):
        # Empty input reaches the final flush without an earlier block flush.
        for method in ("write", "flush"):
            with self.subTest(method=method):
                out = BytesIO()
                with patch.object(out, method, side_effect=OSError(method)):
                    with self.assertRaisesRegex(OSError, method):
                        bz3.compress_file(BytesIO(), out, self.block_size)

    def test_split_header_and_openmp_batches(self):
        for size in (1, self.block_size, 2 * self.block_size - 1, 5 * self.block_size + 1):
            with self.subTest(size=size):
                data = (bytes(range(256)) * (size // 256 + 1))[:size]
                packed = bz3.compress(data, self.block_size, num_threads=2)
                self.assertEqual(packed, bz3.compress(data, self.block_size))
                for decoder in (backends.BZ3Decompressor(), backends.BZ3OmpDecompressor(2)):
                    self.assertEqual(decoder.decompress(packed[:8]), b"")
                    self.assertEqual(decoder.decompress(packed[8:]), data)

    def test_short_reads_and_truncation(self):
        data = b"short reads across headers and payload"
        packed = bz3.compress(data, self.block_size)
        for decode in (bz3.decompress_file, bz3.recover_file):
            out = BytesIO()
            decode(ShortReader(packed), out)
            self.assertEqual(out.getvalue(), data)
        self.assertTrue(bz3.test_file(ShortReader(packed)))
        self.assertTrue(bz3.test_file(BytesIO(packed[:9])))
        for cut in (8, 10, 13, 16, 17, len(packed) - 1):
            with self.subTest(cut=cut):
                partial = packed[:cut]
                self.assertFalse(bz3.test_file(ShortReader(partial)))
                with self.assertRaises(ValueError):
                    bz3.test_file(ShortReader(partial), should_raise=True)
                for decode in (bz3.decompress_file, bz3.recover_file):
                    with self.assertRaises(ValueError):
                        decode(ShortReader(partial), BytesIO())
                for threads in (1, 2):
                    with self.assertRaises(ValueError):
                        bz3.decompress(partial, num_threads=threads)
                    with bz3.open(BytesIO(partial), "rb", num_threads=threads) as reader:
                        with self.assertRaises(ValueError):
                            reader.read()

    def test_block_length_limits(self):
        header = bz3.compress(b"", self.block_size)
        for compressed, original in ((8, self.block_size + 1), (bz3.bound(self.block_size) + 1, 1)):
            stream = header + pack("<II", compressed, original)
            for decoder in (backends.BZ3Decompressor(), backends.BZ3OmpDecompressor(2)):
                with self.assertRaisesRegex(ValueError, "Inconsistent headers"):
                    decoder.decompress(stream)
            with self.assertRaisesRegex(ValueError, "Inconsistent headers"):
                bz3.test_file(BytesIO(stream), should_raise=True)

    def test_unwritten_file_stays_empty(self):
        for threads in (1, 2):
            out = BytesIO()
            with bz3.open(out, "wb", block_size=self.block_size, num_threads=threads):
                pass
            self.assertEqual(out.getvalue(), b"")

    def test_openmp_thread_count(self):
        for count in (0, -1, 1 << 31):
            with self.assertRaises((ValueError, OverflowError)):
                backends.BZ3OmpCompressor(self.block_size, count)
            with self.assertRaises((ValueError, OverflowError)):
                backends.BZ3OmpDecompressor(count)
