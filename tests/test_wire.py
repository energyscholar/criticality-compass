"""Wire client tests W1-W7, over canned byte streams (no dynamics, no plant): the client reads a fixed list of reply lines and writes to a sink.

W1 four request kinds only. W2 BoxPoint range. W3 zero-byte close. W4 budget refusal. W5 a reply that fits no schema. W6 vendored files pinned by sha256
(literals below: the toolset's three wire files at the commit named in the wire contract's vendoring record). W7 the reply hash.
"""
import hashlib, io, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass.wire import channel as ch, schema

PINS = {"compass/wire/schema.py": "e85a38790f06636d855b729347562e86b0baae34b14c35d4e883d2a595a74f93",
        "tests/conformance.py": "4db9b406e93a8ab9f963d1e15ec9faee1f55403f6330c400d147d6fcedef7cd9",
        "docs/wire-contract.md": "3d888c12545ecbf2e6e208e1defd0d45e09a2e8dceeb1d2e09a2151a4dc1595a"}
HELLO = schema.hello(2, 1, 3, 100)
Y = schema.y([[0.5, 1.5, 2.5]] * 4, 4)
BP = ch.BoxPoint(512, 1024, (-1.0, -1.0), (1.0, -1.0))


def session(replies, calls):
    """Run `calls(channel)` over the canned reply lines; return (channel, the request lines written)."""
    sink = io.BytesIO()
    c = ch.Channel(io.BytesIO(b"".join(replies)), sink)
    calls(c)
    return c, sink.getvalue().splitlines()


def w1():
    _, lines = session([HELLO, schema.OK, Y, schema.BYE], lambda c: (c.hello(), c.set(BP), c.read(4, [(0, 1, 1.0)]), c.bye()))
    kinds = [schema.parse(x, 2, 1)[0] for x in lines]
    return set(ch.REQ) == {"hello", "set", "read", "bye"} and kinds == ["hello", "set", "read", "bye"]


def w2():
    bad = 0
    for t in (-1, 1025):
        try:
            ch.BoxPoint(t, 1024, (-1.0,), (1.0,))
        except ValueError:
            bad += 1
    try:
        ch.BoxPoint(0, 1024, (-1.0,), (1.5,))
    except ValueError:
        bad += 1
    us = [u for t in range(1025) for u in ch.BoxPoint(t, 1024, (-1.0,), (1.0,)).u()]
    return bad == 3 and all(-1.0 <= u <= 1.0 for u in us) and us[0] == -1.0 and us[-1] == 1.0


def w3():
    out = []
    c, lines = session([], lambda c: out.extend([c.hello(), c.bye()]))
    return out == [ch.PlantAbsent(), ch.PlantAbsent()] and lines == [b'{"hello":1}']


def w4():
    out = []
    c, lines = session([HELLO, schema.OK, schema.REFUSED, schema.BYE], lambda c: out.extend([c.hello(), c.set(BP), c.read(500), c.read(1), c.bye()]))
    reads = [x for x in lines if b'"read"' in x]
    return out[2] == out[3] == ch.BudgetRefused() and len(reads) == 1 and lines[-1] == b'{"bye":1}' and out[4] == ch.Bye()


def w5():
    bad = [b'{"ok":2}\n', b'{"ok":true}\n', b'{"y":"x","spent":1}\n', b'{"surprise":1}\n', b"not json\n", b'{"ok":1}', b'{"y":[[NaN]],"spent":1}\n',
           b'{"refused":"other"}\n', b"[1]\n", b'{"contract":1,"dials":1,"actuators":1,"sensors":1,"budget":1}\n']
    good = [ch.typed(x) for x in (schema.OK, schema.BYE, schema.REFUSED, HELLO, Y)]
    return all(ch.typed(x) == ch.Malformed() for x in bad) and good[3] == ch.Hello(2, 1, 3, 100) and good[4].spent == 4


def w6():
    return all(hashlib.sha256((ROOT / p).read_bytes()).hexdigest() == h for p, h in PINS.items())


def w7():
    replies = [HELLO, schema.OK, Y, schema.BYE]
    c, lines = session(replies, lambda c: (c.hello(), c.set(BP), c.read(4), c.bye()))
    return c.reply_sha256() == hashlib.sha256(b"".join(replies)).hexdigest() != hashlib.sha256(b"".join(x + b"\n" for x in lines)).hexdigest()


bad = 0
for name, check in (("W1", w1), ("W2", w2), ("W3", w3), ("W4", w4), ("W5", w5), ("W6", w6), ("W7", w7)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
