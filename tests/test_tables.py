"""Table tests T1-T4.

T1: the CALL table that tables.py generates from its closed form equals the 27-row literal below, written by hand from the
README's call table, plus the one NOT_EVALUATED row (a reading refused at the kernel door gives no signal).
T2: the generated phase table is total and unique over phase x event, for both axis kinds and both values of flat_advances_streak.
T3: every terminal, and the refused-scan and unconfirmed-offset CANT_TELL, has its own interpret sentence: a log of one header and one O line per
terminal (the keyed ends add their S line) renders to a distinct final paragraph, none of them the cannot-read sentence.
T4: validate() rejects a row list with a repeated key and one with a missing key.
"""
import itertools, json, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from compass import tables
from compass.interpret import CANNOT, interpret

G = {"+": "SIG+", "U": "UNRES", "-": "SIG-"}
ROWS = {  # (A_lo, A_hi): the call for B = +, U, -
    "+-": ("stay", "stay", "stay"),
    "++": ("raise", "UNREACHABLE", "UNREACHABLE"),
    "+U": ("raise", "raise", "UNREACHABLE"),
    "U+": ("raise", "raise", "UNREACHABLE"),
    "--": ("UNREACHABLE", "UNREACHABLE", "lower"),
    "-U": ("UNREACHABLE", "lower", "lower"),
    "U-": ("UNREACHABLE", "lower", "lower"),
    "-+": ("no-signal", "no-signal", "no-signal"),
    "UU": ("raise", "flat", "lower"),
}
LITERAL = {(G[k[0]], G[k[1]], G[b]): call for k, calls in ROWS.items() for b, call in zip("+U-", calls)}


def t1():
    call = dict(tables.CALL)
    return len(LITERAL) == 27 and call == {**LITERAL, tables.NOT_EVALUATED: "no-signal"} and len(tables.CALL) == 28


def t2():
    ok = True
    for L, S, flag, axis in itertools.product((1, 2, 4), (1, 4), (True, False), tables.AXES):
        rows = tables.phase_rows(L, S, flag, axis)
        states = set(tables.states(L, S, axis))
        ok &= tables.validate(rows, tables.phase_keys(L, S, axis))
        ok &= all(effect in tables.EFFECTS and nxt in states | set(tables.TERMINALS) for _, (effect, nxt) in rows)
        ok &= axis == "AXIS" or all(effect != "follow" for _, (effect, _) in rows)
        # an escalation in a scan enters HOLD below it; in HOLD it is answered by a new FIND
        ok &= all(dict(rows)[(k, "escalation")] == ("enter-below", tables.hold(0, 0)) for k in (("FIND",), ("OFFSET",)))
        ok &= all(v == ("rescan", ("FIND",)) for (k, e), v in rows if k[0] == "HOLD" and e == "escalation")
    return ok


def t4():
    keys = [("a",), ("b",)]
    return (tables.validate([(("a",), 1), (("b",), 2)], keys) and not tables.validate([(("a",), 1), (("a",), 2), (("b",), 3)], keys)
            and not tables.validate([(("a",), 1)], keys))


def t3():
    head = json.dumps(["H", {"log": "compass-log/1", "mode": "steps", "hello": {"dials": 1, "actuators": 1, "sensors": 1, "budget": 99}}]) + "\n"
    scan = '["P","FIND",0]\n["S",0,"FIND","NOT_EVALUATED","refused",null,0]\n'
    flat = '["P","OFFSET",0]\n["S",0,"OFFSET",[],"none",null,0]\n'
    ends = [(t, "") for t in tables.TERMINALS] + [("CANT_TELL", scan), ("CANT_TELL", flat)]
    outs = [interpret(head + body + json.dumps(["O", t, 1, 2, 3, None, None, None]) + "\n") for t, body in ends]
    return CANNOT not in outs and len({o.split("\n\n")[-1] for o in outs}) == len(outs)


bad = 0
for name, check in (("T1", t1), ("T2", t2), ("T3", t3), ("T4", t4)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
