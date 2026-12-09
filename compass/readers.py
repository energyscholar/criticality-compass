"""readers.py - the three readers, the probe and the reply hash.

Reads  : one measure read's window y, as the wire returns it: w rows (samples) of m floats (sensors). Writes: nothing.
Returns: a SLOWING reading, larger = slower, as one float. A window the reduction cannot fit gives a non-finite float; that is a
         value, and the kernel door in steering.py refuses it (it is never raised, guarded or replaced here).
Each reader reduces every sensor's window first, then takes the mean across the m sensors ([M] across_sensors = "mean-after-reduce").
Drive  : each reader's measure read carries its own drive (`Reader.drive`): empty for fluct and memory; for response, a kick train
         in which every kick drives all k actuators at once at one declared amplitude (wire contract J12). Settle reads carry an
         empty drive for every reader: they only let the set settle and never steer.
`probe(vs)` is the ONE place the n_rep readings of a probe become (v, e): v their mean ([M] across_reps = "mean") and e their
standard error ([M] error = "replicate-se"). Blocks within one window are not used: near onset they are not independent.
`admit(name, hello)` is the typing check of a reader against the hello: a reader whose needs the hello cannot meet is a Refused.
Implements the README sections "Readers" and "The probe". Mining source: the legacy readers (tag legacy-5c719ce), rewritten.
"""
import hashlib, math
from dataclasses import dataclass
from typing import Callable

import numpy as np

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
# A constant window is 0/0: a non-finite reading, refused at the door.
# [M] reduce.memory = "lag1-autocorrelation"
#   keeps    : "the lag-one product sum of each sensor's deviations over its sum of squares"
#   discards : "the window mean and variance, and every lag beyond one sample"
def memory(y, n_kicks):
    d = _sensors(y)
    d = d - d.mean(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return float(np.mean(np.sum(d[:-1] * d[1:], axis=0) / np.sum(d * d, axis=0)))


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
#   4. the reading is -rate. phi <= 0 (no decay to fit) gives a non-finite reading, which the door refuses; so does span < 2.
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


# tipped: the escalation reading. The plant has tipped (gone critical: a sustained run, not a slowing) when the window holds `rows`
# consecutive rows whose mean across sensors is above `level`. Undeclared, level is +inf and no window tips.
# [M] escalate = { level, rows }
#   keeps    : declared per settings file (keeps.escalate)
#   discards : declared per settings file (discards.escalate)
def tipped(y, tip):
    level, rows = tip
    above = np.concatenate([[0], (_sensors(y).mean(axis=1) > level).astype(int), [0]])
    edges = np.flatnonzero(np.diff(above))
    return bool(np.max(edges[1::2] - edges[::2], initial=0) >= rows)


def _undriven(w, n_kicks, amp, k):
    return []


def _kick_train(w, n_kicks, amp, k):
    """Every kick drives all k actuators at once, at the same amplitude: [actuator, sample, amplitude] per actuator per kick."""
    return [[a, tj, amp] for tj in kick_times(w, n_kicks) for a in range(k)]


@dataclass(frozen=True)
class Reader:
    reduce: Callable     # (y, n_kicks) -> the slowing reading
    drive: Callable      # (w, n_kicks, amp, k) -> the measure read's kick list
    needs: int           # the actuators the hello must offer
    m: dict              # the [M] words this reader requires, exactly


# The other across-probe items' keeps/discards text (each carries its own, of at most 120 characters):
#   across_sensors "mean-after-reduce": keeps "the mean over sensors of each sensor's reduced reading"; discards "which sensor gave which"
#   across_reps "mean":                 keeps "the mean of the n_rep measure-read readings"; discards "their order"
#   class "interval-vs-zero":           keeps "whether [a - z s, a + z s] lies above, below or across zero"; discards "the size of a"
READERS = {
    "fluct": Reader(fluct, _undriven, 0, {"reduce.fluct": "variance"}),
    "memory": Reader(memory, _undriven, 0, {"reduce.memory": "lag1-autocorrelation"}),
    "response": Reader(response, _kick_train, 1, {"reduce.response": "negative-recovery-rate", "drive": "all-actuators"}),
}


def reading(name, y, n_kicks):
    """The slowing reading of one measure read by the reader `name`."""
    return READERS[name].reduce(y, n_kicks)


def admit(name, hello):
    """The reader, or REFUSED_SETTINGS when the hello offers fewer actuators than it needs (response on k = 0)."""
    r = READERS[name]
    return r if hello.actuators >= r.needs else Refused("REFUSED_SETTINGS", f"the {name} reader needs {r.needs} actuator(s); the plant offers {hello.actuators}")
