"""Kernel tests: K-id, K-door, K-nan.

K-id: A and B equal, by repr (signed zeros included), literals recorded from the legacy Python reference of the kernel
(legacy blobs: cc/kernel.py a5cc7c4a0c19e7ec19fa35b4c65ca5a905430ff4, cc/admit.py e27031a31c30e6b1cd73ec2ae91c1885192974b5, tag legacy-5c719ce).
The literals were recorded once by running those two files on the fields below; this test never imports them.
K-door: a cyclic relation is refused at `declare`. K-nan: a non-finite field is a `Refused` value through `admitted`.
"""
import pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from compass import kernel

P = kernel.Provenance.STEERING
PATH9 = [(i + 1, i) for i in range(8)]
# name: (nodes, edges, one component of node values, repr of A, repr of B)
CASES = {
    "path3": (3, [(1, 0), (2, 1)], [[0.5, 2.25, 1.0]], "[[1.75, -1.25]]", "[[1.75, 0.5]]"),
    "path9": (9, PATH9, [[0.3, -0.3, -0.7, -0.8999999999999995, -0.8999999999999997, -0.7, -0.29999999999999877, 0.3000000000000009, 1.1000000000000008]],
              "[[-0.6, -0.39999999999999997, -0.1999999999999995, -2.220446049250313e-16, 0.19999999999999973, 0.4000000000000012, 0.5999999999999996, 0.7999999999999998]]",
              "[[-0.6, -1.0, -0.5999999999999994, -0.19999999999999973, 0.1999999999999995, 0.600000000000001, 1.0000000000000009, 1.3999999999999995]]"),
    "dag": (5, [(1, 0), (2, 0), (3, 1), (3, 2), (4, 3)], [[1.5, -0.25, 0.75, 3.0, 2.0]], "[[-1.75, -0.75, 3.25, 2.25, -1.0]]", "[[-1.75, -0.75, 1.5, 1.5, 4.5]]"),
    "zeros": (3, [(1, 0), (2, 1)], [[-0.0, 1e-300, -0.0]], "[[1e-300, -1e-300]]", "[[1e-300, 0.0]]"),
}


def kid():
    for n, edges, data, a_lit, b_lit in CASES.values():
        rel = kernel.declare(n, edges, [P] * len(edges))
        a = kernel.A(kernel.nodefield(data), rel)
        if repr(a.spatial.tolist()) != a_lit or repr(kernel.B(a, rel).spatial.tolist()) != b_lit:
            return False
    return True


def kdoor():
    try:
        kernel.declare(3, [(0, 1), (1, 2), (2, 0)], [P] * 3)
    except ValueError:
        return True
    return False


def knan():
    return isinstance(kernel.admitted([1, float("nan"), 2]), kernel.Refused) and isinstance(kernel.admitted([1.0, 2.0]), kernel.NodeField)


bad = 0
for name, check in (("K-id", kid), ("K-door", kdoor), ("K-nan", knan)):
    ok = check()
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
