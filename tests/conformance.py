"""conformance.py - the shared wire conformance suite: C1-C5 and C8 of the wire contract, section 5.

Wire contract: CONTRACT.md sha256 3d888c12545ecbf2e6e208e1defd0d45e09a2e8dceeb1d2e09a2151a4dc1595a.
Carried byte-identical by the instrument package and the plant package, and checked by sha (contract J9).
Stdlib only, and it imports nothing from either package.

I/O. Every check takes `cmd`, the argv that opens ONE fresh plant session on its stdin/stdout: a local test plant,
or the real forced-command channel from the instrument host. A check opens as many sessions as it needs, and
returns a list of failure strings; an empty list is a PASS, and a plant that says nothing is a failure, not an
exception. `talk()` is the one client: it sends a fixed script of request lines, closes stdin, and returns what
came back. Requests and replies alternate strictly on the wire; sending the whole script at once is equivalent for
a plant that answers line by line, and it also shows what a plant does with lines it should never have read (a
session that has ended must answer nothing more).

Each check names, in its docstring, the mutant that turns it RED (contract section 5).
C6 (packaging) and C7 (sealed path) are deployment checks made by the operator through the real channel, not here.
"""
import json
import subprocess

HELLO, BYE = {"hello": 1}, {"bye": 1}
MALFORMED, REFUSED = {"error": "malformed"}, {"refused": "budget"}
# the only strings any reply may carry (contract section 4), and the key set of every reply form there is
WORDS = {"ok", "bye", "budget", "malformed"}
FORMS = [{"contract", "dials", "actuators", "sensors", "budget"}, {"ok"}, {"y", "spent"},
         {"refused"}, {"error"}, {"bye"}]
CLOSED = [{"truth": 1}, {"where": 1}, {"reset": 1}, {"seed": 1}, {"set": [0], "extra": 1}]


def _json(raw):
    """One reply line as an object; a line that is not JSON comes back as {"unparsed": text}, which no form allows."""
    try:
        return json.loads(raw)
    except ValueError:
        return {"unparsed": raw.decode("utf-8", "replace")}


def talk(cmd, requests):
    """One session: send the request lines, close stdin. Returns (replies, stdout bytes, stderr bytes, exit status)."""
    p = subprocess.run(cmd, input="".join(json.dumps(r) + "\n" for r in requests).encode(),
                       capture_output=True, timeout=600)
    return [_json(x) for x in p.stdout.splitlines()], p.stdout, p.stderr, p.returncode


def read(w, drive=()):
    """A read request of window w with the given kicks [a, t, x]."""
    return {"read": {"window": w, "drive": list(drive)}}


def counts(cmd):
    """[(n, k, m, B)] from a well-formed hello reply; [] when the plant gives none (silence, garbage)."""
    r = talk(cmd, [HELLO, BYE])[0][:1]
    hello = [h for h in r if isinstance(h, dict) and set(h) == FORMS[0]]
    return [(h["dials"], h["actuators"], h["sensors"], h["budget"]) for h in hello]


def counted(check):
    """`check(cmd, counts)` as a check of `cmd` alone: with no well-formed hello it returns that failure,
    so every check is total and a silent plant FAILs instead of raising. Mutant: index the hello directly."""
    def run(cmd):
        got = counts(cmd)
        return check(cmd, *got[:1]) if got else ["no well-formed hello reply"]
    run.__doc__, run.__name__ = check.__doc__, check.__name__
    return run


def ends(cmd, bad):
    """True iff `bad`, sent after hello, gets malformed and ends the session: the bye after it is never answered."""
    return talk(cmd, [HELLO, bad, BYE])[0][1:] == [MALFORMED]


def c1(cmd):
    """Closed set: each non-request gets malformed and ends the session. Mutant: a fifth request kind."""
    return [f"{json.dumps(b)} did not get malformed and end" for b in CLOSED if not ends(cmd, b)]


@counted
def c2(cmd, c):
    """Box: out of the box, NaN, or the wrong length gets malformed. Mutant: clamp instead of refuse."""
    n = c[0]
    bad = [[1.0000001] + [0.0] * (n - 1), [float("nan")] + [0.0] * (n - 1), [0.0] * (n + 1)]
    kept = [u for u in bad if not ends(cmd, {"set": u})]
    return [f"set {json.dumps(u)} was not malformed-and-ended" for u in kept]


@counted
def c3(cmd, c):
    """No repeat: two reads with the same u and drive differ. The drive kicks every actuator at sample 0, so a
    noise-free plant continues from the kicked state instead of replaying it. Mutant: re-prepare the state per read."""
    n, k = c[:2]
    r = read(4, [[a, 0, 1.0] for a in range(k)])
    y = [x.get("y") for x in talk(cmd, [HELLO, {"set": [0.0] * n}, r, r, BYE])[0]]
    differ = len(y) == 5 and y[2] is not None and y[2] != y[3]
    return [] if differ else [f"two identical reads gave {y[2:4]}"]


def strings(x):
    """Every string VALUE inside a reply (its keys are the contract's own field names, checked by FORMS)."""
    if isinstance(x, str):
        return [x]
    vals = x.values() if isinstance(x, dict) else x if isinstance(x, list) else []
    return [s for v in vals for s in strings(v)]


@counted
def c4(cmd, c):
    """No names: across recorded sessions every reply has a known form and carries no string but the four words.
    Mutant: a name in hello."""
    n, _, _, b = c
    script = [HELLO, {"set": [0.0] * n}, read(2), read(b + 1), BYE]
    replies = talk(cmd, script)[0] + talk(cmd, [HELLO, {"truth": 1}])[0]
    bad = [r for r in replies if set(r) not in FORMS or not set(strings(r)) <= WORDS]
    return [f"reply carries a name or an unknown field: {json.dumps(r)[:200]}" for r in bad]


@counted
def c5(cmd, c):
    """Budget: a read past B is refused, spends nothing, and the session goes on. Mutants: no budget check; spend
    before the check."""
    b = c[3]
    r = talk(cmd, [HELLO, read(b + 1), read(1), BYE])[0]
    ok = len(r) == 4 and r[1] == REFUSED and r[2].get("spent") == 1 and r[3] == BYE
    return [] if ok else [f"read past the budget then read(1) gave {json.dumps(r[1:])[:200]}"]


def c8(cmd):
    """Quiet failure: `cmd` opens a session whose plant raises before hello. Nothing reaches the channel: no stdout,
    no stderr, exit 0. Mutants: stderr left open to the channel; a nonzero exit status."""
    _, out, err, rc = talk(cmd, [HELLO, BYE])
    quiet = (out, err, rc) == (b"", b"", 0)
    return [] if quiet else [f"stdout {len(out)} B, stderr {len(err)} B, exit {rc}"]
