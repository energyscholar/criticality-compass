"""settings.py - the strict parse of a settings file into a frozen `Settings`, the run-id check, and the budget viability check.

Reads  : the settings file's text (TOML) and, for `ready`, the plant's hello. Writes: nothing.
Returns: a `Settings`, or a Refused value whose terminal is REFUSED_SETTINGS and whose sentence says why. Nothing here raises.
Tables : [line] T, a, b (the two corners, box coordinates, one per dial), primary (the dial whose coordinate strictly increases with
         tick), null_check; [follow] dial (optional: the secondary dial of a follow axis), steps (optional, 1..1024, default 16: its J, needs dial); [find] scan_points, several (optional, "end" or "span", default "end": what a level scan does with more than one candidate); [hold] move, L, S,
         flat_advances_streak, g_div (16 or 32, default 32), margin (ticks, default 64); [read] w, w_settle, n_kicks, amp; [budget] min_hold, min_follow; [log] mode; [M] (parsed by steering).
         Every key is required except the defaults below and [follow]; no other key may appear. n_rep and z live only in [M].
Rules  : T is a multiple of 64 (d = T/16, its half and g = T/g_div are whole ticks); w is a multiple of n_kicks + 1 (every kick time is a
         whole sample); |amp| <= 1. null_check true: the corners are equal (the declared, never-scored null self-check line). False:
         the primary coordinate strictly increases from a to b. A follow axis moves the secondary dial from its corner value toward +1
         in `follow.steps` steps (default FOLLOW_STEPS = 16) of 1/steps of the axis; the corners and both ends of the follow path must lie in the box, which
         holds only when the secondary coordinate of both corners is -1 (the plant's start). The BoxPoint built at the parse checks it.
Viable : (34 + 3 N_min) n_rep (w + w_settle) <= the hello budget, N_min = min_hold, or with a follow axis max(min_hold, (min_follow + 1) S);
         and the line has as many dials as the plant. Checked after the hello, before any set (README, "Budget viability").
Implements the README sections "Settings", "Positions and the line" and "Budget viability". Mining source: none (new).
"""
import math, re, tomllib
from dataclasses import dataclass

from compass import log, readers, steering
from compass.tables import Refused
from compass.wire.channel import BoxPoint

FOLLOW_STEPS = 16       # the default J: one follow step is 1/16 of the secondary axis unless [follow] steps declares another
RUN_ID = re.compile(r"[0-9a-f]{16}")


@dataclass(frozen=True)
class Settings:
    T: int
    a: tuple
    b: tuple
    primary: int
    null_check: bool
    axis: str            # "NONE" or "AXIS"
    J: int               # the last follow index (1 and unused with no axis)
    f: tuple             # the follow vector: +2 on the secondary dial, so index j sits j/J of the way along it
    move: int
    L: int
    S: int
    flat_advances: bool
    w: int
    w_settle: int
    n_kicks: int
    amp: float
    min_hold: int
    min_follow: int
    mode: str
    g_div: int           # HOLD reads at centre +- T // g_div: 16 (the FIND edge d) or 32
    m: steering.M
    block: dict          # the parsed file, for the log header
    margin: int = 64     # HOLD after an escalation in a scan starts this many ticks below the last quiet scan tick
    reference: tuple | None = None      # a level HOLD's (prime or None, target, tolerance, direction); None: the peak HOLD
    several: str = "end"                # a level scan with several candidates: "end" says none, "span" hands HOLD the whole span


def _count(lo):
    return lambda v: type(v) is int and v >= lo


def _flag(v):
    return type(v) is bool


def _corner(v):
    return type(v) is list and len(v) >= 1 and all(type(x) in (int, float) for x in v)


KEYS = {"line.T": _count(64), "line.a": _corner, "line.b": _corner, "line.primary": _count(0), "line.null_check": _flag,
        "find.scan_points": lambda v: type(v) is int and v == 17, "find.several": lambda v: v in ("end", "span"), "hold.move": _count(1), "hold.L": _count(1), "hold.S": _count(1),
        "hold.flat_advances_streak": _flag, "hold.g_div": lambda v: type(v) is int and v in (16, 32), "hold.margin": _count(0), "read.w": _count(2), "read.w_settle": _count(1), "read.n_kicks": _count(1),
        "read.amp": lambda v: type(v) in (int, float) and math.isfinite(v) and abs(v) <= 1, "budget.min_hold": _count(10),
        "budget.min_follow": _count(2), "log.mode": lambda v: v in log.MODES}
OPTIONAL = {"follow.dial": _count(0), "follow.steps": lambda v: type(v) is int and 1 <= v <= 1024, "hold.prime": _count(0), "hold.target": lambda v: type(v) in (int, float) and math.isfinite(v),
            "hold.tolerance": lambda v: type(v) in (int, float) and math.isfinite(v) and v > 0, "hold.direction": lambda v: type(v) is int and v in (-1, 1)}
LEVEL = {"hold.target", "hold.tolerance", "hold.direction"}      # a level HOLD's words, declared together or not at all
RAW_LOGS = {"one-stream-frames": ("io", "trace")}                # rows that are raw samples never ride in a log
DEFAULTS = {"line.null_check": False, "find.several": "end", "hold.flat_advances_streak": True, "hold.g_div": 32, "hold.margin": 64, "budget.min_hold": 10, "budget.min_follow": 2, "log.mode": "steps"}


def _refused(sentence):
    return Refused("REFUSED_SETTINGS", sentence)


def _then(x, step):
    """`step(x)`, unless x is already a Refused value, which passes through unchanged."""
    return x if type(x) is Refused else step(x)


def _flat(d):
    return {f"{t}.{k}": v for t, sub in d.items() if t != "M" and type(sub) is dict for k, v in sub.items()} if type(d) is dict else {}


def _typed(d):
    flat = {**DEFAULTS, **_flat(d)}
    rules = {**KEYS, **{k: OPTIONAL[k] for k in flat.keys() & OPTIONAL.keys()}}
    bad = sorted(set(flat) ^ set(rules)) + sorted(k for k in rules.keys() & flat.keys() if not rules[k](flat[k]))
    tops = set(d) - {"line", "follow", "find", "hold", "read", "budget", "log", "M"} if type(d) is dict else {"(not a table)"}
    return _refused(f"settings keys missing, undeclared or ill-typed: {bad + sorted(tops)}") if bad or tops else flat


def _related(flat, d):
    a, b, p = [float(x) for x in flat["line.a"]], [float(x) for x in flat["line.b"]], flat["line.primary"]
    rows = {True: d.get("M"), False: {}}[type(d.get("M")) is dict].get("across_sensors")
    rules = ((flat["line.T"] % 64 == 0, "T must be a multiple of 64"),
             (LEVEL & flat.keys() in (set(), LEVEL) and ("hold.prime" not in flat or LEVEL <= flat.keys()),
              "hold.target, hold.tolerance and hold.direction are declared together, and hold.prime only with them"),
             (flat.get("hold.prime", 0) <= flat["line.T"] and not (LEVEL & flat.keys() and flat["line.null_check"]),
              "hold.prime is a tick of the line, and a null-check line has no level HOLD"),
             (flat["log.mode"] not in RAW_LOGS.get(rows, ()), "rows of raw samples are logged in quiet or steps mode only"),
             (flat["read.w"] % (flat["read.n_kicks"] + 1) == 0, "w must be a multiple of n_kicks + 1"),
             (len(a) == len(b) and p < len(a), "the corners must have the same length and include the primary dial"),
             (flat.get("follow.dial", 0) < len(a), "the follow dial must be a dial of the line"),
             ("follow.steps" not in flat or "follow.dial" in flat, "follow.steps needs follow.dial"),
             ({True: a == b, False: a[p:p + 1] < b[p:p + 1]}[flat["line.null_check"]],
              "a null-check line has equal corners; any other line strictly increases the primary coordinate from a to b"))
    bad = [s for ok, s in rules if not ok]
    return _refused("; ".join(bad)) if bad else {**flat, "line.a": tuple(a), "line.b": tuple(b)}


def _boxed(flat):
    axis = {True: "AXIS", False: "NONE"}["follow.dial" in flat]
    f = tuple(2.0 * (i == flat.get("follow.dial")) for i in range(len(flat["line.a"])))
    J = {"AXIS": flat.get("follow.steps", FOLLOW_STEPS), "NONE": 1}[axis]
    try:
        BoxPoint(0, flat["line.T"], flat["line.a"], flat["line.b"], 0, J, f)
    except ValueError:
        return _refused("a corner, or an end of the follow path, lies outside the box [-1, 1]")
    return {**flat, "axis": axis, "J": J, "f": f}


def _settings(flat, d):
    reference = {True: tuple(flat.get(k) for k in ("hold.prime", "hold.target", "hold.tolerance", "hold.direction")), False: None}[LEVEL <= flat.keys()]
    return _then(steering.parse_m(d.get("M")), lambda m: Settings(
        flat["line.T"], flat["line.a"], flat["line.b"], flat["line.primary"], flat["line.null_check"], flat["axis"], flat["J"], flat["f"],
        flat["hold.move"], flat["hold.L"], flat["hold.S"], flat["hold.flat_advances_streak"], flat["read.w"], flat["read.w_settle"],
        flat["read.n_kicks"], float(flat["read.amp"]), flat["budget.min_hold"], flat["budget.min_follow"], flat["log.mode"], flat["hold.g_div"], m, d, flat["hold.margin"], reference, flat["find.several"]))


def build(d):
    """The Settings for a parsed settings table, or a Refused value."""
    return _then(_then(_then(_typed(d), lambda flat: _related(flat, d)), _boxed), lambda flat: _settings(flat, d))


def parse(text):
    """The Settings for the text of a settings file (str or bytes), or a Refused value."""
    try:
        d = tomllib.loads(text.decode() if type(text) is bytes else text)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
        return _refused(f"the settings file is not TOML: {err}")
    return build(d)


def run_id(text):
    """The run id when it has the wire contract's form (16 lowercase hex characters), else a Refused value."""
    return text if RUN_ID.fullmatch(text) else _refused("the run id must be 16 lowercase hex characters")


def ready(s, hello):
    """The reader, when these settings can run on this plant: the dial count matches, the budget is viable and the reader is served."""
    n_min = {"NONE": s.min_hold, "AXIS": max(s.min_hold, (s.min_follow + 1) * s.S)}[s.axis]
    prime = (s.reference or (None,))[0]      # a level HOLD reads one probe per step, and a prime skips the scan
    cost = {False: 34 + 3 * n_min, True: 17 * (prime is None) + n_min}[s.reference is not None] * s.m.n_rep * (s.w + s.w_settle)
    words = dict(s.m.words)
    rules = ((hello.dials == len(s.a), f"the line has {len(s.a)} dials and the plant {hello.dials}"),
             (readers.READERS[s.m.reader].fits(words, s.w // (s.n_kicks + 1) * hello.sensors), f"the reader's words {words} do not fit one kick segment"),
             (cost <= hello.budget, f"the run needs {cost} samples for {n_min} steps and the plant offers {hello.budget}"))
    bad = [sentence for ok, sentence in rules if not ok]
    return _refused("; ".join(bad)) if bad else readers.admit(s.m.reader, hello)
