"""kernel.py - a subset of the ABR kernel (Kernel V8): the door types and the operators A and B, in Python.

Copyright 2026 Bruce Stephenson
Upstream (abr-kernel, metatron_kernel_v8, rev 5c7941e0ce644dba844d3732fc25f9063db40f33), Apache-2.0:
Copyright 2026 Metatron Dynamics, Inc.
Change note (Apache-2.0 section 4(b)): a subset (types, A, B) translated to Python, and one provenance, Steering, that upstream V8 does not define.
Mined from the legacy Python reference at tag legacy-5c719ce: cc/kernel.py (blob a5cc7c4a0c19e7ec19fa35b4c65ca5a905430ff4) and
cc/admit.py (blob e27031a31c30e6b1cd73ec2ae91c1885192974b5). tests/test_kernel.py (K-id) pins A and B to values recorded from those two files.

What it reads and writes: a declared relation (a directed acyclic graph over n nodes, one provenance per edge) and a field of finite node values;
it returns edge fields. Nothing is read from disk and nothing is written.

The door is the constructor. A Relations, NodeField or EdgeField exists only if it was admitted, so the operators below hold no branch:
  A(x)[e] = x[src(e)] - x[tgt(e)]
  B(g)[e] = g[e] + the sum of g over the edges leaving tgt(e)      (immediate successors only; a terminal edge adds nothing)
R is not here: nothing in this build declares rho_base or chi_0, so R is the value NOT_EVALUATED (kept in steering.py).
Only compass/steering.py imports this module. Do not add smoothing, clamps or guards here; extend the door's refusal instead.
"""
from dataclasses import dataclass
from enum import Enum

import numpy as np


class Provenance(Enum):
    CONTINUATION = "Continuation"   # within-family continuation
    COUPLING = "Coupling"           # cross-family coupling
    STEERING = "Steering"           # declared under the Origin's ruling, pending kernel revision; upstream V8 has no such provenance


def _owned(a):
    """A copy that owns its memory and is read-only, so a later write to the caller's array never reaches it."""
    o = np.array(a)
    o.setflags(write=False)
    return o


def acyclic(n, src, tgt):
    """Kahn's algorithm: True iff the directed graph has no cycle."""
    indeg = np.bincount(tgt, minlength=n)
    out = [[] for _ in range(n)]
    for s, t in zip(src, tgt):
        out[s].append(t)
    frontier, seen = [i for i in range(n) if indeg[i] == 0], 0
    while frontier:
        i = frontier.pop()
        seen += 1
        for t in out[i]:
            indeg[t] -= 1
            if indeg[t] == 0:
                frontier.append(t)
    return seen == n


@dataclass(frozen=True)
class Relations:
    """Directed, acyclic, every edge with a provenance; src and tgt are owned read-only int arrays. Refuses at construction."""
    n: int
    src: np.ndarray
    tgt: np.ndarray
    provenance: tuple

    def __post_init__(self):
        src = np.asarray(self.src, dtype=int).reshape(-1)
        tgt = np.asarray(self.tgt, dtype=int).reshape(-1)
        prov = tuple(self.provenance)
        if len(src) != len(tgt) or len(prov) != len(src):
            raise ValueError("REFUSED: every edge needs a source, a target and one provenance")
        if not all(isinstance(p, Provenance) for p in prov):
            raise ValueError("REFUSED: every edge needs a declared provenance")
        if not ((src >= 0) & (src < self.n) & (tgt >= 0) & (tgt < self.n)).all():
            raise ValueError("REFUSED: an edge endpoint lies outside the declared nodes")
        if not acyclic(self.n, src, tgt):
            raise ValueError("REFUSED: a cycle is inadmissible: a node would be its own predecessor")
        object.__setattr__(self, "src", _owned(src))
        object.__setattr__(self, "tgt", _owned(tgt))
        object.__setattr__(self, "provenance", prov)


@dataclass(frozen=True)
class Refused:
    """A value refusal: what the door says about data it will not admit (data refuses by returning this; a declaration raises)."""
    sentence: str


def _shaped(data):
    x = np.asarray(data, dtype=float)
    return x.reshape(1, -1) if x.ndim == 1 else x


def _refusal(x):
    """The one place a NodeField's refusal is written: None when `x` is admissible, else the Refused."""
    if x.ndim != 2:
        return Refused("REFUSED: a NodeField is k components x n nodes")
    if not np.isfinite(x).all():
        return Refused("REFUSED: every value must be finite")
    return None


@dataclass(frozen=True)
class NodeField:
    """k components x n nodes, every value finite; data is an owned read-only float array. Refuses at construction."""
    data: np.ndarray

    def __post_init__(self):
        x = _shaped(self.data)
        r = _refusal(x)
        if r is not None:
            raise ValueError(r.sentence)
        object.__setattr__(self, "data", _owned(x))


@dataclass(frozen=True)
class EdgeField:
    """What A and B make: k components x E edges, an owned read-only array."""
    spatial: np.ndarray

    def __post_init__(self):
        object.__setattr__(self, "spatial", _owned(self.spatial))


def declare(n, edges, provenance):
    """A Relations from (src, tgt) pairs and one provenance per edge, or a raise (a declaration: the run must not start)."""
    src = np.array([s for s, _ in edges], dtype=int).reshape(-1)
    tgt = np.array([t for _, t in edges], dtype=int).reshape(-1)
    return Relations(n, src, tgt, tuple(provenance))


def nodefield(data):
    """A NodeField, or a raise. Data that may be non-finite goes through `admitted`."""
    return NodeField(data)


def admitted(data):
    """The value door for DATA: a NodeField, or a Refused value (the run continues and the reason travels)."""
    x = _shaped(data)
    r = _refusal(x)
    return r if r is not None else NodeField(x)


def _out_sum(rel, v):
    """Per node i: the sum of v[e] over the edges e leaving i."""
    return np.bincount(rel.src, weights=v, minlength=rel.n)


def A(x: NodeField, rel: Relations) -> EdgeField:
    """Edge differences: source value minus target value, per component."""
    return EdgeField(x.data[:, rel.src] - x.data[:, rel.tgt])


def B(g: EdgeField, rel: Relations) -> EdgeField:
    """Each edge plus the sum over the edges leaving its target (immediate successors only)."""
    return EdgeField(np.array([s + _out_sum(rel, s)[rel.tgt] for s in g.spatial]).reshape(g.spatial.shape))
