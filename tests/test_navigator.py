"""Navigator tests N1-N11: the pure step `decide` on scripted cells and triples (N1-N5, N7-N9), and `run` through a recording channel
(N6, N10, N11) whose replies are scripted from the commanded dial position and the read count (a script, not a plant: no dynamics).

The fixture tests/navigator.toml is a one-dial fluct line; `conf(axis=True)` makes it the two-dial line with a follow axis on dial 1.
N11 covers every terminal a scripted run can reach; INTERNAL is not reachable from readings (N9), so no run ends there.
"""
import dataclasses, hashlib, io, json, pathlib, random, sys, tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import interpret, log, navigator, readers, replay, settings, steering, tables
from compass.wire import channel as ch, schema

U, P, N = "UNRES", "SIG+", "SIG-"
MIRROR = {"stay": "stay", "raise": "lower", "lower": "raise", "no-signal": "no-signal", "flat": "flat"}
FIND_READS = 17 * 3 * 2      # 17 probes, n_rep = 3, a settle read and a measure read each


def conf(axis=False):
    d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    if axis:
        d["line"].update(a=[-1.0, -1.0], b=[1.0, -1.0])
        d["follow"] = {"dial": 1}
    return settings.build(d)


def held(s, c=512):
    return dataclasses.replace(navigator.start(s), key=tables.hold(0, 0), c=c)


def tri(s, vs, es=(0.1, 0.1, 0.1)):
    return steering.triple(s.m, [readers.Probe(v, e) for v, e in zip(vs, es)])


def scan(code):
    return steering.Cells(tuple(code), tuple({P: 1.0, N: -1.0, U: 0.0}[k] for k in code), (), steering.R)


def draws(seed, n):
    """n random triples (readings, errors), with exact zeros and exact ties among both."""
    rng = random.Random(seed)
    return [([rng.choice((0.0, 1.0, rng.gauss(0, 1))) for _ in range(3)], [rng.choice((0.0, 0.5, rng.expovariate(1))) for _ in range(3)])
            for _ in range(n)]


class Plant:
    """Scripted replies: hello; ok to a set; to a read, a window alternating +-a, a = level(u, read count, window); bye.
    From read `end[0]` on (default 4000, a budget refusal), every read is answered with the raw line `end[1]`. `sent` holds every reply line the client read."""

    def __init__(self, level, dials=1, budget=10 ** 9, end=(4000, schema.REFUSED)):      # a runaway run ends in HORIZON, never hangs
        self.level, self.dials, self.budget, self.end = level, dials, budget, end
        self.u, self.reads, self.spent, self.out, self.sent = None, 0, 0, b"", []

    def write(self, line):
        q = json.loads(line)
        self.out = {"hello": lambda: schema.hello(self.dials, 1, 1, self.budget), "set": lambda: self.put(q["set"]),
                    "read": lambda: self.window(q["read"]["window"]), "bye": lambda: schema.BYE}[next(iter(q))]()

    def put(self, u):
        self.u = u
        return schema.OK

    def window(self, w):
        self.reads, self.spent = self.reads + 1, self.spent + w
        a = self.level(self.u, self.reads, w)
        return self.end[1] if self.reads >= self.end[0] else schema.y([[a * (-1) ** t] for t in range(w)], self.spent)

    def flush(self):
        pass

    def readline(self):
        self.sent.append(self.out)
        return self.out


def peak(u, n, w):
    return 1.0 / (1.0 + 16 * u[0] ** 2)


def go(s, plant):
    c, out = ch.Channel(plant, plant), io.StringIO()
    term = navigator.run(s, c, log.open("trace", out))
    return term, c, [json.loads(x) for x in out.getvalue().splitlines()]


def n1():
    s = conf()
    a, went = navigator.decide(navigator.start(s), scan([U] * 5 + [P, P, U, N, N] + [U] * 6))
    b, held_ = navigator.decide(a, scan([U] * 6 + [P, N] + [U] * 7))
    return (a.key, went, held_, b.key, b.lo, b.hi, b.c) == (("OFFSET",), "go", "go", tables.hold(0, 0), 416, 544, 480)


def n2():
    s = conf()
    up, down = navigator.decide(held(s), tri(s, (0, 1, 2)))[0], navigator.decide(held(s), tri(s, (2, 1, 0)))[0]
    return (up.said, up.c, down.said, down.c) == ("raise", 528, "lower", 496)


def n3():
    s, out = conf(), []
    st = held(s)
    for vs in [(1, 0, 1)] * 3 + [(0, 1, 0)] + [(1, 0, 1)] * 4:
        st, act = navigator.decide(st, tri(s, vs))
        out.append(act)
    return out == ["go"] * 7 + ["LOST"]


def stays(s, n):
    st, act = held(s), None
    for _ in range(n):
        st, act = navigator.decide(st, tri(s, (0, 1, 0)))
    return st.j, act


def n4():
    return stays(conf(), 9) == (0, "go") and stays(conf(True), 3) == (0, "go") and stays(conf(True), 4) == (1, "go")


def n5():
    s = conf()
    st, act = navigator.decide(held(s, 984), tri(s, (0, 1, 2)))
    return (act, st.c) == ("BOX_EDGE", 984)


def n6():
    term, c, recs = go(conf(), Plant(lambda u, n, w: peak(u, n, w) if w == 2 else 1.0, end=(400, schema.REFUSED)))
    return term == "CANT_TELL" and sum(r[0] == "R" and r[4] == "z" for r in recs) == FIND_READS // 2


def n7():
    s = conf()
    base = held(s)
    said = [(navigator.decide(base, tri(s, v, e))[0].said, navigator.decide(base, tri(s, v[::-1], e[::-1]))[0].said) for v, e in draws(7, 2000)]
    return all(b == MIRROR[a] for a, b in said)


def n8():
    s = conf()
    vs = (0, 10, 9, 19, 29, 39, 44, 39, 49, 59, 69, 79, 89, 99, 109, 119, 129)      # a bump on a slope (edges 0, 1), a peak (edges 5, 6)
    st, _ = navigator.decide(navigator.start(s), steering.path(s.m, [readers.Probe(float(v), 0.01) for v in vs]))
    return (st.key, st.lo, st.hi) == (tables.hold(0, 0), 320, 448)


def n9():
    s = conf()
    base = held(s)
    return all(navigator.decide(base, tri(s, v, e))[1] != "INTERNAL" for v, e in draws(11, 10 ** 4))


def n10():
    term, c, recs = go(conf(), Plant(peak, budget=1000))
    return term == "REFUSED_SETTINGS" and [json.loads(q) for q, _ in c.exchanges] == [{"hello": 1}, {"bye": 1}] and recs[-1][1] == term


def n11():
    after = lambda later: (lambda u, n, w: peak(u, n, w) if n <= FIND_READS else later(u))
    runs = {"HORIZON": (conf(), Plant(peak, end=(300, schema.REFUSED))), "CANT_TELL": (conf(), Plant(lambda u, n, w: 1.0)),
            "NO_ONSET": (conf(), Plant(lambda u, n, w: 2.0 + u[0])),
            "LOST": (conf(), Plant(after(lambda u: 1.0))), "BOX_EDGE": (conf(), Plant(after(lambda u: 2.0 + u[0]))),
            "LINE_END": (conf(True), Plant(peak, dials=2)), "WIRE_MALFORMED": (conf(), Plant(peak, end=(5, b"junk\n"))),
            "PLANT_ABSENT": (conf(), Plant(peak, end=(5, b""))), "REFUSED_SETTINGS": (conf(), Plant(peak, budget=1000))}
    ok = True
    for want, (s, p) in runs.items():
        term, c, recs = go(s, p)
        byes = sum(json.loads(q) == {"bye": 1} for q, _ in c.exchanges)
        sha = hashlib.sha256(b"".join(p.sent)).hexdigest()
        ok &= (term, byes, recs[-1][0], recs[-1][1], recs[-1][-1]) == (want, int(want != "PLANT_ABSENT"), "O", want, sha) == (want, byes, "O", want, c.reply_sha256())
    return ok


def n12():
    # HOLD probes sit at the centre +- T // g_div: 16 when declared, 32 when g_div is absent, and g_div = 8 is refused
    def hold_ticks(**hold):
        d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
        d["hold"].update(hold)
        s = settings.build(d)
        return s if type(s) is tables.Refused else navigator.ticks(held(s, 512))
    d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    return (hold_ticks(g_div=16) == [448, 512, 576] and hold_ticks() == [480, 512, 544]
            and type(hold_ticks(g_div=8)) is tables.Refused and "g_div" not in d["hold"])


def n13():
    # every v3 shakedown file is accepted, declares a confidence and g_div = 16, and is ready on a plant of the right size
    files = sorted((ROOT / "settings/shakedown/v3").glob("*.toml"))
    got = [settings.parse((f).read_bytes()) for f in files]
    return (len(files) == 10 and all(type(s) is settings.Settings and s.g_div == 16 and s.m.z == 4.303 for s in got)
            and all(type(settings.ready(s, ch.Hello(len(s.a), 1, 1, 200000))) is not tables.Refused for s in got))


def n14():
    # an offset scan brackets across a band of UNRES edges: P, U, N is one candidate of any width, and HOLD starts at its midpoint
    a = navigator.decide(navigator.start(conf()), scan([U] * 5 + [P, P, U, N, N] + [U] * 6))[0]
    t = navigator.ticks(a)
    b, went = navigator.decide(a, scan([U] * 5 + [P, U, N] + [U] * 7))
    return (b.key, went, b.lo, b.hi, b.c) == (tables.hold(0, 0), "go", t[5], t[8], (t[5] + t[8]) // 2)


def n16():
    # every v4 shakedown file is accepted, with z = t(0.95, n_rep - 1), and is ready on a plant of the right size
    files = sorted((ROOT / "settings/shakedown/v4").glob("*.toml"))
    got = {f.stem: settings.parse(f.read_bytes()) for f in files}
    big = {"pitchfork", "dhopf-d0", "dhopf-d1", "fhn"}
    return (len(files) == 10 and all(type(s) is settings.Settings and s.g_div == 16 and s.m.z == (2.365 if k in big else 4.303) for k, s in got.items())
            and all(type(settings.ready(s, ch.Hello(len(s.a), 1, 1, 10 ** 6 if k in big else 200000))) is not tables.Refused for k, s in got.items()))


def n17():
    # FIND with every edge SIG+ ends NO_ONSET; a fully resolved no-pair OFFSET scan ends CANT_TELL (pure decide)
    term, _, recs = go(conf(), Plant(lambda u, n, w: 2.0 + u[0]))
    off = navigator.decide(dataclasses.replace(navigator.start(conf()), key=("OFFSET",)), scan([P] * 16))
    return term == "NO_ONSET" and not any(r[0] == "P" and r[1] == "OFFSET" for r in recs) and (off[0].said, off[1]) == ("none", "CANT_TELL")


def n18():
    # a scan with UNRES edges and no pair ends CANT_TELL, in FIND (a run) and in OFFSET (pure decide)
    term, _, recs = go(conf(), Plant(lambda u, n, w: 2.0 + min(u[0], 0)))
    off = navigator.decide(dataclasses.replace(navigator.start(conf()), key=("OFFSET",)), scan([P] * 8 + [U] * 8))
    return term == "CANT_TELL" and [r[4] for r in recs if r[0] == "S"][-1] == "unresolved" and (off[0].said, off[1]) == ("unresolved", "CANT_TELL")


def n19():
    # a reading refused at the kernel door ends CANT_TELL, said "refused", from FIND and from OFFSET
    s, cells = conf(), steering.Cells(tables.NOT_EVALUATED, (), (), steering.R)
    return all((lambda r: (r[0].said, r[1]) == ("refused", "CANT_TELL"))(navigator.decide(dataclasses.replace(navigator.start(s), key=k), cells))
               for k in (("FIND",), ("OFFSET",)))


def tipping(margin=None):
    """The fixture with the escalation group declared (level 0.5, rows 5) and, when given, hold.margin."""
    d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    d["M"].update(escalate={"level": 0.5, "rows": 5}, keeps={**d["M"]["keeps"], "escalate": "k"}, discards={**d["M"]["discards"], "escalate": "d"})
    d["hold"].update({} if margin is None else {"margin": margin})
    return settings.build(d)


class TipPlant(Plant):
    """Plant, except a measure read (w = 10) at u >= 0.5, or at u >= 0.3 during reads 80..95 (the first HOLD triple's top probe), is a sustained run of 1.0: it tips."""

    def window(self, w):
        tip = w == 10 and (self.u[0] >= 0.5 or (self.u[0] >= 0.3 and 80 <= self.reads + 1 <= 95))
        return {True: lambda: (setattr(self, "reads", self.reads + 1), setattr(self, "spent", self.spent + w), schema.y([[1.0]] * w, self.spent))[2],
                False: lambda: Plant.window(self, w)}[tip]()


def n20():
    # a run: FIND stops at the first tipped probe (tick 768: 12 probes of 6 reads, then a settle read and the tipped measure read),
    # HOLD starts margin ticks below the last quiet tick 704; an escalation in HOLD is answered by a new FIND, then HOLD again;
    # replay of the log is Same()
    s, out = tipping(), io.StringIO()
    c = ch.Channel(*[TipPlant(peak, end=(300, schema.REFUSED))] * 2)
    em = log.open("trace", out)
    term = navigator.run(s, c, dataclasses.replace(em, H=lambda h: em.H({**h, "settings": s.block})))
    recs = [json.loads(x) for x in out.getvalue().splitlines()]
    sr = [r for r in recs if r[0] == "S"]
    first = recs.index(sr[0])
    reads = [r for r in recs[:first] if r[0] == "R"]
    esc = [(r[2], r[4]) for r in sr if r[4] == "escalation"]
    return (term == "HORIZON" and len(reads) == 74 and reads[-1][4] == "t" and reads[-1][2] == 768 and sr[1][5] == 640
            and esc == [("FIND", "escalation"), ("HOLD", "escalation"), ("FIND", "escalation")] and replay.replay(out.getvalue()) == replay.Same()
            and "where the plant tipped" in interpret.interpret(out.getvalue()) and "1 escalation" in interpret.interpret(out.getvalue()))


def n21():
    # pure decide: a scan tipped at probe i holds at tick(i) - d - margin, lo/hi = (tick(i) - d, tick(i)); tipped at probe 1 the hold
    # would leave the line: BOX_EDGE; a HOLD that tipped goes back to FIND at the same follow index, said "escalation"
    s, s0 = tipping(), tipping(0)
    tip = lambda i: steering.Cells({"tipped": i}, (), (), steering.R)
    a, went = navigator.decide(navigator.start(s), tip(12))
    b = navigator.decide(navigator.start(s0), tip(12))[0]
    edge = navigator.decide(navigator.start(s), tip(1))
    h, hw = navigator.decide(dataclasses.replace(held(s), j=3), tip(2))
    return ((a.key, went, a.c, a.lo, a.hi, a.said, b.c) == (tables.hold(0, 0), "go", 640, 704, 768, "escalation", 704)
            and edge[1] == "BOX_EDGE" and (h.key, hw, h.j, h.said) == (("FIND",), "go", 3, "escalation"))


bad = 0
def n22():
    # the v7 shakedown file is accepted (kicked ring-down reader, level HOLD primed at 640) and ready on the frame plant it was written
    # for: 2 dials, 1 actuator, 256 samples per row, budget 262500 rows (its cost: 10 steps x 2 reps x (4000 + 562) = 91240 rows)
    files = sorted((ROOT / "settings/shakedown/v7").glob("*.toml"))
    got = [settings.parse(f.read_bytes()) for f in files]
    return (len(files) == 1 and all(type(s) is settings.Settings and s.reference == (640, -0.7, 0.25, 1) and s.m.reader == "kicked_ringdown"
                                    for s in got)
            and all(type(settings.ready(s, ch.Hello(2, 1, 256, 262500))) is not tables.Refused for s in got)
            and all(type(settings.ready(s, ch.Hello(2, 1, 256, 91239))) is tables.Refused for s in got))


def _steps(**follow):
    d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    d["line"].update(a=[-1.0, -1.0], b=[1.0, -1.0])
    d["follow"] = follow
    return settings.build(d)


def n23():
    """[follow] steps = 64 with a dial parses to J = 64."""
    s = _steps(dial=1, steps=64)
    return type(s) is settings.Settings and s.J == 64


def n24():
    """[follow] dial alone keeps J = 16."""
    s = _steps(dial=1)
    return type(s) is settings.Settings and s.J == 16


def n25():
    """steps = 0 and steps = 1025 are refused."""
    return all(type(_steps(dial=1, steps=v)) is tables.Refused for v in (0, 1025))


def n26():
    """steps without a dial is refused."""
    return type(_steps(steps=64)) is tables.Refused


for name, check in (("N1", n1), ("N2", n2), ("N3", n3), ("N4", n4), ("N5", n5), ("N6", n6), ("N7", n7), ("N8", n8), ("N9", n9), ("N10", n10), ("N11", n11), ("N12", n12), ("N13", n13), ("N14", n14), ("N16", n16), ("N17", n17), ("N18", n18), ("N19", n19), ("N20", n20), ("N21", n21), ("N22", n22), ("N23", n23), ("N24", n24), ("N25", n25), ("N26", n26)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
