"""
Copyright (c) 2008-2023 synodriver <diguohuangjiajinweijun@gmail.com>
"""

import os
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
# Each event maps to the allocator (or object) whose lifetime it describes.
ALLOCATIONS = {
    "PyMem_Malloc": "PyMem",
    "PyMem_Calloc": "PyMem",
    "bz3_new": "bz3_state",
    "BZ3OmpDecompressor __cinit__": "BZ3OmpDecompressor",
}
RELEASES = {
    "PyMem_Free": "PyMem",
    "bz3_free": "bz3_state",
    "BZ3OmpDecompressor __dealloc__": "BZ3OmpDecompressor",
}


def check_memlog(lines):
    live = {}
    allocations = Counter()
    for lineno, line in enumerate(lines, 1):
        event, _, address = line.strip().rpartition(" ")
        family = ALLOCATIONS.get(event) or RELEASES.get(event)
        if family is None:
            continue  # stderr can also contain diagnostics and test output
        key = (family, int(address, 16))
        if event in ALLOCATIONS:
            if key in live:
                raise ValueError(f"line {lineno}: {line.strip()} already allocated at line {live[key]}")
            live[key] = lineno
            allocations[event] += 1
        elif key not in live:
            raise ValueError(f"line {lineno}: {line.strip()} has no matching allocation")
        else:
            del live[key]
    if live:
        raise ValueError(f"allocations missing a release (family, address -> line): {live}")
    if not allocations:
        raise ValueError("no MEMLOG events")
    return allocations


class TestMemlog(unittest.TestCase):
    def test_interleaved_allocations_and_reuse(self):
        events = (
            "PyMem_Malloc A", "bz3_new B", "PyMem_Free A",
            "PyMem_Calloc 0xa", "bz3_free B", "PyMem_Free A",
        )
        self.assertEqual(sum(check_memlog(events).values()), 3)

    def test_invalid_logs(self):
        for events in (
            (),
            ("PyMem_Malloc A",),
            ("PyMem_Free A", "PyMem_Malloc A"),
            ("PyMem_Malloc A", "PyMem_Calloc A"),
            ("PyMem_Malloc A", "PyMem_Free A", "PyMem_Free A"),
            ("PyMem_Malloc A", "bz3_free A"),
        ):
            with self.subTest(events=events), self.assertRaises(ValueError):
                check_memlog(events)

    def test_saved_logs(self):
        paths = sorted(TEST_DIR.glob("mem*.log"))
        if not paths:
            self.skipTest("no saved debug logs")
        for path in paths:
            with self.subTest(path=path), path.open(encoding="utf-8") as log:
                check_memlog(log)

    def run_logged_tests(self, *cases):
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join([str(TEST_DIR.parent), env.get("PYTHONPATH", "")])
        tests = ["test_cython_stream.TestCythonStream." + case for case in cases]
        child = subprocess.run(
            [sys.executable, "-m", "unittest", "-q", *tests],
            cwd=str(TEST_DIR), env=env, stderr=subprocess.PIPE, universal_newlines=True,
        )
        self.assertEqual(child.returncode, 0, child.stderr)
        return check_memlog(child.stderr.splitlines())

    def test_current_extension(self):
        from bz3 import backends

        if not backends.BZ3Compressor.__module__.startswith("bz3.backends.cython"):
            self.skipTest("Cython backend required")
        from bz3.backends.cython import _bz3

        if not _bz3._memdebug_enabled:
            self.skipTest("build the Cython extension with --debug --force")
        allocations = self.run_logged_tests("test_compress_file_output_errors")
        self.assertEqual(allocations, {"bz3_new": 2, "PyMem_Malloc": 2})
        allocations = self.run_logged_tests(
            "test_split_header_and_openmp_batches",
            "test_openmp_thread_count",
            "test_short_reads_and_truncation",
        )
        self.assertEqual(set(allocations), set(ALLOCATIONS))


if __name__ == "__main__":
    unittest.main()
