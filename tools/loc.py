"""The counter: branch sites of a module, counted from its syntax tree, and the code lines as information.

Branches: 1 for each `if`, conditional expression, `while`, `except` clause and `match` case, 1 for each `if` of a comprehension, and
          (operands - 1) for each `and` / `or` chain. A cap on this number cannot be met by packing code into fewer lines.
Disguised: a branch written as data: a dict literal whose keys are all among True, False and None (`{True: a, False: b}[c]`), and a tuple
          or list literal subscripted by anything but a constant or a slice (`(a, b)[c]`). Each counts 1; the cap for it is 0.
Reads  : every .py file under compass/ and tests/ of the tree given as argv[1] (default: this tree), and tests/mutants.toml.
Writes : stdout only (tests/conformance.py is vendored and not counted). One `compass/<module> BRANCHES DISGUISED LINES` line per module, then
         the totals, `tests total N` (code lines), and `mutant rows N`.
Source : the budget table of the README; `tests/test_packaging.py` (X-branch) imports `branches`, `disguised` and `modules`.
"""
import ast, io, pathlib, sys, tokenize

LAYOUT = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER, tokenize.ENCODING}


def count(path):
    """Number of lines of `path` that hold at least one code token (docstring statements excluded)."""
    text = pathlib.Path(path).read_text()
    doc = {n.lineno for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
    lines = set()
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type not in LAYOUT and t.start[0] not in doc:
            lines.update(range(t.start[0], t.end[0] + 1))
    return len(lines)


def _walk(path):
    return list(ast.walk(ast.parse(pathlib.Path(path).read_text())))


def branches(path):
    """Branch sites of `path`: if, if-expression, while, except clause, match case, each comprehension `if`, and operands - 1 per and/or."""
    nodes = _walk(path)
    return (sum(isinstance(n, (ast.If, ast.IfExp, ast.While, ast.ExceptHandler, ast.match_case)) for n in nodes)
            + sum(len(c.ifs) for c in nodes if isinstance(c, ast.comprehension)) + sum(len(b.values) - 1 for b in nodes if isinstance(b, ast.BoolOp)))


def _flag(n):
    """1 when node `n` is a disguised branch: a dict keyed only by True, False or None, or a tuple or list indexed by a non-constant."""
    keyed = isinstance(n, ast.Dict) and n.keys and all(isinstance(k, ast.Constant) and (k.value is None or isinstance(k.value, bool)) for k in n.keys)
    indexed = isinstance(n, ast.Subscript) and isinstance(n.value, (ast.Tuple, ast.List)) and not isinstance(n.slice, (ast.Constant, ast.Slice))
    return int(bool(keyed or indexed))


def disguised(path):
    """Disguised branch sites of `path`: see the module docstring."""
    return sum(_flag(n) for n in _walk(path))


def modules(root):
    """Map each compass/ module path (relative, posix) to its branch count."""
    return {str(p.relative_to(root)): branches(p) for p in sorted(pathlib.Path(root, "compass").rglob("*.py"))}


if __name__ == "__main__":
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent)
    files = sorted(root.joinpath("compass").rglob("*.py")) + [root / "tools/nearness.py", root / "tools/nullshare.py", root / "tools/track.py"]
    rows = [(str(f.relative_to(root)), branches(f), disguised(f), count(f)) for f in files]
    print("module branches disguised lines")
    print(*(" ".join(map(str, r)) for r in rows), sep="\n")
    print("total", *(sum(r[i] for r in rows) for i in (1, 2, 3)))
    print("tests total", sum(count(p) for p in sorted(root.joinpath("tests").glob("*.py")) if p.name != "conformance.py"))
    print("mutant rows", root.joinpath("tests/mutants.toml").read_text().count("[[mutant]]"))
