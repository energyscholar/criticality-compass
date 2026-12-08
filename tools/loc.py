"""The code-line counter: lines holding a token that is not a comment, not a docstring and not layout.

Reads  : every .py file under compass/ and tests/ of the tree given as argv[1] (default: this tree), and tests/mutants.toml.
Writes : stdout only (tests/conformance.py is vendored and not counted). One `compass/<module> N` line per module, then `compass total N`, `tests total N`, and `mutant rows N`.
Source : the budget table of the README; `tests/test_packaging.py` (X-loc) imports `count` and `modules`.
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


def modules(root):
    """Map each compass/ module path (relative, posix) to its code-line count."""
    return {str(p.relative_to(root)): count(p) for p in sorted(pathlib.Path(root, "compass").rglob("*.py"))}


if __name__ == "__main__":
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent)
    mods = modules(root)
    print(*(f"{k} {v}" for k, v in mods.items()), sep="\n")
    print("compass total", sum(mods.values()))
    print("tests total", sum(count(p) for p in sorted(root.joinpath("tests").glob("*.py")) if p.name != "conformance.py"))
    print("mutant rows", root.joinpath("tests/mutants.toml").read_text().count("[[mutant]]"))
