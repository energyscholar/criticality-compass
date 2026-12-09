"""Interpreter and replay tests I1-I5, P-replay, P-replay-short, P-replay-noheader and P-replay-notlog and I-plural, on logs that a scripted run writes here once in each of the four modes.

The script answers a read with a window alternating +-a, where a is set by the commanded dial 0 plus a fixed wobble per read (a script,
not a plant: no dynamics). It runs on tests/navigator.toml made a two-dial line with a follow axis; from read 300 on, every read is
refused, so each run ends in HORIZON. I5 reads the output as paragraphs: the header's, one per phase entry (P record), then the end's.
"""
import builtins, dataclasses, io, json, math, pathlib, re, sys, tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import log, navigator, settings
from compass.interpret import CANNOT, STOPPED, interpret
from compass.replay import Mismatch, NotReplayable, Same, replay
from compass.wire import channel as ch, schema

COUNTED = ("reads", "read", "decisions", "decision", "stay", "raise", "lower", "flat", "no-signal", "UNREACHABLE")
GARBAGE = ["not json\n", "[1, 2]\n", '{"H": 1}\n', '["Z", 1]\n', '["S"]\n', '["O"]\n', '["H", 5]\n', '"text"\n', '["H", {"mode": "loud"}]\n']


class Script:
    dials = 2

    def __init__(self):
        self.u, self.n, self.spent, self.out = None, 0, 0, b""

    def write(self, line):
        q = json.loads(line)
        self.out = {"hello": lambda: schema.hello(self.dials, 1, 1, 10 ** 9), "set": lambda: self.put(q["set"]),
                    "read": lambda: self.read(q["read"]["window"]), "bye": lambda: schema.BYE}[next(iter(q))]()

    def put(self, u):
        self.u = u
        return schema.OK

    def read(self, w):
        self.n, self.spent = self.n + 1, self.spent + w
        a = 1 / (1 + 16 * (self.u[0] - 0.1) ** 2) + 0.03 * math.sin(2.3 * self.n)
        return schema.REFUSED if self.n >= 300 else schema.y([[a * (-1) ** t] for t in range(w)], self.spent)

    def flush(self):
        pass

    def readline(self):
        return self.out


def logged(mode):
    d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    d["line"].update(a=[-1.0, -1.0], b=[1.0, -1.0])
    d["follow"] = {"dial": 1}
    p, out = Script(), io.StringIO()
    em = log.open(mode, out)
    navigator.run(settings.build(d), ch.Channel(p, p), dataclasses.replace(em, H=lambda h: em.H({"settings": d, **h})))
    return out.getvalue()


LOGS = {m: logged(m) for m in log.MODES}
QUIET = "This run was logged in quiet mode: only its start and end were recorded."


def i1():
    def refuse(*a, **k):
        raise OSError("interpret opened a file")
    saved = builtins.open, io.open
    builtins.open = io.open = refuse
    try:
        return all(interpret(LOGS[m]) not in ("", CANNOT) for m in log.MODES)
    finally:
        builtins.open, io.open = saved


def i2():
    return all(interpret(g) == CANNOT for g in GARBAGE) and "cannot read" in CANNOT.lower() and CANNOT.count(". ") == 0


def i3():
    text = LOGS["steps"]
    lines = text.splitlines(keepends=True)
    cuts = ["".join(lines[:k]) for k in (1, 2, 3, len(lines) // 2, len(lines) - 1)] + [text[: len(text) // 2 + 7]]
    return all("in progress" in interpret(c) for c in cuts) and "in progress" not in interpret(text)


def i4():
    out = {m: interpret(LOGS[m]) for m in log.MODES}
    rendered = all(CANNOT not in t and "budget ran out" in t for t in out.values())
    return rendered and QUIET in out["quiet"] and out["quiet"].count("\n\n") == 1 and all("Held from step" in out[m] for m in ("steps", "io", "trace"))


def recount(seg, word):
    return sum(1 for r in seg if (r[0], word) in (("R", "reads"), ("R", "read"), ("S", "decisions"), ("S", "decision")) or r[0] == "S" and r[4] == word)


def i5():
    ok = True
    for mode in ("steps", "trace"):
        recs = [json.loads(x) for x in LOGS[mode].splitlines()]
        fields = {v for r in recs if r[0] in "PSO" for v in r[1:] if type(v) is int} | set(next(r for r in recs if r[0] == "H")[1]["hello"].values())
        cuts = [i for i, r in enumerate(recs) if r[0] in "PO"]
        segs = dict(enumerate((recs[a:b] for a, b in zip(cuts, cuts[1:])), 1))
        paras = interpret(LOGS[mode]).split("\n\n")
        ok &= len(paras) == len(segs) + 2
        for i, para in enumerate(paras):
            for n, w in re.findall(r"\b(\d+)\b(?: ([\w-]+))?", para):
                ok &= int(n) == recount(segs[i], w) if i in segs and w in COUNTED else int(n) in fields
    return ok


def edited(text, at, value):
    """The log with its `at`-th measure reading set to `value` (at = -1 edits the z in the header instead)."""
    lines = [json.loads(x) for x in text.splitlines()]
    measures = [r for r in lines if r[0] == "R" and r[4] != "z"]
    {True: lambda: next(r for r in lines if r[0] == "H")[1]["settings"]["M"]["resolution"].update(z=value), False: lambda: measures[at].__setitem__(4, value)}[at < 0]()
    return "".join(json.dumps(r) + "\n" for r in lines)


def p_replay():
    same = [replay(LOGS[m]) for m in log.MODES] == [NotReplayable("quiet"), Same(), Same(), Same()]
    first = navigator.ticks(navigator.start(settings.parse((ROOT / "tests/navigator.toml").read_text())))
    bad = [replay(edited(LOGS["steps"], at, v)) for at, v in ((15, 1e9), (15, "x"), (len(first) * 3 + 4, "x"), (-1, 1e6))]
    return same and bad == [Mismatch(0, "cellcode"), Mismatch(0, "cellcode"), Mismatch(1, "cellcode"), Mismatch(0, "cellcode")]


def p_replay_short():
    """The log up to its last S record, with the last R record removed: that decision cannot be fully read."""
    lines = LOGS["steps"].splitlines(keepends=True)
    lines = lines[: max(i for i, x in enumerate(lines) if x.startswith('["S"')) + 1]
    cut = max(i for i, x in enumerate(lines) if x.startswith('["R"'))
    verdict = replay("".join(lines[:cut] + lines[cut + 1:]))
    return type(verdict) is Mismatch and verdict.field == "readings"


class Absent(Script):
    def readline(self):
        return b""


def p_replay_noheader():
    """A PLANT_ABSENT run writes no H (the zero-byte close comes before any hello): replay says no-header, and does not raise."""
    d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
    p, out = Absent(), io.StringIO()
    em = log.open("trace", out)
    navigator.run(settings.build(d), ch.Channel(p, p), dataclasses.replace(em, H=lambda h: em.H({"settings": d, **h})))
    return '["H"' not in out.getvalue() and replay(out.getvalue()) == NotReplayable("no-header")


def p_replay_notlog():
    """A text whose lines fail the record check is not-a-log: not JSON, not a list, a wrong field count, an unknown kind, a reading that is
    neither z, x nor a number, and a header whose mode is not one of the log's modes."""
    lines = LOGS["steps"].splitlines(keepends=True)
    swapped = ["not json\n", '{"a": 1}\n', '["R"]\n', '["Z", 1]\n']
    verdicts = [replay("".join(lines[:3] + [bad] + lines[4:])) for bad in swapped]
    head = json.loads(lines[0])
    head[1]["mode"] = []
    verdicts += [replay(edited(LOGS["steps"], 15, "oops")), replay(json.dumps(head) + "\n" + "".join(lines[1:]))]
    return verdicts == [NotReplayable("not-a-log")] * 6


def i_plural():
    """Every count agrees with its noun: 1 gives the singular, any other number the plural."""
    def text(d, a, s, n):
        return "".join(json.dumps(r) + "\n" for r in (["H", {"mode": "steps", "hello": {"dials": d, "actuators": a, "sensors": s, "budget": 10}}], ["O", "HORIZON", n, n, 1, None, None, "x"]))
    return ("1 dial, 1 actuator, 1 sensor and" in interpret(text(1, 1, 1, 5)) and "2 dials, 0 actuators, 3 sensors and" in interpret(text(2, 0, 3, 5))
            and "after 1 step and 1 read" in interpret(text(1, 1, 1, 1)))


def i_cant_tell():
    """A real unresolved run and a real none run each render to their own STOPPED sentence, not the CANNOT text."""
    class Flat(Script):
        dials = 1

        def read(self, w):
            self.n, self.spent = self.n + 1, self.spent + w
            a = self.level(self.u)
            return schema.REFUSED if self.n >= 300 else schema.y([[a * (-1) ** t] for t in range(w)], self.spent)

    def text(level):
        d = tomllib.loads((ROOT / "tests/navigator.toml").read_text())
        p, out = Flat(), io.StringIO()
        p.level = level
        navigator.run(settings.build(d), ch.Channel(p, p), log.open("steps", out))
        return out.getvalue()
    want = (("unresolved", lambda u: 1.0, STOPPED["CANT_TELL"]), ("none", lambda u: 2.0 + u[0], STOPPED["NO_ONSET"]))
    return all(said in (t := text(level)) and interpret(t) != CANNOT and want_s in interpret(t) for said, level, want_s in want)


bad = 0
for name, check in (("I1", i1), ("I2", i2), ("I3", i3), ("I4", i4), ("I5", i5), ("P-replay", p_replay), ("P-replay-short", p_replay_short), ("P-replay-noheader", p_replay_noheader), ("P-replay-notlog", p_replay_notlog), ("I-plural", i_plural), ("I-cant-tell", i_cant_tell)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
