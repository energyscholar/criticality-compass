"""Mutant runner. For each row of tests/mutants.toml: copy compass/, tests/, tools/, docs/, settings/ and pyproject.toml (when present) to a temp dir, replace `old` by `new`
in `file`, run the named test scripts, and expect RED. An absent `old` is BROKEN (the row is stale); a green run is SURVIVED.
`--self` runs two built-in rows on a one-file tree: an absent `old` must report BROKEN and an identity replacement SURVIVED.
Exit 0 only when every row is RED (or, with --self, when both reports are as expected)."""
import pathlib, shutil, subprocess, sys, tempfile, tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def run_row(row, root):
    """Verdict for one row against the tree at `root`: RED, SURVIVED or BROKEN."""
    with tempfile.TemporaryDirectory() as tmp:
        for d in ("compass", "tests", "tools", "docs", "settings"):
            if (root / d).is_dir():
                shutil.copytree(root / d, pathlib.Path(tmp, d), ignore=shutil.ignore_patterns("__pycache__"))
        if (root / "pyproject.toml").is_file():
            shutil.copy(root / "pyproject.toml", tmp)
        f = pathlib.Path(tmp, row["file"])
        text = f.read_text()
        if row["old"] not in text:
            return "BROKEN"
        f.write_text(text.replace(row["old"], row["new"], 1))
        return "RED" if any(subprocess.run([sys.executable, t], cwd=tmp, capture_output=True).returncode for t in row["tests"]) else "SURVIVED"


def self_check():
    """The two rows --self promises, on a throwaway one-file tree with one always-green test."""
    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)
        (t / "compass").mkdir(); (t / "tests").mkdir()
        (t / "compass/m.py").write_text("X = 1\n"); (t / "tests/ok.py").write_text("print('ok')\n")
        base = {"file": "compass/m.py", "tests": ["tests/ok.py"]}
        got = [run_row({**base, "old": "ABSENT", "new": "Y"}, t), run_row({**base, "old": "X = 1", "new": "X = 1"}, t)]
    print("self:", got)
    return got == ["BROKEN", "SURVIVED"]


if __name__ == "__main__":
    if "--self" in sys.argv:
        sys.exit(0 if self_check() else 1)
    rows = tomllib.loads((ROOT / "tests/mutants.toml").read_text())["mutant"]
    verdicts = {r["name"]: run_row(r, ROOT) for r in rows}
    print(*(f"{v} {n}" for n, v in verdicts.items()), sep="\n")
    sys.exit(0 if all(v == "RED" for v in verdicts.values()) else 1)
