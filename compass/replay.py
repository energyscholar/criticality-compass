"""replay.py - provenance: `replay(log_text) -> Same | Mismatch(step, field) | NotReplayable(mode)`, pure.

Reads  : the text of one log, handed in as a string; it opens nothing. Writes: nothing.
Method : the Settings come from the H record's parsed settings block, M included, so z and n_rep are the logged run's own. The measure
         readings are the R records whose v is not "z" (a settle read), in order; "x" (a non-finite reading) is read back as NaN, which
         the kernel door refuses (a level HOLD does not evaluate it), as it did the original; "t" (a tipped measure read) ends its probe and its decision's probes. Each decision takes n_rep readings per probe for the ticks its state
         reads, forms the probes with `readers.probe` and the cells with the phase's steering form, and folds `navigator.decide`. Every
         produced (step, phase, cellcode, call, centre, follow_index) is checked against the logged S record, field by field, in order.
         Total: each decision counts the readings it needs before taking them; a log that runs short is Mismatch(step, "readings").
Terminal: O.terminal is checked only when `decide` produced it. HORIZON, WIRE_MALFORMED and PLANT_ABSENT come from the wire, and
         REFUSED_SETTINGS from the viability check before the first decision, so after a "go" they are what the log may end in.
         A log without O is a prefix and ends nowhere wrong.
Proves : the decisions are a function of the logged readings and settings, and a change to the code that decides is detected.
Door   : `records(text)` is the one door: complete lines only (a last line without its newline is ignored), each through json.loads (the
         one `try`, ValueError only), each record checked against a shape table (kind in log.KINDS, field count per kind, the header's mode
         and settings, each R reading z, x or a number). A text that fails is None, and replay says NotReplayable("not-a-log"); a text with
         no H is NotReplayable("no-header"). Out of scope: a text that passes the check yet carries other malformed values.
Quiet  : a quiet log has no R or S records, so it is NotReplayable("quiet").
Implements the README section "Replay". Mining source: none (new).
"""
import json, math
from dataclasses import dataclass

from compass import log, navigator, readers, settings

FIELDS = ("step", "phase", "cellcode", "call", "centre", "follow_index")
AFTER_GO = ("HORIZON", "WIRE_MALFORMED", "PLANT_ABSENT", "REFUSED_SETTINGS", None)
READ_BACK = {"x": math.nan}
COUNT = {"H": 1, "P": 2, "R": 5, "S": 6, "K": 4, "O": 7, "Q": 1, "A": 1}      # fields after the kind
EXTRA = {"H": lambda h: isinstance(h, dict) and {"mode", "settings"} <= h.keys() and h["mode"] in tuple(log.MODES)
         and isinstance(h["settings"], dict) and type(settings.build(h["settings"])) is settings.Settings,
         "R": lambda spent, tick, rep, v, yh: v in ("z", "x", "t") or type(v) in (int, float)}


@dataclass(frozen=True)
class Same:
    pass


@dataclass(frozen=True)
class Mismatch:
    step: int
    field: str


@dataclass(frozen=True)
class NotReplayable:
    mode: str


def _probes(vs, at, n_ticks, n):
    """(the probes of one decision, the next index): n readings per probe, a probe ending early at a tipped reading "t", which also
    ends the decision's probes, as in the run; (None, at) when the log runs short."""
    out = []
    while len(out) < n_ticks and navigator.TIPPED not in out:
        got = vs[at:at + n]
        k = ([i + 1 for i, v in enumerate(got) if v == navigator.TIPPED] + [n])[0]
        if len(got) < k:
            return None, at
        at, out = at + k, out + [navigator.TIPPED if got[k - 1] == navigator.TIPPED else readers.probe(got[:k])]
    return out, at


def _fold(recs, head):
    s = settings.build(head["settings"])
    m = s.m
    vs = [READ_BACK.get(r[4], r[4]) for r in recs if r[0] == "R" and r[4] != "z"]
    logged = [r[1:] for r in recs if r[0] == "S"]
    state, action, at = navigator.start(s), "go", 0
    for k, row in enumerate(logged):
        st = state
        probes, at = _probes(vs, at, len(navigator.ticks(st)), m.n_rep)
        if probes is None:
            return Mismatch(k, "readings")
        cells = navigator.cells_of(st.key[0], m, probes, s.reference)
        state, action = navigator.decide(st, cells)
        made = json.loads(json.dumps([k, st.key[0], cells.code, state.said, st.c, st.j]))
        diff = [f for f, a, b in zip(FIELDS, made, row) if a != b]
        if diff:
            return Mismatch(k, diff[0])
    end = next((r[1] for r in recs if r[0] == "O"), None)
    return Same() if end in {"go": AFTER_GO}.get(action, (action, None)) else Mismatch(len(logged), "terminal")


def _good(r):
    """One record passes the shape table: a list, a known kind, that kind's field count, and the header's and readings' own rules."""
    return (isinstance(r, list) and bool(r) and isinstance(r[0], str) and len(r[0]) == 1 and r[0] in log.KINDS
            and COUNT[r[0]] == len(r) - 1 and EXTRA.get(r[0], lambda *f: True)(*r[1:]))


def records(text):
    """The tuple of records of the complete lines of `text`, or None when any line fails the shape table (the one door)."""
    try:
        recs = tuple(json.loads(x) for x in text.split("\n")[:-1])
    except ValueError:
        return None
    return recs if all(map(_good, recs)) else None


def replay(log_text):
    """Same when every logged decision is the one the logged readings and settings produce; else the first Mismatch. Total over any text."""
    recs = records(log_text)
    head = None if recs is None else next((r[1] for r in recs if r[0] == "H"), None)
    reason = "not-a-log" if recs is None else ("no-header" if head is None else head["mode"])
    return {r: (lambda r=r: NotReplayable(r)) for r in ("quiet", "no-header", "not-a-log")}.get(reason, lambda: _fold(recs, head))()
