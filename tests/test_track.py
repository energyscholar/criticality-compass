"""Tracked-edge tests TR1-TR7 (tools/track.py), on synthetic steps-mode logs whose H record carries tests/kicked.toml (the kicked ring-down
reader, T = 1024, M.kicked.rate 48000) and a hello of 256 sensors, so a row lasts 256/48000 s and 3000 rows are 16 s. The test
declarations name kicked_ringdown (the reading is -K); the shipped ones name kicked_peak. A decision is (phase, step, follow index,
[(tick, [reading, ...], [spent, ...]), ...]): each read is a settle R record and a measure R record whose `spent` advances, then one S record.
TR1 hand check: three probes, E and V after each equal to the values worked out below, to a relative 1e-10 (V is a difference of two numbers near 10^6 and loses about 10^-10 of itself).
   Declaration slope s = 0.01, read_sd = 0.1, q = 2, k_max = 3; start E = 512, V = 1024^2 = 1048576; one row is 1/187.5 s.
   Probe 1: tick 600, K = 1 and 2 at 3000 and 6000 rows: n = 2, K = 1.5, t = 4500 rows = 24 s. f = 1.5 - 0.01 (512 - 600) = 2.38;
     S = 0.0001 V + 0.01 / 2 = 104.8626; G = V s / S = 10485.76 / 104.8626; E = 512 + G f = 749.98865..., V = V (1 - G s) = 49.99761...
   Probe 2: tick 620, K = 1.5 and 2.5 at 12000 and 15000 rows: t = 72 s, K = 2; V += 2 (72 - 24) = 96 first, giving 145.99761...
     f = 2 - 0.01 (749.98865... - 620) = 0.70011...; S = 0.0001 V + 0.005 = 0.01959976...; E = 802.13974..., V = 37.24474...
   Probe 3: tick 640, one finite read K = 2 (the other is "x") at 18000 rows: n = 1, t = 96 s, V += 2 (96 - 72) first.
     f = 2 - 0.01 (802.13974... - 640) = 0.37860...; S = 0.0001 V + 0.01 / 1; E = 819.56203..., V = 46.01736...
TR2 right errors: 200 runs of 30 probes of a simulated random-walk edge at the declared slope, read_sd and q (quiet and loud), over the
HOLD probes after the third: |z| < 2 in [0.93, 0.97], |z| < 1 in [0.65, 0.72], sd of z in [0.95, 1.05].
TR3 the edge follows: seeds 0 to 99, the edge moves by 100 ticks halfway; E ends within 3 standard errors of the new place in at least 93
of 100 seeds, and with q = 1e-9 in at most 15 of 100.
TR4 not used: "x" and "t" reads, and K at or above k_max, leave E and V as they were and print "not used"; one finite read of two counts n = 1;
reads after the last S record change nothing; an OFFSET scan and a HOLD decision of three ticks give one row per tick, in order.
TR5 a follow step starts the state again. TR6 refusals. TR7 the scatter line equals a direct calculation (HOLD only), NOT EVALUATED with
single reads only.
"""
import json, math, pathlib, sys, tempfile, tomllib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import track

DECL = {"reader": "kicked_ringdown", "slope": 0.0126, "read_sd": 0.29, "q": 1.16, "k_max": 3.0, "keeps": {"edge": "a"}, "discards": {"side": "b"}}
SMALL = {**DECL, "slope": 0.01, "read_sd": 0.1, "q": 2.0}
SETTINGS = tomllib.loads((ROOT / "tests/kicked.toml").read_text())
ROW = 256 / 48000


def recs(decisions, conf=SETTINGS, tail=()):
    """The records of a log: H with a hello, P, then each decision's reads and its S record; `tail` reads follow the last S record."""
    out = [["H", {"log": "compass-log/1", "mode": "steps", "settings": conf, "hello": {"sensors": 256}}], ["P", "FIND", 0]]
    for phase, step, index, probes in decisions:
        out += [r for tick, vs, sp in probes for v, s in zip(vs, sp) for r in (["R", s - 562, tick, 0, "z", "ab"], ["R", s, tick, 0, v, "ab"])]
        out.append(["S", step, phase, "inside", "stay", probes[-1][0], index])
    out += [r for tick, vs, sp in tail for v, s in zip(vs, sp) for r in (["R", s - 562, tick, 0, "z", "ab"], ["R", s, tick, 0, v, "ab"])]
    return out


def text(rs):
    return "".join(json.dumps(r) + "\n" for r in rs)


def hold(probes, step=0, index=0):
    return [("HOLD", step + i, index, [p]) for i, p in enumerate(probes)]


def tr1():
    got = track.track(recs(hold([(600, [-1.0, -2.0], [3000, 6000]), (620, [-1.5, -2.5], [12000, 15000]), (640, [-2.0, "x"], [18000, 21000])])), SMALL)
    want = [(749.9886518167583, 49.9976159278904), (802.1397449525612, 37.24474280891367), (819.5620353520677, 46.01736141945284)]
    return (len(got) == 3 and [r["n"] for r in got] == [2, 2, 1]
            and all(abs(r["E1"] - e) < 1e-10 * e and abs(r["sd1"] ** 2 - v) < 1e-10 * v for r, (e, v) in zip(got, want))
            and abs(got[1]["t"] - 72) < 1e-12 and abs(got[1]["sd0"] ** 2 - (want[0][1] + 96)) < 1e-10 * 146)


def simulate(seed, d, n=30, jump=0.0):
    """(rows, the true edge at the last probe) of a random-walk edge at the declared slope, read_sd and q (the true q is the declared 1.16),
    one step of variance q dt between probes, seen by both reads of a probe; two reads 4562 rows apart, probes 9124 rows apart, tick 600;
    `jump` ticks are added to the edge halfway."""
    rng, edge, ds = np.random.default_rng(seed), 640.0, []
    for i in range(n):
        edge += rng.normal(0, math.sqrt(1.16 * 9124 * ROW)) + jump * (i == n // 2)
        pair = [-(0.0126 * (edge - 600) + d["read_sd"] * rng.standard_normal()) for _ in range(2)]
        ds.append((600, pair, [9124 * i + 4562, 9124 * i + 9124]))
    return track.track(recs(hold(ds)), d), edge


def zs(rows):
    return [r["z"] for r in rows[3:] if r["used"]]


def tr2():
    for sd in (0.29, 0.09):
        z = np.array([x for s in range(200) for x in zs(simulate(s, {**DECL, "read_sd": sd})[0])])
        got = (float((abs(z) < 2).mean()), float((abs(z) < 1).mean()), float(np.std(z)))
        print(f"  TR2 read_sd {sd}: {got[0]:.3f} {got[1]:.3f} {got[2]:.3f} on {len(z)}")
        if not (0.93 <= got[0] <= 0.97 and 0.65 <= got[1] <= 0.72 and 0.95 <= got[2] <= 1.05):
            return False
    return True


def tr3():
    def hits(d):
        return sum(abs(r[-1]["E1"] - end) < 3 * r[-1]["sd1"] for r, end in (simulate(s, d, jump=100.0) for s in range(100)))
    right, blind = hits(DECL), hits({**DECL, "q": 1e-9})
    print(f"  TR3 declared q {right} of 100, q 1e-9 {blind} of 100")
    return right >= 93 and blind <= 15


def tr4():
    base = hold([(600, [-1.0, -1.0], [3000, 6000]), (600, ["x", "t"], [9000, 12000]), (600, [-3.5, -3.5], [15000, 18000]),
                 (600, [-1.0, "x"], [21000, 24000]), (600, [-1.0, -1.0], [27000, 30000])])
    tail = [(600, [-0.2, -0.2], [33000, 36000])]
    rows, more = track.track(recs(base), SMALL), track.track(recs(base, tail=tail), SMALL)
    lines = track.render(text(recs(base)), SMALL)
    one = rows[3]
    frozen = rows[1]["E0"] == rows[0]["E1"] == rows[1]["E1"] == rows[2]["E1"] == rows[3]["E0"]
    frozen = frozen and rows[1]["sd0"] == rows[1]["sd1"] == rows[0]["sd1"] == rows[2]["sd1"] and not rows[1]["used"] and not rows[2]["used"]
    scan = [("OFFSET", 0, 0, [(t, [-1.0, -1.0], [3000 + 9000 * i, 6000 + 9000 * i]) for i, t in enumerate((560, 576, 592, 608, 624))]),
            ("HOLD", 1, 0, [(t, [-1.0, -1.0], [60000 + 9000 * i, 63000 + 9000 * i]) for i, t in enumerate((592, 608, 624))])]
    ticks = [r["tick"] for r in track.track(recs(scan), SMALL)]
    return (frozen and rows == more and "not used" in lines[1] and "K NOT EVALUATED (no finite read)" in lines[1] and "not used" in lines[2]
            and "K 3.500" in lines[2] and one["n"] == 1 and one["used"] and "(1 reads)" in lines[3]
            and abs(one["S"] - (0.01 ** 2 * one["sd0"] ** 2 + 0.1 ** 2)) < 1e-12 and ticks == [560, 576, 592, 608, 624, 592, 608, 624]
            and len(lines) == 5 + 3)


def tr5():
    ds = hold([(600, [-1.0, -1.0], [3000, 6000]), (600, [-1.0, -1.0], [9000, 12000])], 0, 0)
    ds += hold([(600, ["x", "x"], [15000, 18000]), (600, [-1.0, -1.0], [21000, 24000]), (600, [-1.0, -1.0], [27000, 30000])], 2, 1)
    rows = track.track(recs(ds), SMALL)
    return (rows[1]["E0"] != 512 and rows[2]["E0"] == 512 and rows[2]["sd0"] == 1024 and rows[3]["E0"] == 512 and rows[3]["sd0"] == 1024
            and rows[4]["sd0"] ** 2 > rows[3]["sd1"] ** 2 and not rows[2]["used"])


def refused(d):
    try:
        track.declare(d)
    except ValueError as e:
        return str(e)
    return None


def tr6():
    bad = [{k: v for k, v in DECL.items() if k != m} for m in DECL] + [{**DECL, "extra": 1}]
    bad += [{**DECL, k: v} for k in ("slope", "read_sd", "q", "k_max") for v in (0, -1.0, math.nan, math.inf, -math.inf, True)]
    bad += [{**DECL, "keeps": "x"}, {**DECL, "reader": 3}]
    said = [refused(d) for d in bad]
    ok = all(s and "\n" not in s and s.endswith(("missing", "known", "zero", "string", "table")) for s in said) and refused(DECL) is None
    ok = ok and refused(tomllib.loads((ROOT / "settings/nearness/track-howl-quiet.toml").read_text())) is None
    ok = ok and refused(tomllib.loads((ROOT / "settings/nearness/track-howl-loud.toml").read_text())) is None
    other = track.render(text(recs(hold([(600, [-1.0, -1.0], [3000, 6000])]))), {**DECL, "reader": "kicked_peak"})
    fluct = track.render(text(recs(hold([(600, [1.0, 1.0], [3000, 6000])]), tomllib.loads((ROOT / "tests/navigator.toml").read_text()))), DECL)
    return (ok and other == ["NOT EVALUATED (declared for kicked_peak)"] and fluct == ["NOT EVALUATED (reader fluct declares no decay rate)"]
            and track.render("", DECL) == ["NOT EVALUATED (reader None declares no decay rate)"])


def tr7():
    ds = [("FIND", 0, 0, [(500, [-5.0, -1.0], [1000, 2000])])]
    ds += hold([(600, [-1.0, -1.4], [3000, 7562]), (600, [-1.2, -1.1, -1.3], [10000, 12000, 15000]), (600, [-1.0, "x"], [20000, 24000]),
                (600, [-1.1, -1.2], [30000, 34000])], 1)
    got = track.render(text(recs(ds)), DECL)
    a, b, c = [1.0, 1.4], [1.2, 1.1, 1.3], [1.1, 1.2]
    ss = sum(sum((x - sum(g) / len(g)) ** 2 for x in g) for g in (a, b, c))
    own, gap = math.sqrt(ss / (1 + 2 + 1)), np.mean([4562, 2000, 4000]) * ROW
    here = math.sqrt(0.29 ** 2 + 0.0126 ** 2 * 1.16 * gap / 2)
    want = f"scatter: declared read_sd 0.290, expected here {here:.3f}, this run's own {own:.3f} (from 3 pairs)"
    singles = track.render(text(recs(hold([(600, [-1.0, "x"], [3000, 6000]), (600, [-1.1, -1.2], [9000, 12000])]) + [("HOLD", 9, 0, [(600, ["x", "x"], [1, 2])])])), DECL)
    none = [x for x in track.render(text(recs(hold([(600, [-1.0], [3000]), (600, [-1.2], [9000])]))), DECL) if x.startswith("scatter")][0]
    return want in got and "NOT EVALUATED" in none and "from 0 pairs" in none and singles[-3].startswith("scatter: declared read_sd 0.290, expected")


bad = 0
for name, check in (("TR1", tr1), ("TR2", tr2), ("TR3", tr3), ("TR4", tr4), ("TR5", tr5), ("TR6", tr6), ("TR7", tr7)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    print(("ok " if ok else "FAIL ") + name)
    bad += not ok
sys.exit(1 if bad else 0)
