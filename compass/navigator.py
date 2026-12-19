"""navigator.py - the pure step `decide(state, cells)` over the generated tables, and `run(settings, channel, log)`, the one I/O loop.

Reads  : the Settings, the channel's typed replies, and the cells `steering` forms from each decision's probes. Writes: the log records,
         through the Emitters it is handed (H after the hello, P on each phase entry, R per read, S and K per decision, Q/A per
         exchange, O once, last). It reads no clock, no file and no environment.
Phases : FIND reads 17 probes at d = T/16 and forms one STEERING path over them. Dropping UNRES edges, each adjacent (SIG+, SIG-) pair
         is a candidate; the one whose smaller |A| of its two flanks is largest is selected ([M] selection.find). A span of exactly 2d
         is the bracket; a wider one runs the one offset scan of 16 probes at d/2 + i d, whose edges pair as FIND's do, dropping UNRES; its
         candidate, at any width, is where HOLD starts. HOLD starts at the bracket's midpoint with g = T/g_div (hold.g_div, 16 or 32) and reads the triple (c - g, c, c + g); the call table
         and the phase table give the effect. A move whose next triple would leave 0..T is BOX_EDGE (the centre is unchanged); a
         follow step past the axis end is LINE_END. The terminals are values: `decide` returns "go" or a terminal name.
Wire   : every terminal except a lost transport sends one bye (the channel's phase table sends nothing after a zero-byte close), and
         O carries the reply hash taken after the bye (wire contract J3).
Implements the README sections "Phases", "The probe" and "Terminals". Mining source: the legacy navigator loop (tag legacy-5c719ce),
rewritten as a step over generated tables.
"""
import dataclasses
from dataclasses import dataclass

from compass import readers, settings as settings_, steering, tables
from compass.wire import channel as ch

DROPS = {"FIND": ("UNRES",), "OFFSET": ("UNRES",),      # the classes a scan's reduction removes before pairing edges
         "LEVEL": (tables.NOT_EVALUATED,)}              # and a level scan's, before forming its runs and crossings
MOVE = {"keep": 0, "move+": 1, "move-": -1}


@dataclass(frozen=True)
class Rules:
    T: int
    d: int
    g: int
    move: int
    J: int
    table: dict
    margin: int = 64
    reference: tuple | None = None      # a level HOLD's (prime, target, tolerance, direction); None: the peak HOLD
    several: str = "end"                # what a level scan does with several candidates: a key of SEVERAL


@dataclass(frozen=True)
class State:
    """The phase-table key, the HOLD centre c, the follow index j, the reported bracket (lo, hi) and what the last decision said."""
    rules: Rules
    key: tuple
    c: object = None
    j: int = 0
    lo: object = None
    hi: object = None
    said: str = ""


def start(s):
    """The FIND state for these settings."""
    table = tables.phase_table(s.L, s.S, s.flat_advances, s.axis)
    prime = (s.reference or (None,))[0]
    key = {True: ("FIND",), False: tables.hold(0, 0)}[prime is None]
    return State(Rules(s.T, s.T // 16, s.T // s.g_div, s.move, s.J, table, s.margin, s.reference, s.several), key, c=prime)


def ticks(state):
    """The ticks of the probes the state reads next: the scan, the offset scan or the HOLD triple."""
    r = state.rules
    return {"FIND": lambda: [i * r.d for i in range(17)], "OFFSET": lambda: [r.d // 2 + i * r.d for i in range(16)],
            "HOLD": lambda: {False: [state.c - r.g, state.c, state.c + r.g], True: [state.c]}[r.reference is not None]}[state.key[0]]()


def _pairs(cells, phase):
    """The candidate (rising edge, falling edge) pairs of a scan's classes, after the phase's drops."""
    kept = [i for i, k in enumerate(cells.code) if k not in DROPS[phase]]
    return [(i, k) for i, k in zip(kept, kept[1:]) if (cells.code[i], cells.code[k]) == ("SIG+", "SIG-")]


def _found(state, cells):
    """(event, bracket) of a scan that was evaluated: unresolved or none (no pair; unresolved when an edge is UNRES), or the selected candidate's span, a bracket when it is exactly 2d wide."""
    t, a, pairs = ticks(state), cells.a, _pairs(cells, state.key[0])
    if not pairs:
        return {True: "unresolved", False: "none"}["UNRES" in cells.code], None
    i, k = max(pairs, key=lambda c: min(abs(a[c[0]]), abs(a[c[1]])))
    return {True: "bracket", False: "wide"}[t[k + 1] - t[i] == 2 * state.rules.d], (t[i], t[k + 1])


# a str code is NOT_EVALUATED (a reading refused at the door, or not evaluated by a level HOLD); a dict code is {"tipped": i}: probe i's measure read tipped
SCAN = {tuple: _found, str: lambda state, cells: ("refused", None), dict: lambda state, cells: ("escalation", None)}


def _below(state, nxt, cells):
    """HOLD `margin` ticks below the last quiet scan tick (one scan step below the tipped probe); the onset lies in (quiet, tipped]."""
    r = state.rules
    top = ticks(state)[cells.code["tipped"]]
    c, g = top - r.d - r.margin, r.g * (r.reference is None)
    return {True: (dataclasses.replace(state, key=nxt, c=c, lo=top - r.d, hi=top, said="escalation"), "go"),
            False: (dataclasses.replace(state, said="escalation"), "BOX_EDGE")}[0 <= c - g and c + g <= r.T]


# A level scan (a reference declared, no prime): each probe's level class (steering.level). The probes it could not evaluate are
# dropped (DROPS["LEVEL"]); over the rest, exactly one candidate, an in-band run of probes or one crossing of adjacent probes in the
# declared direction, is the span HOLD starts at. Several is `none` under find.several = "end" and, under "span", the span from the
# smallest lower tick to the largest upper tick of all the candidates (where HOLD starts, not a claim about the onset); none is `none` when every probe was evaluated, and `refused` when
# one was not (the scan did not resolve every edge, so it cannot say NO_ONSET).
LEVEL_CROSSINGS = {-1: ("above", "below"), 1: ("below", "above")}      # direction: the reading's sign of change with tick


SEVERAL = {"end": lambda cands: ("none", None), "span": lambda cands: ("bracket", (min(x for x, _ in cands), max(y for _, y in cands)))}


def _level_found(state, cells):
    kept = [(x, a) for x, a in zip(ticks(state), cells.code) if a not in DROPS["LEVEL"]]
    t, k = [x for x, _ in kept], [a for _, a in kept]
    runs = list(zip([x for x, a, b in zip(t, (None, *k), k) if a != "inside" == b], [x for x, a, b in zip(t, k, (*k[1:], None)) if a == "inside" != b]))
    cands = runs + [(x, y) for x, y, a, b in zip(t, t[1:], k, k[1:]) if (a, b) == LEVEL_CROSSINGS[state.rules.reference[3]]]
    nothing = {True: "refused", False: "none"}[tables.NOT_EVALUATED in cells.code]
    return {0: lambda: (nothing, None), 1: lambda: ("bracket", cands[0]), 2: lambda: SEVERAL[state.rules.several](cands)}[min(len(cands), 2)]()


LEVEL_SCAN = {**SCAN, tuple: _level_found}


def _scan(state, cells):
    event, span = {False: SCAN, True: LEVEL_SCAN}[state.rules.reference is not None][type(cells.code)](state, cells)
    effect, nxt = state.rules.table[(state.key, event)]
    held = {"enter-hold": lambda: (dataclasses.replace(state, key=nxt, c=sum(span) // 2, lo=span[0], hi=span[1], said=event), "go"),
            "scan-offset": lambda: (dataclasses.replace(state, key=nxt, said=event), "go"), "end": lambda: (dataclasses.replace(state, said=event), nxt),
            "enter-below": lambda: _below(state, nxt, cells)}
    return held[effect]()


def _moved(state, nxt, effect, said):
    r = state.rules
    c2 = state.c + MOVE[effect] * r.move
    lo, hi, g = {False: (c2 - r.g, c2 + r.g, r.g), True: (None, None, 0)}[r.reference is not None]
    inside = 0 <= c2 - g and c2 + g <= r.T
    return {True: (dataclasses.replace(state, key=nxt, c=c2, lo=lo, hi=hi, said=said), "go"),
            False: (dataclasses.replace(state, said=said), "BOX_EDGE")}[inside]


def _followed(state, nxt, effect, said):
    j2 = state.j + 1
    return {True: (dataclasses.replace(state, key=nxt, j=j2, said=said), "go"),
            False: (dataclasses.replace(state, said=said), "LINE_END")}[j2 <= state.rules.J]


def _rescan(state, nxt, effect, said):
    """An escalation in HOLD: in the peak HOLD a new FIND; in a level HOLD (a reference declared, primed or not) HOLD again `margin`
    ticks below the tick that tipped (a level HOLD reads its one probe at c), as `_below` enters below a tipped scan probe: the onset
    lies above. Never a scan up through the onset, and never back at the prime, which is the first entry only. A re-entry off the
    line is BOX_EDGE."""
    r = state.rules
    c = state.c - r.margin
    again = {True: (dataclasses.replace(state, key=tables.hold(0, 0), c=c, lo=c, hi=state.c, said=said), "go"),
             False: (dataclasses.replace(state, said=said), "BOX_EDGE")}[0 <= c <= r.T]
    return {True: (dataclasses.replace(state, key=nxt, c=state.c, said=said), "go"), False: again}[r.reference is None]


EFFECT = {"keep": _moved, "move+": _moved, "move-": _moved, "follow": _followed, "rescan": _rescan,
          "end": lambda state, nxt, effect, said: (dataclasses.replace(state, said=said), nxt)}
HOLD_EVENT = {tuple: tables.CALL_MAP.__getitem__, str: tables.CALL_MAP.__getitem__, dict: lambda code: "escalation"}


# A level HOLD's calls: the level class of its one probe against the target; `before` the target in the declared direction raises.
# An overlap (the interval across a band edge) is "flat": with flat_advances_streak = false it holds the no-signal streak (neither
# advances nor resets it) and breaks the stay run, so it is evidence neither of loss nor of being on target.
LEVEL_EVENTS = {sign: {**HOLD_EVENT, str: {"inside": "stay", "overlap": "flat", tables.NOT_EVALUATED: "no-signal", before: "raise",
                                           after: "lower"}.__getitem__} for sign, (before, after) in LEVEL_CROSSINGS.items()}


def _hold(state, cells):
    call = {None: HOLD_EVENT, **LEVEL_EVENTS}[(state.rules.reference or (None,))[-1]][type(cells.code)](cells.code)
    effect, nxt = state.rules.table[(state.key, call)]
    return EFFECT[effect](state, nxt, effect, call)


def decide(state, cells):
    """(the next state, "go" or the terminal) for the cells of the probes read at `ticks(state)`."""
    return {"FIND": _scan, "OFFSET": _scan, "HOLD": _hold}[state.key[0]](state, cells)


class _End(Exception):
    """A wire reply or a settings check that ends the run; it carries the terminal, and `run` turns it back into a value."""

    def __init__(self, terminal):
        self.terminal = terminal


def _pass(x):
    return x


def _end(terminal):
    def stop(x):
        raise _End(terminal)
    return stop


GATE = {ch.Hello: _pass, ch.Ok: _pass, ch.Reading: _pass, readers.Reader: _pass, ch.BudgetRefused: _end("HORIZON"),
        ch.Malformed: _end("WIRE_MALFORMED"), ch.Bye: _end("WIRE_MALFORMED"), ch.PlantAbsent: _end("PLANT_ABSENT"),
        tables.Refused: _end("REFUSED_SETTINGS")}


@dataclass
class _Run:
    """The loop's running counts and handles (not a decision input: `decide` never sees it)."""
    s: object
    channel: object
    log: object
    reader: object = None
    k: int = 0
    seen: int = 0
    steps: int = 0
    reads: int = 0
    spent: int = 0
    state: object = None


def _drain(run):
    """Log every exchange the channel put on the wire since the last call (a write-only bye has no reply line), then drop the reply
    bytes of every logged exchange but the last (whose reply the read hash takes): a session never holds its replies, which may be raw
    samples. The request lines stay."""
    for q, a in run.channel.exchanges[run.seen:]:
        run.log.Q(q)
        if a is not None:
            run.log.A(a)
    run.channel.exchanges[:-1] = [(q, None) for q, _ in run.channel.exchanges[:-1]]
    run.seen = len(run.channel.exchanges)


def _ask(run, reply):
    """Log the exchange, then pass the reply on, or end the run with the terminal the reply's type names."""
    _drain(run)
    return GATE[type(reply)](reply)


def _read(run, window, drive):
    got = _ask(run, run.channel.read(window, drive))
    run.reads, run.spent = run.reads + 1, got.spent
    return got, readers.yhash(run.channel.exchanges[-1][1])


TIPPED = "t"      # a probe whose measure read tipped (readers.tipped): it ends the probe, and the R record carries "t" as its reading


def _probe(run, tick):
    """set the point, then n_rep times a settle read (logged, never steering) and a measure read; the probe of the measure reads,
    or TIPPED at the first measure read that tipped (the remaining reads of the probe are not taken)."""
    s, j = run.s, run.state.j
    _ask(run, run.channel.set(ch.BoxPoint(tick, s.T, s.a, s.b, j, s.J, s.f)))
    drive = run.reader.drive(s.w, s.n_kicks, s.amp, run.k)
    vs = []
    for rep in range(s.m.n_rep):
        settle, h = _read(run, s.w_settle, ())
        run.log.R(run.spent, tick, rep, None, h)
        measure, h = _read(run, s.w, drive)
        tip = readers.tipped(measure.y, s.m.tip, s.m.row, dict(s.m.words))
        vs.append({True: TIPPED, False: readers.reading(s.m.reader, measure.y, s.n_kicks, s.m.words)}[tip])
        run.log.R(run.spent, tick, rep, vs[-1], h)
        if tip:
            return TIPPED
    return readers.probe(vs)


CELLS = {"FIND": steering.path, "OFFSET": steering.path, "HOLD": steering.triple}


def _level_path(m, probes, reference):
    got = [steering.level(m, p, *reference[1:3]) for p in probes]
    return steering.Cells(tuple(c.code for c in got), tuple(x for c in got for x in c.a), (), steering.R)


LEVEL_CELLS = {"FIND": _level_path, "OFFSET": _level_path, "HOLD": lambda m, probes, ref: steering.level(m, probes[0], *ref[1:3])}


def cells_of(phase, m, probes, reference=None):
    """The cells of a decision's probes; a decision whose last probe TIPPED has the code {"tipped": its index} and no kernel values.
    Under a level reference each probe is classed against the target (steering.level) instead of the path or triple."""
    return {True: lambda: steering.Cells({"tipped": len(probes) - 1}, (), (), steering.R),
            False: {False: lambda: CELLS[phase](m, probes), True: lambda: LEVEL_CELLS[phase](m, probes, reference)}[reference is not None]
            }[probes[-1] is TIPPED]()


def _until_tipped(run, ts):
    """The probes at ticks ts, in order, up to and including the first that TIPPED: the scan or triple stops there."""
    probes = []
    for t in ts:
        probes.append(_probe(run, t))
        if probes[-1] is TIPPED:
            break
    return probes


def _loop(run):
    hello = _ask(run, run.channel.hello())
    run.log.H({"hello": dataclasses.asdict(hello)})
    run.reader, run.k = _ask(run, settings_.ready(run.s, hello)), hello.actuators
    action, phase = "go", None
    while action == "go":
        st = run.state
        if st.key[0] != phase:
            phase = st.key[0]
            run.log.P(phase, run.steps)
        cells = cells_of(phase, run.s.m, _until_tipped(run, ticks(st)), run.s.reference)
        run.state, action = decide(st, cells)
        run.log.S(run.steps, phase, cells.code, run.state.said, st.c, st.j)
        run.log.K(run.steps, cells.a, cells.b)
        run.steps += 1
    return action


def run(settings, channel, log):
    """One session: hello, the viability check, FIND, HOLD and FOLLOW to a terminal; then bye, and O last. Returns the terminal."""
    r = _Run(settings, channel, log, state=start(settings))
    try:
        terminal = _loop(r)
    except _End as stop:
        terminal = stop.terminal
    channel.bye()
    _drain(r)
    log.O(terminal, r.steps, r.reads, r.spent, r.state.lo, r.state.hi, channel.reply_sha256())
    return terminal
