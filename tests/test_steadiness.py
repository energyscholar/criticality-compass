"""Steadiness reader tests SD1-SD6, on constructed windows. The reading of one sensor is q = mean^2 / mean square; across sensors, the min.

Textbook values used: a uniform law on 0..n (a finite queue at balance, or a fill from empty at a constant rate) has q = 3 n / (2 (2 n + 1)),
which tends to 3/4; a geometric law of ratio r (a queue below balance) has q = r / (1 + r), below 1/2; a constant window has q = 1.
"""
import math, pathlib, sys, tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import navigator, readers, settings, tables
from compass.wire.channel import Hello


def close(a, b):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def q(*sensors):
    return readers.reading("steadiness", [list(row) for row in zip(*sensors)], 1)


def declaration(**changes):
    """The navigator fixture as a level HOLD read by steadiness, with the target at the balanced queue's value."""
    d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    d["hold"].update(target=0.75, tolerance=0.01, direction=1)
    d["M"].update(reduce={"steadiness": "squared-mean-over-mean-square"}, across_sensors="min-after-reduce", **changes)
    return d


RAMP, SHORT = [float(i) for i in range(25)], [0.0] * 14 + [1.0] * 6 + [2.0] * 3 + [3.0] * 2      # a fill from empty; a short queue
FULL, STEADY = [24.0] * 25, [2.5] * 25                                                           # at the buffer; a constant second sensor


def sd1():
    # 1, 3: mean 2, mean square 5, q = 4/5. The least steady sensor gives the reading, in either sensor order.
    return close(q([1.0, 3.0]), 0.8) and close(q([1.0, 3.0], [2.0, 2.0]), 0.8) and close(q([2.0, 2.0], [1.0, 3.0]), 0.8)


def sd2():
    # no unit and no buffer size: scaling a sensor changes nothing; a constant window reads 1, whatever its level
    return close(q([7.0 * x for x in SHORT]), q(SHORT)) and close(q(FULL, STEADY), 1.0) and close(q([3.0] * 25), 1.0)


def sd3():
    # the ramp at n = 24 reads 72/98; the geometric law (r = 0.9, truncated where its weight is below 1e-15) reads r / (1 + r)
    k, p = range(400), [0.1 * 0.9 ** i for i in range(400)]
    law = sum(i * w for i, w in zip(k, p)) ** 2 / sum(i * i * w for i, w in zip(k, p))
    return close(q(RAMP), 72 / 98) and close(law, 0.9 / 1.9) and q(SHORT) < 0.5 < 0.75 < q([20.0 + x for x in RAMP])


def sd4():
    # a window of zeros is 0/0: a non-finite reading, not a number and not raised
    return not math.isfinite(q([0.0] * 25, STEADY))


def sd5():
    # the declared words are exact: another across_sensors word is refused here, and this one is refused under another reader
    other = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    other["M"]["across_sensors"] = "min-after-reduce"
    wrong = declaration()
    wrong["M"]["across_sensors"] = "mean-after-reduce"
    r = readers.READERS["steadiness"]
    return (type(settings.build(declaration())) is settings.Settings and type(settings.build(wrong)) is tables.Refused
            and type(settings.build(other)) is tables.Refused and r.drive(25, 1, 0.0, 1) == [] and readers.admit("steadiness", Hello(1, 0, 2, 1500)) is r)


def sd6():
    # a level scan over short windows then full ones is one crossing, and HOLD starts at its midpoint; a window of zeros among the
    # short ones is dropped; a line that stays short has no crossing and ends NO_ONSET
    s = settings.build(declaration())
    at = lambda w: readers.probe([q(w, STEADY)] * s.m.n_rep)
    scan = lambda ws: navigator.decide(navigator.start(s), navigator.cells_of("FIND", s.m, [at(w) for w in ws], s.reference))
    crossing = [scan([SHORT] * 8 + [FULL] * 9), scan([[0.0] * 25] + [SHORT] * 7 + [FULL] * 9)]
    return [(t, st.lo, st.hi, st.c) for st, t in crossing] == [("go", 448, 512, 480)] * 2 and scan([SHORT] * 17)[1] == "NO_ONSET"


bad = 0
for name, check in (("SD1", sd1), ("SD2", sd2), ("SD3", sd3), ("SD4", sd4), ("SD5", sd5), ("SD6", sd6)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
