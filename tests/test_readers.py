"""Reader tests RD1-RD6, on noise-free constructed windows whose values are worked out by hand from the estimators in
compass/readers.py, compared with math.isclose(rel_tol=1e-9, abs_tol=1e-12).

A window is w rows (samples) of m floats (sensors). Every reader returns a SLOWING reading: larger = slower.
"""
import math, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from compass import readers, steering, tables
from compass.wire.channel import Hello

ITEMS = ("reduce", "across_sensors", "across_reps", "class")


def close(a, b):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def m_response():
    """A declared [M] for the response reader, as the settings file would carry it."""
    return steering.parse_m({"relation": "steering-path", "direction": "dial-coordinate", "provenance": "Steering",
                             "origin_ruling": "2026-11-15", "reduce": {"response": "negative-recovery-rate"},
                             "across_sensors": "mean-after-reduce", "across_reps": "mean", "class": "interval-vs-zero",
                             "drive": "all-actuators", "resolution": {"z": 2.0}, "error": "replicate-se", "n_rep": 3,
                             "selection": {"find": "largest-min-abs-A"}, "keeps": dict.fromkeys(ITEMS, "k"), "discards": dict.fromkeys(ITEMS, "d")})


def kicked(w, n_kicks, sensors):
    """w samples; per sensor (level c, kick amplitude x, rate): c before the first kick, c + x e^(-rate (t - t_j)) from kick j on."""
    span = w // (n_kicks + 1)
    return [[c + (x * math.exp(-rate * (t % span)) if t >= span else 0.0) for c, x, rate in sensors] for t in range(w)]


def rd1():
    # sensor 0: 1, 2, 3, 4 (mean 2.5, population variance 1.25); sensor 1: 2, 4, 6, 8 (variance 5.0). Mean across sensors: 3.125.
    return close(readers.reading("fluct", [[1.0, 2.0], [2.0, 4.0], [3.0, 6.0], [4.0, 8.0]], 0), 3.125)


def rd2():
    # sensor 0: 1..5, deviations -2..2, lag-1 products sum to 4, squares to 10: 0.4.
    # sensor 1: 1, -1, 1, -1, 1, mean 0.2, deviations 0.8, -1.2, ...: products 4 x (-0.96) = -3.84, squares 4.8: -0.8. Mean: -0.2.
    return close(readers.reading("memory", [[1.0, 1.0], [2.0, -1.0], [3.0, 1.0], [4.0, -1.0], [5.0, 1.0]], 0), -0.2)


def rd3():
    # w = 40, 3 kicks at t_j = 10, 20, 30; baseline = samples [0, 10) of the same read. Sensor rates 0.2 and 0.4, one with a
    # negative gain: the fitted decay factor is e^(-rate) per sensor whatever the sign, so the reading is -(0.2 + 0.4) / 2.
    y = kicked(40, 3, [(0.7, 0.5, 0.2), (-0.3, -0.8, 0.4)])
    train = readers.READERS["response"].drive(40, 3, 0.25, 3)
    return (close(readers.reading("response", y, 3), -0.3) and train == [[a, t, 0.25] for t in (10, 20, 30) for a in range(3)]
            and readers.READERS["fluct"].drive(40, 3, 0.25, 3) == [] and readers.READERS["memory"].drive(40, 3, 0.25, 3) == [])


def rd4():
    k0, k1 = Hello(1, 0, 2, 1000), Hello(1, 1, 2, 1000)
    r = readers.admit("response", k0)
    return (isinstance(r, tables.Refused) and r.terminal == "REFUSED_SETTINGS" and readers.admit("fluct", k0) is readers.READERS["fluct"]
            and readers.admit("memory", k0) is readers.READERS["memory"] and readers.admit("response", k1) is readers.READERS["response"])


def rd5():
    # readings 1, 2, 4: mean 7/3; sample variance (16 + 1 + 25)/9 / 2 = 7/3; SE = sqrt(7/3) / sqrt(3) = sqrt(7) / 3.
    p = readers.probe([1.0, 2.0, 4.0])
    return close(p.v, 7 / 3) and close(p.e, math.sqrt(7) / 3)


def rd6():
    # recovery rates 0.5, 0.1, 0.5 along the line: readings -0.5, -0.1, -0.5, a peak in slowing, so the cell is (SIG+, SIG-).
    probes = [readers.probe([readers.reading("response", kicked(40, 3, [(0.2, 0.5, rate)]), 3)] * 3) for rate in (0.5, 0.1, 0.5)]
    return steering.triple(m_response(), probes).code[:2] == ("SIG+", "SIG-")


def rd7():
    # tipped: a run of `rows` consecutive rows above level (mean across sensors) tips; rows - 1 does not, nor two runs of rows - 1;
    # the undeclared level (+inf) never tips; the mean across two sensors decides, not either sensor alone
    up = lambda runs, w=40: [[1.0] if any(a <= t < b for a, b in runs) else [0.0] for t in range(w)]
    tip = (0.5, 5)
    return (readers.tipped(up([(3, 8)]), tip) and not readers.tipped(up([(3, 7)]), tip) and not readers.tipped(up([(0, 4), (10, 14)]), tip)
            and not readers.tipped(up([(0, 40)]), (math.inf, 1)) and readers.tipped([[1.0, 0.2]] * 5, tip) and not readers.tipped([[1.0, -0.2]] * 5, tip))


bad = 0
for name, check in (("RD1", rd1), ("RD2", rd2), ("RD3", rd3), ("RD4", rd4), ("RD5", rd5), ("RD6", rd6), ("RD7", rd7)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
