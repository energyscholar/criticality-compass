"""Kicked peak tests KP1-KP4: the band found from the read's own spectral peak (KP1), the reading through it on one mode (KP2) and on
two modes one tooth apart (KP3), and the doors of its words (KP4). kicked_ringdown itself is tested, unchanged, in test_kicked.py.

The synthetic read: 4000 rows of 256 samples at 48000 samples/s, kicked at kick_times(4000, 9); each kick starts a ring-down of
amplitude 0.01 and a random phase at each mode, added to what is still ringing; white noise of rms 0.0013; a seeded generator.
"""
import copy, pathlib, sys, tomllib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import readers, settings, tables
from compass.wire.channel import Hello

RATE, ROW, W, N_KICKS = 48000.0, 256, 4000, 9
SEARCH, WIDTH = [6000.0, 7000.0], 24.0
WORDS = (("fit", [0.1, 0.8]), ("floor", 0.3), ("order", 4), ("rate", RATE), ("search", SEARCH), ("width", WIDTH))
T = np.arange(W * ROW) / RATE


def noise(seed):
    return np.random.default_rng(seed).normal(0.0, 0.0013, W * ROW)


def kicked(modes, seed):
    """The read as W x ROW frames: noise plus, for each (f Hz, K 1/s), a ring-down of amplitude 0.01 started at every kick."""
    rng, x = np.random.default_rng(seed + 1), noise(seed)
    for tj in readers.kick_times(W, N_KICKS):
        tau = np.clip(T - tj * ROW / RATE, 0.0, None)
        for f, k in modes:
            x = x + (T >= tj * ROW / RATE) * 0.01 * np.exp(-k * tau) * np.sin(2 * np.pi * f * tau + rng.uniform(0, 2 * np.pi))
    return x.reshape(W, ROW)


def kp1():
    # a steady tone in the search range, with a louder tone at 1335 Hz outside it: the band is [c - 12, c + 12] about the in-range tone
    ok = True
    for tone in (6436.0, 6460.0, 6484.0):
        x = noise(7) + 0.01 * np.sin(2 * np.pi * tone * T) + 0.05 * np.sin(2 * np.pi * 1335.0 * T)
        lo, hi = readers.peak_band(x.reshape(W, ROW), SEARCH, WIDTH, RATE)
        ok &= abs(hi - lo - WIDTH) < 1e-9 and abs((lo + hi) / 2 - tone) < 0.5
    return bool(ok)


def kp2():
    # one mode on each of three teeth, at K 0.85 and 3.0: the reading is -K within 0.15 whichever tooth it sits on. (The stored v14
    # band, [6448, 6472], reads the 6436 and 6484 modes non-finite: one tooth off the band is on its skirt.)
    got = [(readers.reading("kicked_peak", kicked([(f, k)], 11), N_KICKS, WORDS), k) for f in (6436.0, 6460.0, 6484.0) for k in (0.85, 3.0)]
    return all(abs(g + k) < 0.15 for g, k in got)


def kp3():
    # two modes one tooth apart, kicked equally, K 0.85 and 3.0 (both orderings): the largest peak is the less damped mode, and the
    # reading is its -K within 0.15
    got = [readers.reading("kicked_peak", kicked(modes, 13), N_KICKS, WORDS)
           for modes in ([(6436.0, 0.85), (6460.0, 3.0)], [(6436.0, 3.0), (6460.0, 0.85)])]
    return all(abs(g + 0.85) < 0.15 for g in got)


FIX = tomllib.loads((ROOT / "tests/kicked.toml").read_text())


def peak(**kicked):
    """tests/kicked.toml with the kicked_peak reader and its words; `kicked` overrides them (None drops a word)."""
    d = copy.deepcopy(FIX)
    d["M"]["reduce"] = {"kicked_peak": "ringdown-envelope-decay-at-peak"}
    words = {"search": SEARCH, "width": WIDTH, "rate": RATE, "order": 4, "floor": 0.3, "fit": [0.1, 0.8], **kicked}
    d["M"]["kicked"] = {k: v for k, v in words.items() if v is not None}
    return d


def kp4():
    # the words admit; both word sets (band and search) or neither are refused at build; a width not less than the search span, a
    # search reaching the Nyquist frequency, and a band about the lowest searched peak reaching 0 Hz are refused at ready
    hello = Hello(2, 1, 256, 262500)
    s = settings.build(peak())
    late = [settings.build(peak(**w)) for w in ({"width": 1000.0}, {"search": [6000.0, 24000.0]}, {"search": [10.0, 7000.0]})]
    early = [settings.build(peak(band=[6448.0, 6472.0])), settings.build(peak(search=None, width=None))]
    return (isinstance(s, settings.Settings) and s.m.words == WORDS and isinstance(settings.ready(s, hello), readers.Reader)
            and all(isinstance(e, tables.Refused) for e in early)
            and all(isinstance(x, settings.Settings) and isinstance(settings.ready(x, hello), tables.Refused) for x in late))


bad = 0
for name, check in (("KP1", kp1), ("KP2", kp2), ("KP3", kp3), ("KP4", kp4)):
    ok = check()
    print(("ok " if ok else "FAIL ") + name)
    bad += not ok
sys.exit(1 if bad else 0)
