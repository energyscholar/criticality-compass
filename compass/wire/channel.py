"""channel.py - the instrument's client of the wire: hello, then (set | read)*, then bye, over a byte stream (wire contract, sections 2 and 3).

Reads  : reply lines from the transport's stdout, one JSON object per line. Writes: request lines to the transport's stdin.
Types  : every reply is one of Hello, Ok, Reading(y, spent), BudgetRefused, Malformed, PlantAbsent (a zero-byte close) or Bye. `typed` is total:
         a line that fits no reply form is `Malformed`, never an exception. A `set` takes a BoxPoint (an integer tick on a declared line), so
         a value outside [-1, 1] cannot be built, let alone sent.
Phases : the channel is a state machine over (phase, request kind), a total table (`ACT`). After a budget refusal nothing but `bye` goes on the wire;
         after a zero-byte close nothing does (no `bye`: the transport is lost); after a malformed reply only `bye` is written, unanswered.
Hash   : the J3 reply hash is sha256 over the exact bytes of every reply line, newline included, in order; `reply_sha256()` returns it.
Record  : `exchanges` lists every (request, reply) pair that reached the wire, for the io and trace logs. The navigator drops a reply's
         bytes once it is logged (all but the last exchange keep their request only), so a session never holds its replies.
The transport command is spawned by `Channel.spawn(argv)` from the argv the CLI gives; this module never logs or stores it.
"""
import hashlib, json, math, subprocess
from dataclasses import dataclass

from compass.wire import schema


@dataclass(frozen=True)
class BoxPoint:
    """An integer tick 0..T on the line from corner a to corner b (tuples of box coordinates, one per dial), and an integer follow
    index j in 0..J that moves the point j/J of the way along the follow vector f (zero, and J = 1, on a line with no follow axis).
    Refuses at construction: corners a, b, a + f and b + f must lie in the box, so every point of the swept region does too."""
    tick: int
    T: int
    a: tuple
    b: tuple
    j: int = 0
    J: int = 1
    f: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "f", tuple(self.f) or (0.0,) * len(self.a))
        ends = (self.a, self.b, tuple(x + y for x, y in zip(self.a, self.f)), tuple(x + y for x, y in zip(self.b, self.f)))
        corners = len(self.a) == len(self.b) == len(self.f) and all(-1.0 <= c <= 1.0 for c in sum(ends, ()))   # NaN fails both comparisons
        follow = type(self.j) is int and type(self.J) is int and 0 <= self.j <= self.J and self.J >= 1
        if not (type(self.tick) is int and type(self.T) is int and 0 <= self.tick <= self.T and self.T >= 1 and corners and follow):
            raise ValueError("REFUSED: a BoxPoint is an integer tick on 0..T and a follow index on 0..J, between corners inside the box")

    def u(self):
        """The dial vector: corner a, plus tick/T of the way to corner b, plus j/J of f; inside [-1, 1] because the corners are."""
        s, r = self.tick / self.T, self.j / self.J
        return [x + s * (y - x) + r * z for x, y, z in zip(self.a, self.b, self.f)]


@dataclass(frozen=True)
class Hello:
    dials: int
    actuators: int
    sensors: int
    budget: int


@dataclass(frozen=True)
class Reading:
    y: tuple        # w rows of m floats
    spent: int      # samples spent so far in the session


@dataclass(frozen=True)
class Ok: pass


@dataclass(frozen=True)
class BudgetRefused: pass


@dataclass(frozen=True)
class Malformed: pass


@dataclass(frozen=True)
class PlantAbsent: pass


@dataclass(frozen=True)
class Bye: pass


def _bad():
    raise ValueError


def _int(v):
    return v if type(v) is int else _bad()


def _num(v):
    return float(v) if type(v) in (int, float) and math.isfinite(v) else _bad()


def _hello(d):
    return Hello(*(_int(d[k]) for k in ("dials", "actuators", "sensors", "budget"))) if d["contract"] == schema.CONTRACT else _bad()


def _reading(d):
    return Reading(tuple(tuple(_num(v) for v in row) for row in d["y"]), _int(d["spent"]))


FORMS = {frozenset({"contract", "dials", "actuators", "sensors", "budget"}): _hello,
         frozenset({"ok"}): lambda d: Ok() if _int(d["ok"]) == 1 else _bad(),
         frozenset({"y", "spent"}): _reading,
         frozenset({"refused"}): lambda d: BudgetRefused() if d["refused"] == "budget" else _bad(),
         frozenset({"error"}): lambda d: Malformed() if d["error"] == "malformed" else _bad(),
         frozenset({"bye"}): lambda d: Bye() if _int(d["bye"]) == 1 else _bad()}


def typed(raw):
    """One reply line (bytes, newline included) as a typed reply. Total: zero bytes is PlantAbsent, anything unreadable is Malformed."""
    if not raw:
        return PlantAbsent()
    try:
        d = json.loads(raw)
        return FORMS[frozenset(d)](d) if raw.endswith(b"\n") else _bad()
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return Malformed()


def _line(obj):
    return (json.dumps(obj, separators=(",", ":"), allow_nan=False) + "\n").encode()


REQ = {"hello": lambda _: _line({"hello": 1}),
       "set": lambda bp: _line({"set": bp.u()}),
       "read": lambda wd: _line({"read": {"window": wd[0], "drive": [list(k) for k in wd[1]]}}),
       "bye": lambda _: _line({"bye": 1})}
PHASES = ("OPEN", "HORIZON", "ABSENT", "BROKEN", "CLOSED")
NEXT = {BudgetRefused: "HORIZON", PlantAbsent: "ABSENT", Malformed: "BROKEN", Bye: "CLOSED"}      # reply type -> the phase it moves to
ACT = {(p, k): "last" for p in PHASES for k in REQ}      # "last": answer with the last reply, put nothing on the wire
ACT.update({("OPEN", k): "send" for k in REQ})
ACT.update({("HORIZON", "bye"): "send", ("BROKEN", "bye"): "write-only"})


class Channel:
    """The session. Methods return typed replies; the phase table decides what reaches the wire."""

    def __init__(self, rfile, wfile):
        self.r, self.w, self.phase, self.last, self.sha = rfile, wfile, "OPEN", PlantAbsent(), hashlib.sha256()
        self.exchanges = []      # (request line, reply line or None when nothing was read), for every exchange that reached the wire

    @classmethod
    def spawn(cls, argv):
        """Open the transport: argv is the command the CLI was given, run with stdin and stdout piped."""
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        return cls(p.stdout, p.stdin)

    def ask(self, kind, payload=None):
        mode = ACT[(self.phase, kind)]
        if mode == "last":
            return self.last
        try:
            self.w.write(REQ[kind](payload))
            self.w.flush()
            raw = b"" if mode == "write-only" else self.r.readline()
        except OSError:
            raw = b""                                    # a broken pipe is a lost transport
        self.exchanges.append((REQ[kind](payload), None if mode == "write-only" else raw))
        if mode == "write-only":
            return self.last
        self.sha.update(raw)
        self.last = typed(raw)
        self.phase = NEXT.get(type(self.last), self.phase)
        return self.last

    def hello(self):
        return self.ask("hello")

    def set(self, point: BoxPoint):
        return self.ask("set", point)

    def read(self, window, drive=()):
        return self.ask("read", (window, drive))

    def bye(self):
        return self.ask("bye")

    def reply_sha256(self):
        """The J3 hash so far, as 64 hex characters."""
        return self.sha.hexdigest()
