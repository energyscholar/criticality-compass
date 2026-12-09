"""log.py - the ONE writer of the run log: JSONL, one record per line, flushed per line, append-only; format `compass-log/1`.

Reads  : nothing. It writes only what it is handed; the header dict (settings block, code, tree, transport hash, hello) is built by the CLI.
Writes : to one text stream (or, through `open_file`, one append-mode file, in a directory it creates when missing). No other module opens or writes the log (test L6).
Lines  : each is a JSON array [kind, fields...] in compact separators; floats keep full repr precision; NaN and Infinity are never written.
  H [header dict + "log" and "mode"]      once, after hello       P [phase, step]                          each phase entry
  R [spent, tick, rep, v, yhash]          each read: v is that measure read's own reading; a settle read writes "z", a non-finite reading "x", a tipped read "t"
  S [step, phase, cellcode, call, centre, follow_index]           each decision
  Q / A [the request / reply line]        each wire exchange, verbatim, as the JSON value of the line (its newline is implied)
  K [step, A[], B[], "NE"]                kernel values per decision; R is not evaluated
  O [terminal, steps, reads, spent, lo_tick, hi_tick, reply_sha256]   once, last
The probe's (v, e) are not logged: `navigator.run` and `replay` both form them with `readers.probe`.
Modes are a total table (`MODES`); `open` builds one `Emitters` record from it, so no call site tests the mode. The default mode is `steps`.
Only io and trace record raw y (it rides in the A lines). A reply line that is not JSON is stored as a string, which can exceed `bound`.
The log carries no truth and no host, user or path; the run id is passed in by the CLI.
Mining source: the old-log audit (record check in the review file), and the wire contract's reply-hash rule.
"""
import io as _io
import json, math
import pathlib
from dataclasses import dataclass
from typing import Callable

VERSION = "compass-log/1"
KINDS = "HPRSQAKO"
MODES = {"quiet": frozenset("HO"), "steps": frozenset("HPRSO"), "io": frozenset("HPRSQAO"), "trace": frozenset("HPRSQAKO")}


def _reading(v):
    """The R slot for v: "z" for a settle read (None), "t" for a measure read that tipped, "x" for a non-finite reading, else the float."""
    return {type(None): lambda: "z", str: lambda: v}.get(type(v), lambda: v if math.isfinite(v) else "x")()


def _wire(line):
    """A wire line (bytes, newline last) as the JSON value it carries, so the log line is the same bytes within a fixed overhead."""
    text = line.decode("utf-8", "replace").rstrip("\n")
    try:
        return json.loads(text)
    except ValueError:
        return text


SHAPE = {"H": lambda h: (h,), "P": lambda phase, step: (phase, step), "R": lambda spent, tick, rep, v, yh: (spent, tick, rep, _reading(v), yh),
         "S": lambda *f: f, "Q": lambda line: (_wire(line),), "A": lambda line: (_wire(line),),
         "K": lambda step, a, b: (step, list(a), list(b), "NE"), "O": lambda *f: f}


@dataclass(frozen=True)
class Emitters:
    """One callable per record kind: the writer if the mode records the kind, else a no-op."""
    H: Callable
    P: Callable
    R: Callable
    S: Callable
    Q: Callable
    A: Callable
    K: Callable
    O: Callable


def _writer(kind, stream, shape):
    def emit(*args):
        stream.write(json.dumps([kind, *shape(*args)], separators=(",", ":"), allow_nan=False) + "\n")
        stream.flush()
    return emit


def open(mode, stream):
    """The Emitters for `mode` writing to `stream`. An unknown mode is a KeyError: the table is total over the declared modes."""
    shape = {**SHAPE, "H": lambda h: ({"log": VERSION, "mode": mode, **h},)}
    return Emitters(**{k: _writer(k, stream, shape[k]) if k in MODES[mode] else (lambda *a: None) for k in KINDS})


def open_file(mode, path):
    """`open` on an append-mode text file at `path`, whose directory is created if missing (the only place a log file is opened)."""
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    return open(mode, _io.open(path, "a", encoding="utf-8"))


def bound(mode, reads, steps, phases, wire=()):
    """Upper bound in bytes of a log of `mode`; `wire` lists the byte length of every wire line (counted exactly). K lines assume 2 edges."""
    steps_bound = 4096 + 88 * reads + 64 * steps + 32 * phases + 240
    return {"quiet": 4096 + 240, "steps": steps_bound, "io": steps_bound + sum(n + 8 for n in wire),
            "trace": steps_bound + sum(n + 8 for n in wire) + steps * (32 + 48 * 2)}[mode]
