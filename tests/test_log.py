"""Log tests L1-L7. Synthetic headers and records only. L4 checks the trace K record against a kernel recompute from the R records.

Each line of a log is a JSON array [kind, ...fields]. Quiet writes H and O; steps adds P, R, S; io adds Q and A; trace adds K.
"""
import ast, io, json, pathlib, re, socket, getpass, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import kernel, log, readers, steering
from compass.wire import schema

HDR = {"run": "0123456789abcdef", "code": "c" * 40, "tree": "t" * 64, "settings_sha": "s" * 64, "transport": "x" * 64,
       "settings": {**{f"f{i}": -1.2345678901234567e-05 for i in range(40)}, "keeps": ["k" * 120] * 4},
       "hello": {"dials": 2, "actuators": 1, "sensors": 3, "budget": 200000, "contract": 1}}
HELLO, Y = schema.hello(2, 1, 3, 200000), schema.y([[0.5, 1.5, 2.5]] * 4, 4)
W = -1.2345678901234567e-05
ONE = {"H": (HDR,), "P": ("FIND", 0), "R": (200000, 1024, 2, W, "0123456789ab"), "S": (40, "FOLLOW", "SIG+,SIG-,UNRES", "no-signal", 1024, 16),
       "Q": (b'{"hello":1}\n',), "A": (Y,), "K": (40, [W, W], [W, W]), "O": ("HORIZON", 40, 924, 200000, 1024, 1024, "f" * 64)}


def run(mode, calls=ONE, extra=()):
    """Write one of each kind (or the given ordered (kind, args) calls) in `mode`; return the log text."""
    s = io.StringIO()
    e = log.open(mode, s)
    for kind, args in (extra or [(k, a) for k, a in calls.items()]):
        getattr(e, kind)(*args)
    return s.getvalue()


def kinds(text):
    return [json.loads(x)[0] for x in text.splitlines()]


def l1():
    return all(set(kinds(run(m))) == set(log.MODES[m]) for m in log.MODES) and len(kinds(run("quiet"))) == 2


def l2():
    steps = run("steps")
    nan = run("steps", extra=[("R", (1, 2, 0, float("nan"), "ab")), ("R", (1, 2, 0, float("inf"), "ab")), ("R", (1, 2, 0, None, "ab"))])
    rows = [json.loads(x, parse_constant=lambda c: 1 / 0) for x in nan.splitlines()]
    return '"y"' not in steps and "0123456789ab" in steps and [r[4] for r in rows] == ["x", "x", "z"]


def l3():
    sent, got = [b'{"hello":1}\n', b'{"bye":1}\n'], [HELLO, schema.BYE]
    text = run("io", extra=[x for q, a in zip(sent, got) for x in (("Q", (q,)), ("A", (a,)))])
    wire = [json.loads(x) for x in text.splitlines() if json.loads(x)[0] in "QA"]
    rebuilt = b"".join((json.dumps(w[1], separators=(",", ":")) + "\n").encode() for w in wire)
    return rebuilt == b"".join(x for p in zip(sent, got) for x in p)


def l4():
    """R records -> readers.probe -> steering -> the K writer; A and B recomputed from the same R records by the kernel directly."""
    reps = {448: [0.1, 0.3, 0.2], 480: [1.0, 1.4, 1.1], 512: [0.4, 0.2, 0.5]}
    calls = [("R", (100 * t + i, t, i, v, "0123456789ab")) for t, vs in reps.items() for i, v in enumerate(vs)]
    logged = [json.loads(x) for x in run("trace", extra=calls).splitlines()]
    probes = {}
    for r in logged:
        probes.setdefault(r[2], []).append(r[4])
    c = steering.triple(steering.M("fluct", 2.0, 3, ()), [readers.probe(vs) for vs in probes.values()])
    k = json.loads(run("trace", extra=[("K", (7, c.a, c.b))]))
    rel = kernel.declare(3, [(1, 0), (2, 1)], [kernel.Provenance.STEERING] * 2)
    a = kernel.A(kernel.nodefield([[readers.probe(vs).v for vs in probes.values()]]), rel)
    return k == ["K", 7, a.spatial[0].tolist(), kernel.B(a, rel).spatial[0].tolist(), "NE"]


def synthetic(mode):
    """A 40-step run at 18 reads per step, 34 FIND probes of 6 reads, worst-case-width floats; returns (text, reads, wire line lengths)."""
    reads, wire, calls = 40 * 18 + 34 * 6, [len(HELLO), len(Y)] * 5, [("H", (HDR,))]
    calls += [("P", ("HOLD", i)) for i in range(3)] + [("R", ONE["R"])] * reads + [("S", ONE["S"])] * 40 + [("K", ONE["K"])] * 40
    calls += [("Q", (b'{"hello":1}\n',)), ("A", (HELLO,)), ("A", (Y,))] * 5 + [("O", ONE["O"])]
    return run(mode, extra=calls), reads, wire


def l5():
    ok = True
    for mode in log.MODES:
        text, reads, wire = synthetic(mode)
        lines = text.splitlines()
        ok &= len(text.encode()) <= log.bound(mode, reads, 40, 3, wire) and all(json.loads(x) for x in lines)
    return ok and len(synthetic("trace")[0]) > len(synthetic("steps")[0])


def l6():
    """No module but log.py opens a file, and none but log.py and the transport channel writes."""
    bad = []
    for p in (ROOT / "compass").rglob("*.py"):
        for n in ast.walk(ast.parse(p.read_text())):
            name = n.func.attr if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) else getattr(getattr(n, "func", None), "id", "")
            if p.name != "log.py" and name in ("open", "write_text", "write_bytes") or p.name not in ("log.py", "channel.py") and name in ("write", "writelines"):
                bad.append(f"{p.name}:{name}")
    return not bad


def l7():
    text = run("steps")
    return not (socket.gethostname() in text or getpass.getuser() in text or re.search(r'"/|/home|/Users', text))


bad = 0
for name, check in (("L1", l1), ("L2", l2), ("L3", l3), ("L4", l4), ("L5", l5), ("L6", l6), ("L7", l7)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
