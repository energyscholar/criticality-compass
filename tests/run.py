"""Runs every tests/test_*.py script and prints its `ok NAME` / `FAIL NAME` lines; exit 1 if any script failed."""
import pathlib, subprocess, sys

bad = 0
for script in sorted(pathlib.Path(__file__).resolve().parent.glob("test_*.py")):
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
    print(r.stdout + r.stderr, end="")
    bad += r.returncode != 0
sys.exit(1 if bad else 0)
