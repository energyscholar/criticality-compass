"""Packaging tests. X-loc: every compass module is at or under its code-line cap, the total is at or under 2000, and tools/nullshare.py
is at or under its cap of 35, and tools/nearness.py at or under its cap of 140. X-pkg: the packages in pyproject.toml are exactly the dotted package names under compass/. NS1: tools/nullshare.py gives p0 in [0.86, 0.91] for n_rep = 3, z = 2 (seeded, 10^5 draws; the delta
audit measured 0.884), and the share of a constructed log counts only the UNRES edges of its first scan.

Reads  : the tree this file sits in, through tools/loc.py, and tests/navigator.toml. Writes: `ok NAME` / `FAIL NAME` lines; exit 1 on any FAIL.
Caps   : the README's module budget table. A module that is not in the table is itself a failure (nothing is unplanned).
NS1's log: 17 probes of three equal readings (so every error is 0), the first five equal and the rest rising by 1, give 4 UNRES edges
(A = 0 with no error is neither SIG+ nor SIG-) and 12 SIG+; a second scan of equal readings follows and must not be counted.
NS2: a log with no H record counts as zero edges: share([headerless, t]) == share([t]), share([headerless]) == (0, 0), and the script run on
a headerless file alone exits 0 and prints exactly `<file>: no header, not counted` and `no edges: no verdict`.
A later phase adds X-imp here.
"""
import json, pathlib, subprocess, sys, tempfile, tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import loc, nullshare

CAPS = {"compass/__init__.py": 0, "compass/_version.py": 1, "compass/kernel.py": 90, "compass/steering.py": 120, "compass/readers.py": 200,
        "compass/settings.py": 150, "compass/tables.py": 150, "compass/navigator.py": 350, "compass/log.py": 120, "compass/interpret.py": 200,
        "compass/replay.py": 100, "compass/cli.py": 120, "compass/wire/__init__.py": 0, "compass/wire/schema.py": 60, "compass/wire/channel.py": 120}
TOTAL = 2000


def xloc():
    mods = loc.modules(ROOT)
    over = [f"{m} {n} > {CAPS.get(m, 'no cap')}" for m, n in mods.items() if n > CAPS.get(m, -1)]
    over += [f"total {sum(mods.values())} > {TOTAL}"] * (sum(mods.values()) > TOTAL) + ["tools/nullshare.py > 35"] * (loc.count(ROOT / "tools/nullshare.py") > 35)
    over += ["tools/nearness.py > 140"] * (loc.count(ROOT / "tools/nearness.py") > 140)
    print("\n".join("  " + o for o in over), end="\n" * bool(over))
    return not over


def xpkg():
    listed = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["packages"]
    found = {".".join(p.parent.relative_to(ROOT).parts) for p in (ROOT / "compass").rglob("__init__.py")}
    return sorted(listed) == sorted(found)


def ns1():
    head = ["H", {"log": "compass-log/1", "mode": "steps", "settings": tomllib.loads((ROOT / "tests/navigator.toml").read_text())}]
    nodes = [0.0] * 5 + [float(i) for i in range(1, 13)] + [7.0] * 17
    reads = [r for i, v in enumerate(nodes) for rep in range(3) for r in (["R", 0, i, rep, "z", "ab"], ["R", 0, i, rep, v, "ab"])]
    text = "".join(json.dumps(r) + "\n" for r in [head, ["P", "FIND", 0]] + reads)
    return 0.86 <= nullshare.p0(3, 2.0) <= 0.91 and nullshare.share([text, text]) == (8, 32)


def ns2():
    nodes = [0.0] * 5 + [float(i) for i in range(1, 13)]
    reads = [r for i, v in enumerate(nodes) for rep in range(3) for r in (["R", 0, i, rep, "z", "ab"], ["R", 0, i, rep, v, "ab"])]
    headerless = "".join(json.dumps(r) + "\n" for r in [["P", "FIND", 0]] + reads)
    head = json.dumps(["H", {"log": "compass-log/1", "mode": "steps", "settings": tomllib.loads((ROOT / "tests/navigator.toml").read_text())}])
    with tempfile.TemporaryDirectory() as tmp:
        f = pathlib.Path(tmp, "headerless.jsonl")
        f.write_text(headerless)
        run = subprocess.run([sys.executable, str(ROOT / "tools/nullshare.py"), str(f)], capture_output=True, text=True)
    t = head + "\n" + headerless
    return (nullshare.share([headerless, t]) == nullshare.share([t]) and nullshare.share([headerless]) == (0, 0) and run.returncode == 0
            and run.stdout.splitlines() == [f"{f}: no header, not counted", "no edges: no verdict"])


bad = 0
for name, check in (("X-loc", xloc), ("X-pkg", xpkg), ("NS1", ns1), ("NS2", ns2)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
