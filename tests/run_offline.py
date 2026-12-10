"""Run the suite with isolated output paths and no network or child processes."""

import os
import sys
import tempfile
import unittest
from pathlib import Path


def block_external_io(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr",
                 "socket.getnameinfo", "socket.sendto", "subprocess.Popen", "os.system", "os.startfile"}:
        raise AssertionError(f"Offline suite forbids {event}")


def main():
    with tempfile.TemporaryDirectory(prefix="mahjong-test-") as folder:
        root = Path(folder)
        os.environ["MAJSOUL_RATING_OUTPUTS"] = str(root / "reports")
        os.environ["MAJSOUL_RATING_RUNTIME"] = str(root / "runtime")
        os.environ["MPLCONFIGDIR"] = str(root / "matplotlib")
        os.environ.pop("MAJSOUL_RATING_LEGACY_HISTORY", None)
        sys.addaudithook(block_external_io)
        suite = unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parent))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() and result.testsRun else 1


if __name__ == "__main__":
    raise SystemExit(main())
