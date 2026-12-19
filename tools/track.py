"""track.py - the tracked edge of one steps-mode log: `python3 tools/track.py LOG DECLARATION`.

A declared report; no kernel operator is evaluated. It reads a log and prints; nothing it computes reaches the navigator, and the log
format and the live path are unchanged.
Reads  : the log through the replay door (`replay.records`), its reader and line length T from its own H record, the row time
         `hello.sensors / M.kicked.rate`, and a TOML declaration: `reader`, `slope` (1/s per tick), `read_sd` (1/s), `q` (ticks^2/s) and
         `k_max` (1/s), each number finite and above zero, then the tables `[keeps]` and `[discards]`. Writes: stdout only.
Probe  : the measure reads (v not "z") of one tick, consecutive, between two S or P records, closed by the next S record; K is the mean of
         the finite rates (`nearness.RATE`), n their number, t the mean `spent` of those reads times the row time. Reads after the last
         S record are no probe. Two gates, and no others: a probe with no finite read, and a probe whose K is not below `k_max`, are not
         used; the line prints K and the standing edge, marked "not used".
Rule   : the edge's place E (ticks) with variance V is a random walk. Start E = T/2, V = T^2. Each used probe: V += q (t - t_prev)
         (nothing for the first); f = K - slope (E - tick); S = slope^2 V + read_sd^2 / n; G = V slope / S; E += G f; V -= G slope V.
         A change of follow index (the last field of the closing S record) is another place on the edge: the state starts again, and
         the next used probe adds no q dt.
Rows   : one dict per probe: step, phase, tick, index, t, K, n, used, f, S, z, E0 and sd0 (before the reading, after the drift term),
         E1 and sd1 (after), and rates and times (the finite reads), with t, f, S and z None when not used.
Lines  : one per HOLD probe, then the scatter line (declared, expected here, and the run's own pooled within-probe sd) and two error
         lines (|z| < 2, |z| < 1 and the sd of z, over all used HOLD probes and after the third used one). A reader with no decay rate, or not the
         declared one, prints one NOT EVALUATED line.
"""
import itertools, math, pathlib, sys, tomllib

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from compass import replay, settings
from nearness import RATE, READ

NUMBERS = ("slope", "read_sd", "q", "k_max")
KEYS = {"reader", "keeps", "discards", *NUMBERS}


def declare(d):
    """The declaration `d` itself, or ValueError with one sentence: a missing or unknown key, a number not finite and above zero."""
    for sentence, bad in ((f"declaration key {k} is missing", k not in d) for k in sorted(KEYS)):
        if bad:
            raise ValueError(sentence)
    for k in sorted(d.keys() - KEYS):
        raise ValueError(f"declaration key {k} is not known")
    for k in NUMBERS:
        if isinstance(d[k], bool) or not isinstance(d[k], (int, float)) or not math.isfinite(d[k]) or d[k] <= 0:
            raise ValueError(f"declaration key {k} must be a finite number above zero")
    for k in ("reader", "keeps", "discards"):
        if not isinstance(d[k], (str if k == "reader" else dict)):
            raise ValueError(f"declaration key {k} must be {'a string' if k == 'reader' else 'a table'}")
    return d


def probes(recs, rate):
    """[(step, phase, tick, follow index, [(spent, K), ...] of the finite reads), ...], one per probe closed by an S record."""
    out, reads = [], []
    for r in recs:
        if r[0] == "R" and r[4] != "z":
            reads.append((r[2], r[1], rate(READ.get(r[4], r[4]))))
        if r[0] == "S":
            out += [(r[1], r[2], tick, r[-1], [(s, k) for _, s, k in g if math.isfinite(k)])
                    for tick, g in ((tick, list(g)) for tick, g in itertools.groupby(reads, key=lambda x: x[0]))]
        if r[0] in ("S", "P"):
            reads = []
    return out


def header(recs, d):
    """(reason, T, row time): the reason is None when the log's reader is the declared one and has a decay rate."""
    head = next((r[1] for r in recs if r[0] == "H"), None)
    reader = getattr(getattr(settings.build(head["settings"]) if head is not None else None, "m", None), "reader", None)
    if reader not in RATE:
        return f"NOT EVALUATED (reader {reader} declares no decay rate)", 0, 0
    if reader != d["reader"]:
        return f"NOT EVALUATED (declared for {d['reader']})", 0, 0
    return None, head["settings"]["line"]["T"], head["hello"]["sensors"] / head["settings"]["M"]["kicked"]["rate"]


def track(records, d):
    """The rows of the declared report: one per probe, in order; empty when the log's reader is not the declared one."""
    recs = list(records)
    reason, T, dt = header(recs, d)
    if reason:
        return []
    rate, rows = RATE[d["reader"]], []
    E, V, tp, idx = T / 2, float(T) ** 2, None, None
    for step, phase, tick, ix, fin in probes(recs, rate):
        if ix != idx:
            E, V, tp, idx = T / 2, float(T) ** 2, None, ix
        n = len(fin)
        K = sum(k for _, k in fin) / n if n else math.nan
        t = sum(s for s, _ in fin) / n * dt if n else None
        used = n > 0 and K < d["k_max"]
        V0 = V + d["q"] * (t - tp) if used and tp is not None else V
        f = K - d["slope"] * (E - tick) if used else None
        S = d["slope"] ** 2 * V0 + d["read_sd"] ** 2 / n if used else None
        G = V0 * d["slope"] / S if used else 0.0
        E1, V1 = (E + G * f, V0 - G * d["slope"] * V0) if used else (E, V)
        rows.append(dict(step=step, phase=phase, tick=tick, index=ix, t=t if used else None, K=K, n=n, used=used, f=f, S=S,
                         z=f / math.sqrt(S) if used else None, E0=E, sd0=math.sqrt(V0 if used else V), E1=E1, sd1=math.sqrt(V1),
                         rates=[k for _, k in fin], times=[s * dt for s, _ in fin]))
        E, V = E1, V1
        tp = t if used else tp
    return rows


def errors(zs):
    """(|z| < 2 count, |z| < 1 count, N, sd of z about its own mean, divisor N) of the surprises `zs`."""
    z = np.array(zs, dtype=float)
    return int((abs(z) < 2).sum()), int((abs(z) < 1).sum()), len(z), float(np.std(z)) if len(z) else math.nan


def error_text(label, zs):
    a, b, n, sd = errors(zs)
    return f"errors, {label}: |z| < 2 on {a} of {n} · |z| < 1 on {b} of {n} · sd of z " + (f"{sd:.2f}" if n else "NOT EVALUATED")


def scatter_text(rows, d):
    """The scatter line: the declared read_sd, the one expected here, and this run's own (pooled within-probe sd, used HOLD probes with
    two or more finite reads); never used by the rule."""
    got = [r for r in rows if r["phase"] == "HOLD" and r["used"] and r["n"] >= 2]
    if not got:
        return f"scatter: declared read_sd {d['read_sd']:.3f}, expected here NOT EVALUATED, this run's own NOT EVALUATED (from 0 pairs)"
    ss = sum(float(((np.array(r["rates"]) - np.mean(r["rates"])) ** 2).sum()) for r in got)
    own = math.sqrt(ss / sum(r["n"] - 1 for r in got))
    gap = float(np.mean([r["times"][1] - r["times"][0] for r in got]))
    here = math.sqrt(d["read_sd"] ** 2 + d["slope"] ** 2 * d["q"] * gap / 2)
    return f"scatter: declared read_sd {d['read_sd']:.3f}, expected here {here:.3f}, this run's own {own:.3f} (from {len(got)} pairs)"


def line(r, standing):
    """One HOLD probe's line; `standing` is (E, error, step) of the last used probe's edge, or None before the first."""
    head = f"step {r['step']} tick {r['tick']}: " + (f"K {r['K']:.3f} /s ({r['n']} reads)" if r["n"] else "K NOT EVALUATED (no finite read)")
    if r["used"]:
        return (f"{head} · edge {r['E1']:.1f} ± {r['sd1']:.1f} · distance {r['E1'] - r['tick']:.1f} ± {r['sd1']:.1f} ticks"
                f" · z {r['f'] / math.sqrt(r['S']):+.2f}")
    return f"{head} · not used · edge {r['E1']:.1f} ± {r['sd1']:.1f} as of step {standing}"


def render(text, d):
    """The report's lines for the log `text`: one per HOLD probe, the scatter line, the two error lines; or one NOT EVALUATED line."""
    recs = replay.records(text) or ()
    reason = header(recs, d)[0]
    if reason:
        return [reason]
    rows, out, standing, ix = track(recs, d), [], "the start", None
    for r in rows:
        standing = "the start" if r["index"] != ix else standing
        standing, ix = r["step"] if r["used"] else standing, r["index"]
        out += [line(r, standing)] * (r["phase"] == "HOLD")
    z = [r["z"] for r in rows if r["phase"] == "HOLD" and r["used"]]
    return out + [scatter_text(rows, d), error_text("all HOLD probes", z), error_text("after the third HOLD probe", z[3:])]


if __name__ == "__main__":
    try:
        print(*render(pathlib.Path(sys.argv[1]).read_text(), declare(tomllib.loads(pathlib.Path(sys.argv[2]).read_text()))), sep="\n")
    except ValueError as e:
        sys.exit(f"refused: {e}")
