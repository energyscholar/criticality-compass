"""nullshare.py - the null check on a degenerate line (README "Null check"): `python3 tools/nullshare.py LOG...`.

share : the UNRES edges over all edges of the FIRST scan of each null-check log, its classes recomputed from the R records through
        `readers.probe` and `steering.path` (K holds A values, not classes). The first scan is the measure reads after the log's first P
        record, when that is FIND, and before the next S or P record (the cut `tools/nearness.py` makes for a step). A log whose first P
        record is not FIND has no first scan and counts (0, 0). A refused first scan has no edges and adds none.
p0    : the pure-noise UNRES share for (n_rep, z): a seeded Monte Carlo of `draws` edges, each between two probes of n_rep standard
        normal readings, through the same probe and steering forms. One path carries every draw, so adjacent edges share a node:
        the share's expectation is the one-edge p0, and only its spread is touched.
Rule  : reject the settings version when share < p0 - 2 sqrt(p0 (1 - p0) / edges). Adjacent edges share a node, so the bound is approximate.
Header : a log with no H record (or that is not a log, by the replay door) has no first scan: it counts zero edges, and the script prints
         `<file>: no header, not counted` for it. With no edges at all it prints `no edges: no verdict` and exits 0; m comes from the first log with a header.
Prints: one line, the counts, p0, the threshold and the verdict. Reads only the logs named; writes nothing else.
"""
import math, pathlib, sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from compass import readers, replay, settings, steering

EDGES = {tuple: lambda code: (code.count("UNRES"), len(code)), str: lambda code: (0, 0)}      # a str code is NOT_EVALUATED


def first_scan(text):
    """(settings, the first scan's code) of one log: the log's own H record is read through the replay door, and a log with no header, or
    that is not a log, is (None, "NO_HEADER")."""
    recs = replay.records(text) or ()
    head = next((r[1] for r in recs if r[0] == "H"), None)
    if head is None:
        return None, "NO_HEADER"
    return scan(recs, settings.build(head["settings"]))


def scan(recs, s):
    """(s, the code) of the first scan: the measure reads after the log's first P record, when that is FIND, and before the next S or P
    record. A log whose first P record is not FIND (or that has none) has no first scan: its code is a str and counts (0, 0)."""
    first = next((i for i, r in enumerate(recs) if r[0] == "P"), None)
    if first is None or recs[first][1] != "FIND":
        return s, "NO_FIRST_SCAN"
    end = next((i for i, r in enumerate(recs) if i > first and r[0] in ("S", "P")), len(recs))
    vs = [{"x": math.nan}.get(r[4], r[4]) for r in recs[first + 1:end] if r[0] == "R" and r[4] != "z"][: 17 * s.m.n_rep]      # FIND reads 17 probes
    return s, steering.path(s.m, [readers.probe(vs[i:i + s.m.n_rep]) for i in range(0, len(vs), s.m.n_rep)]).code


def share(texts):
    """(UNRES edges, edges) over the first scans of the logs."""
    codes = [first_scan(t)[1] for t in texts]
    counts = [EDGES[type(c)](c) for c in codes]
    return sum(c[0] for c in counts), sum(c[1] for c in counts)


def p0(n_rep, z, draws=10 ** 5, seed=0):
    probes = [readers.probe(x) for x in np.random.default_rng(seed).standard_normal((draws + 1, n_rep))]
    return steering.path(steering.M("fluct", z, n_rep, ()), probes).code.count("UNRES") / draws


def threshold(p, edges):
    return p - 2 * math.sqrt(p * (1 - p) / edges)


def verdict(unres, edges, m):
    """The result line; no edges, no verdict (and then there may be no m to take n_rep and z from)."""
    return "no edges: no verdict" if edges == 0 else line(unres, edges, m)


def line(unres, edges, m):
    p = p0(m.n_rep, m.z)
    return (f"share {unres}/{edges} = {unres / edges:.4f}; p0 {p:.4f} (n_rep {m.n_rep}, z {m.z}); threshold {threshold(p, edges):.4f};"
            f" {'reject' if unres / edges < threshold(p, edges) else 'pass'}")


if __name__ == "__main__":
    names, texts = sys.argv[1:], [pathlib.Path(a).read_text() for a in sys.argv[1:]]
    scans = [first_scan(t) for t in texts]
    print(*(f"{n}: no header, not counted" for n, (s, _) in zip(names, scans) if s is None), sep="\n", end="\n" * (None in [s for s, _ in scans]))
    print(verdict(*share(texts), next((s.m for s, _ in scans if s is not None), None)))
