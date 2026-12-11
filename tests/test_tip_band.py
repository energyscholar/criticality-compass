"""Band-limited escalation tests TB1-TB6: the "peak-band-rms" row reading, the rms of each row of the read band-limited to the
reader's own band (the width Hz about the read's largest peak inside search). A broadband burst does not tip it (TB1); a sustained
howl tips it (TB2), also one that dies out inside the read (TB3); an in-search burst outside the band does not (TB3b), nor a loud
tone outside the search range (TB4). TB5 is the door of escalate.row per reader; TB5b drives the shipped v15 and v16 howl files
through settings and the reading as the navigator's probe passes them.

The harness: 4000 rows of 256 samples at 48000 samples/s, a quiet steady mode at 6436 Hz of amplitude 0.002, white noise of rms
0.0013, a seeded generator; kicked_peak's words as in v16. Each test passes on 6 seeds.
"""
import copy, pathlib, sys, tomllib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import readers, settings, tables
from compass.wire.channel import Hello

RATE, ROW, W, N_KICKS, MODE = 48000.0, 256, 4000, 9, 6436.0
WORDS = (("fit", [0.1, 0.8]), ("floor", 0.3), ("order", 4), ("rate", RATE), ("search", [6000.0, 7000.0]), ("width", 24.0))
TIP = (0.007, 100)
T = np.arange(W * ROW) / RATE
ROWT = np.repeat(np.arange(W), ROW)      # the row of every sample
SEEDS = range(6)


def harness(seed, mode=0.002):
    return np.random.default_rng(seed).normal(0.0, 0.0013, W * ROW) + mode * np.sin(2 * np.pi * MODE * T)


def burst(seed):
    """White noise of rms 0.10 on rows 2000-2199."""
    return ((ROWT >= 2000) & (ROWT < 2200)) * np.random.default_rng(seed + 100).normal(0.0, 0.10, W * ROW)


def howl(end=W):
    """A tone at the mode whose amplitude rises linearly from 0 at row 1000 to 0.02 at row 1500, then holds 0.02 until row `end`."""
    amp = np.clip((ROWT - 1000) / 500, 0.0, 1.0) * 0.02 * (ROWT < end)
    return amp * np.sin(2 * np.pi * MODE * T)


def tips(x, row):
    return readers.tipped(x.reshape(W, ROW), TIP, row, WORDS)


def longest(x):
    above = np.concatenate([[0], (readers.ROWS["peak-band-rms"].function(x.reshape(W, ROW), dict(WORDS)) > TIP[0]).astype(int), [0]])
    edges = np.flatnonzero(np.diff(above))
    return int(np.max(edges[1::2] - edges[::2], initial=0))


def tb1():
    # one broadband burst (rms 0.10, 200 rows): rms tips, peak-band-rms does not; its longest band run above level is at most 20 rows
    xs = [harness(s) + burst(s) for s in SEEDS]
    return all(tips(x, "rms") and not tips(x, "peak-band-rms") and longest(x) <= 20 for x in xs)


def tb2():
    # a sustained howl at the mode (row rms about 0.014 from row 1500), with TB1's burst: both readings tip
    xs = [harness(s) + howl() + burst(s) for s in SEEDS]
    return all(tips(x, "rms") and tips(x, "peak-band-rms") for x in xs)


def tb3():
    # TB2's howl on rows 1000-2500 only, zero after: a run that ends before the read's end still tips peak-band-rms
    return all(tips(harness(s) + howl(2500), "peak-band-rms") for s in SEEDS)


def tb3b():
    # the mode at 0.008 and a 6800 Hz tone of amplitude 0.03 on rows 2000-2149: inside search, outside the band about 6436: no tip
    tone = ((ROWT >= 2000) & (ROWT < 2150)) * 0.03 * np.sin(2 * np.pi * 6800.0 * T)
    return all(not tips(harness(s, 0.008) + tone, "peak-band-rms") for s in SEEDS)


def tb4():
    # a loud steady 1335 Hz tone (amplitude 0.05, row rms about 0.035), outside search, with the quiet mode: rms tips, the band does not
    xs = [harness(s) + 0.05 * np.sin(2 * np.pi * 1335.0 * T) for s in SEEDS]
    return all(tips(x, "rms") and not tips(x, "peak-band-rms") for x in xs)


KICKED = tomllib.loads((ROOT / "tests/kicked.toml").read_text())
FLUCT = tomllib.loads((ROOT / "tests/navigator.toml").read_text())


def peak(row):
    """tests/kicked.toml with the kicked_peak reader and its words (as test_kicked_peak.py's peak()), escalate.row = row."""
    d = copy.deepcopy(KICKED)
    d["M"]["reduce"] = {"kicked_peak": "ringdown-envelope-decay-at-peak"}
    d["M"]["kicked"] = {k: v for k, v in WORDS}
    d["M"]["escalate"]["row"] = row
    return d


def ringdown(row):
    d = copy.deepcopy(KICKED)
    d["M"]["escalate"]["row"] = row
    return d


def fluct(row):
    """tests/navigator.toml (the fluct reader) with an escalation group added."""
    d = copy.deepcopy(FLUCT)
    d["M"]["escalate"] = {"level": 0.007, "rows": 100, "row": row}
    d["M"]["keeps"]["escalate"], d["M"]["discards"]["escalate"] = "k", "d"
    return d


def tb5():
    # admitted: rms and peak-band-rms under kicked_peak, mean and rms under fluct; refused: peak-band-rms under kicked_ringdown and
    # under fluct (its needs are not the reader's words), an unknown row word, and mean under kicked_peak (not in its choice)
    admitted = [peak("rms"), peak("peak-band-rms"), fluct("mean"), fluct("rms")]
    refused = [ringdown("peak-band-rms"), fluct("peak-band-rms"), peak("loudness"), peak("mean")]
    return (all(isinstance(settings.build(d), settings.Settings) for d in admitted)
            and all(isinstance(settings.build(d), tables.Refused) for d in refused))


def tb5b():
    # the shipped v15 and v16 howl files: built, ready on the frame plant, and on a quiet synthetic read the escalation reading and
    # the reader's reading run with s.m.words exactly as the navigator's probe passes them: no tip, a float reading
    hello, x, ok = Hello(2, 1, 256, 262500), harness(0).reshape(W, ROW), True
    for version, row in (("v15", "rms"), ("v16", "peak-band-rms")):
        s = settings.parse((ROOT / f"settings/shakedown/{version}/howl.toml").read_bytes())
        ok &= isinstance(s, settings.Settings) and isinstance(settings.ready(s, hello), readers.Reader)
        ok &= s.m.row == row and s.m.words == WORDS
        ok &= not readers.tipped(x, s.m.tip, s.m.row, dict(s.m.words))
        ok &= type(readers.reading(s.m.reader, x, s.n_kicks, s.m.words)) is float
    return bool(ok)


bad = 0
for name, check in (("TB1", tb1), ("TB2", tb2), ("TB3", tb3), ("TB3b", tb3b), ("TB4", tb4), ("TB5", tb5), ("TB5b", tb5b)):
    ok = check()
    print(("ok " if ok else "FAIL ") + name)
    bad += not ok
sys.exit(1 if bad else 0)
