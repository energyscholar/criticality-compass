"""Level-HOLD tests LH1-LH6: a declared reference (prime, target, tolerance, direction) in [hold] makes HOLD read one probe per step
and class it against target +- tolerance (steering.level). On the navigator test fixture (the fluct reader), with probes made by hand
(LH1-LH4) and through a recording channel whose plant answers a reading that rises with tick (LH5, LH6).
"""
import dataclasses, io, json, math, pathlib, sys, tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import log, navigator, readers, replay, settings, tables
from compass.wire import channel as ch, schema


def declaration(prime=None, direction=-1, target=0.000567, tolerance=0.000035):
    d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    d["hold"].update(target=target, tolerance=tolerance, direction=direction)
    d["hold"].update({True: {}, False: {"prime": prime}}[prime is None])
    return d


ABOVE, BELOW, INSIDE = readers.Probe(.00065, 0), readers.Probe(.00048, 0), readers.Probe(.000567, 0)
OVERLAP, MISSING = readers.Probe(.000567, .00005), readers.Probe(float("nan"), 0)


def lh1():
    # admission: the level words together or not at all; a prime only with them and only on the line; direction is +-1 and an int
    bad = [declaration(1025), declaration(direction=0), declaration(direction=True), declaration(tolerance=0.0), declaration(target=math.inf)]
    partial = declaration()
    del partial["hold"]["tolerance"]
    lone = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    lone["hold"]["prime"] = 512
    s = settings.build(declaration())
    return (isinstance(s, settings.Settings) and s.reference == (None, 0.000567, 0.000035, -1)
            and all(isinstance(settings.build(d), tables.Refused) for d in bad + [partial, lone])
            and settings.build(tomllib.loads((ROOT / "tests/navigator.toml").read_text())).reference is None)


def lh2():
    # a level FIND: one in-band run or one crossing in the declared direction is the span HOLD starts at; none or several is NO_ONSET
    s = settings.build(declaration())
    got = [navigator.decide(navigator.start(s), navigator.cells_of("FIND", s.m, probes, s.reference)) for probes in
           ([ABOVE] * 8 + [INSIDE] + [BELOW] * 8, [ABOVE] * 8 + [BELOW] * 9, [ABOVE] * 8 + [OVERLAP] + [BELOW] * 8,
            [INSIDE, ABOVE, INSIDE] + [BELOW] * 14)]
    return [(t, st.c) for st, t in got] == [("go", 512), ("go", 480), ("NO_ONSET", None), ("NO_ONSET", None)]


def lh3():
    # a primed HOLD reads one probe at the prime; direction -1: above the band raises, below lowers, inside stays, else no-signal
    s = settings.build(declaration(512))
    st = navigator.start(s)
    got = [navigator.decide(st, navigator.cells_of("HOLD", s.m, [p], s.reference)) for p in (ABOVE, BELOW, INSIDE, OVERLAP, MISSING)]
    return (navigator.ticks(st) == [512] and st.key == tables.hold(0, 0)
            and [(t, n.said, n.c) for n, t in got] == [("go", "raise", 528), ("go", "lower", 496), ("go", "stay", 512),
                                                       ("go", "no-signal", 512), ("go", "no-signal", 512)])


def lh4():
    # a tipped probe in a primed HOLD is an escalation that HOLDs again at the prime (never a rescan from tick 0), from anywhere
    s = settings.build(declaration(512))
    st = navigator.decide(navigator.start(s), navigator.cells_of("HOLD", s.m, [ABOVE], s.reference))[0]
    nxt, t = navigator.decide(st, navigator.cells_of("HOLD", s.m, [navigator.TIPPED], s.reference))
    return (st.c, t, nxt.key, nxt.c, nxt.said) == (528, "go", tables.hold(0, 0), 512, "escalation")


class Rising:
    """Scripted replies: a fluct window whose variance is 0.5 + 0.5 u (u the dial coordinate, -1 .. 1): the reading rises with tick."""

    def __init__(self, reads=300):
        self.u, self.reads, self.spent, self.out, self.cap = None, 0, 0, b"", reads

    def write(self, line):
        q = json.loads(line)
        self.out = {"hello": lambda: schema.hello(1, 1, 1, 10 ** 9), "set": lambda: self.put(q["set"]),
                    "read": lambda: self.window(q["read"]["window"]), "bye": lambda: schema.BYE}[next(iter(q))]()

    def put(self, u):
        self.u = u
        return schema.OK

    def window(self, w):
        self.reads, self.spent = self.reads + 1, self.spent + w
        a = math.sqrt(0.5 + 0.5 * self.u[0])
        return schema.REFUSED if self.reads > self.cap else schema.y([[a * (-1) ** t] for t in range(w)], self.spent)

    def flush(self):
        pass

    def readline(self):
        return self.out


def go(direction):
    s = settings.build(declaration(640, direction, 0.5, 0.05))      # the band [0.45, 0.55]: ticks 461 .. 563; the prime reads 0.625
    p, out = Rising(), io.StringIO()
    c, em = ch.Channel(p, p), log.open("trace", out)
    term = navigator.run(s, c, dataclasses.replace(em, H=lambda h: em.H({**h, "settings": s.block})))
    return term, c, [json.loads(x) for x in out.getvalue().splitlines()], out.getvalue()


def lh5():
    # the declared direction matches the plant: lower from 640 by 16 until inside the band (560), then stay; the log replays Same;
    # the channel keeps every request line but drops the reply bytes of every logged exchange except the last
    term, c, recs, text = go(1)
    steps = [(r[4], r[5]) for r in recs if r[0] == "S"]
    return (steps[:6] == [("lower", 640), ("lower", 624), ("lower", 608), ("lower", 592), ("lower", 576), ("stay", 560)]
            and all(x == ("stay", 560) for x in steps[5:]) and term == "HORIZON" and replay.replay(text) == replay.Same()
            and all(a is None for _, a in c.exchanges[:-1]) and len(c.exchanges) > 100)


def lh6():
    # the wrong sign: direction -1 declared on a plant whose reading rises with tick. Above the band, it RAISES (away from the band)
    # every step and never holds inside it, until the box edge. The log shows it: every S record is "above" / "raise", c rising by 16.
    term, c, recs, text = go(-1)
    steps = [(r[3], r[4], r[5]) for r in recs if r[0] == "S"]
    return (term == "BOX_EDGE" and steps == [("above", "raise", 640 + 16 * i) for i in range(len(steps))] and steps[-1][2] == 1024
            and replay.replay(text) == replay.Same())


bad = 0
for name, check in (("LH1", lh1), ("LH2", lh2), ("LH3", lh3), ("LH4", lh4), ("LH5", lh5), ("LH6", lh6)):
    ok = check()
    print(("ok " if ok else "FAIL ") + name)
    bad += not ok
sys.exit(1 if bad else 0)
