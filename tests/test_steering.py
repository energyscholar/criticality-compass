"""Steering tests: S-seal, S-plant, S1-S6, LV1.

S-seal walks the AST of compass/: only steering.py imports compass.kernel; only steering, readers, log, interpret and replay read
`.v` / `.e` (a Probe's fields); only cli.py imports time, datetime or timeit; and navigator.py exists and defines
run(settings, channel, log) with exactly those parameters (a tree without navigator.py fails the seal).
S-plant checks that S-seal can fail: three planted navigator files, each with one violation, are each reported.
"""
import ast, math, pathlib, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import kernel, readers, steering, tables

PROBE_READERS = {"steering.py", "readers.py", "log.py", "interpret.py", "replay.py"}
CLOCKS = {"time", "datetime", "timeit"}
ITEMS = ("reduce", "across_sensors", "across_reps", "class")


def imported(n, pkg):
    """The dotted names an import node brings in, with relative imports resolved against the file's package parts `pkg`."""
    if isinstance(n, ast.Import):
        return {a.name for a in n.names}
    if not isinstance(n, ast.ImportFrom):
        return set()
    base = ".".join(pkg[:len(pkg) - n.level + 1] if n.level else ()) + ("." if n.level and n.module else "") + (n.module or "")
    return {base} | {f"{base}.{a.name}" for a in n.names}


def seal(root):
    """Every violation of the seal in the tree at `root`, as short sentences."""
    found = []
    files = sorted(pathlib.Path(root, "compass").rglob("*.py"))
    for p in files:
        tree = ast.parse(p.read_text())
        pkg = p.relative_to(root).parent.parts
        for n in ast.walk(tree):
            names = imported(n, pkg)
            found += [f"{p.name} imports the kernel"] * (p.name != "steering.py" and any(x.startswith("compass.kernel") for x in names))
            found += [f"{p.name} imports a clock"] * (p.name != "cli.py" and any(x.split(".")[0] in CLOCKS for x in names))
            found += [f"{p.name} reads a probe field"] * (p.name not in PROBE_READERS and isinstance(n, ast.Attribute) and n.attr in ("v", "e"))
        if p.name == "navigator.py":
            runs = [f.args for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == "run"]
            sigs = [[a.arg for a in r.posonlyargs + r.args + r.kwonlyargs] + [r.vararg, r.kwarg] for r in runs]
            found += ["navigator.run is not run(settings, channel, log)"] * (sigs != [["settings", "channel", "log", None, None]])
    found += ["navigator.py is missing"] * (pathlib.Path(root, "compass/navigator.py") not in files)
    return found


def s_seal():
    return seal(ROOT) == []


def s_plant():
    good = "def run(settings, channel, log):\n    pass\n"
    plants = ["def step(hi, lo):\n    return hi.v - lo.v\n" + good, "import timeit\n" + good, "def run(settings, channel, log, clock):\n    pass\n"]
    ok = True
    for text in plants:
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "compass").mkdir()
            pathlib.Path(tmp, "compass/navigator.py").write_text(text)
            ok &= seal(tmp) != []
    return ok


def m_table(**extra):
    """A declared [M] for the fluct reader, with `extra` keys merged in."""
    return {"relation": "steering-path", "direction": "dial-coordinate", "provenance": "Steering", "origin_ruling": "2026-11-15",
            "reduce": {"fluct": "variance"}, "across_sensors": "mean-after-reduce", "across_reps": "mean", "class": "interval-vs-zero",
            "resolution": {"z": 2.0}, "error": "replicate-se", "n_rep": 3, "selection": {"find": "largest-min-abs-A"},
            "keeps": dict.fromkeys(ITEMS, "k" * 120), "discards": dict.fromkeys(ITEMS, "d"), **extra}


def s1():
    # a peak triple: readings 0, 2, -5. A_lo = 2, A_hi = -7, B at the centre edge = -5 = r2 - r0 (and B at the terminal edge = 2).
    probes = [readers.Probe(v, 0.1) for v in (0.0, 2.0, -5.0)]
    c = steering.triple(steering.parse_m(m_table()), probes)
    rel = kernel.declare(3, [(1, 0), (2, 1)], [kernel.Provenance.STEERING] * 2)
    a = kernel.A(kernel.nodefield([[0.0, 2.0, -5.0]]), rel)
    want = (tuple(a.spatial[0].tolist()), tuple(kernel.B(a, rel).spatial[0].tolist()))
    return (c.a, c.b) == want and c.code == ("SIG+", "SIG-", "SIG-") and c.b[1] == -5.0 - 0.0


def s2():
    m = steering.parse_m(m_table())
    cells = [steering.triple(m, [readers.Probe(v, 0.1) for v in vs]) for vs in ((0.0, 1.0, 0.5), (0.0, math.nan, 0.5))]
    return (steering.R is tables.NOT_EVALUATED and all(c.r is tables.NOT_EVALUATED and not isinstance(c.r, float) for c in cells)
            and cells[1].code is tables.NOT_EVALUATED)


def s3():
    m = steering.parse_m(m_table())
    refused = [m_table(reduce={"fluct": "detrended-variance"}), m_table(rho_base=0.5), m_table(keeps=dict.fromkeys(ITEMS, "k" * 121))]
    got = [steering.parse_m(t) for t in refused]
    return (isinstance(m, steering.M) and (m.reader, m.z, m.n_rep) == ("fluct", 2.0, 3)
            and all(isinstance(r, tables.Refused) and r.terminal == "REFUSED_SETTINGS" for r in got))


def s4():
    # a declared confidence resolves once to t(0.95, n_rep - 1); the same edge is UNRES with it and SIG+ with a declared z = 2
    e = 0.3 / math.sqrt(2)
    edge = lambda m: steering.path(steering.parse_m(m), [readers.Probe(0.0, e), readers.Probe(1.0, e)]).code
    conf = m_table(resolution={"confidence": 0.95})
    return edge(conf) == ("UNRES",) and edge(m_table()) == ("SIG+",) and steering.parse_m(conf).z == 4.303


def s5():
    # the quantile table is keyed by nu; the refusals: confidence 0.9, n_rep out of the table, both keys, neither key; a z file parses
    refused = [m_table(resolution={"confidence": 0.9}), m_table(resolution={"confidence": 0.95}, n_rep=40),
               m_table(resolution={"confidence": 0.95, "z": 2.0}), m_table(resolution={}), m_table(resolution={"confidence": 1})]
    got = [steering.parse_m(t) for t in refused]
    return (steering.T95[2] == 4.303 and list(steering.T95) == list(range(1, 31)) and isinstance(steering.parse_m(m_table()), steering.M)
            and all(isinstance(r, tables.Refused) and r.terminal == "REFUSED_SETTINGS" for r in got))


def s6():
    # the escalation group is optional and all-or-none: absent, tip is (+inf, 1); declared, tip is (level, rows); a partial group,
    # a level of 0 or a rows of 0 is refused
    full = lambda **e: m_table(escalate={"level": 0.02, "rows": 100, **e}, keeps={**dict.fromkeys(ITEMS, "k"), "escalate": "k"},
                               discards={**dict.fromkeys(ITEMS, "d"), "escalate": "d"})
    refused = [m_table(escalate={"level": 0.02, "rows": 100}), full(level=0), full(rows=0), full(rows=2.0)]
    return (steering.parse_m(m_table()).tip == (math.inf, 1) and steering.parse_m(full()).tip == (0.02, 100)
            and all(isinstance(steering.parse_m(t), tables.Refused) for t in refused))


def lv1():
    # a level HOLD calls no kernel operator: with kernel.A and kernel.admitted replaced by functions that raise, `level` still gives
    # above, below, inside and overlap (gap = reading - target, interval gap +- z e against +- tolerance) and NOT_EVALUATED for NaN v or inf e
    def boom(*a, **k):
        raise AssertionError("the kernel was called")
    m, target, tol = steering.parse_m(m_table()), -0.7, 0.25
    cases = [((-0.7 + 2.0, 0.1), "above", 2.0), ((-0.7 - 2.0, 0.1), "below", -2.0), ((-0.7, 0.05), "inside", 0.0), ((-0.5, 0.1), "overlap", 0.2),
             ((math.nan, 0.1), tables.NOT_EVALUATED, None), ((-0.7, math.inf), tables.NOT_EVALUATED, None)]
    saved = kernel.A, kernel.admitted
    kernel.A = kernel.admitted = boom
    try:
        got = [steering.level(m, readers.Probe(v, e), target, tol) for (v, e), _, _ in cases]
    finally:
        kernel.A, kernel.admitted = saved
    return (kernel.A is saved[0] and kernel.admitted is saved[1]
            and all(g.code == code and (g.a == () if gap is None else (type(g.a[0]) is float and math.isclose(g.a[0], gap, abs_tol=1e-12)))
                    and g.b == () and g.r == tables.NOT_EVALUATED for g, (_, code, gap) in zip(got, cases)))


bad = 0
for name, check in (("S-seal", s_seal), ("S-plant", s_plant), ("S1", s1), ("S2", s2), ("S3", s3), ("S4", s4), ("S5", s5), ("S6", s6), ("LV1", lv1)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
