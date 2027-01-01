"""
Copyright (c) 2008-2023 synodriver <diguohuangjiajinweijun@gmail.com>
"""

import sys

import bz3

sys.path.append(".")
import io
import os
import tarfile
import tempfile
from random import randint
from unittest import TestCase

from bz3 import (
    bound,
    compress_file,
    compress_into,
    decompress_file,
    decompress_into,
    libversion,
)
from bz3 import open as bz3_open
from bz3 import test_file as bz3_test_file

# os.environ["BZ3_USE_CFFI"] = "1"


def _create_test_tar(path: str) -> bytes:
    entries = (
        ("repetitive.bin", b"bzip3-test-block-" * 70000),
        ("bytes.bin", bytes(range(256)) * 4500),
    )
    with tarfile.open(path, "w") as tf:
        for name, payload in entries:
            info = tarfile.TarInfo(name=name)
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
    with open(path, "rb") as f:
        return f.read()


class TestCompress(TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmpdir = self._tmpdir.name

    def _path(self, name: str) -> str:
        return os.path.join(self.tmpdir, name)

    def test_compress(self):
        input_path = self._path("test_input.tar")
        compressed_path = self._path("compressed.bz3")
        _create_test_tar(input_path)
        with open(input_path, "rb") as inp, open(compressed_path, "wb") as out:
            compress_file(inp, out, 1000 * 1000)
        with open(compressed_path, "rb") as inp:
            self.assertTrue(bz3_test_file(inp, True))

    def test_decompress(self):
        input_path = self._path("test_input.tar")
        compressed_path = self._path("compressed.bz3")
        output_path = self._path("output.tar")
        expected = _create_test_tar(input_path)
        with open(input_path, "rb") as inp, open(compressed_path, "wb") as out:
            compress_file(inp, out, 1000 * 1000)
        with open(compressed_path, "rb") as inp, open(output_path, "wb") as out:
            decompress_file(inp, out)
        with open(output_path, "rb") as out:
            self.assertEqual(out.read(), expected)

    def test_filelike_write(self):
        path = self._path("test.bz3")
        with bz3_open(path, "wt", encoding="utf-8") as f:
            f.write("test data")
        with bz3_open(path, "rt", encoding="utf-8") as f:
            self.assertEqual(f.read(), "test data")

    def test_filelike_seek(self):
        path = self._path("test.bz3")
        with bz3_open(path, "wt", encoding="utf-8") as f:
            f.write("test data")
        with bz3_open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(0, 0)
            self.assertEqual(f.read(), b"test data")

    def test_zerocopy(self):
        outsize = bound(100)
        out = bytearray(200)
        out2 = bytearray(200)
        for i in range(1000):
            inp = bytes([randint(0, 255) for _ in range(100)])
            buffer_updated = compress_into(inp, out)
            buffer_updated = decompress_into(out[:buffer_updated], out2)
            self.assertEqual(bytes(out2[:buffer_updated]), inp)

    def test_version(self):
        self.assertRegex(libversion(), r"^[0-9]+\.[0-9]+")

    def test_zerosize(self):
        self.assertEqual(bz3.decompress(bz3.compress(b"")), b"", 'fail to compress b""')


if __name__ == "__main__":
    import unittest

    unittest.main()
