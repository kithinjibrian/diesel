## FEATURE: A run holding a continuation saves and restores like any other, every frame inside the continuation checked on restore

## OBJECTIVE
A handler's clause keeps the continuation while the run waits on the host:

```
.effect ask 0
.host wait 0

.handler later body
.on ask hold

.function main 0 1
    HANDLE  r0, later
    PRINT   r0                  ; got Ann
    RETNIL

.function body 0 2
    PERFORM r0, ask             ; body pauses; hold runs
    LOADK   r1, "got "
    CONCAT  r0, r1, r0
    RET     r0

.function hold 1 3              ; the paused rest of body in r0
    PERFORM r2, wait            ; the run waits here, holding the continuation
    MOVE    r1, r0
    RESUME  r1                  ; body carries on with the host's answer
    RET     r1
```

Today `start` refuses this run: it can't be saved. With this PRP:

```
lughac run examples/host.la -- start examples/later.dasm w
call 0 waits: wait(); saved to w.log and w.run
lughac run examples/host.la -- answer examples/later.dasm w 0 '"Ann"'
got Ann
finished
```

The second command restores the run from `w.run`, continuation and all, in a new process.

## CONTEXT
- **Read first:**
  - decisions 45, 48 and 49;
  - `src/snapshot.la`, `src/bytes.la`, `src/effects.la`, `src/value.la`, `src/call_log.la`.
- **New:**
  - `src/restore_check.la`: the checks that a restored run is one the VM could have reached. They
    move out of `snapshot.la`, which would pass 500 lines with the continuation checks (378 now).
    `snapshot.la` keeps the format: writing, reading, and calling the checks.
  - `examples/later.dasm`: the objective.
- **Changed:**
  - `bytes`: a continuation is written in full (its frames, registers and waiting register), and
    read back only when the reader is asked for a run's values;
  - `snapshot`: version 10; saves continuations; refuses one nested too deep;
  - `call_log`: still never reads a continuation;
  - `test/snapshot_test.la`, `test/handlers_test.la`, `test/host_test.la`, a new
    `test/restore_check_test.la`, `docs/DASM_GUIDE.md`.
- **Principles:**
  - **Trust no byte:** a restored continuation must describe frames the VM could have captured,
    so resuming it can't read outside the program or its registers.
  - **Errors are values,** never panics, however the bytes were made.
- **Decisions:** follows 49, and lifts its "can't be saved yet". None it depends on is open.

## REQUIREMENTS

### Must Do
- **`snapshot.save`** saves a run whose registers hold continuations, at any depth inside arrays,
  records and other continuations.
- **`snapshot.restore`** gives back a run that behaves exactly as the saved one: its
  continuations equal the saved ones, and resume to the same results, as often as before.
- **Each restored continuation is checked against the program,** as the run's own frames are:
  - it has at least one frame and at most the run's frame limit;
  - every frame runs a function that exists, at an `ip` inside it;
  - the frames' registers lie one window after another from 0, and the registers number exactly
    what the frames need;
  - the first frame is a handled one: it runs its handler's body;
  - each frame above was started by the frame below it, the way the VM starts frames (`CALL`,
    `HANDLE`, or `RESUME`);
  - the top frame is paused just after a `PERFORM rA, op` whose `rA` is the waiting register; the
    first frame's handler has a clause for `op`; and no frame above the first has a handler that
    takes `op`, since the nearest takes it;
  - the values in its registers are checked the same way, continuations inside included.

  A continuation that fails is `RestoreError.Impossible`, naming what is wrong.
- **Depth:** a continuation's registers start a new count of array and record depth, as they do
  while running. Continuations inside continuations nest at most 32 deep in a saved run:
  - deeper, `save` gives `Fault.Unsaveable("continuations nested over 32 deep")`;
  - bytes nesting deeper are refused on restore.
- **The host library** saves such runs: `Refusal.Unsaveable` is left only for the depth limit.
- **The call log never holds a continuation:** its reader refuses tag 8 as an unknown tag.

### Must NOT Do
- **No continuations to or from the host:** they still can't be call arguments or answers.
- **No change to replay or the call log's format.** Replay rebuilds continuations by running.
- **No sharing in the bytes:** a continuation stored twice is written twice. Values never change,
  so this changes nothing but the size.

## DESIGN
- **Bytes:** tag 8, then the waiting register (1 byte), the frame count, each frame as the run's
  are written (function, `ip`, base, result, handler), then the register count and each register.
  `put_value` always writes this, so fingerprints and saved runs agree.
- **Reading:** `Reader.value()` refuses tag 8, as now; a new `Reader.run_value()` reads it, for
  `snapshot` only. Both refuse nesting past their limits.
- **Checking:** `restore_check.check(program, bindings, saved)`, with `started` and `before`
  moved from `snapshot`, and a new `check_continuation(program, limit, k)`. It walks every
  register of the stack, and of each continuation, recursively.
- **A continuation's first frame's `result`** is the register that waited in the frame it was
  cut from, which is gone. `RESUME` replaces it, so any value is accepted, and it is kept so a
  restored continuation equals the saved one.
- **Snapshot version 10.** A version 9 run never holds a continuation; the bump makes an older
  reader say "format 10" instead of naming an unknown tag.

## TESTS
- [x] `test/snapshot_test.la`:
  - the objective's run saves, restores and finishes with `got Ann`;
  - a restored continuation resumed twice gives both results (multi-shot survives saving);
  - a continuation inside an array, and one inside another continuation, round-trip;
  - no change to one byte of a run holding a continuation makes one that panics;
  - continuations nested 33 deep can't be saved.
- [x] `test/restore_check_test.la`, one test per check, each a saved run with one thing changed:
  - a frame running no function, or an `ip` outside it;
  - registers that don't fit the frames;
  - a first frame not handled, or not running its handler's body;
  - a frame its frame below didn't start;
  - a top frame not just after a `PERFORM`, or with the wrong waiting register;
  - an operation the first frame's handler doesn't take, or one a frame above it takes;
  - more frames than the limit.
- [x] `test/call_log_test.la`: a log with a continuation's tag is refused.
- [x] `test/host_test.la`: the objective through `host.start` and `host.answer`.

## ACCEPTANCE
- [x] The objective's commands give the output shown.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, `docs/DASM_GUIDE.md` and TODO updated.

## CALLS MADE IN DISCOVERY (for review)
- **Continuations are checked as strictly as the run's own frames,** with the same rule for how a
  frame is started, since a resumed continuation becomes frames of the run.
- **The check for the nearest handler:** a continuation is only ever cut at the nearest frame that
  takes its operation, so one whose upper frames also take it is refused.
- **A separate depth for continuations,** 32 like arrays: the VM doesn't limit continuation
  nesting while running, so a deep run is refused at save, rather than a reader recursing without
  limit on bytes from outside.
- **Only the snapshot reader accepts continuations:** the call log holds what the host saw, and
  the host never sees one.
- **Version 10,** for a clear error from an older reader.
- **The split of `snapshot.la`** into the format and `restore_check.la`, to stay under 500 lines.

## CHANGES MADE WHILE BUILDING (for review)
- **The new snapshot tests live in `test/saved_continuations_test.la`,** not `snapshot_test.la`,
  which they would have taken to 521 lines. Nothing already in `snapshot_test.la` moved.
- **`restore_check` returns why a run fails as a sentence,** and `snapshot` makes it
  `RestoreError.Impossible`, so the two modules don't import each other.
- **`bytes` gained `put_frame` and `Reader.frame`,** shared by a run's frames and a
  continuation's, and `ReadError.BadHandlerTag`.
- **Strings over 1 MiB are refused at any depth of a restored value,** where before only a
  register's own string was checked: the continuation checks walk every value anyway.
- **Decision 50** records lifting 49's "can't be saved yet".

