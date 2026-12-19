"""readers.py - the six readers, the probe and the reply hash.

Reads  : one measure read's window y, as the wire returns it: w rows (samples) of m floats (sensors). Writes: nothing.
Returns: a SLOWING reading, larger = slower, as one float (steadiness alone is a level reading, for a level HOLD). A window the reduction cannot fit gives a non-finite float; that is a
         value, and the kernel door in steering.py refuses it (a level HOLD does not evaluate it) (it is never raised, guarded or replaced here).
Each reader reduces every sensor's window first, then takes the mean across the m sensors ([M] across_sensors = "mean-after-reduce"),
except kicked_ringdown and kicked_peak, whose rows are frames: each row is m consecutive raw samples of one microphone
("one-stream-frames"), and steadiness, which takes the min across the sensors ("min-after-reduce").
Drive  : each reader's measure read carries its own drive (`Reader.drive`): empty for fluct, memory and steadiness; for response, a kick train
         in which every kick drives all k actuators at once at one declared amplitude (wire contract J12). Settle reads carry an
         empty drive for every reader: they only let the set settle and never steer.
`probe(vs)` is the ONE place the n_rep readings of a probe become (v, e): v their mean ([M] across_reps = "mean") and e their
standard error ([M] error = "replicate-se"). Blocks within one window are not used: near onset they are not independent.
`admit(name, hello)` is the typing check of a reader against the hello: a reader whose needs the hello cannot meet is a Refused.
Implements the README sections "Readers" and "The probe". Mining source: the legacy readers (tag legacy-5c719ce), rewritten.
"""
import hashlib, math
from dataclasses import dataclass, field, replace
from typing import Callable, NamedTuple

import numpy as np
from scipy import signal

from compass.tables import Refused


@dataclass(frozen=True)
class Probe:
    """One probe: v, the mean of its n_rep readings, and e, their standard error."""
    v: float
    e: float


def probe(vs):
    """(v, e) of the n_rep readings: e is the sample SD (ddof 1) divided by sqrt(n_rep). A non-finite reading makes v non-finite."""
    v = np.asarray(vs, dtype=float)
    with np.errstate(invalid="ignore"):
        return Probe(float(v.mean()), float(v.std(ddof=1) / math.sqrt(len(v))))


def yhash(raw):
    """sha256 of one reply line's bytes, first 12 hex characters: a convenience for matching reads, not a proof."""
    return hashlib.sha256(raw).hexdigest()[:12]


def _sensors(y):
    """The window as a w x m float array."""
    return np.asarray(y, dtype=float).reshape(len(y), -1)


# fluct: the population variance (ddof 0) of each sensor's window, then the mean across sensors.
# [M] reduce.fluct = "variance"
#   keeps    : "the mean square deviation of each sensor's measure read about its own mean"
#   discards : "the window mean, the sample order, and any structure in time"
def fluct(y, n_kicks):
    x = _sensors(y)
    return float(np.mean(np.mean((x - x.mean(axis=0)) ** 2, axis=0)))


# memory: per sensor, sum (x_t - mean)(x_{t+1} - mean) / sum (x_t - mean)^2 over the window, then the mean across sensors.
# A constant window is 0/0: a non-finite reading, refused at the door (not evaluated, in a level HOLD).
# [M] reduce.memory = "lag1-autocorrelation"
#   keeps    : "the lag-one product sum of each sensor's deviations over its sum of squares"
#   discards : "the window mean and variance, and every lag beyond one sample"
def memory(y, n_kicks):
    d = _sensors(y)
    d = d - d.mean(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return float(np.mean(np.sum(d[:-1] * d[1:], axis=0) / np.sum(d * d, axis=0)))


# steadiness: per sensor, mean^2 / mean square of the window (1 / (1 + CV^2), CV the coefficient of variation), then the min across
# sensors, so the least steady sensor gives the reading whatever the order the sensors come in. It is in [0, 1] and has no unit.
# It is a LEVEL reading, not a peak: a one-signed sensor that keeps returning to zero reads low, one held at a level reads 1.
# A window whose every sample is zero is 0/0: a non-finite reading, refused at the door (not evaluated, in a level HOLD).
# [M] reduce.steadiness = "squared-mean-over-mean-square", across_sensors = "min-after-reduce"
#   keeps    : "the squared mean of each sensor's measure read over its mean square"
#   discards : "the sensor's scale and unit, the sample order, and every moment above the second"
def steadiness(y, n_kicks):
    x = _sensors(y)
    with np.errstate(divide="ignore", invalid="ignore"):
        return float(np.min(x.mean(axis=0) ** 2 / np.mean(x * x, axis=0)))


def kick_times(w, n_kicks):
    """t_j = (j + 1) w / (n_kicks + 1), j = 0 .. n_kicks - 1. The settings make w a multiple of n_kicks + 1, so no t_j is rounded."""
    span = w // (n_kicks + 1)
    return [(j + 1) * span for j in range(n_kicks)]


# response: the negative of the recovery rate, per sample.
#   1. baseline: the mean of the SAME read's samples [0, t_0), before the first kick (the settle read is never a baseline);
#   2. response r(tau), tau = 0 .. span - 1: the mean over kicks of the samples [t_j, t_j + span), minus the baseline
#      (span = w / (n_kicks + 1) is the gap between kicks, and the last kick's span ends at w);
#   3. the recovery-rate fit: the least-squares decay factor phi = sum r(tau+1) r(tau) / sum r(tau)^2 (tau = 0 .. span - 2), and
#      rate = -log(phi). For r = x e^(-rate tau) this is exact. It needs no sign or scale of r (a sensor of negative gain gives
#      the same phi), and a sample at or near zero does not break it as a log of each sample would.
#   4. the reading is -rate. phi <= 0 (no decay to fit) gives a non-finite reading, which the door refuses (a level HOLD does not evaluate it); so does span < 2.
# [M] reduce.response = "negative-recovery-rate", drive = "all-actuators"
#   keeps    : "the log of the least-squares decay factor of the kick-triggered average, baseline removed"
#   discards : "the response amplitude and sign, the baseline level, and the shape beyond one decay factor"
def response(y, n_kicks):
    x = _sensors(y)
    t = kick_times(len(x), n_kicks)
    span = len(x) // (n_kicks + 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        base = x[:span].mean(axis=0)
        r = np.mean([x[tj:tj + span] for tj in t], axis=0) - base
        phi = np.sum(r[1:] * r[:-1], axis=0) / np.sum(r[:-1] ** 2, axis=0)
        rate = -np.log(phi)
    return float(np.mean(-rate))


# kicked_ringdown: the negative of the kicked ring-down damping K (1/s), on rows that are frames of one microphone's raw samples.
#   1. the whole read, in row order, is band-passed (Butterworth, `order`, `band` Hz at `rate` samples/s, forward and back) and its
#      Hilbert envelope power taken; 2. the mean over kicks of the power over [t_j, t_j + span) rows (span = the kick gap, derived);
#   3. floor = the median of that mean's last `floor` s; K = -1/2 the least-squares slope of ln(mean - floor) over `fit` = [s0, s1) s.
#   The reading is -K. An excess <= 0 in the fit span gives a log that is not finite, so a non-finite reading: refused at the door (not evaluated, in a level HOLD).
# [M] reduce.kicked_ringdown = "ringdown-envelope-decay", across_sensors = "one-stream-frames", drive = "all-actuators"
#   keeps    : declared per settings file (keeps.reduce)
#   discards : declared per settings file (discards.reduce)
def ringdown_k(x, kick_rows, span, band, rate, order, floor, fit):
    """-K of frames x (rows of consecutive samples) kicked at `kick_rows`, each kick's segment `span` rows long."""
    n, sos = x.shape[1], signal.butter(order, band, btype="band", fs=rate, output="sos")
    e = np.abs(signal.hilbert(signal.sosfiltfilt(sos, x.ravel()))) ** 2
    m = np.array([e[r * n:(r + span) * n] for r in kick_rows]).mean(0)
    i0, i1 = int(fit[0] * rate), int(fit[1] * rate)
    t = np.arange(i0, i1) / rate - (i0 + i1 - 1) / (2 * rate)
    with np.errstate(divide="ignore", invalid="ignore"):
        return float(0.5 * np.sum(t * np.log(m[i0:i1] - np.median(m[-int(floor * rate):]))) / np.sum(t * t))


def kicked_ringdown(y, n_kicks, **words):
    return ringdown_k(_sensors(y), kick_times(len(y), n_kicks), len(y) // (n_kicks + 1), **words)


def peak_band(x, search, width, rate):
    """[c - width/2, c + width/2] Hz, c the frequency of the largest Hann-windowed rfft power of the whole read inside `search` (inclusive)."""
    s = np.asarray(x, dtype=float).ravel()
    p, f = np.abs(np.fft.rfft(s * np.hanning(len(s)))) ** 2, np.fft.rfftfreq(len(s), 1 / rate)
    inside = (f >= search[0]) & (f <= search[1])
    c = float(f[inside][np.argmax(p[inside])])
    return [c - width / 2, c + width / 2]


# kicked_peak: kicked_ringdown's -K, with the band measured from each read instead of stored. Rows are frames, as for kicked_ringdown.
#   0. the band is the `width` Hz about the read's own largest spectral peak inside `search` (peak_band: the Hann-windowed rfft power
#      of the whole read, in row order; no state is carried between reads);
#   1. the whole read, in row order, is band-passed (Butterworth, `order`, that band, at `rate` samples/s, forward and back) and its
#      Hilbert envelope power taken; 2. the mean over kicks of the power over [t_j, t_j + span) rows (span = the kick gap, derived);
#   3. floor = the median of that mean's last `floor` s; K = -1/2 the least-squares slope of ln(mean - floor) over `fit` = [s0, s1) s.
#   The reading is -K. An excess <= 0 in the fit span gives a log that is not finite, so a non-finite reading: refused at the door (not evaluated, in a level HOLD).
# [M] reduce.kicked_peak = "ringdown-envelope-decay-at-peak", across_sensors = "one-stream-frames", drive = "all-actuators"
#   keeps    : declared per settings file (keeps.reduce)
#   discards : declared per settings file (discards.reduce)
def kicked_peak(y, n_kicks, search, width, rate, order, floor, fit):
    x = _sensors(y)
    return ringdown_k(x, kick_times(len(y), n_kicks), len(y) // (n_kicks + 1), peak_band(x, search, width, rate), rate, order, floor, fit)


def band_rows(x, band, rate):
    """The rms of each row of frames x after the whole read, in row order, is band-limited to `band` Hz (inclusive): every rfft bin
    of the read's own rfftfreq grid outside the band set to zero, and the irfft back to the read's length."""
    s = np.asarray(x, dtype=float).ravel()
    f = np.fft.rfftfreq(len(s), 1 / rate)
    keep = (f >= band[0]) & (f <= band[1])
    return np.sqrt(np.mean(np.fft.irfft(np.fft.rfft(s) * keep, len(s)).reshape(np.shape(x)) ** 2, axis=1))


# tipped: the escalation reading. The plant has tipped (gone critical: a sustained run, not a slowing) when the window holds `rows`
# consecutive rows whose row reading is above `level`. Undeclared, level is +inf and no window tips. The row reading is a declared
# word, escalate.row: "mean" (the mean across sensors, the default), "rms" (the root mean square of the row: for frame rows, whose
# mean is near zero, the loudness of that frame), or "peak-band-rms": the rms of each row of the read band-limited to the reader's
# own band (the `width` Hz about the read's largest peak inside `search`), so a broadband event outside that band does not count.
# Each row reading is (function(x, words), needs): needs are the reader word short names it reads; the settings refuse a row
# reading whose needs the reader's words do not meet.
# [M] escalate = { level, rows, row }
#   keeps    : declared per settings file (keeps.escalate)
#   discards : declared per settings file (discards.escalate)
class Row(NamedTuple):
    function: Callable      # (x, words) -> one reading per row
    needs: frozenset        # the reader word short names the function reads


# "mean" and "rms" read the row alone (they need no word and ignore words).
ROWS = {**{name: Row(lambda x, w, f=f: f(x), frozenset())
           for name, f in {"mean": lambda x: x.mean(axis=1), "rms": lambda x: np.sqrt(np.mean(x * x, axis=1))}.items()},
        "peak-band-rms": Row(lambda x, w: band_rows(x, peak_band(x, w["search"], w["width"], w["rate"]), w["rate"]),
                             frozenset({"search", "width", "rate"}))}


def tipped(y, tip, row="mean", words=()):
    level, rows = tip
    above = np.concatenate([[0], (ROWS[row].function(_sensors(y), dict(words)) > level).astype(int), [0]])
    edges = np.flatnonzero(np.diff(above))
    return bool(np.max(edges[1::2] - edges[::2], initial=0) >= rows)


def _undriven(w, n_kicks, amp, k):
    return []


def _kick_train(w, n_kicks, amp, k):
    """Every kick drives all k actuators at once, at the same amplitude: [actuator, sample, amplitude] per actuator per kick."""
    return [[a, tj, amp] for tj in kick_times(w, n_kicks) for a in range(k)]


def _num(v):
    return type(v) in (int, float) and math.isfinite(v)


def _span(v):
    return type(v) is list and len(v) == 2 and all(map(_num, v)) and 0 <= v[0] < v[1]


def _always(words, samples):
    return True


def _k_fits(w, samples):
    """The band lies below the Nyquist frequency, and the fit window and the floor span lie inside one kick segment of `samples`."""
    return 0 < w["band"][0] and w["band"][1] < w["rate"] / 2 and max(w["fit"][1], w["floor"]) * w["rate"] <= samples


# kicked_ringdown's numeric words, [M] kicked = { band, rate, order, floor, fit }: each a settings word, none with a default.
K_WORDS = {"kicked.band": _span, "kicked.rate": lambda v: _num(v) and v > 0, "kicked.order": lambda v: type(v) is int and v >= 1,
           "kicked.floor": lambda v: _num(v) and v > 0, "kicked.fit": _span}


def _kp_fits(w, samples):
    """The search range and the band about any peak in it lie inside (0, Nyquist), the width is less than the search span, and the
    fit window and the floor span lie inside one kick segment of `samples`."""
    lo, hi, half, nyq = w["search"][0], w["search"][1], w["width"] / 2, w["rate"] / 2
    return 0 < lo - half and lo < hi < nyq and 0 < w["width"] < hi - lo and hi + half < nyq and max(w["fit"][1], w["floor"]) * w["rate"] <= samples


# kicked_peak's numeric words, [M] kicked = { search, width, rate, order, floor, fit }: each a settings word, none with a default.
KP_WORDS = {"kicked.search": _span, "kicked.width": lambda v: _num(v) and v > 0,
            **{k: K_WORDS[k] for k in ("kicked.rate", "kicked.order", "kicked.floor", "kicked.fit")}}


@dataclass(frozen=True)
class Reader:
    reduce: Callable     # (y, n_kicks, **words) -> the slowing reading
    drive: Callable      # (w, n_kicks, amp, k) -> the measure read's kick list
    needs: int           # the actuators the hello must offer
    m: dict              # the [M] words this reader requires, exactly
    words: dict = field(default_factory=dict)      # the reader's numeric [M] words and their tests; passed to reduce by short name
    fits: Callable = _always                        # (words, samples per kick segment) -> whether the words fit the read
    choose: dict = field(default_factory=dict)      # [M] words the settings file chooses among, with their tests; never passed to reduce


# The other across-probe items' keeps/discards text (each carries its own, of at most 120 characters):
#   across_sensors "mean-after-reduce": keeps "the mean over sensors of each sensor's reduced reading"; discards "which sensor gave which"
#   across_sensors "min-after-reduce":  keeps "the smallest of the sensors' reduced readings"; discards "which sensor gave it, and the others"
#   across_reps "mean":                 keeps "the mean of the n_rep measure-read readings"; discards "their order"
#   class "interval-vs-zero":           keeps "whether [a - z s, a + z s] lies above, below or across zero"; discards "the size of a"
READERS = {
    "fluct": Reader(fluct, _undriven, 0, {"reduce.fluct": "variance"}),
    "memory": Reader(memory, _undriven, 0, {"reduce.memory": "lag1-autocorrelation"}),
    "steadiness": Reader(steadiness, _undriven, 0, {"reduce.steadiness": "squared-mean-over-mean-square", "across_sensors": "min-after-reduce"}),
    "response": Reader(response, _kick_train, 1, {"reduce.response": "negative-recovery-rate", "drive": "all-actuators"}),
    "kicked_ringdown": Reader(kicked_ringdown, _kick_train, 1, {"reduce.kicked_ringdown": "ringdown-envelope-decay", "drive": "all-actuators",
                              "across_sensors": "one-stream-frames", "escalate.row": "rms"}, K_WORDS, _k_fits),
    "kicked_peak": Reader(kicked_peak, _kick_train, 1, {"reduce.kicked_peak": "ringdown-envelope-decay-at-peak", "drive": "all-actuators",
                          "across_sensors": "one-stream-frames"}, KP_WORDS, _kp_fits),
}
# kicked_peak's escalation row reading is chosen by the settings file: "rms" (the frame's loudness) or "peak-band-rms" (its band's).
READERS["kicked_peak"] = replace(READERS["kicked_peak"], choose={"escalate.row": lambda v: v in {"rms", "peak-band-rms"}})


def reading(name, y, n_kicks, words=()):
    """The slowing reading of one measure read by the reader `name`, with its declared numeric words ((short name, value) pairs)."""
    return READERS[name].reduce(y, n_kicks, **dict(words))


def admit(name, hello):
    """The reader, or REFUSED_SETTINGS when the hello offers fewer actuators than it needs (response on k = 0)."""
    r = READERS[name]
    return r if hello.actuators >= r.needs else Refused("REFUSED_SETTINGS", f"the {name} reader needs {r.needs} actuator(s); the plant offers {hello.actuators}")
