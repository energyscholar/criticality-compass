"""steering.py - the ONE door to the kernel: the typed M, the STEERING path relation over probe readings, and the cells.

Reads  : the [M] table of the settings (a dict, as parsed from TOML) and the probes of one decision. Writes: nothing.
Returns: `parse_m` gives an `M` or a Refused value (terminal REFUSED_SETTINGS). `triple` and `path` give `Cells`: the class code,
         the raw kernel A and B values (for the trace log's K record) and R, which is the value NOT_EVALUATED in this build.
The declaration (README, "Origin declaration and M"; declared under the Origin's ruling, pending kernel revision):
  D  the instrument's own probe readings, finite reals, one per probe;
  T  a directed path over the probes of one decision, each edge from the larger commanded dial coordinate to the smaller.
     The settings refuse a line whose primary coordinate does not strictly increase with tick, so dial order is tick order here:
     probes arrive in tick order and edge i runs from node i + 1 to node i;
  P  Steering;  A  only the declared reductions and a uniform shift before A; a non-finite reading is refused at the door, as a
     value; rho_base and chi_0 are not declared, so R is NOT_EVALUATED.
Kernel: A[e] = x[src] - x[tgt]; B[e] = A[e] + the sum of A over the edges leaving tgt(e) (one hop). On a triple, A_lo = r1 - r0,
A_hi = r2 - r1, and B at the edge whose target is the centre is B[e1] = r2 - r0.
Classes: the class projection C ([M] class = "interval-vs-zero"): the interval [a - z s, a + z s] lies above zero (SIG+), below it
(SIG-) or across it (UNRES). s for A on edge i (nodes i, i + 1) is sqrt(e_i^2 + e_{i+1}^2); for B on edge i >= 1 (r_{i+1} - r_{i-1})
it is sqrt(e_{i-1}^2 + e_{i+1}^2), and on the terminal edge, where B = A, it is A's.
Mining source: legacy cc/hold.py and cc/holdtab.py (tag legacy-5c719ce), whose hand-rolled reading difference this replaces.
"""
import math
from dataclasses import dataclass

import numpy as np

from compass import kernel, readers
from compass.tables import CLASS_OF, NOT_EVALUATED, Refused

R = NOT_EVALUATED       # rho_base and chi_0 are undeclared: R is never evaluated and never a number


@dataclass(frozen=True)
class M:
    """The parsed declaration: the reader in use, z, n_rep, and the keeps/discards texts as ((path, text), ...)."""
    reader: str
    z: float
    n_rep: int
    texts: tuple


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


def _rules(reader):
    """The exact key set of [M] for this reader, each key with its test."""
    rules = {k: _is(v) for k, v in WORDS.items()}
    rules.update({k: _is(v) for k, v in reader.m.items()})
    rules.update({"resolution.z": _positive, "n_rep": _count})
    rules.update({f"{side}.{item}": _text for side in ("keeps", "discards") for item in TEXTED})
    return rules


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
    rules = _rules(readers.READERS[names[0]])
    extra, missing = sorted(set(flat) - set(rules)), sorted(set(rules) - set(flat))
    wrong = sorted(p for p in set(rules) & set(flat) if not rules[p](flat[p]))
    if extra or missing or wrong:
        return Refused("REFUSED_SETTINGS", f"[M] is not as declared: undeclared {extra}, missing {missing}, wrong {wrong}")
    texts = tuple(sorted((p, flat[p]) for p in flat if p.split(".")[0] in ("keeps", "discards")))
    return M(names[0], float(flat["resolution.z"]), flat["n_rep"], texts)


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


def triple(m, probes):
    """A HOLD triple at ticks (c - g, c, c + g): code (A_lo, A_hi, B at the edge whose target is the centre)."""
    return _cells(m, probes, lambda ac, bc: (ac[0], ac[1], bc[1]))


def path(m, probes):
    """A scan of probes in tick order: code is one class per edge (A only; a scan uses no B)."""
    return _cells(m, probes, lambda ac, bc: ac)
