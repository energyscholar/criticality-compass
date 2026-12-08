"""cli.py - the command line: `compass run --settings F --transport "CMD ..." --run-id ID [--log MODE] --out DIR`;
`compass interpret LOG`; `compass replay LOG`.

Reads  : the settings file, the run id and the transport command from the command line, and the package's own files for the tree hash.
Writes : the run log `<out>/<run-id>.jsonl` (through log.py); one sentence on stderr when the settings are refused. The exit status is
         the terminal's outcome code (0 a navigation terminal, 2 the wire failed, 3 the settings were refused, 4 an internal fault).
Header : H holds the run id; code (the commit git archive fills into _version.py); tree (sha256 over the bytes of the package's .py files
         in sorted path order); transport (sha256 of the command string: the command itself is never logged); settings_sha (sha256 of
         the file's bytes); the parsed settings; and the hello. It holds no host, user or path.
Refusal: settings or a run id refused at parse open no session. Refused settings with a good run id: the log gets one O line and no H.
         A refused run id names no log file, so none is written; the sentence on stderr and the exit status carry the refusal.
Reading: `interpret` prints the log's plain-language rendering (exit 0). `replay` prints its verdict, exit 0 for Same, 1 for a
         Mismatch and 2 for a log that cannot be replayed. Both read the log file's text and hand it to the pure function.
This is the only module that may import a clock; it needs none. Implements the README section "Running". Mining source: none (new).
"""
import argparse, dataclasses, hashlib, pathlib, shlex, sys

from compass import _version, log, navigator, settings
from compass.interpret import interpret
from compass.replay import Mismatch, NotReplayable, Same, replay
from compass.tables import OUTCOME, Refused
from compass.wire.channel import Channel

PACKAGE = pathlib.Path(__file__).resolve().parent
EXIT = dict(OUTCOME)
VERDICT = {Same: 0, Mismatch: 1, NotReplayable: 2}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tree_sha():
    """sha256 over the bytes of every .py file of the package, in sorted path order."""
    h = hashlib.sha256()
    for p in sorted(PACKAGE.rglob("*.py")):
        h.update(p.read_bytes())
    return h.hexdigest()


def refuse(why, mode, rid, out):
    """The parse refusal: one O line in the run's log when the run id names one, and the sentence on stderr."""
    if type(rid) is str:
        log.open_file(mode, pathlib.Path(out) / f"{rid}.jsonl").O("REFUSED_SETTINGS", 0, 0, 0, None, None, None)
    print(why.sentence, file=sys.stderr)
    return EXIT["REFUSED_SETTINGS"]


def run(args):
    text = pathlib.Path(args.settings).read_bytes()
    s, rid = settings.parse(text), settings.run_id(args.run_id)
    mode = args.log or (s.mode if type(s) is settings.Settings else "steps")
    why = [x for x in (rid, s) if type(x) is Refused]
    if why:
        return refuse(why[0], mode, rid, args.out)
    em = log.open_file(mode, pathlib.Path(args.out) / f"{rid}.jsonl")
    head = {"run": rid, "code": _version.__version__, "tree": tree_sha(), "transport": sha(args.transport.encode()),
            "settings_sha": sha(text), "settings": s.block}
    em = dataclasses.replace(em, H=lambda h, emit=em.H: emit({**head, **h}))
    return EXIT[navigator.run(s, Channel.spawn(shlex.split(args.transport)), em)]


def told(args):
    print(interpret(pathlib.Path(args.log).read_text()))
    return 0


def replayed(args):
    verdict = replay(pathlib.Path(args.log).read_text())
    print(verdict)
    return VERDICT[type(verdict)]


def main(argv=None):
    p = argparse.ArgumentParser(prog="compass", description="Steer along a declared dial line using only a plant's sensor replies.")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="run one session against the plant the transport command reaches")
    r.add_argument("--settings", required=True, help="the settings file (TOML)")
    r.add_argument("--transport", required=True, help="the command whose stdin and stdout carry the wire; only its hash is logged")
    r.add_argument("--run-id", required=True, help="the run id: 16 lowercase hex characters")
    r.add_argument("--log", choices=sorted(log.MODES), help="the log mode (default: the settings file's)")
    r.add_argument("--out", required=True, help="the directory the log <run-id>.jsonl is written to")
    sub.add_parser("interpret", help="print the plain-language rendering of a run log").add_argument("log", help="the run log")
    sub.add_parser("replay", help="recompute a run log's decisions from its readings and settings").add_argument("log", help="the run log")
    args = p.parse_args(argv)
    return {"run": run, "interpret": told, "replay": replayed}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
