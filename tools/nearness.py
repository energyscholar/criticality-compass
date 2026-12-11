"""nearness.py - a live nearness readout of one steps-mode log: `python3 tools/nearness.py LOG DECLARATION [--follow]`.

A report, never a setpoint: it reads a log and prints; nothing it computes reaches the navigator.
Reads  : the log through the replay door (`replay.records`: complete lines only, so a growing log's unterminated last line yields
         nothing yet), its settings from its own H record (`settings.build`: the reader and z), and a TOML declaration that always names
         `reader` and `W` and may name `t0`, `b_cal` and `sigma_b`, all three together. Writes: stdout only.
Rate   : a total table keyed by the log's reader gives the decay rate K of a reading; a reader with no row prints one NOT EVALUATED line.
Steps  : a HOLD step's reads are the measure R records (v not "z") after the previous S or P record, up to its S record; "x" and "t"
         read back as non-finite and are skipped, never counted as zero.
Line   : one per HOLD step. Measured: K +- its replicate error (`readers.probe` over the step's finite K), and tau = 1/K when K's interval
         lies wholly above zero. Fitted: the edge of a least-squares line of K against tick over the last W finite reads (centred form),
         printed only when the slope's interval lies wholly below zero, with its distance from the step's tick. Declared: nearness C =
         x / (x + y) and the slowing 1 / (1 - C) = 1 + x / y, with x = tick - t0 and y = K / b_cal, from the step's own K.
Classes: every field form is chosen by `steering._class` of its interval against zero through a total table; a field that cannot be
         evaluated prints NOT EVALUATED with its class. Too few reads, or one distinct tick, give a non-finite slope error: UNRES.
"""
import math, pathlib, sys, time, tomllib, warnings

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from compass import readers, replay, settings, steering

RATE = {"kicked_ringdown": lambda v: -v, "kicked_peak": lambda v: -v}      # the reader's decay rate K (1/s) from its reading (-K)
READ = {"x": math.nan, "t": math.nan}         # a non-finite and a tipped measure read: no K
SETTLE = {"z": math.nan}                      # a settle read: not a measure read, dropped from the step
HEAD = "nearness C (a declared report; not the kernel's class projection C)"
POLL = 10.0                                   # seconds between reads of a growing log
warnings.simplefilter("ignore", RuntimeWarning)   # numpy warns on an empty or one-read mean; the class tables carry those cases


def steps(recs, rate):
    """[(step, tick, [(read tick, K), ...]), ...] for every HOLD S record, in order."""
    out, reads = [], []
    for r in recs:
        out += {True: lambda: [(r[1], r[5], reads)], False: list}[r[0] == "S" and r[2] == "HOLD"]()
        reads = {"R": lambda: reads + [(r[2], rate({**READ, **SETTLE}.get(r[4], r[4])))] * (r[4] != "z"), "S": list, "P": list}.get(r[0], lambda: reads)()
    return out


def finite(pairs):
    a = np.array(pairs, dtype=float).reshape(-1, 2)
    return a[np.isfinite(a[:, 1])]


def fit(a, z):
    """(edge, its error, the slope's class) of the centred least-squares line K = Kbar + b (t - tbar) over the reads `a`."""
    t, k, n = a[:, 0], a[:, 1], np.float64(len(a))
    with np.errstate(all="ignore"):
        tb, kb = t.sum() / n, k.sum() / n
        sxx, sxy = ((t - tb) ** 2).sum(), ((t - tb) * (k - kb)).sum()
        b = sxy / sxx
        s2 = ((k - kb - b * (t - tb)) ** 2).sum() / (n - 2)
        vb = s2 / sxx
        return tb - kb / b, np.sqrt((s2 / n) / b ** 2 + kb ** 2 * vb / b ** 4), steering._class(b, np.sqrt(vb), z)


def nearness(tick, K, sK, d):
    """(C, sigma_C, slowing, sigma_slowing) of one step's K against the declared t0 and b_cal +- sigma_b."""
    x, y = tick - d["t0"], K / d["b_cal"]
    with np.errstate(all="ignore"):
        sy = np.sqrt((sK / d["b_cal"]) ** 2 + (K * d["sigma_b"] / d["b_cal"] ** 2) ** 2)
        return x / (x + y), x * sy / (x + y) ** 2, 1 + x / y, x * sy / y ** 2


def pm(v, e, f):
    return {True: f"{v:{f}} ± {e:{f}}", False: f"{v:{f}} (error NOT EVALUATED)"}[bool(np.isfinite(e))]


def by_class(cls, form, name):
    """The field's text: `form` when the class is the evaluated one, else NOT EVALUATED with the class."""
    return {**{c: lambda c=c: f"{name} NOT EVALUATED ({c})" for c in ("SIG-", "UNRES", "SIG+")}, form[0]: form[1]}[cls]()


def c_field(tick, K, sK, kc, d, reader):
    near = lambda: by_class(kc, ("SIG+", lambda: "C {} · {}× slowing".format(*(pm(v, e, f) for (v, e), f in zip(
        np.reshape(nearness(tick, K, sK, d), (2, 2)), (".3f", ".1f"))))), "C")
    key = (len({"t0", "b_cal", "sigma_b"} & d.keys()), d["reader"] == reader)
    return {(3, True): near, (0, True): lambda: "C NOT EVALUATED (no t0 declared)",
            **{(n, False): lambda: f"C NOT EVALUATED (declared for {d['reader']})" for n in range(4)},
            **{(n, True): lambda: "C NOT EVALUATED (t0, b_cal and sigma_b are declared together)" for n in (1, 2)}}[key]()


def line(step, tick, reads, window, z, d, reader):
    a = finite(reads)
    p = readers.probe(a[:, 1])
    kc = steering._class(p.v, p.e, z)
    e, se, bc = fit(window, z)
    k = {True: lambda: f"K {pm(p.v, p.e, '.3f')} /s", False: lambda: "K NOT EVALUATED (no finite read)"}[len(a) > 0]()
    tau = by_class(kc, ("SIG+", lambda: f"τ {pm(1 / p.v, p.e / p.v ** 2, '.3f')} s"), "τ")
    edge = by_class(bc, ("SIG-", lambda: f"edge {pm(e, se, '.1f')}, {pm(e - tick, se, '.1f')} ticks above"
                                         f" (pooled over {len(window)} reads, drift not included)"), "edge")
    return f"step {step} tick {tick}: {k} · {tau} · {edge} · {c_field(tick, p.v, p.e, kc, d, reader)}"


def render(text, d):
    """The header and one line per HOLD step of the complete records of `text`; (lines, ended) with ended True once O is logged."""
    recs = replay.records(text) or ()
    head = next((r[1] for r in recs if r[0] == "H"), None)
    s = {True: lambda: settings.build(head["settings"]), False: lambda: None}[head is not None]()
    reader = getattr(getattr(s, "m", None), "reader", None)
    ended = any(r[0] == "O" for r in recs)
    rows = {True: lambda: body(recs, s, d), False: lambda: [f"NOT EVALUATED (reader {reader} declares no decay rate)"]}[reader in RATE]()
    return [f"{HEAD}; reader {reader}; W {d['W']}"] + rows, ended


def body(recs, s, d):
    got, out, seen = steps(recs, RATE[s.m.reader]), [], []
    for step, tick, reads in got:
        seen += reads
        out.append(line(step, tick, reads, finite(seen)[-d["W"]:], s.m.z, d, s.m.reader))
    return out


def follow(path, d, poll=POLL, out=lambda x: print(x, flush=True)):
    """Print each new line of a growing log as its record completes, until the log's O record."""
    shown, ended = 0, False
    while not ended:
        lines, ended = render(pathlib.Path(path).read_text(), d)
        [out(x) for x in lines[shown:]]
        shown = len(lines)
        time.sleep(poll * (not ended))


if __name__ == "__main__":
    decl = tomllib.loads(pathlib.Path(sys.argv[2]).read_text())
    {True: lambda: follow(sys.argv[1], decl), False: lambda: print(*render(pathlib.Path(sys.argv[1]).read_text(), decl)[0], sep="\n")}[
        "--follow" in sys.argv]()
