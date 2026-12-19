# Criticality Compass

A small instrument that steers along one dial line of a system it cannot see, using only that system's sensor replies.

The terms, as this README uses them:

- **Plant:** the system being steered. It might be a simulator or a real machine. The instrument never sees its state, its parameters or its truth. It only sets dials, reads sensors and spends a sample budget, over the wire contract (`docs/wire-contract.md`).
- **Dial:** one control input of the plant, set as a box coordinate in [-1, 1].
- **Line:** a declared straight segment through the dial box, from corner `a` to corner `b`, cut into integer ticks 0..T. The instrument moves only along this line (and, when one is declared, along a follow axis on one more dial).
- **Onset:** the point on the line where the plant's response slows the most, seen as a peak in a slowing reading (larger = slower). The instrument looks for that peak, brackets it and holds it.
- **Probe:** one measurement at one tick: set the dials, then take `n_rep` pairs of reads (a settle read and a measure read), giving a reading `v` and its standard error `e`.
- **Terminal:** the named way a session ends. Every session ends in exactly one terminal, and the terminal decides the exit status.

The instrument has three states, named in the code FIND, OFFSET and HOLD. FIND scans the whole line for a peak. OFFSET is one extra scan, run when FIND's peak is wider than one bracket. HOLD keeps the peak centred with three probes per decision. Following is not a state: it is an effect of HOLD steps, which move the follow dial one step after enough consecutive stays.

## Install

Clone this repository, then `pip install .` from its root. It needs Python 3.11 or later, and numpy (`>=2.0,<3`) and scipy (`>=1.10,<2`, for the kicked ring-down reader's filter) are its only dependencies (`pyproject.toml`). The install provides the `compass` command; `python3 -m compass.cli` also works from a clone.

`compass/_version.py` holds the literal `$Format:%H$` until `git archive` fills in the commit (`.gitattributes` marks it `export-subst`). A log written from a plain clone therefore records that literal in its header's `code` field. The `tree` field (a sha256 over the package's `.py` files) identifies the code in either case.

## Running

Three commands, each given here as the installed `compass` command; from the root of a clone, `python3 -m compass.cli` takes the same arguments.

```
compass run --settings FILE --transport "CMD ..." --run-id ID [--log MODE] --out DIR
compass interpret LOG
compass replay LOG
```

`run` runs one session against the plant the transport command reaches:

- `--settings FILE`: the settings file (TOML; see Settings).
- `--transport "CMD ..."`: any command whose stdin and stdout reach a plant that speaks the wire contract, for example `--transport "ssh PLANT_HOST"`. The string is split shell-style and spawned with its stdin and stdout piped. Only its sha256 is logged, never the command itself.
- `--run-id ID`: 16 lowercase hex characters. Anything else is refused.
- `--log MODE`: `quiet`, `steps`, `io` or `trace` (see Log modes). The default is the settings file's `[log] mode`.
- `--out DIR`: the directory the log `DIR/<run-id>.jsonl` is written to. It is created if it is missing. The file is opened for append.

In the deployment, the instrument host and the plant host are two separate machines. The instrument runs on its own host and reaches the plant host only through the transport. Everything the plant knows about its own truth stays on the plant host, where a separate scorer reads it after the session.

The exit status of `run` is the terminal's outcome code (`OUTCOME` in `compass/tables.py`):

| exit | meaning | terminals |
|---|---|---|
| 0 | the instrument ran, and the terminal is its result | `HORIZON`, `NO_ONSET`, `CANT_TELL`, `LOST`, `BOX_EDGE`, `LINE_END` |
| 2 | the wire failed | `WIRE_MALFORMED`, `PLANT_ABSENT` |
| 3 | the settings or the run id were refused | `REFUSED_SETTINGS` |
| 4 | an internal fault: a table cell that real readings cannot reach | `INTERNAL` |

When a session writes its O record, `run` prints one end line on stderr, in every log mode, in key=value form: `compass: TERMINAL steps=N reads=N samples=N bracket=LO..HI log=PATH` (`bracket=none` when no bracket was reported). stdout stays empty.

Refused settings or a refused run id open no session, and one sentence on stderr says why. With refused settings and a good run id, the log gets one O record and no header. A refused run id names no log file, so none is written. A log path that is missing or a directory is refused: `interpret` prints `no log at PATH` on stderr and `replay` prints `NotReplayable(mode='no-file')`, both exit 2; any other path (a pipe, `<(zcat LOG.gz)`) is read, undecodable bytes replaced. `interpret LOG` prints the log's plain-language rendering and exits 0 (see The interpreter). `replay LOG` prints its verdict and exits 0 for `Same()`, 1 for `Mismatch(step=..., field=...)` and 2 for `NotReplayable(mode=...)` (see Replay).

A local example that needs no plant: `--transport "true"` closes at once, so the session ends `PLANT_ABSENT` with exit 2. The fixture logs in trace mode, so the log holds the hello request, its empty reply and the O record, with no header. Stderr shows `compass: PLANT_ABSENT steps=0 reads=0 samples=0 bracket=none log=/tmp/compass-out/0123456789abcdef.jsonl`.

```
compass run --settings tests/navigator.toml --transport "true" --run-id 0123456789abcdef --out /tmp/compass-out
compass interpret /tmp/compass-out/0123456789abcdef.jsonl
```

## Settings

A settings file is TOML with the tables `[line]`, `[follow]`, `[find]`, `[hold]`, `[read]`, `[budget]`, `[log]` and `[M]` (`compass/settings.py`). Every key is required except the ones with a default, `[follow] dial` and `[follow] steps`, and no other key or table may appear. A file that breaks any rule is refused (`REFUSED_SETTINGS`, exit 3) with one sentence naming what is wrong; nothing in the parse raises.

| key | type and rule | default |
|---|---|---|
| `line.T` | int ≥ 64, a multiple of 64 (so d = T/16, d/2 and g = T/g_div are whole ticks) | none |
| `line.a`, `line.b` | the two corners: lists of numbers, one per dial, the same length | none |
| `line.primary` | int ≥ 0, a dial of the line; unless `null_check`, its coordinate strictly increases from `a` to `b` | none |
| `line.null_check` | bool. True: the corners must be equal (see Null check) | `false` |
| `follow.dial` | optional int ≥ 0, a dial of the line: the follow axis | absent |
| `follow.steps` | optional int, 1 to 1024, needs `follow.dial`: J, the number of follow steps along the axis | `16` |
| `find.scan_points` | must be 17 (fixed by the instrument) | none |
| `find.several` | optional, `"end"` or `"span"`: what a level scan does with more than one candidate (see Level HOLD) | `"end"` |
| `hold.move` | int ≥ 1: ticks per HOLD move | none |
| `hold.L` | int ≥ 1: the L-th consecutive streak step is `LOST` | none |
| `hold.S` | int ≥ 1: S consecutive stays make one follow step | none |
| `hold.flat_advances_streak` | bool: whether a `flat` call advances the streak | `true` |
| `hold.g_div` | 16 or 32: HOLD reads at the centre ± T // g_div (16 is the FIND edge d) | `32` |
| `hold.margin` | int ≥ 0: after an escalation in a scan, HOLD starts this many ticks below the last quiet scan tick; after an escalation in a level HOLD (primed or not), HOLD re-enters this many ticks below the tick that tipped | `64` |
| `hold.target` | optional finite number: a level HOLD's target reading (see Phases) | absent |
| `hold.tolerance` | optional number > 0: the level band's half-width, in the reading's units | absent |
| `hold.direction` | optional int, 1 or -1: the sign with which the reading changes as the tick rises | absent |
| `hold.prime` | optional int 0..T: a level HOLD starts at this tick, with no FIND | absent |
| `read.w` | int ≥ 2: the measure-read window, a multiple of `n_kicks + 1` | none |
| `read.w_settle` | int ≥ 1: the settle-read window | none |
| `read.n_kicks` | int ≥ 1: kicks per measure read (used by the response reader) | none |
| `read.amp` | finite number with \|amp\| ≤ 1: the kick amplitude | none |
| `budget.min_hold` | int ≥ 10 (see Budget viability) | `10` |
| `budget.min_follow` | int ≥ 2 (see Budget viability) | `2` |
| `log.mode` | one of `quiet`, `steps`, `io`, `trace` | `steps` |

`hold.target`, `hold.tolerance` and `hold.direction` are declared together or not at all, `hold.prime` only with them, and a null-check line declares none. A file whose rows are raw samples (`[M] across_sensors = "one-stream-frames"`) must log in `quiet` or `steps` mode.

Every corner, and with a follow axis both ends of the follow path, must lie in the box [-1, 1]; with a follow axis this holds only when the follow dial's coordinate is -1 at both corners. `[M]` is the declaration; its keys are listed under Origin declaration and M.

The test fixture `tests/navigator.toml` is a complete example, a one-dial line read by the fluct reader. It is quoted here without the nine fixed `[M]` words, which are listed under Origin declaration and M:

```toml
[line]
T = 1024
a = [-1.0]
b = [1.0]
primary = 0
null_check = false

[find]
scan_points = 17

[hold]
move = 16
L = 4
S = 4
flat_advances_streak = true

[read]
w = 10
w_settle = 2
n_kicks = 4
amp = 0.5

[budget]
min_hold = 10
min_follow = 2

[log]
mode = "trace"

[M]
n_rep = 3
reduce = { fluct = "variance" }
resolution = { z = 2.0 }          # or { confidence = 0.95 }, exactly one of the two
selection = { find = "largest-min-abs-A" }
keeps = { reduce = "k", across_sensors = "k", across_reps = "k", class = "k" }
discards = { reduce = "d", across_sensors = "d", across_reps = "d", class = "d" }
```

The settings files in the tree:

| File | What it is |
|---|---|
| `settings/shakedown/v1/*.toml` | the ten shakedown settings, one per world class (`at`, `at-drift`, `at-ising`, `dhopf-d0`, `dhopf-d1`, `fhn`, `null-fluct`, `null-memory`, `null-response`, `pitchfork`); the ship script and the bench use them |
| `settings/shakedown/v16/howl.toml` | the howl: the kicked peak-search reader, the escalation reading band-limited to the reader's own band, a level HOLD with no prime and no follow axis (every run starts with the 17-point level scan), and the steps log |
| `settings/nearness/howl-v16.toml` | the howl's nearness declaration (see Nearness readout); it is not a settings file |
| `settings/queue/v6/queue.toml` | the queue settings: the steadiness reader and a level HOLD, with `find.several = "span"` |
| `settings/queue/v2/queue-rig.toml` | the queue settings for the rig |
| `settings/video/v1/video.toml` | the video-feedback loop settings: the response reader and a level HOLD |

Earlier versions are in the git history. A log carries its own settings block, so replay needs no settings file. A log written by an older version of the code may replay as a mismatch; its header's `tree` identifies the code that wrote it.

## Positions and the line

The instrument never sends a free dial vector. Every `set` is built from a `BoxPoint` (`compass/wire/channel.py`): an integer tick 0..T on the line from `a` to `b`, and an integer follow index j in 0..J. Its dial vector is

```
u = a + (tick / T) (b - a) + (j / J) f
```

With no follow axis, J = 1 and f = 0. With a follow axis, J = `follow.steps` (default 16, `FOLLOW_STEPS`) and f is +2 on the follow dial and 0 elsewhere, so each follow step moves that dial 1/J of its axis, from -1 toward +1. A `BoxPoint` whose corners or follow ends leave [-1, 1] cannot be built, so a value outside the box cannot be sent.

FIND probes the ticks `0, d, ..., 16d` (d = T/16). OFFSET probes `d/2 + i d` for i = 0..15. HOLD probes `(c - g, c, c + g)` around its centre c (a level HOLD probes c alone), with g = T // g_div (`hold.g_div`, 32 unless declared; the v3 and v4 files declare 16, so g = d and a HOLD bracket is 2d wide).

## Budget viability

After the plant's hello and before any `set`, the settings are checked against the plant (`settings.ready`):

- the line has as many dials as the plant;
- the run fits the budget: `(34 + 3 N_min) n_rep (w + w_settle) <= budget`, where N_min is `min_hold`, or with a follow axis `max(min_hold, (min_follow + 1) S)`; with a level HOLD the factor `34 + 3 N_min` is `17 + N_min` (one scan of 17, one probe per step), and `N_min` alone when a prime skips the scan;
- the reader's own words fit one kick segment of `w / (n_kicks + 1)` rows of m samples (kicked_ringdown: the band below the Nyquist frequency, the fit window and the floor span inside the segment; kicked_peak: the band about any peak in the search range inside (0 Hz, Nyquist), the width less than the search span, the fit window and the floor span inside the segment);
- the reader can be served: the response and kicked ring-down readers need at least one actuator.

A failure ends the session as `REFUSED_SETTINGS` (exit 3), with the header already logged.

## Phases

The navigator (`compass/navigator.py`) is a pure step `decide(state, cells)` over two generated tables, the call table and the phase table (`compass/tables.py`), and one I/O loop around it.

- **FIND** reads 17 probes and forms one path over them; each edge's A is the later probe's reading minus the earlier one's, classed `SIG+`, `UNRES` or `SIG-`. Dropping the `UNRES` edges, each adjacent (`SIG+`, `SIG-`) pair is a candidate peak; the candidate whose smaller |A| of its two flanks is largest is selected (`selection.find = "largest-min-abs-A"`). A span of exactly 2d is the bracket, and HOLD starts at its midpoint. A wider span runs OFFSET. With no candidate the end depends on the scan: every edge resolved (no `UNRES`) ends in `NO_ONSET`; some edge `UNRES` (a peak may be hidden in it) ends in `CANT_TELL`; a refused reading ends in `CANT_TELL`.
- **OFFSET** reads 16 probes between the FIND ticks and pairs edges as FIND does, dropping UNRES, and its candidate at any width starts HOLD at its midpoint. OFFSET is entered only after FIND resolved a rise and a fall, so an OFFSET scan with no candidate (resolved or not), or with a refused reading, disagrees with the first scan and ends in `CANT_TELL`.
- **Escalation.** A plant can also go critical by tipping: its sensor runs away and stays there (a sustained run), instead of slowing to a peak. With the escalation reading declared (`[M] escalate`, see Readers), every measure read is checked; the first one that tipped ends its probe (no more reads are taken there) and the decision's probes. In FIND or OFFSET it is the onset: the onset lies between the scan tick one step d below the tipped probe (the last quiet tick) and the tipped probe, which are the reported bracket, and HOLD starts `hold.margin` ticks below the last quiet tick (`BOX_EDGE` when that triple would leave the line). In HOLD the escalation is counted (the S record says `escalation`). In the peak HOLD it is answered by a new FIND from tick 0 at the same follow index, which stops at the next tip, then HOLD again; in a level HOLD (a reference declared, with or without `hold.prime`), by HOLD again `hold.margin` ticks below the tick that tipped, the onset lying above it as in a scan (`BOX_EDGE` when that tick would leave the line); the prime is the first entry only, and a scan never climbs up through the onset. Undeclared, no read tips, and the peak path is the only one.
- **HOLD** reads the triple, looks its cell up in the call table and applies the phase table's effect. `raise` and `lower` move the centre by `move` ticks; `stay` keeps it; `no-signal` (and `flat`, when `flat_advances_streak` is true) advances the streak, and the L-th consecutive streak step ends in `LOST`. With `flat_advances_streak` false, `flat` holds the streak without advancing or resetting it. With a follow axis, the S-th consecutive stay is a follow step: the follow index rises by one and HOLD resumes at the same centre.

- **Level HOLD.** With `hold.target`, `hold.tolerance` and `hold.direction` declared, HOLD keeps the reading in a band instead of at a peak. Each step reads one probe at the centre, and `steering.level` classes it against the declared target. A level HOLD compares one reading with a declared reference; it declares no relation and evaluates no kernel operator, and its K record holds the reading minus the target. The interval [gap - z e, gap + z e] lies inside ± tolerance (`inside`: stay), wholly above it (`above`), wholly below it (`below`), or across an edge (`overlap`: the call `flat`, which with `flat_advances_streak = false` holds the no-signal streak, neither advancing nor resetting it, and breaks the stay run; a non-finite reading is not evaluated: no-signal). With direction 1 (the reading rises with tick) `below` raises and `above` lowers; with -1 the reverse. A level scan (no prime) classes its 17 probes the same way and drops the probes it could not evaluate: over the rest, exactly one in-band run, or one crossing of adjacent probes in the declared direction, is the span HOLD starts at; several ends in `NO_ONSET` under `find.several = "end"` (the default), while under `"span"` the span runs from the smallest lower tick to the largest upper tick of all the candidates, in-band runs and crossings alike, and HOLD starts at its midpoint (the span says where HOLD starts, not where the onset is; with the onset within about one scan step of the top of the line, most of the claims it adds are wrong, so the expected limit must be kept away from the top); none ends in `NO_ONSET` when every probe was evaluated and in `CANT_TELL` (the scan event `refused`) when one was not. With `hold.prime` there is no scan: HOLD starts at the prime.

The phase table is generated from L, S, the flag and the axis kind, and checked to be total and unique over every (state, event) pair (test T2).

## The probe

A probe at one tick (`readers.py`, `navigator._probe`): one `set`, then n_rep times a settle read of `w_settle` samples (empty drive, logged, never steering) and a measure read of `w` samples carrying the reader's drive. Each measure read gives one reading. `probe` is the one place the n_rep readings become (v, e): v is their mean, and e is their sample standard deviation (ddof 1) divided by sqrt(n_rep). A non-finite reading makes v non-finite, and the kernel door then refuses the whole decision as `NOT_EVALUATED`.

## Terminals

Ten terminals (`TERMINALS` in `compass/tables.py`), each with one sentence in the interpreter:

- `HORIZON`: the plant refused a read for budget.
- `NO_ONSET`: a FIND scan resolved every edge and found no rise followed by a fall: no peak between the first and last probe at this spacing. The reading was still rising toward an end of the line, so a peak at or beyond an end is not excluded; it does not mean "not critical".
- `CANT_TELL`: the instrument could not tell: a scan left some edges unresolved and resolved no peak among the rest, a reading in the scan could not be evaluated, or the offset scan did not confirm the first scan's peak. A level scan that resolved no edge (no candidate, and a probe it could not evaluate) says `CANT_TELL`, never `NO_ONSET`.
- `LOST`: L consecutive HOLD steps found no signal (or were flat, when flat advances the streak).
- `BOX_EDGE`: the next HOLD triple would have left 0..T; the centre is unchanged. After an escalation in a scan: the plant tipped so near tick 0 that the hold below it would leave the line.
- `LINE_END`: a follow step would pass the end of the follow axis.
- `WIRE_MALFORMED`: the plant sent a reply the wire contract does not allow, or an unrequested bye.
- `PLANT_ABSENT`: the transport closed without a reply.
- `REFUSED_SETTINGS`: the settings or run id were refused at parse, or the settings do not fit this plant.
- `INTERNAL`: a table cell that real readings cannot reach (an `UNREACHABLE` call).

Every terminal except a lost transport sends one `bye`. The O record carries the reply hash taken after it.

## Readers

A reader turns one measure read's window (w samples of m sensors) into one slowing reading, larger = slower (`compass/readers.py`). Each reduces every sensor's window first, then takes the mean across sensors (steadiness takes the smallest). The settings choose one with `[M] reduce.<reader>`.

| reader | `[M]` words | reading | drive |
|---|---|---|---|
| `fluct` | `reduce.fluct = "variance"` | the population variance of each sensor's window | none |
| `memory` | `reduce.memory = "lag1-autocorrelation"` | the lag-one autocorrelation of each sensor's window | none |
| `steadiness` | `reduce.steadiness = "squared-mean-over-mean-square"`, `across_sensors = "min-after-reduce"` | the squared mean over the mean square of each sensor's window, the smallest across sensors | none |
| `response` | `reduce.response = "negative-recovery-rate"`, `drive = "all-actuators"` | minus the recovery rate of the kick-triggered average | kicks |
| `kicked_ringdown` | `reduce.kicked_ringdown = "ringdown-envelope-decay"`, `drive = "all-actuators"`, `across_sensors = "one-stream-frames"`, `escalate.row = "rms"`, `kicked = { band, rate, order, floor, fit }` | -K, minus the kicked ring-down damping (1/s) of one band | kicks |
| `kicked_peak` | `reduce.kicked_peak = "ringdown-envelope-decay-at-peak"`, `drive = "all-actuators"`, `across_sensors = "one-stream-frames"`, `escalate.row = "rms"` or `"peak-band-rms"` (the settings choose), `kicked = { search, width, rate, order, floor, fit }` | -K of the band `width` Hz wide about the read's own largest spectral peak inside `search` | kicks |

The steadiness reader is a level reading for a level HOLD, not a slowing reading with a peak. It lies in [0, 1] and has no unit: a sensor held at one level reads 1, and a one-signed sensor that keeps returning to zero reads low. For a finite queue in its stationary state it is at most 1/2 below balance (a geometric law), tends to 3/4 at balance (a uniform law, large buffer) and tends to 1 above it. A window much shorter than the queue's relaxation time reads higher than the stationary value.

The response reader places `n_kicks` kicks at `t_j = (j + 1) w / (n_kicks + 1)`, each driving all k actuators at once at amplitude `amp`. It takes the baseline from the same read's samples before the first kick, averages the response over the kicks, fits the least-squares decay factor phi, and reads `log(phi)`. The kicked ring-down reader reads frame rows: each row is m consecutive raw samples of one microphone, and the read, in row order, is one stream sampled at `kicked.rate`. It band-passes the stream (Butterworth of `kicked.order`, `kicked.band` Hz, forward and back), takes the Hilbert envelope power, averages it over the kicks (each kick's segment is the kick gap long), subtracts the floor (the median of the segment's last `kicked.floor` s) and fits the least-squares slope of the log over `kicked.fit` = [s0, s1) s; K is minus half that slope, and the reading is -K. An excess at or below the floor gives a non-finite reading. The band, rate, order, floor span and fit window are the system's declared world model, a settings word with no default. The kicked peak reader is the same reduction with the band measured from each read instead of stored: the band is the `kicked.width` Hz about the frequency of the largest Hann-windowed rfft power of the whole read inside `kicked.search` = [lo, hi] Hz (`readers.peak_band`), so a mode that moves between reads is followed; nothing is carried from one read to the next.

The escalation reading (`readers.tipped`) is separate from the slowing reading and optional: `[M] escalate = { level, rows }` with `keeps.escalate` and `discards.escalate`, all four or none, and optionally `escalate.row`, `"mean"` (the default), `"rms"` or `"peak-band-rms"`. A measure read has tipped when `rows` consecutive rows of its window, each the row's mean across sensors (or its rms, for frame rows; or, for `"peak-band-rms"`, the rms of the row after the whole read is band-limited to the reader's own band, the `width` Hz about the read's largest peak inside `search`, so a broadband event outside that band does not count), are above `level`. A row reading names the reader words it needs, and the settings refuse it under a reader without them. It is checked on measure reads only (a settle read never steers).

A window a reader cannot fit (a constant window for memory, a window of zeros for steadiness, phi ≤ 0 for response, no excess over the floor for kicked_ringdown and kicked_peak) gives a non-finite reading. That reading is refused at the kernel door (a level HOLD does not evaluate it); the reader itself never raises, guards or replaces it.

## The call table

A HOLD cell is the classes of (A_lo, A_hi, B) for the triple's readings (r0, r1, r2): A_lo = r1 - r0, A_hi = r2 - r1, B = r2 - r0. Each value's interval [a - z s, a + z s] lies above zero (`SIG+`), below it (`SIG-`) or across it (`UNRES`). The table below is every row `tables.CALL` holds, the 27 rows test T1 is written from plus the `NOT_EVALUATED` row.

| A_lo | A_hi | B | call |
|---|---|---|---|
| `SIG-` | `SIG-` | `SIG-` | lower |
| `SIG-` | `SIG-` | `UNRES` | UNREACHABLE |
| `SIG-` | `SIG-` | `SIG+` | UNREACHABLE |
| `SIG-` | `UNRES` | `SIG-` | lower |
| `SIG-` | `UNRES` | `UNRES` | lower |
| `SIG-` | `UNRES` | `SIG+` | UNREACHABLE |
| `SIG-` | `SIG+` | `SIG-` | no-signal |
| `SIG-` | `SIG+` | `UNRES` | no-signal |
| `SIG-` | `SIG+` | `SIG+` | no-signal |
| `UNRES` | `SIG-` | `SIG-` | lower |
| `UNRES` | `SIG-` | `UNRES` | lower |
| `UNRES` | `SIG-` | `SIG+` | UNREACHABLE |
| `UNRES` | `UNRES` | `SIG-` | lower |
| `UNRES` | `UNRES` | `UNRES` | flat |
| `UNRES` | `UNRES` | `SIG+` | raise |
| `UNRES` | `SIG+` | `SIG-` | UNREACHABLE |
| `UNRES` | `SIG+` | `UNRES` | raise |
| `UNRES` | `SIG+` | `SIG+` | raise |
| `SIG+` | `SIG-` | `SIG-` | stay |
| `SIG+` | `SIG-` | `UNRES` | stay |
| `SIG+` | `SIG-` | `SIG+` | stay |
| `SIG+` | `UNRES` | `SIG-` | UNREACHABLE |
| `SIG+` | `UNRES` | `UNRES` | raise |
| `SIG+` | `UNRES` | `SIG+` | raise |
| `SIG+` | `SIG+` | `SIG-` | UNREACHABLE |
| `SIG+` | `SIG+` | `UNRES` | UNREACHABLE |
| `SIG+` | `SIG+` | `SIG+` | raise |
| `NOT_EVALUATED` | | | no-signal |

`NOT_EVALUATED` is the whole cell when a reading was refused at the kernel door, or a level HOLD did not evaluate it: it carries no signal. `raise` moves the centre to higher ticks and `lower` to lower ones. An `UNREACHABLE` cell cannot come from real readings, because B is the sum of the two A values; the navigator ends it in `INTERNAL`.

## Origin declaration and M

`compass/steering.py` is the one door to the kernel for the peak scan and the HOLD triples (a level HOLD does not pass through it: see Phases, Level HOLD). It declares, under the Origin's ruling, pending kernel revision:

- **D:** the instrument's own probe readings, finite reals, one per probe.
- **T:** a directed path over the probes of one decision, each edge from the larger commanded dial coordinate to the smaller. The settings refuse a line whose primary coordinate does not strictly increase with tick, so dial order is tick order.
- **P:** Steering, a provenance the upstream kernel does not define.
- **A:** only the declared reductions and a uniform shift before A. A non-finite reading is refused at the door, as a value.

These words describe the peak scan. A level HOLD's file must still carry them, and they have no effect there.

`compass/kernel.py` is a Python subset of an upstream kernel: the door types and the operators A (`A[e] = x[src] - x[tgt]`) and B (each edge plus the sum over the edges leaving its target). R is not evaluated: rho_base and chi_0 are not declared, so R is the value `NOT_EVALUATED`. For the upstream provenance and licence, see NOTICE.

`[M]` must hold exactly these keys (`steering.parse_m`), or the settings are refused:

- fixed words: `relation = "steering-path"`, `direction = "dial-coordinate"`, `provenance = "Steering"`, `origin_ruling = "2026-11-15"`, `across_sensors = "mean-after-reduce"` (a reader may declare its own: kicked_ringdown's and kicked_peak's is `"one-stream-frames"`, steadiness's is `"min-after-reduce"`), `across_reps = "mean"`, `class = "interval-vs-zero"`, `error = "replicate-se"`, `selection.find = "largest-min-abs-A"`;
- exactly one `reduce.<reader>` with that reader's words (see Readers), including its numeric words (kicked_ringdown: `kicked.band` and `kicked.fit`, [lo, hi) pairs with 0 ≤ lo < hi, `kicked.rate` > 0, `kicked.order` an int ≥ 1, `kicked.floor` > 0; kicked_peak: `kicked.search` and `kicked.fit`, [lo, hi) pairs with 0 ≤ lo < hi, `kicked.width` > 0, and `kicked.rate`, `kicked.order` and `kicked.floor` as for kicked_ringdown);
- optionally, the escalation group `escalate.level` (a finite number > 0), `escalate.rows` (an int ≥ 1), `keeps.escalate` and `discards.escalate`, all four or none, and `escalate.row` (`"mean"`, `"rms"` or `"peak-band-rms"`, the last only under a reader with `search`, `width` and `rate` words; kicked_ringdown requires `"rms"`, and kicked_peak takes `"rms"` or `"peak-band-rms"`);
- exactly one of `resolution.z`, a finite number > 0, or `resolution.confidence`, the float 0.95, which is resolved once to the Student t quantile for n_rep - 1 degrees of freedom (the table covers 1 to 30, so n_rep ≤ 31); and `n_rep`, an int ≥ 2;
- `keeps.<item>` and `discards.<item>` for `reduce`, `across_sensors`, `across_reps` and `class`: texts of 1 to 120 characters.

## Log modes

The log is JSONL, format `compass-log/1`, one JSON array per line, flushed per line and append-only (`compass/log.py`). Record kinds:

- `H`: the header, once, after the hello: the run id, `code`, `tree`, the transport hash, `settings_sha`, the parsed settings, the hello, the log format and the mode. It holds no host, user or path.
- `P [phase, step]` on each phase entry; `R [spent, tick, rep, v, yhash]` per read (`"z"` for a settle read, `"x"` for a non-finite reading, `"t"` for a measure read that tipped); `S [step, phase, cellcode, call, centre, follow_index]` per decision.
- `Q` / `A`: each wire request and reply, verbatim. `K [step, A[], B[], "NE"]`: the kernel values per decision (for a level HOLD step, A holds the one number reading minus target and B is empty).
- `O [terminal, steps, reads, spent, lo_tick, hi_tick, reply_sha256]`: once, last.

| mode | records | size bound in bytes (`log.bound`) |
|---|---|---|
| `quiet` | H, O | 4336 |
| `steps` (default) | H, P, R, S, O | 4096 + 88 reads + 64 steps + 32 phases + 240 |
| `io` | H, P, R, S, Q, A, O | the steps bound + (length + 8) per wire line |
| `trace` | all eight kinds | the io bound + 128 per step |

Only `io` and `trace` record raw sensor data, inside the A lines; a file whose rows are raw samples (`one-stream-frames`) is refused in those modes, so raw samples never ride in a log. A reply line that is not JSON is stored as a string and can exceed the bound.

## Replay

`replay` (`compass/replay.py`) recomputes every decision from the log alone. The settings come from the header's parsed settings, `[M]` included. The measure readings are the R records that are not settle reads, with `"x"` read back as NaN, so the door refuses it again (a level HOLD does not evaluate it); a `"t"` ends its probe and its decision's probes, as in the run. Each decision takes the readings its state needs, forms the probes and cells with the same code the run used, and steps `decide`. Every produced (step, phase, cellcode, call, centre, follow_index) is compared with the logged S record, field by field.

- `Same()`: every decision matches (exit 0).
- `Mismatch(step, field)`: the first field that differs; a log that runs out of readings is `Mismatch(step, "readings")` (exit 1).
- `NotReplayable("quiet")`: a quiet log has no R or S records (exit 2).
- `NotReplayable("no-header")`: the log has no H record, as when the plant closed before the hello (exit 2).
- `NotReplayable("not-a-log")`: a line is not JSON, or fails the record check (exit 2).
- `NotReplayable("no-file")`: the command line gives this before `replay` is called, when the path is missing or a directory (exit 2). Pipes and `<(zcat LOG.gz)` are read.

Replay gives a verdict for a log, for any prefix of one, and for any text whose lines fail the record check (kind, field count, the header's mode and settings, the readings). A text that passes that check but carries other malformed values is out of scope.

The terminal is checked only when `decide` produced it; `HORIZON`, `WIRE_MALFORMED`, `PLANT_ABSENT` and `REFUSED_SETTINGS` come from outside `decide`. A log without an O record is a prefix and is not a mismatch.

## The interpreter

`interpret` (`compass/interpret.py`) renders a log in plain language from the log alone. It never sees truth; a scored account is the scorer's. Its output is paragraphs separated by one blank line:

- the header's: which mode the run was logged in and what that mode did not record, then the plant's hello (dials, actuators, sensors and budget). A log with no header says the run ended before its session opened.
- one per phase entry, in order: a scan says from which step it ran, how many reads it took and whether it bracketed a peak, found a wider one, found none (every edge resolved), left some edges unresolved, or met a reading it could not evaluate; a HOLD paragraph gives its decisions and reads, the range of its centre, the highest follow index and the count of each call.
- the end's: the steps, reads and samples spent, the last bracket, and the terminal's sentence; or, with no O record, that the run is in progress and has neither passed nor failed.

Every number printed is a field of one record or a count of records within its paragraph. Only complete lines are read, so every prefix of a log renders. A line that is not a `compass-log/1` record gives one sentence saying the text cannot be read as a compass log.

A sample rendering will be added after the first scored sessions.

## Null check

A null-check line (`null_check = true`) has equal corners, so every probe sits at the same point; it is declared and never scored. On such a line the first scan should see pure noise, and most of its edges should be `UNRES`. `python3 tools/nullshare.py LOG...` recomputes the classes of the first scan of each log from its R records and counts the `UNRES` share. It compares the share with p0, the pure-noise `UNRES` share for the logs' n_rep and z, found by a seeded Monte Carlo through the same probe and steering code (p0 ≈ 0.88 for n_rep = 3, z = 2). The first scan is the measure reads after the log's first P record, when that record is FIND, and before the next S or P record; a log whose first P record is not FIND has no first scan either, and counts zero edges (`FIND` is the phase of a peak scan; a level scan is not a null check). A log with no header record has no first scan: it counts zero edges, and one line `<file>: no header, not counted` names it. With no edges at all it prints `no edges: no verdict` and exits 0. Otherwise it prints the counts, p0, the threshold and the verdict: the settings version is rejected when the share is below p0 - 2 sqrt(p0 (1 - p0) / edges).

## Nearness readout

`python3 tools/nearness.py LOG DECLARATION [--follow]` reads one steps-mode log, finished or growing, and prints one line per HOLD step. It is a report, never a setpoint: nothing it prints reaches the navigator. It reads the log through the replay door (complete lines only, so a growing log's unterminated last line prints nothing until it is completed), and the log's own settings give the reader and z. A total table keyed by the reader gives the decay rate K of a reading (`kicked_ringdown` and `kicked_peak`: K = -reading); any other reader prints one `NOT EVALUATED` line. A step's K is the mean of its finite measure reads with their replicate error; a non-finite or tipped read is skipped, never counted as zero. Each line carries:
- measured: K ± its error, and the slowing time τ = 1/K when K's interval lies wholly above zero;
- fitted: the edge, the zero of a least-squares line of K against tick over the last W finite reads, and its distance from the step's tick, printed only when the slope's interval lies wholly below zero (pooled over the window, so it does not follow drift inside it);
- declared: nearness C = x / (x + y) and the slowing 1 / (1 - C) = 1 + x / y, with x = tick - t0 and y = K / b_cal, from the step's own K, so it follows drift step by step. This nearness C is a declared report, not the kernel's class projection C.

The declaration is a TOML file beside the settings (`settings/nearness/`), not an `[M]` word: it always names `reader` and `W`; `t0` (the zero-feedback dial position, in ticks) and `b_cal` ± `sigma_b` (the measured slope magnitude) are declared together or not at all, and without them C prints `NOT EVALUATED (no t0 declared)`. Every field that cannot be evaluated prints `NOT EVALUATED` with its interval class.

## Tracked edge

`python3 tools/track.py LOG DECLARATION` reads one steps-mode log and prints one line per HOLD probe: K, the place of the edge with its stated error, the distance to it in ticks (positive when the edge is above the probe's tick), and z, the surprise of the probe's reading before it was used. It is a declared report: no kernel operator is evaluated, and it steers nothing, so nothing it prints reaches the navigator and the log and the live path are unchanged. The edge is a random walk: each probe whose mean K is below the declared `k_max` moves the estimate and shrinks its variance, and the variance grows with the time since the previous probe. A change of follow index starts the estimate again. A probe with no finite read, or with K not below `k_max`, is printed as "not used". Three last lines give the scatter of the reads (declared, expected, and the run's own) and the share of |z| < 2 and |z| < 1 with the sd of z over the HOLD probes, all and after the third. It cannot tell which side of the edge the system is on. Its stated error is checked for HOLD probes after the third: in the scan the line of K against tick is curved, and the first HOLD lines carry that. The declarations `settings/nearness/track-howl-quiet.toml` and `track-howl-loud.toml` hold the slope, the read scatter, the drift rate `q` and `k_max`, with what each keeps and discards.

## Wire contract

`docs/wire-contract.md` is the only agreement between the instrument and a plant, and it is the authority; this is a summary. It is line-delimited JSON over a byte stream; requests and replies alternate, and the instrument speaks first. There are four requests: `hello`, `set`, `read` and `bye`. A `read` runs the plant forward w samples with an optional kick drive and returns the m sensors' samples and the budget spent. There are exactly two refusal words: `budget` (a read past the remaining budget) and `malformed` (anything else). No message can carry truth, state, names, units or a reset. Both sides compute a sha256 over every reply line, and the instrument writes it in its O record.

## Tests

- `python3 tests/run.py` runs every `tests/test_*.py` script and prints `ok NAME` or `FAIL NAME`; it exits 1 on any failure.
- `python3 tests/mutants.py` applies each row of `tests/mutants.toml` to a temporary copy of the tree (`compass/`, `tests/`, `tools/`, `docs/`, `settings/` and `pyproject.toml`) and expects the named tests to turn RED. A mutant row names a file, an `old` text, its `new` replacement and the test scripts that must catch it. A row whose `old` text is absent is BROKEN; one whose tests stay green SURVIVED. It exits 0 only when every row is RED.
- `python3 tests/mutants.py --self` checks the runner itself on a one-file tree.
- `python3 tools/loc.py` prints, for each module of `compass/` and for the three tools that are capped, its branch sites, its disguised branches and its code lines, then the totals, the tests' code lines and the number of mutant rows.

## Budget

The module map and its branch budget. A branch site is counted from the syntax tree by `tools/loc.py`: 1 for each `if`, conditional expression, `while`, `except` clause and `match` case, 1 for each `if` of a comprehension, and (operands - 1) for each `and` / `or` chain. A branch written as data does not escape the count: a dict keyed only by `True`, `False` or `None`, or a tuple or list literal indexed by a condition, is a disguised branch, and every module must have none. The caps are `CAPS` in `tests/test_packaging.py`, and test X-branch fails any module whose count is not exactly its cap (so a branch added or removed shows as a diff to the table), has a disguised branch, or is not in this table.

| module | purpose | branch sites | cap |
|---|---|---|---|
| `compass/__init__.py` | package marker | 0 | 0 |
| `compass/_version.py` | the commit, filled in by `git archive` | 0 | 0 |
| `compass/cli.py` | the command line: run, interpret, replay | 11 | 11 |
| `compass/interpret.py` | the plain-language rendering of a log | 13 | 13 |
| `compass/kernel.py` | the kernel subset: door types, A and B | 13 | 13 |
| `compass/log.py` | the one writer of the run log | 3 | 3 |
| `compass/navigator.py` | the pure decision step and the one I/O loop | 32 | 32 |
| `compass/readers.py` | the six readers, the escalation reading, the probe and the reply hash | 15 | 15 |
| `compass/replay.py` | recompute a log's decisions, and the one record door | 30 | 30 |
| `compass/settings.py` | the settings parse, run-id check and viability check | 40 | 40 |
| `compass/steering.py` | the one door to the kernel, `M`, the cells, and the level class (which is not a kernel call) | 26 | 26 |
| `compass/tables.py` | the alphabet and every total table | 14 | 14 |
| `compass/wire/__init__.py` | package marker | 0 | 0 |
| `compass/wire/channel.py` | the instrument's client of the wire | 27 | 27 |
| `compass/wire/schema.py` | the wire's request table and reply forms | 14 | 14 |
| **compass total** | | **238** | **238** |

| tool | purpose | branch sites | cap |
|---|---|---|---|
| `tools/loc.py` | the branch and code-line counter | not capped | none |
| `tools/nullshare.py` | the null check | 15 | 15 |
| `tools/nearness.py` | the nearness readout | 11 | 11 |
| `tools/track.py` | the tracked edge, read from a log | 48 | 48 |

The tests total 1466 code lines, and `tests/mutants.toml` holds 129 mutant rows.

## Status

So far the instrument has passed unit tests and mutant checks only. No live two-host session has run yet, and there are no scored results.

## History

The earlier tree is archived privately. Docstrings that cite `legacy-5c719ce` refer to that archived tree.

## License

Apache-2.0; see LICENSE and NOTICE.
