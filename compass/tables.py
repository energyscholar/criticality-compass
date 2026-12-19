"""tables.py - the alphabet and every total table of the navigator, as tuples of (key, value) rows, and `validate`.

Reads  : nothing (no settings file, no clock); the phase table is generated from the numbers it is handed (L, S, the flag, the axis kind).
Writes : nothing. Imports nothing from compass.
Holds  : the reading classes; NOT_EVALUATED (the value of R, and the cell of a reading refused at the kernel door, or not evaluated by a level HOLD); the calls; the
         generated CALL table (README, "The call table"); the phase table generator; the terminals and their outcome codes; `Refused`.
A table is a tuple of (key, value) rows. `validate(rows, keys)` is true iff every key appears exactly once and no other key appears;
`table(rows, keys)` builds the dict, or raises (a declaration that fails stops the build before any run).
Mining source: the legacy hold table (tag legacy-5c719ce), rewritten as generated, total tables.
"""
from dataclasses import dataclass
from itertools import product

NOT_EVALUATED = "NOT_EVALUATED"
CLASSES = (("SIG-", -1), ("UNRES", 0), ("SIG+", 1))     # the class of an interval [a - z s, a + z s] against 0, and its sign
CLASS_OF = {sign: name for name, sign in CLASSES}
CALLS = ("stay", "raise", "lower", "no-signal", "flat")
UNREACHABLE = "UNREACHABLE"
TERMINALS = ("HORIZON", "NO_ONSET", "CANT_TELL", "LOST", "BOX_EDGE", "LINE_END", "WIRE_MALFORMED", "PLANT_ABSENT", "REFUSED_SETTINGS", "INTERNAL")
# Outcome codes, the CLI's exit status: 0 = the instrument ran and the terminal is its result; 2 = the wire failed;
# 3 = the settings were refused; 4 = an internal fault (a table cell that real readings cannot reach).
OUTCOME = (("HORIZON", 0), ("NO_ONSET", 0), ("CANT_TELL", 0), ("LOST", 0), ("BOX_EDGE", 0), ("LINE_END", 0),
           ("WIRE_MALFORMED", 2), ("PLANT_ABSENT", 2), ("REFUSED_SETTINGS", 3), ("INTERNAL", 4))


@dataclass(frozen=True)
class Refused:
    """A refusal as a value: the terminal it ends in and one plain sentence saying why."""
    terminal: str
    sentence: str


def validate(rows, keys):
    """True iff the rows' keys are unique and are exactly `keys`."""
    ks = [k for k, _ in rows]
    return len(ks) == len(set(ks)) and set(ks) == set(keys)


def table(rows, keys):
    """The rows as a dict, after `validate`; a table that is not total and unique is a declaration error, raised."""
    if not validate(rows, keys):
        raise ValueError("a table is not total and unique over its keys")
    return dict(rows)


# The call table. A HOLD triple at ticks (c - g, c, c + g) has edges from the larger dial coordinate to the smaller, so
# A_lo = r1 - r0, A_hi = r2 - r1 and, at the edge whose target is the centre, B = A_hi + A_lo = r2 - r0. With the class signs
# as -1, 0, +1 and sum = lo + hi, the generator's closed form is:
#   sum > 0 raise; sum < 0 lower; sum = 0: (+,-) stay (the peak is between the outer reads), (-,+) no-signal (a trough),
#   (0,0) decided by B: + raise, - lower, 0 flat.
#   B is UNREACHABLE iff sum * b < 0, or |sum| = 2 and b != sum / 2 (B is the sum of the two A values, and its interval is
#   no wider than the sum of theirs). The navigator maps UNREACHABLE to the terminal INTERNAL.
# Mirroring the line maps (lo, hi, b) to (-hi, -lo, -b), and this form maps stay to stay, raise to lower, no-signal and flat to
# themselves: no row uses an ordered side.
SUM_CALL = {2: "raise", 1: "raise", -1: "lower", -2: "lower"}
B_DECIDES = {1: "raise", 0: "flat", -1: "lower"}


def action(lo, hi, b):
    """The call for class signs (lo, hi, b), by the closed form above."""
    s = lo + hi
    unreachable = s * b < 0 or (abs(s) == 2 and 2 * b != s)
    by_sum = {**SUM_CALL, 0: {1: "stay", -1: "no-signal", 0: B_DECIDES[b]}[lo]}
    return UNREACHABLE if unreachable else by_sum[s]


SIGNS = tuple(sign for _, sign in CLASSES)
CALL_KEYS = tuple(tuple(CLASS_OF[x] for x in cell) for cell in product(SIGNS, repeat=3)) + (NOT_EVALUATED,)
CALL = tuple(((CLASS_OF[lo], CLASS_OF[hi], CLASS_OF[b]), action(lo, hi, b)) for lo, hi, b in product(SIGNS, repeat=3)) + (
    (NOT_EVALUATED, "no-signal"),)      # a reading refused at the door, or not evaluated by a level HOLD, carries no signal
CALL_MAP = table(CALL, CALL_KEYS)

# The phase table. States: ("FIND",) the 17-point scan, ("OFFSET",) the one offset scan, and ("HOLD", i, j): i is the streak
# (consecutive no-signal steps, and flat steps when flat_advances_streak), j the count of consecutive stays (AXIS only).
# Scan events: bracket (a span of exactly two scan steps), wide (a wider span: run the offset scan), none (every edge resolved, no pair),
# unresolved (some edge UNRES, no pair), refused (a reading in the scan was refused at the door, or not evaluated by a level HOLD), escalation (a measure read of a
# probe tipped: the plant went critical; the scan stops at that probe, and the onset lies between the scan tick below it and it). The offset scan is the last scan: its `wide` span, like a bracket, enters HOLD at its midpoint.
# HOLD events are the calls, UNREACHABLE and escalation. Effects: keep, move+ / move- (by `move` ticks), follow (one follow step on the
# second dial, HOLD resumes at the same centre), scan-offset, enter-hold, enter-below (HOLD `margin` ticks below the last quiet
# scan tick), rescan (an escalation in HOLD is counted; in the peak HOLD it is answered by a new FIND from tick 0, at the same follow index, and in
# a level HOLD, primed or not, by HOLD again `margin` ticks below the tick that tipped), end.
#   stay       resets the streak; counts one stay; the S-th consecutive stay is a follow (AXIS) and resets the count.
#   raise/lower resets the streak and the stay count.
#   no-signal  advances the streak and resets the stay count; the L-th consecutive streak step is LOST.
#   flat       with flat_advances_streak true: exactly as no-signal.
#              with it false: HOLDS the streak (neither advances nor resets it) and resets the stay count. A flat step carries
#              no evidence either way, so it must not clear a run of no-signal steps; it is not a stay, so it breaks the stay run.
#   UNREACHABLE ends in INTERNAL.
AXES = ("NONE", "AXIS")
SCAN_EVENTS = ("bracket", "wide", "none", "unresolved", "refused", "escalation")
EVENTS = {"FIND": SCAN_EVENTS, "OFFSET": SCAN_EVENTS, "HOLD": CALLS + (UNREACHABLE, "escalation")}
EFFECTS = ("keep", "move+", "move-", "follow", "scan-offset", "enter-hold", "enter-below", "rescan", "end")


def hold(i, j):
    return ("HOLD", i, j)


def states(L, S, axis):
    """Every state for streak length L, stay run S and the axis kind (with NONE there is no stay count)."""
    return (("FIND",), ("OFFSET",)) + tuple(hold(i, j) for i in range(L) for j in range({"NONE": 1, "AXIS": S}[axis]))


def phase_keys(L, S, axis):
    return tuple((s, e) for s in states(L, S, axis) for e in EVENTS[s[0]])


def phase_rows(L, S, flat_advances, axis):
    """The phase table rows ((state, event), (effect, next)) for these numbers; total over `phase_keys(L, S, axis)`."""
    js = range({"NONE": 1, "AXIS": S}[axis])
    streak = ("no-signal", "flat") if flat_advances else ("no-signal",)
    rows = [((scan, "bracket"), ("enter-hold", hold(0, 0))) for scan in (("FIND",), ("OFFSET",))]
    rows += [((("FIND",), "none"), ("end", "NO_ONSET")), ((("OFFSET",), "none"), ("end", "CANT_TELL"))]
    rows += [((scan, ev), ("end", "CANT_TELL")) for scan in (("FIND",), ("OFFSET",)) for ev in ("unresolved", "refused")]
    rows += [((("FIND",), "wide"), ("scan-offset", ("OFFSET",))), ((("OFFSET",), "wide"), ("enter-hold", hold(0, 0)))]
    rows += [((scan, "escalation"), ("enter-below", hold(0, 0))) for scan in (("FIND",), ("OFFSET",))]
    held = list(product(range(L), js))
    rows += [((hold(i, j), "escalation"), ("rescan", ("FIND",))) for i, j in held]
    rows += [((hold(i, j), "raise"), ("move+", hold(0, 0))) for i, j in held]
    rows += [((hold(i, j), "lower"), ("move-", hold(0, 0))) for i, j in held]
    rows += [((hold(i, j), UNREACHABLE), ("end", "INTERNAL")) for i, j in held]
    rows += [((hold(i, j), "flat"), ("keep", hold(i, 0))) for i, j in held if not flat_advances]
    rows += [((hold(i, j), "stay"), ("keep", hold(0, j + 1))) for i, j in held if axis == "AXIS" and j + 1 < S]
    rows += [((hold(i, j), "stay"), ("follow", hold(0, 0))) for i, j in held if axis == "AXIS" and j + 1 == S]
    rows += [((hold(i, j), "stay"), ("keep", hold(0, 0))) for i, j in held if axis == "NONE"]
    rows += [((hold(i, j), ev), ("keep", hold(i + 1, 0))) for i, j in held if i + 1 < L for ev in streak]
    rows += [((hold(i, j), ev), ("end", "LOST")) for i, j in held if i + 1 == L for ev in streak]
    return tuple(rows)


def phase_table(L, S, flat_advances, axis):
    """The phase table as a dict, validated against its keys."""
    return table(phase_rows(L, S, flat_advances, axis), phase_keys(L, S, axis))
