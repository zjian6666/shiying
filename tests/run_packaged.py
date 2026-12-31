"""Execute the offline suite against a staged application, with its own interpreter."""
import sys
from pathlib import Path
import unittest

app = Path(sys.argv[1]).resolve()
tests = Path(__file__).resolve().parent
sys.path[:0] = [str(app), str(tests)]
import server
import yt_dlp

assert Path(server.__file__).resolve() == app / 'server.py'
assert Path(yt_dlp.__file__).resolve().is_relative_to(app)
assert Path(sys.executable).resolve().is_relative_to(app)
suite = unittest.defaultTestLoader.discover(str(tests), pattern='test_*.py')
if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
    raise SystemExit(1)
