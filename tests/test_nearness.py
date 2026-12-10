"""Nearness readout tests NR1-NR9 (tools/nearness.py), on synthetic steps-mode logs whose H record carries tests/kicked.toml (the
kicked ring-down reader, z = 2): each HOLD step is a settle and a measure R record per read, then its S record. The reading is -K.
NR1 exact linear K recovers the edge and C to 1e-9; NR2 noisy K recovers the stated errors of the edge and of C within 20% (seeded,
300 draws); NR3 rising K: edge NOT EVALUATED; NR4 negative K: tau and C NOT EVALUATED; NR5 one tick: edge NOT EVALUATED (UNRES), C
printed; NR6 no t0 declared, or another reader declared: C NOT EVALUATED, K, tau and the edge printed; NR7 a non-finite read is
skipped, never counted as zero; NR8 a reader with no decay rate: one NOT EVALUATED line; NR9 follow: an unterminated last line prints
nothing until it is completed, and --follow prints the finished log's lines and ends at its O record.
"""
import json, pathlib, subprocess, sys, tempfile, tomllib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import nearness
from compass import replay

DECL = {"reader": "kicked_ringdown", "W": 24, "t0": -551.4, "b_cal": 0.014, "sigma_b": 0.0}
B, EDGE = 0.014, 740.0


def log(steps, conf="tests/kicked.toml", end=True):
    """A steps log: steps is [(tick, [reading, ...]), ...], one HOLD S record each; O last when `end`."""
    recs = [["H", {"log": "compass-log/1", "mode": "steps", "settings": tomllib.loads((ROOT / conf).read_text())}], ["P", "HOLD", 0]]
    for i, (tick, vs) in enumerate(steps):
        recs += [r for v in vs for r in (["R", 0, tick, 0, "z", "ab"], ["R", 0, tick, 0, v, "ab"])]
        recs.append(["S", i, "HOLD", "inside", "stay", tick, 0])
    recs += [["O", "HORIZON", len(steps), 0, 0, None, None, "ab"]] * end
    return "".join(json.dumps(r) + "\n" for r in recs)


def lines(text, d=DECL):
    return nearness.render(text, d)[0]


def parsed(text):
    return nearness.steps(replay.records(text), nearness.RATE["kicked_ringdown"])


def nr1():
    ticks = [600 + 4 * i for i in range(12)]
    text = log([(t, [-B * (EDGE - t)] * 2) for t in ticks])
    got = parsed(text)
    e, se, cls = nearness.fit(nearness.finite([p for _, _, r in got for p in r]), 2.0)
    tick, K = got[-1][1], nearness.finite(got[-1][2])[:, 1].mean()
    c, sc, slow, ss = nearness.nearness(tick, K, 0.0, DECL)
    return (abs(e - EDGE) < 1e-9 and cls == "SIG-" and abs(c - (tick + 551.4) / (EDGE + 551.4)) < 1e-9
            and abs(slow - (EDGE + 551.4) / (EDGE - tick)) < 1e-9 and "edge 740.0" in lines(text)[-1])


def nr2():
    rng, ticks, sig = np.random.default_rng(1), np.repeat(np.arange(600, 700, 8), 2), 0.02
    edges, ses, cs, scs = [], [], [], []
    for _ in range(300):
        k = B * (EDGE - ticks) + sig * rng.standard_normal(len(ticks))
        e, se, _ = nearness.fit(np.column_stack([ticks, k]), 2.0)
        reads = B * (EDGE - 680) + sig * rng.standard_normal(20)
        p = parsed(log([(680, list(-reads))]))[0]
        a = nearness.finite(p[2])[:, 1]
        c, sc, _, _ = nearness.nearness(680, a.mean(), a.std(ddof=1) / np.sqrt(len(a)), DECL)
        edges, ses, cs, scs = edges + [e], ses + [se], cs + [c], scs + [sc]
    return abs(np.std(edges) / np.mean(ses) - 1) < 0.2 and abs(np.std(cs) / np.mean(scs) - 1) < 0.2


def nr3():
    return all("edge NOT EVALUATED (SIG+)" in x for x in lines(log([(t, [-0.5 - 0.01 * t] * 2) for t in range(600, 700, 16)]))[3:])


def nr4():
    last = lines(log([(t, [0.5, 0.6]) for t in (600, 616, 632)]))[-1]
    return "τ NOT EVALUATED (SIG-)" in last and "C NOT EVALUATED (SIG-)" in last


def nr5():
    last = lines(log([(640, [-1.40, -1.45])] * 3))[-1]
    return "edge NOT EVALUATED (UNRES)" in last and " C 0." in last and "× slowing" in last


def nr6():
    text = log([(t, [-B * (EDGE - t)] * 2) for t in range(600, 700, 16)])
    bare, other = {"reader": "kicked_ringdown", "W": 24}, {**DECL, "reader": "fluct"}
    a, b = lines(text, bare)[-1], lines(text, other)[-1]
    return (a.endswith("C NOT EVALUATED (no t0 declared)") and b.endswith("C NOT EVALUATED (declared for fluct)")
            and all(f in x for x in (a, b) for f in ("K 0.616 ± 0.000 /s", "τ 1.623 ± 0.000 s", "edge 740.0 ± 0.0")))


def nr7():
    got = lines(log([(640, [-1.0, "x"]), (640, ["t"]), (640, [-1.0, -1.2, "x"])]))
    return ("K 1.000 (error NOT EVALUATED) /s" in got[1] and "τ NOT EVALUATED (UNRES)" in got[1] and "C NOT EVALUATED (UNRES)" in got[1]
            and "K NOT EVALUATED (no finite read)" in got[2] and "K 1.100 ± 0.100 /s" in got[3])


def nr8():
    return lines(log([(512, [0.5, 0.6])], "tests/navigator.toml"))[1:] == ["NOT EVALUATED (reader fluct declares no decay rate)"]


def nr9():
    text = log([(t, [-B * (EDGE - t)] * 2) for t in (600, 616, 632)], end=False)
    cut = text[:-1]
    with tempfile.TemporaryDirectory() as tmp:
        f, d = pathlib.Path(tmp, "run.jsonl"), pathlib.Path(tmp, "d.toml")
        f.write_text(log([(t, [-B * (EDGE - t)] * 2) for t in (600, 616, 632)]))
        d.write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in DECL.items()))
        run = subprocess.run([sys.executable, str(ROOT / "tools/nearness.py"), str(f), str(d), "--follow"], capture_output=True, text=True,
                             timeout=60)
        once = subprocess.run([sys.executable, str(ROOT / "tools/nearness.py"), str(f), str(d)], capture_output=True, text=True)
    return (len(lines(cut)) == len(lines(text)) - 1 and nearness.render(text, DECL)[1] is False
            and run.returncode == 0 and run.stdout == once.stdout and len(run.stdout.splitlines()) == 4)


bad = 0
for name, check in (("NR1", nr1), ("NR2", nr2), ("NR3", nr3), ("NR4", nr4), ("NR5", nr5), ("NR6", nr6), ("NR7", nr7), ("NR8", nr8),
                    ("NR9", nr9)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    print(("ok " if ok else "FAIL ") + name)
    bad += not ok
sys.exit(1 if bad else 0)
