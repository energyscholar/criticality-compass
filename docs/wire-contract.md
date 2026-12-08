# Wire contract: instrument ↔ plant

This file is the only agreement between the instrument and a plant. Both sides carry these exact bytes. A change to the wire is a change to this file.

## 1. Principle

A real system gives you three things: the dials you can turn, the sensors you can read, and time that keeps running. It gives you nothing else. A simulated plant meets the instrument the same way. Everything a simulator could give but a real system could not is made unreachable by construction: no message can carry it.

## 2. Transport

- **Format:** line-delimited JSON on a byte stream. Each line is one object. Requests and replies alternate strictly, and the instrument speaks first.
- **Deployment:** the instrument runs on the instrument host as its own unix user. The plant runs on a separate plant host behind a forced-command ssh key, restricted by a `from=` line, with no pty and no forwarding.
- **Testing:** every test in which the instrument talks to a plant runs across these two hosts. Unit tests of one package alone do not talk to a plant and may run on either host.
- **Packaging:** the instrument and the plant are separate packages, and neither imports the other. The only shared code is the message schema module, vendored into both and checked by sha.

## 3. Messages: four requests, closed

The plant parses a total table over exactly four request kinds. These requests get `{"error": "malformed"}`, and the session ends:
- an object whose kind is not in the table;
- an object that carries a key its kind does not define.

| request | reply | meaning |
|---|---|---|
| `{"hello": 1}` | `{"contract": 18211, "dials": n, "actuators": k, "sensors": m, "budget": B}` | Sent once, first. Every value is an integer count. |
| `{"set": [u_1 … u_n]}` | `{"ok": 1}` | Moves the dials. Each u_i is a finite float in [−1, 1]. `ok` means accepted, not arrived; any lag or settling is the plant's own dynamics and is never reported. |
| `{"read": {"window": w, "drive": [[a, t, x] …]}}` | `{"y": [[…m floats…] × w], "spent": s}` | Runs the plant forward w samples while applying the drive, and returns what the m sensors saw. w is an integer ≥ 1. |
| `{"bye": 1}` | `{"bye": 1}` | Ends the session. |

- **Box coordinates.** Every dial lives in [−1, 1]. The map from box to physical dial is private to the plant and is never sent. A `set` outside the box, a `set` with a non-finite value, or a `set` of the wrong length is `malformed`. It is never clamped.
- **Drive.** A list of kicks (actuator index a, sample t within the window, amplitude x), all chosen by the instrument. Actuators and sensors are named by index only, 0…k−1 and 0…m−1. Indices carry no graph, degree or position. The plant draws its private index map once, at start. Only discrete kicks exist.
- **Floats only.** Sensor values are floats, including counts.
- **Refusals.** A read whose w exceeds the remaining budget gets `{"refused": "budget"}`, and no sample is spent. Every other failure is `malformed`. There are exactly two refusal words.

## 4. Unreachable by construction

| a simulator could give | why no message carries it |
|---|---|
| truth: the critical value, the distance to onset, the type | No request asks for it and no reply has a field for it. A request such as `{"truth": 1}` is `malformed`. |
| state readback | Replies carry only the m sensor channels over the window. |
| exact repeat reads | There is no reset, seed, snapshot or restore request. Time runs forward only, and the plant owns its noise stream. |
| an unkicked twin for subtraction | No request names a second copy. Baselines come from the instrument's own unkicked reads. |
| names | `hello` carries counts only. The only strings in any reply are `ok`, `bye`, `budget` and `malformed`. |
| units or ranges | Box coordinates only. |
| free reads | Every read spends budget. The budget is fixed at `hello`. |

**Truth log.** The plant writes its own truth to a log on the plant host only: physical dials, onset distance, index map and seed. A separate scorer reads it after the session. The instrument's host never holds it. The log is bounded: one header line, then one line for each setting that a later read observed, written at that read, then an end line and the reply-hash line. It never exceeds 3 + B lines.

## 5. Conformance tests (one shared suite)

Each test names the mutant that turns it RED.
- **C1, closed set:** `{"truth":1}`, `{"where":1}`, `{"reset":1}`, `{"seed":1}` and `{"set":[0],"extra":1}` each get `malformed` and end the session. *Mutant: a fifth request kind.*
- **C2, box:** a `set` with 1.0000001, NaN or the wrong length gets `malformed`. *Mutant: clamp instead of refuse.*
- **C3, no repeat:** two reads with the same u and drive differ on a plant with σ > 0. At σ = 0 the second read continues the first rather than replaying it. *Mutant: re-prepare the state on each read.*
- **C4, no names:** across a recorded session, the only strings in replies are the four fixed words. *Mutant: a name in `hello`.*
- **C5, budget:** a read past B gets `{"refused":"budget"}`. *Mutant: no budget check.*
- **C6, packaging:** each package fails to import the other. *Mutant: add the dependency.*
- **C7, sealed path:** running as the instrument user through the real channel, three attempts fail: reading the truth log, importing the plant package, and sending `{"truth":1}`.
- **C8, quiet failure:** a plant-side exception produces nothing on the channel beyond the protocol. Stderr goes to a plant-host file, and the gate exits 0.

## 6. Joint interface

- **J1, run id:** 16 lowercase hex characters, random, written by the queue writer. It is opaque and is the only join key.
- **J2, queue entry:** `{"run": <J1>, "world": <world file stem>, "prereg_sha": <sha of the pass-rule file, or "shakedown">}`, written on the plant host. The instrument never sees it.
- **J3, reply hash:** both sides compute sha256 over the exact bytes of every reply line, each including its newline, in order from the `hello` reply to the last reply. The plant writes it as the final truth-log line `{"reply_sha256": …}`. The instrument writes it in its final log record. The instrument sends `bye` on every terminal except loss of transport.
- **J4, line geometry:** every scored line spans the full axis of its primary dial, from −1 to +1. The geometry is fixed at shakedown v1. The one exception is a declared, never-scored null self-check line whose two corners are the same point.
- **J5, chance and gate:** the scorer computes each world's chance level by Monte Carlo (at least 10⁴ draws) of the world's onset draw against the instrument's declared bracket width. FIND passes only if at least 8 of 10 sessions are correct AND the binomial tail at that chance is below 0.01. The reported bracket is at most 1/8 of the line.
- **J6, scorer custody:** the scorer runs on the plant host as the truth-owning user. Only the operator invokes it. For shakedown sessions its output is exactly `{run, terminal, find_in, hold_in_fraction, follow_in_fraction, reads_spent}`.
- **J7, shakedown separation:** whoever authors instrument settings never reads plant world files and never acts as the truth user.
- **J8, shakedown worlds:** each acceptance world has a shakedown world with the same plant and drift class and its own draw.
- **J9, this text:** carried byte-identical by both packages and checked by sha. File headers cite "wire contract" plus this file's sha.
- **J10, HOLD gating:** HOLD is gated only on the drifting world. Elsewhere it is reported.
- **J11:** locating the codimension-2 point is out of scope.
- **J12, kicks:** every kick in the instrument's train drives all k actuators at once, at the same declared amplitude.
