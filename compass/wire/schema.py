"""schema.py - wire contract: the total request table and the reply forms (sections 3 and 4).

Wire contract: CONTRACT.md sha256 3d888c12545ecbf2e6e208e1defd0d45e09a2e8dceeb1d2e09a2151a4dc1595a.
Carried byte-identical by the instrument package and the plant package, and checked by sha (contract J9).
Stdlib only, and it imports nothing from either package.

I/O. parse(line, n, k) maps EVERY byte string to exactly one value:
    ("hello", None) | ("set", [u_1 .. u_n]) | ("read", (w, [(a, t, x), ...])) | ("bye", None) | ("malformed", None)
There is no error path out of parse: a malformed request is a value, and its reply is MALFORMED. Inside, each
kind's parser either builds its typed payload or raises Malformed, which parse turns into the value. Typing:
  hello, bye   the integer 1, nothing else.
  set          a list of exactly n numbers, each finite and in [-1, 1]. Never clamped: NaN fails both
               comparisons, +-inf fails the bound, so neither can be built.
  read         exactly the keys window and drive. window: an int >= 1. drive: a list of [a, t, x] with a an int in
               0..k-1, t an int in 0..w-1, x finite in [-1, 1]. With k = 0 no kick can be built, so only an empty
               drive parses. Duplicate (a, t) entries are kept; the plant adds them.
  bools are not ints here (type(True) is bool), and an object with any other key, or a second key, is malformed.
Replies are built here and nowhere else, as bytes lines (compact JSON, then a newline): hello(), y(), and the
constants OK, BYE, REFUSED, MALFORMED. `y` carries floats only and `spent`, the samples spent so far in the session.
The only strings any reply can carry are ok, bye, budget and malformed; non-finite floats cannot be encoded.
"""
import json
import math

CONTRACT = 18211


class Malformed(ValueError):
    """Raised inside a kind's parser; parse() turns it into the value ("malformed", None)."""


def _bad():
    raise Malformed


def _one(v, n, k):
    """The payload of hello and bye: exactly the integer 1."""
    return None if type(v) is int and v == 1 else _bad()


def _int(v, lo, hi):
    """An int (never a bool) in [lo, hi)."""
    return v if type(v) is int and lo <= v < hi else _bad()


def _unit(v):
    """A finite number in [-1, 1], as a float."""
    return float(v) if type(v) in (int, float) and -1.0 <= v <= 1.0 else _bad()


def _set(v, n, k):
    return [_unit(x) for x in v] if type(v) is list and len(v) == n else _bad()


def _kick(d, k, w):
    d = d if type(d) is list and len(d) == 3 else _bad()
    return _int(d[0], 0, k), _int(d[1], 0, w), _unit(d[2])


def _read(v, n, k):
    typed = type(v) is dict and v.keys() == {"window", "drive"} and type(v["drive"]) is list
    w = _int(v["window"], 1, math.inf) if typed else _bad()
    return w, [_kick(d, k, w) for d in v["drive"]]


TABLE = {"hello": _one, "set": _set, "read": _read, "bye": _one}


def parse(line, n, k):
    """The total request table: one (kind, payload) value for every byte string."""
    try:
        (kind, v), = json.loads(line).items()
        return kind, TABLE[kind](v, n, k)
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
        return "malformed", None


def _line(obj):
    return (json.dumps(obj, separators=(",", ":"), allow_nan=False) + "\n").encode()


def hello(n, k, m, budget):
    return _line({"contract": CONTRACT, "dials": n, "actuators": k, "sensors": m, "budget": budget})


def y(rows, spent):
    return _line({"y": [[float(v) for v in r] for r in rows], "spent": spent})


OK, BYE = _line({"ok": 1}), _line({"bye": 1})
REFUSED, MALFORMED = _line({"refused": "budget"}), _line({"error": "malformed"})
