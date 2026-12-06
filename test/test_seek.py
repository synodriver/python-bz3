"""
Copyright (c) 2008-2023 synodriver <diguohuangjiajinweijun@gmail.com>
"""

import os
import sys
from io import DEFAULT_BUFFER_SIZE, SEEK_END, BytesIO
from unittest import TestCase
from unittest.mock import patch

sys.path.append(".")

import bz3

current_dir = os.path.dirname(__file__)


class TestSeek(TestCase):
    def test_readall_caches_eof_and_size(self):
        data = b"abcdef" * DEFAULT_BUFFER_SIZE
        source = BytesIO(bz3.compress(data))
        with patch.object(source, "read", wraps=source.read) as read, bz3.open(source) as reader:
            self.assertEqual(reader.read(1), data[:1])
            self.assertEqual(reader.read(), data[1:])
            read.reset_mock()
            self.assertEqual(reader.read(), b"")
            self.assertEqual(reader.seek(0, SEEK_END), len(data))
            self.assertEqual(reader.read(1), b"")
            read.assert_not_called()
            self.assertEqual(reader.seek(-3, SEEK_END), len(data) - 3)
            self.assertEqual(reader.read(), data[-3:])

    def setUp(self) -> None:
        if not os.path.exists(os.path.join(current_dir, "test.bz3")):
            with bz3.open(
                os.path.join(current_dir, "test.bz3"), "wb", num_threads=os.cpu_count()
            ) as f:
                f.write(b"1111" * 1000)

    def test_seek(self):
        with bz3.open(
            os.path.join(current_dir, "test.bz3"), "rb", num_threads=os.cpu_count()
        ) as f:
            for i in range(100):
                self.assertEqual(f.read(1000), b"1" * 1000, "read error")
                f.seek(0, 2)
                f.seek(0, 0)
            pass

    def tearDown(self) -> None:
        print("done")


if __name__ == "__main__":
    import unittest

    unittest.main()
