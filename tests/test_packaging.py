"""Packaging tests. X-branch: every compass module, and tools/nearness.py, tools/nullshare.py and tools/track.py, has exactly as many branch sites
(tools/loc.py `branches`, counted from the syntax tree) as its cap, and no disguised branch (`disguised`: a dict keyed only by True, False
or None, or a tuple or list literal indexed by a non-constant). A module with no cap fails; a branch added or removed shows as a diff to the
table. X-pkg: the packages in pyproject.toml are exactly the dotted package names under compass/. NS1: tools/nullshare.py gives p0 in [0.86, 0.91] for n_rep = 3, z = 2 (seeded, 10^5 draws; the delta
audit measured 0.884), and the share of a constructed log counts only the UNRES edges of its first scan, the reads between its first P record
(FIND) and the next S or P record; a log whose first P record is not FIND counts (0, 0).

Reads  : the tree this file sits in, through tools/loc.py, and tests/navigator.toml. Writes: `ok NAME` / `FAIL NAME` lines; exit 1 on any FAIL.
Caps   : the README's module table (branch sites). A module that is not in the table is itself a failure (nothing is unplanned).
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

CAPS = {"compass/__init__.py": 0, "compass/_version.py": 0, "compass/kernel.py": 13, "compass/steering.py": 26, "compass/readers.py": 15,
        "compass/settings.py": 40, "compass/tables.py": 14, "compass/navigator.py": 32, "compass/log.py": 3, "compass/interpret.py": 13,
        "compass/replay.py": 30, "compass/cli.py": 11, "compass/wire/__init__.py": 0, "compass/wire/schema.py": 14, "compass/wire/channel.py": 27,
        "tools/nearness.py": 11, "tools/nullshare.py": 15, "tools/track.py": 48}


def xbranch():
    got = {**loc.modules(ROOT), **{f: loc.branches(ROOT / f) for f in ("tools/nearness.py", "tools/nullshare.py", "tools/track.py")}}
    bad = [f"{m} {n} != {CAPS.get(m, 'no cap')}" for m, n in got.items() if n != CAPS.get(m, -1)]
    bad += [f"{m} has {loc.disguised(ROOT / m)} disguised" for m in got if loc.disguised(ROOT / m)]
    print("\n".join("  " + o for o in bad), end="\n" * bool(bad))
    return not bad


def xpkg():
    listed = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["packages"]
    found = {".".join(p.parent.relative_to(ROOT).parts) for p in (ROOT / "compass").rglob("__init__.py")}
    return sorted(listed) == sorted(found)


def ns1():
    head = ["H", {"log": "compass-log/1", "mode": "steps", "settings": tomllib.loads((ROOT / "tests/navigator.toml").read_text())}]
    nodes = [0.0] * 5 + [float(i) for i in range(1, 13)] + [7.0] * 17
    reads = [r for i, v in enumerate(nodes) for rep in range(3) for r in (["R", 0, i, rep, "z", "ab"], ["R", 0, i, rep, v, "ab"])]
    reads[6 * 17:6 * 17] = [["S", 16, "FIND", "inside", "stay", 0, 0]]      # the first scan ends after the reads of node 16, the 17th node
    text, hold = ("".join(json.dumps(r) + "\n" for r in [head, ["P", phase, 0]] + reads) for phase in ("FIND", "HOLD"))
    return 0.86 <= nullshare.p0(3, 2.0) <= 0.91 and nullshare.share([text, text]) == (8, 32) and nullshare.share([hold, hold]) == (0, 0)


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
for name, check in (("X-branch", xbranch), ("X-pkg", xpkg), ("NS1", ns1), ("NS2", ns2)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
