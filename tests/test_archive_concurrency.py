"""Regression for cross-process contention and release after a failed write."""

import subprocess
import sys

import pytest

from juya.archive import locked

PROBE = """
import sys
from pathlib import Path
from filelock import FileLock, Timeout
try:
    with FileLock(Path(sys.argv[1]) / ".archive.lock", timeout=0.25):
        print("acquired")
except Timeout:
    print("busy")
"""


def test_archive_excludes_other_process_and_unlocks_on_error(tmp_path):
    def probe():
        return subprocess.check_output([sys.executable, "-c", PROBE, str(tmp_path)], text=True).strip()

    with pytest.raises(RuntimeError, match="cancel"):
        with locked(tmp_path):
            assert probe() == "busy"
            raise RuntimeError("cancel")
    assert probe() == "acquired"
