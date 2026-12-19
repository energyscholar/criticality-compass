"""Level-HOLD tests LH1-LH21: a declared reference (prime, target, tolerance, direction) in [hold] makes HOLD read one probe per step
and class it against target +- tolerance (steering.level). On the navigator test fixture (the fluct reader), with probes made by hand
(LH1-LH4, LH7-LH16) and through a recording channel whose plant answers a reading that rises with tick (LH5, LH6).
LH4, LH7, LH8, LH13, LH14: an escalation in a level HOLD, primed or not, re-enters HOLD margin ticks below the tick that tipped.
LH15, LH16: a level scan drops the probes it could not evaluate; no candidate with such a probe says refused (CANT_TELL).
LH3, LH9-LH12: an overlap is "flat", which under flat_advances_streak = false holds the no-signal streak and breaks the stay run, and
under the default true is a no-signal.
LH17-LH21: find.several = "span" hands a level scan with several candidates to HOLD as one span; the default "end" ends it as before.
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
    # a level FIND: one in-band run or one crossing in the declared direction is the span HOLD starts at; none or several is NO_ONSET.
    # The third case (an overlap between the two flanks) is NO_ONSET: it keeps the mutant level-overlap-stays RED; leave it as it is.
    s = settings.build(declaration())
    got = [navigator.decide(navigator.start(s), navigator.cells_of("FIND", s.m, probes, s.reference)) for probes in
           ([ABOVE] * 8 + [INSIDE] + [BELOW] * 8, [ABOVE] * 8 + [BELOW] * 9, [ABOVE] * 8 + [OVERLAP] + [BELOW] * 8,
            [INSIDE, ABOVE, INSIDE] + [BELOW] * 14)]
    return [(t, st.c) for st, t in got] == [("go", 512), ("go", 480), ("NO_ONSET", None), ("NO_ONSET", None)]


def lh3():
    # a primed HOLD reads one probe at the prime; direction -1: above the band raises, below lowers, inside stays, an overlap is flat
    # (a declared change: it was no-signal), a refused reading is no-signal
    s = settings.build(declaration(512))
    st = navigator.start(s)
    got = [navigator.decide(st, navigator.cells_of("HOLD", s.m, [p], s.reference)) for p in (ABOVE, BELOW, INSIDE, OVERLAP, MISSING)]
    return (navigator.ticks(st) == [512] and st.key == tables.hold(0, 0)
            and [(t, n.said, n.c) for n, t in got] == [("go", "raise", 528), ("go", "lower", 496), ("go", "stay", 512),
                                                       ("go", "flat", 512), ("go", "no-signal", 512)])


def lh4():
    # a tipped probe in a primed HOLD is an escalation that HOLDs again margin (64) ticks below the tick that tipped (a declared change:
    # it was the prime), never a rescan from tick 0; the reported bracket is (the re-entry, the tipped tick)
    s = settings.build(declaration(512))
    st = navigator.decide(navigator.start(s), navigator.cells_of("HOLD", s.m, [ABOVE], s.reference))[0]
    nxt, t = navigator.decide(st, navigator.cells_of("HOLD", s.m, [navigator.TIPPED], s.reference))
    return (st.c, t, nxt.key, nxt.c, nxt.lo, nxt.hi, nxt.said) == (528, "go", tables.hold(0, 0), 464, 464, 528, "escalation")


def fold(s, probes, st=None):
    """The (state, terminal) of each decision of a level HOLD over one probe per step, from `st` (default the start), to a terminal."""
    out, st = [], st or navigator.start(s)
    for p in probes:
        st, t = navigator.decide(st, navigator.cells_of("HOLD", s.m, [p], s.reference))
        out.append((st, t))
        if t != "go":
            break
    return out


def lh7():
    # two tips descend twice: 512 tips, HOLD at 448; 448 tips, HOLD at 384 (the prime is the first entry only)
    got = fold(settings.build(declaration(512)), [navigator.TIPPED, INSIDE, navigator.TIPPED])
    return [(st.c, t, st.said) for st, t in got] == [(448, "go", "escalation"), (448, "go", "stay"), (384, "go", "escalation")]


def lh8():
    # a re-entry below tick 0 ends BOX_EDGE: a prime at 32 tips, 32 - 64 is off the line; the centre is unchanged
    got = fold(settings.build(declaration(32)), [navigator.TIPPED])
    return [(st.c, t, st.said) for st, t in got] == [(32, "BOX_EDGE", "escalation")]


def level(flat, axis=False, prime=512):
    d = declaration(prime)
    d["hold"]["flat_advances_streak"] = flat
    d["line"].update({False: {}, True: {"a": [-1.0, -1.0], "b": [1.0, -1.0]}}[axis])
    d.update({False: {}, True: {"follow": {"dial": 1}}}[axis])
    return settings.build(d)


def lh9():
    # flat_advances_streak = false (the fixture's L = 4): L + 1 overlaps hold the streak and never end LOST; L refused readings do
    s = level(False)
    over, missing = fold(s, [OVERLAP] * 5), fold(s, [MISSING] * 5)
    return ([t for _, t in over] == ["go"] * 5 and over[-1][0].key == tables.hold(0, 0)
            and [t for _, t in missing] == ["go"] * 3 + ["LOST"])


def lh10():
    # an overlap between two refused readings neither resets nor advances the no-signal streak
    got = fold(level(False), [MISSING, OVERLAP, MISSING])
    return [st.key for st, _ in got] == [tables.hold(1, 0), tables.hold(1, 0), tables.hold(2, 0)]


def lh11():
    # on a follow axis (S = 4) S overlaps do not follow: an overlap breaks the stay run; S insides do follow
    s = level(False, axis=True)
    over, inside = fold(s, [OVERLAP] * 4), fold(s, [INSIDE] * 4)
    return ([st.j for st, _ in over] == [0] * 4 and [st.said for st, _ in over] == ["flat"] * 4
            and inside[-1][0].j == 1 and [st.j for st, _ in fold(s, [INSIDE] * 3 + [OVERLAP] + [INSIDE] * 3)] == [0] * 7)


def lh12():
    # the fixture's default flat_advances_streak = true keeps today's behaviour: L overlaps end LOST
    return [t for _, t in fold(level(True), [OVERLAP] * 4)] == ["go"] * 3 + ["LOST"]


def entered(s):
    """The HOLD state a level scan with no prime enters when its 14th probe tips: c = 832 - 64 - margin = 704, (lo, hi] = (768, 832]."""
    return navigator.decide(navigator.start(s), navigator.cells_of("FIND", s.m, [MISSING] * 13 + [navigator.TIPPED], s.reference))[0]


def lh13():
    # LH4 with no prime: a tip in HOLD entered by a tipped scan HOLDs again margin (64) ticks below the tick that tipped, never a
    # rescan from tick 0 (a scan takes most of a session's probes); the reported bracket is (the re-entry, the tipped tick)
    s = settings.build(declaration())
    st = navigator.decide(entered(s), navigator.cells_of("HOLD", s.m, [ABOVE], s.reference))[0]
    nxt, t = navigator.decide(st, navigator.cells_of("HOLD", s.m, [navigator.TIPPED], s.reference))
    return (st.c, t, nxt.key, nxt.c, nxt.lo, nxt.hi, nxt.said) == (720, "go", tables.hold(0, 0), 656, 656, 720, "escalation")


def lh14():
    # LH7 with no prime: two tips descend twice from the scan's entry: 704 tips, HOLD at 640; 640 tips, HOLD at 576
    s = settings.build(declaration())
    got = fold(s, [navigator.TIPPED, INSIDE, navigator.TIPPED], entered(s))
    return [(st.c, t, st.said) for st, t in got] == [(640, "go", "escalation"), (640, "go", "stay"), (576, "go", "escalation")]


def lh15():
    # a level scan that resolved no candidate and read a probe it could not evaluate says refused and ends CANT_TELL, not NO_ONSET
    # (which says every edge was resolved); a scan with every probe evaluated and no candidate still ends NO_ONSET
    s = settings.build(declaration())
    got = [navigator.decide(navigator.start(s), navigator.cells_of("FIND", s.m, probes, s.reference)) for probes in
           ([MISSING] * 17, [MISSING] * 8 + [BELOW] * 9, [INSIDE, ABOVE, INSIDE] + [BELOW] * 14)]
    return [(t, st.said) for st, t in got] == [("CANT_TELL", "refused"), ("CANT_TELL", "refused"), ("NO_ONSET", "none")]


def lh16():
    # the level scan drops the probes it could not evaluate before forming candidates: a crossing across a blind probe is a bracket
    # spanning it (direction -1: above then below), and an in-band run split by a blind probe is one run
    s = settings.build(declaration())
    got = [navigator.decide(navigator.start(s), navigator.cells_of("FIND", s.m, probes, s.reference)) for probes in
           ([MISSING] * 12 + [ABOVE, MISSING] + [BELOW] * 3, [ABOVE] * 7 + [INSIDE, MISSING, INSIDE] + [BELOW] * 7)]
    return [(t, st.said, st.c, st.lo, st.hi) for st, t in got] == [("go", "bracket", 832, 768, 896), ("go", "bracket", 512, 448, 576)]


def scan(s, probes):
    """The (terminal, state) of one level scan over `probes`, as the fields a test compares."""
    st, t = navigator.decide(navigator.start(s), navigator.cells_of("FIND", s.m, probes, s.reference))
    return t, st.key, st.c, st.lo, st.hi, st.said


def with_several(word, direction=-1):
    d = declaration(direction=direction)
    d["find"]["several"] = word
    return settings.build(d)


def lh17():
    # direction +1, crossings at cells 7-8 and 9-10: "span" hands HOLD the whole span, the default ends the session
    probes = [BELOW] * 8 + [ABOVE, BELOW] + [ABOVE] * 7
    got = scan(with_several("span", 1), probes)
    return got[0] == "go" and got[2:] == (544, 448, 640, "bracket") and scan(with_several("end", 1), probes)[0] == "NO_ONSET"


def lh18():
    # with fewer than two candidates "span" and the default are the same
    cases = ([ABOVE] * 8 + [BELOW] * 9, [ABOVE] * 17, [MISSING] * 17, [ABOVE] * 8 + [MISSING] + [BELOW] * 8)
    same = all(scan(with_several("span"), p) == scan(with_several("end"), p) for p in cases)
    return same and [scan(with_several("span"), p)[0] for p in cases] == ["go", "NO_ONSET", "CANT_TELL", "go"]


def lh19():
    # an in-band run and a separate crossing: the span covers both
    got = scan(with_several("span"), [INSIDE] * 2 + [ABOVE] * 5 + [BELOW] * 10)
    return got[0] == "go" and got[2:] == (224, 0, 448, "bracket") and scan(with_several("end"), [INSIDE] * 2 + [ABOVE] * 5 + [BELOW] * 10)[0] == "NO_ONSET"


def lh20():
    # the key is optional and "end" is its default; any other value is refused
    d = declaration()
    plain, end = settings.build(d), with_several("end")
    bad = [with_several(v) for v in ("both", 1, [])]
    return (dataclasses.replace(plain, block=None) == dataclasses.replace(end, block=None) and plain.several == "end" and with_several("span").several == "span"
            and all(isinstance(b, tables.Refused) and b.terminal == "REFUSED_SETTINGS" for b in bad))


def lh21():
    # the queue settings, version 6: version 4's file with find.several = "span" and nothing else changed
    v6, v4 = (settings.build(tomllib.loads((ROOT / f"settings/queue/{v}/queue.toml").read_text())) for v in ("v6", "v4"))
    return (not isinstance(v6, tables.Refused) and v6.several == "span" and v4.several == "end"
            and dataclasses.replace(v6, block=None, several="end") == dataclasses.replace(v4, block=None))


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
for name, check in (("LH1", lh1), ("LH2", lh2), ("LH3", lh3), ("LH4", lh4), ("LH5", lh5), ("LH6", lh6), ("LH7", lh7), ("LH8", lh8),
                    ("LH9", lh9), ("LH10", lh10), ("LH11", lh11), ("LH12", lh12), ("LH13", lh13), ("LH14", lh14),
                    ("LH15", lh15), ("LH16", lh16), ("LH17", lh17), ("LH18", lh18), ("LH19", lh19), ("LH20", lh20), ("LH21", lh21)):
    ok = check()
    print(("ok " if ok else "FAIL ") + name)
    bad += not ok
sys.exit(1 if bad else 0)
