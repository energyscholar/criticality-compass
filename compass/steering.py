"""steering.py - the ONE door to the kernel: the typed M, the STEERING path relation over probe readings, and the cells; and the level class,
which is not a kernel call.

Reads  : the [M] table of the settings (a dict, as parsed from TOML) and the probes of one decision. Writes: nothing.
Returns: `parse_m` gives an `M` or a Refused value (terminal REFUSED_SETTINGS). `triple` and `path` give `Cells`: the class code,
         the raw kernel A and B values (for the trace log's K record) and R, which is the value NOT_EVALUATED in this build.
         `level` gives `Cells` too, with no kernel call: a level HOLD compares one reading with a declared reference, and its K record
         holds that reading minus the target.
The declaration (README, "Origin declaration and M"; declared under the Origin's ruling, pending kernel revision):
  D  the instrument's own probe readings, finite reals, one per probe;
  T  a directed path over the probes of one decision, each edge from the larger commanded dial coordinate to the smaller.
     The settings refuse a line whose primary coordinate does not strictly increase with tick, so dial order is tick order here:
     probes arrive in tick order and edge i runs from node i + 1 to node i;
  P  Steering;  A  only the declared reductions and a uniform shift before A; a non-finite reading is refused at the door, as a
     value; rho_base and chi_0 are not declared, so R is NOT_EVALUATED.
Kernel: A[e] = x[src] - x[tgt]; B[e] = A[e] + the sum of A over the edges leaving tgt(e) (one hop). On a triple, A_lo = r1 - r0,
A_hi = r2 - r1, and B at the edge whose target is the centre is B[e1] = r2 - r0.
Classes: the class projection C ([M] class = "interval-vs-zero"): z is declared (resolution.z) or resolved once from a declared
confidence 0.95 to the Student t quantile T95[n_rep - 1]; the interval [a - z s, a + z s] lies above zero (SIG+), below it
(SIG-) or across it (UNRES). s for A on edge i (nodes i, i + 1) is sqrt(e_i^2 + e_{i+1}^2); for B on edge i >= 1 (r_{i+1} - r_{i-1})
it is sqrt(e_{i-1}^2 + e_{i+1}^2), and on the terminal edge, where B = A, it is A's.
Mining source: legacy cc/hold.py and cc/holdtab.py (tag legacy-5c719ce), whose hand-rolled reading difference this replaces.
"""
import math
from dataclasses import dataclass

import numpy as np

from compass import kernel, readers
from compass.tables import CLASS_OF, NOT_EVALUATED, Refused

# Student t, two-sided 0.95, keyed by degrees of freedom nu = n_rep - 1. Edge s uses nu = n_rep - 1, which is conservative.
T95 = dict(enumerate((12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
                      2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042), 1))

R = NOT_EVALUATED       # rho_base and chi_0 are undeclared: R is never evaluated and never a number


@dataclass(frozen=True)
class M:
    """The parsed declaration: the reader in use, z, n_rep, and the keeps/discards texts as ((path, text), ...)."""
    reader: str
    z: float
    n_rep: int
    texts: tuple
    tip: tuple = (math.inf, 1)      # (level, rows) of the escalation reading; an undeclared level is +inf, so no window ever tips
    row: str = "mean"               # the escalation's row reading, escalate.row (readers.ROWS)
    words: tuple = ()               # the reader's numeric words, ((short name, value), ...)


@dataclass(frozen=True)
class Cells:
    """code: the classes (a triple's (A_lo, A_hi, B), or a path's one class per edge), or NOT_EVALUATED; a, b: kernel values; r: R."""
    code: object
    a: tuple
    b: tuple
    r: object


def _is(word):
    return lambda v: v == word


def _positive(v):
    return type(v) in (int, float) and math.isfinite(v) and v > 0


def _count(v):
    return type(v) is int and v >= 2      # n_rep >= 2, so the replicate SE is defined


def _text(v):
    return type(v) is str and 0 < len(v) <= 120


WORDS = {"relation": "steering-path", "direction": "dial-coordinate", "provenance": "Steering", "origin_ruling": "2026-11-15",
         "across_sensors": "mean-after-reduce", "across_reps": "mean", "class": "interval-vs-zero", "error": "replicate-se",
         "selection.find": "largest-min-abs-A"}
TEXTED = ("reduce", "across_sensors", "across_reps", "class")      # the items that carry keeps and discards text


def _conf(v):
    return type(v) is float and v == 0.95      # the one declared confidence, whose table is T95


# The escalation reading, optional as a group: escalate.level (finite > 0) and escalate.rows (int >= 1) with keeps.escalate and
# discards.escalate. Declared, a measure read whose rows (mean across sensors) stay above level for `rows` consecutive rows has tipped.
ESCALATE = {"escalate.level": _positive, "escalate.rows": lambda v: type(v) is int and v >= 1, "keeps.escalate": _text, "discards.escalate": _text}
RESOLUTION = {"resolution.z": _positive, "resolution.confidence": _conf}     # [M] declares exactly one of these


def _rules(reader, res):
    """The exact key set of [M] for this reader and its one resolution key, each key with its test."""
    rules = {k: _is(v) for k, v in WORDS.items()}
    rules.update({k: _is(v) for k, v in reader.m.items()})
    rules.update(reader.choose)
    rules.update(reader.words)
    rules.update({res: RESOLUTION.get(res, _positive), "n_rep": _count})
    rules.update({f"{side}.{item}": _text for side in ("keeps", "discards") for item in TEXTED})
    return rules


def _escalate(flat, reader):
    """The escalation group's rules when any of its keys is declared (then all four are required, and escalate.row may be), else none.
    escalate.row must name a row reading whose needs are among the reader's word short names."""
    short = {k.split(".", 1)[1] for k in reader.words}
    row = {k: lambda v: v in readers.ROWS and readers.ROWS[v].needs <= short for k in {"escalate.row"} & flat.keys()}
    return {True: {**ESCALATE, **row}, False: {}}[bool(ESCALATE.keys() & flat.keys())]


def _flat(d, pre=""):
    """A nested table as {dotted.path: leaf}."""
    out = {}
    for k, v in d.items():
        out.update(_flat(v, f"{pre}{k}.") if type(v) is dict else {pre + k: v})
    return out


def parse_m(table):
    """The typed M, or a Refused: the keys must be exactly the declared ones (rho_base and chi_0 are not), each as declared."""
    flat = _flat(table) if type(table) is dict else {}
    names = [p.split(".", 1)[1] for p in flat if p.startswith("reduce.")]
    if len(names) != 1 or names[0] not in readers.READERS:
        return Refused("REFUSED_SETTINGS", "[M] must declare exactly one reduce.<reader>, one of " + ", ".join(readers.READERS))
    res = [p for p in flat if p.startswith("resolution.")]
    if len(res) != 1:
        return Refused("REFUSED_SETTINGS", "[M] must declare exactly one of resolution.z, resolution.confidence")
    reader = readers.READERS[names[0]]
    rules = {**_escalate(flat, reader), **_rules(reader, res[0])}      # a reader's own escalate.row word, when it has one, wins
    extra, missing = sorted(set(flat) - set(rules)), sorted(set(rules) - set(flat))
    wrong = sorted(p for p in set(rules) & set(flat) if not rules[p](flat[p]))
    if extra or missing or wrong:
        return Refused("REFUSED_SETTINGS", f"[M] is not as declared: undeclared {extra}, missing {missing}, wrong {wrong}")
    if res[0] == "resolution.confidence" and flat["n_rep"] - 1 not in T95:
        return Refused("REFUSED_SETTINGS", f"[M] resolution.confidence needs n_rep - 1 in 1..{len(T95)}")
    z = T95.get(flat["n_rep"] - 1) if res[0] == "resolution.confidence" else float(flat[res[0]])
    texts = tuple(sorted((p, flat[p]) for p in flat if p.split(".")[0] in ("keeps", "discards")))
    words = tuple((k.split(".", 1)[1], flat[k]) for k in sorted(reader.words))
    return M(names[0], z, flat["n_rep"], texts, (float(flat.get("escalate.level", math.inf)), flat.get("escalate.rows", 1)),
             flat.get("escalate.row", "mean"), words)


def _class(a, s, z):
    """The interval [a - z s, a + z s] against zero; s >= 0, so at most one comparison holds."""
    return CLASS_OF[int(a - z * s > 0) - int(a + z * s < 0)]


def _evaluate(m, v, e, code):
    n = len(v)
    rel = kernel.declare(n, [(i + 1, i) for i in range(n - 1)], [kernel.Provenance.STEERING] * (n - 1))
    edges = kernel.A(kernel.nodefield(v), rel)
    a, b = edges.spatial[0], kernel.B(edges, rel).spatial[0]
    s_a = np.hypot(e[:-1], e[1:])
    s_b = np.concatenate([s_a[:1], np.hypot(e[:-2], e[2:])])
    ac = tuple(_class(x, s, m.z) for x, s in zip(a, s_a))
    bc = tuple(_class(x, s, m.z) for x, s in zip(b, s_b))
    return Cells(code(ac, bc), tuple(a.tolist()), tuple(b.tolist()), R)


def _refused(m, v, e, code):
    return Cells(NOT_EVALUATED, (), (), R)


DOOR = {kernel.NodeField: _evaluate, kernel.Refused: _refused}     # the door's two values, each with its own continuation


def _cells(m, probes, code):
    """Every reading and error goes through the kernel door together: one non-finite value refuses the whole decision."""
    v = np.array([p.v for p in probes], dtype=float)
    e = np.array([p.e for p in probes], dtype=float)
    return DOOR[type(kernel.admitted(np.concatenate([v, e])))](m, v, e, code)


# A level HOLD compares one reading with a declared reference: it declares no relation and evaluates no kernel operator. The gap is the
# reading minus the target (the K record then holds that one number); the interval [gap - z e, gap + z e] is classed against
# [-tolerance, tolerance]: above, below, inside, or overlap (it crosses a band edge). e >= 0, so no other combination is reachable.
LEVEL_CLASS = {(True, False, False): "above", (False, True, False): "below", (False, False, True): "inside", (False, False, False): "overlap"}


def level(m, probe, target, tolerance):
    """The level class of one probe against the declared target and tolerance: a plain projection of the reading, no kernel call. A
    non-finite reading or error is not evaluated (this finite test is the function's one declared guard)."""
    if not (math.isfinite(probe.v) and math.isfinite(probe.e)):
        return Cells(NOT_EVALUATED, (), (), R)
    gap = float(probe.v) - target
    lo, hi = gap - m.z * probe.e, gap + m.z * probe.e
    return Cells(LEVEL_CLASS[(bool(lo > tolerance), bool(hi < -tolerance), bool(-tolerance <= lo and hi <= tolerance))], (gap,), (), R)


def triple(m, probes):
    """A HOLD triple at ticks (c - g, c, c + g): code (A_lo, A_hi, B at the edge whose target is the centre)."""
    return _cells(m, probes, lambda ac, bc: (ac[0], ac[1], bc[1]))


def path(m, probes):
    """A scan of probes in tick order: code is one class per edge (A only; a scan uses no B)."""
    return _cells(m, probes, lambda ac, bc: ac)
