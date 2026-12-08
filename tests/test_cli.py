"""CLI test C-out: `run --out DIR` creates DIR when it is missing, on every path that opens the log.

Each case calls compass.cli.main in-process with --out <tempdir>/missing, a directory that does not exist. The transport is `true`, which
closes at once. Cases: the session path (exit 2 and a log file); refused settings with a good run id (exit 3 and a log of one O line); a
bad run id (exit 3, and the directory is still absent: a refused run id names no log file).
Reads  : tests/navigator.toml. Writes: `ok NAME` / `FAIL NAME` lines; exit 1 on any FAIL.
"""
import contextlib, io, json, os, pathlib, sys, tempfile, threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from compass import cli

GOOD, BAD = "0123456789abcdef", "BAD"


def case(settings, rid):
    """(exit status, the directory's file names or None when it is absent, the log's text) of one run into a missing directory."""
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp, "missing")
        with contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["run", "--settings", str(settings), "--transport", "true", "--run-id", rid, "--out", str(out)])
        names = sorted(p.name for p in out.iterdir()) if out.is_dir() else None
        return code, names, (out / f"{rid}.jsonl").read_text() if names else ""


def c_out():
    with tempfile.TemporaryDirectory() as tmp:
        refused = pathlib.Path(tmp, "bad.toml")
        refused.write_text("not toml")
        session, held, nothing = case(ROOT / "tests/navigator.toml", GOOD), case(refused, GOOD), case(refused, BAD)
    one_o = [json.loads(x)[0] for x in held[2].splitlines()] == ["O"]
    return session[:2] == (2, [f"{GOOD}.jsonl"]) and held[:2] == (3, [f"{GOOD}.jsonl"]) and one_o and nothing == (3, None, "")


def ran(out, *extra):
    """(exit status, stderr text) of a PLANT_ABSENT session into `out`."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        code = cli.main(["run", "--settings", str(ROOT / "tests/navigator.toml"), "--transport", "true", "--run-id", GOOD, "--out", str(out), *extra])
    return code, err.getvalue()


def c_end():
    with tempfile.TemporaryDirectory() as tmp:
        line = f"compass: PLANT_ABSENT steps=0 reads=0 samples=0 bracket=none log={tmp}/a/{GOOD}.jsonl\n"
        quiet = f"compass: PLANT_ABSENT steps=0 reads=0 samples=0 bracket=none log={tmp}/b/{GOOD}.jsonl\n"
        return ran(pathlib.Path(tmp, "a")) == (2, line) and ran(pathlib.Path(tmp, "b"), "--log", "quiet") == (2, quiet)


def seen(*argv):
    """(exit status, stdout, stderr) of cli.main(argv)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def c_nofile():
    with tempfile.TemporaryDirectory() as tmp:
        gone, folder, gz, fifo = (str(pathlib.Path(tmp, n)) for n in ("gone", "dir", "gz", "fifo"))
        os.mkdir(folder)
        pathlib.Path(gz).write_bytes(b"\x1f\x8b\x08\x00\xff\n")
        ran(pathlib.Path(tmp, "o"))
        real = pathlib.Path(tmp, "o", f"{GOOD}.jsonl")
        os.mkfifo(fifo)
        threading.Thread(target=lambda: pathlib.Path(fifo).write_text(real.read_text()), daemon=True).start()
        fifo_verdict = seen("replay", fifo)
        checks = [seen("replay", gone) == (2, "NotReplayable(mode='no-file')\n", ""),
                  seen("interpret", gone) == (2, "", f"no log at {gone}\n"),
                  seen("replay", folder)[0] == 2 and seen("interpret", folder)[0] == 2,
                  seen("replay", gz) == (2, "NotReplayable(mode='not-a-log')\n", ""),
                  seen("interpret", gz)[0] == 0,
                  fifo_verdict == seen("replay", str(real)) != seen("replay", gone)]
    return all(checks)


bad = 0
for name, check in (("C-out", c_out), ("C-end", c_end), ("C-nofile", c_nofile)):
    try:
        ok = check()
    except Exception as e:
        ok = False
        print("  error:", type(e).__name__, e)
    bad += not ok
    print(("ok " if ok else "FAIL ") + name)
sys.exit(1 if bad else 0)
