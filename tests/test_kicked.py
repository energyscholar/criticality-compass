"""Kicked ring-down tests KR1-KR5: the K reader on constructed frames (KR1, KR2), its words and their fit (KR3), the frame-row log
refusal (KR4) and the rms escalation row (KR5). The fixture tests/kicked.toml is a level-HOLD howl declaration on the kicked ring-down reader.

A frame row is 256 consecutive samples of one microphone; the reader treats the read, in row order, as one stream.
"""
import copy, math, pathlib, sys, tomllib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import readers, settings, tables
from compass.wire.channel import Hello

V7 = tomllib.loads((ROOT / "tests/kicked.toml").read_text())
WORDS = (("band", [6320.0, 6344.0]), ("fit", [0.1, 0.8]), ("floor", 0.3), ("order", 4), ("rate", 48000.0))
RATE, ROW, SPAN = 48000, 256, 400          # one kick segment: 400 rows of 256 samples, 2.133 s


def frames(envelope, n_kicks=2):
    """(n_kicks + 1) segments of SPAN rows: silence, then after each kick a 6332 Hz tone of amplitude envelope(tau), tau s since the kick."""
    tau = np.arange(SPAN * ROW) / RATE
    seg = envelope(tau) * np.sin(2 * np.pi * 6332.0 * tau)
    return np.concatenate([np.zeros(SPAN * ROW)] + [seg] * n_kicks).reshape(-1, ROW)


def kr1():
    # an in-band tone of envelope e^(-K tau) has envelope power e^(-2 K tau): the reading is -K, within 0.02 /s (the filter edges) for
    # K = 3 and 6, where the tail floor (power e^(-2 K 1.98), the median of the last 0.3 s) is e^(-2.37 K) of the fit window's least
    # power e^(-1.6 K): under 1e-3. At K = 1 it is 0.09 of it and the reading is -1.054: the floor is part of the estimator
    got = [readers.reading("kicked_ringdown", frames(lambda tau, k=k: np.exp(-k * tau)), 2, WORDS) for k in (1.0, 3.0, 6.0)]
    return abs(got[0] + 1.054) < 0.001 and all(abs(g + k) < 0.02 for g, k in zip(got[1:], (3.0, 6.0)))


def kr2():
    # a flat floor (silence) and a steady tone (no decay: the excess over the floor crosses zero) give a non-finite reading, a value
    got = [readers.reading("kicked_ringdown", frames(f), 2, WORDS) for f in (lambda tau: 0 * tau, lambda tau: 1 + 0 * tau)]
    return not any(map(math.isfinite, got))


def changed(**kicked):
    d = copy.deepcopy(V7)
    d["M"]["kicked"].update(kicked)
    return d


def kr3():
    # the v7 words admit; a missing or ill-typed word is refused; words that do not fit one kick segment are refused by `ready`
    s = settings.build(V7)
    short = settings.build(changed(fit=[0.1, 3.0]))
    missing = copy.deepcopy(V7)
    del missing["M"]["kicked"]["order"]
    hello = Hello(2, 1, 256, 262500)
    return s.m.words == WORDS and (
        isinstance(settings.ready(s, hello), readers.Reader) and isinstance(settings.ready(short, hello), tables.Refused)
        and isinstance(settings.ready(settings.build(changed(band=[6320.0, 24000.0])), hello), tables.Refused)
        and all(isinstance(settings.build(d), tables.Refused) for d in (missing, changed(order=0), changed(rate=-1.0), changed(fit=[0.8, 0.1]))))


def kr4():
    # frame rows never ride in a log: io and trace are refused with the sentence, steps and quiet admit
    got = {}
    for mode in ("io", "trace", "steps", "quiet"):
        d = copy.deepcopy(V7)
        d["log"]["mode"] = mode
        got[mode] = settings.build(d)
    return (all(isinstance(got[k], tables.Refused) and "raw samples" in got[k].sentence for k in ("io", "trace"))
            and all(isinstance(got[k], settings.Settings) for k in ("steps", "quiet")))


def kr5():
    # the rms row: a loud zero-mean frame tips on rms and not on the mean; the reader requires escalate.row = "rms"
    loud = [[0.01 * (-1) ** j for j in range(ROW)]] * 100 + [[0.0] * ROW] * 10
    mean = copy.deepcopy(V7)
    mean["M"]["escalate"]["row"] = "mean"
    return (readers.tipped(loud, (0.007, 100), "rms") and not readers.tipped(loud, (0.007, 100), "mean")
            and not readers.tipped(loud[1:], (0.007, 100), "rms") and settings.build(V7).m.row == "rms"
            and isinstance(settings.build(mean), tables.Refused))


bad = 0
for name, check in (("KR1", kr1), ("KR2", kr2), ("KR3", kr3), ("KR4", kr4), ("KR5", kr5)):
    ok = check()
    print(("ok " if ok else "FAIL ") + name)
    bad += not ok
sys.exit(1 if bad else 0)
