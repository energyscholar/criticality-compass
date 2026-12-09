"""interpret.py - the plain-language view of one run log, from the log alone: `interpret(log_text) -> str`.

Reads  : the text of one log, handed in as a string. It opens nothing, reads no clock and never sees truth (a scored narration is the
         scorer's). Writes: nothing; it returns the text.
Total  : any text gives a rendering, or the one CANNOT sentence. Only complete lines are records: an unterminated last line is an
         unfinished write and is not read, so every prefix of a log renders, and a log without its O record is "in progress",
         neither passed nor failed. A line that is not a record of a known kind makes the whole text CANNOT.
Shape  : paragraphs separated by one blank line: the header's (the mode, what the mode did not record, and the plant's hello); one per
         phase entry (P record), in order; and the end's (the O record and its terminal sentence, or "in progress").
Numbers: every number printed is a field of one named record (the H hello, P, S, O) or a count of records within the paragraph's phase
         entry: "N reads" counts R records, "N decisions" S records, "N stay" (any call) the S records with that call (test I5).
Terms  : each terminal has exactly one sentence, and the CANT_TELL that a refused reading or an unconfirming offset scan gives has its own (test T3).
Implements the README section "The interpreter". Mining source: none (new).
"""
import json
from collections import Counter

KIND = dict.fromkeys("HPRSQAKO")       # looking a record's kind up here is the format check: an unknown kind is a KeyError
CANNOT = "Cannot read this text as a compass log: a line in it is not a compass-log/1 record."
NOTE = {"quiet": "This run was logged in quiet mode: only its start and end were recorded.",
        "steps": "This run was logged in steps mode: its phases, reads and decisions were recorded, but not its wire lines.",
        "io": "This run was logged in io mode: its phases, reads, decisions and wire lines were recorded, but not its kernel values.",
        "trace": "This run was logged in trace mode: its phases, reads, decisions, wire lines and kernel values were recorded.",
        "none": "This log has no header: the run ended before its session opened."}
SCAN = {"bracket": "bracketed a peak in the reading", "wide": "found a peak wider than one bracket",
        "none": "resolved every edge and found no rise followed by a fall",
        "unresolved": "left some edges unresolved and resolved no peak among the rest", "refused": "met a reading that could not be evaluated, so no peak was sought",
        "escalation": "stopped at a probe where the plant tipped (a sustained run in a measure read): the onset lies below it",
        None: "is still reading"}
STOPPED = {"HORIZON": "It stopped because the plant's budget ran out.",
           "NO_ONSET": "It stopped because every edge of the scan was resolved and no rise was followed by a fall: no peak between the first and last probe at this spacing. The reading was still rising toward an end of the line, so a peak at or beyond that end is not excluded.",
           "CANT_TELL": "It stopped because it could not tell: some edges of the scan were unresolved and no peak was resolved among the rest.",
           ("CANT_TELL", "refused"): "It stopped because it could not tell: a reading in the scan could not be evaluated, so no onset could be sought.",
           ("CANT_TELL", "none"): "It stopped because it could not tell: the offset scan resolved every edge and did not confirm the peak the first scan found.",
           "LOST": "It stopped because the peak was lost: too many decisions in a row moved the hold or found no signal.",
           "BOX_EDGE": "It stopped because the next hold triple would have left the line.",
           ("BOX_EDGE", "escalation"): "It stopped because the plant tipped so near the start of the line that a hold below it would leave the line.",
           "LINE_END": "It stopped because the follow reached the end of its axis.",
           "WIRE_MALFORMED": "It stopped because the plant sent a reply the wire contract does not allow.",
           "PLANT_ABSENT": "It stopped because the plant was gone: the transport closed without a reply.",
           "REFUSED_SETTINGS": "It stopped before steering because the settings were refused for this plant.",
           "INTERNAL": "It stopped on an internal fault: a table cell that real readings cannot reach."}
IN_PROGRESS = "The log has no end record: the run is in progress, so it has neither passed nor failed."


def _n(k, word):
    return f"{k} {word}" + {1: ""}.get(k, "s")


def _of(seg, kind):
    return [r for r in seg if r[0] == kind]


def _head(h):
    hello = h.get("hello")
    told = (f" The plant offered {_n(hello['dials'], 'dial')}, {_n(hello['actuators'], 'actuator')}, {_n(hello['sensors'], 'sensor')} and a budget of"
            f" {hello['budget']} samples.") if hello else ""
    return NOTE[h.get("mode", "none")] + told


def _scan(name):
    def render(p, seg):
        calls = [r[4] for r in _of(seg, "S")] or [None]
        return f"{name} from step {p[2]} ({_n(len(_of(seg, 'R')), 'read')}) and {SCAN[calls[-1]]}."
    return render


def _hold(p, seg):
    s = _of(seg, "S")
    calls = ", ".join(f"{n} {c}" for c, n in Counter(r[4] for r in s).items())
    where = (f", centred between ticks {min(r[5] for r in s)} and {max(r[5] for r in s)}, with the follow index up to"
             f" {max(r[6] for r in s)}; the calls were {calls}") if s else ""
    return f"Held from step {p[2]}: {_n(len(s), 'decision')} and {_n(len(_of(seg, 'R')), 'read')}{where}."


PHASE = {"FIND": _scan("Scanned the line"), "OFFSET": _scan("Ran the offset scan"), "HOLD": _hold}


def _phases(recs):
    """(P record, the records after it up to the next P or O), in order."""
    cuts = [i for i, r in enumerate(recs) if r[0] in "PO"] + [len(recs)]
    return [(recs[a], recs[a + 1:b]) for a, b in zip(cuts, cuts[1:]) if recs[a][0] == "P"]


def _ended(o, last):
    bracket = f"the last bracket was ticks {o[5]} to {o[6]}" if o[5] is not None else "no bracket was reported"
    told = f"It ended after {_n(o[2], 'step')} and {_n(o[3], 'read')}, with {_n(o[4], 'sample')} spent; {bracket}. "
    return told + STOPPED.get((o[1], last), STOPPED[o[1]])


ENDS = {list: _ended, type(None): lambda o, last: IN_PROGRESS}


def _render(recs):
    [KIND[r[0]] for r in recs]
    heads = [r[1] for r in recs if r[0] == "H"] or [{}]
    end = next((r for r in recs if r[0] == "O"), None)
    last = ([r[4] for r in recs if r[0] == "S"] or [None])[-1]
    paras = [_head(heads[0])] + [PHASE[p[1]](p, seg) for p, seg in _phases(recs)] + [ENDS[type(end)](end, last)]
    return "\n\n".join(paras)


def interpret(log_text):
    """The plain-language rendering of `log_text`, or CANNOT when a complete line of it is not a record."""
    try:
        return _render([json.loads(x) for x in log_text.split("\n")[:-1]])
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return CANNOT
