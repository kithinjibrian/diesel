## FEATURE: A host gives yielding calls deadlines, and answers a call itself once its deadline passes

## OBJECTIVE
The script doesn't change. It calls host functions as before:

```
.host decision 1
.host sleep 1

.function main 0 2
    LOADK   r0, 8812
    CALLH   r0, decision      ; waits for a manager
    ISERR   r1, r0
    JMPF    r1, decided
    PRINT   r0                ; error: timed out
    RETNIL
decided:
    LOADK   r0, 3600
    CALLH   r0, sleep         ; answered nil an hour later
    PRINT   r0
    RETNIL
```

The host gives the yielding calls their deadlines:

```lugha
let t = Timers.new()
    .after("decision", 3 * DAY, Value.Err("timed out"))
    .from_arg("sleep", 0, Value.Nil);
let w = host.start(text, b, t, now);         // w.due == now + 3 days
let s = host.tick(text, b, t, w.run, w.log, now + 3 * DAY);
// the run resumes with error: timed out, prints it, and ends
```

With the example host:

```
DIESEL_TIMERS='decision=259200 sleep=arg0' DIESEL_NOW=1700000000 \
    lughac run examples/host.la -- start examples/waits.dasm w
call 0 waits: decision(8812), until 1700259200; saved to w.log and w.run
DIESEL_TIMERS='decision=259200 sleep=arg0' DIESEL_NOW=1700300000 \
    lughac run examples/host.la -- tick examples/waits.dasm w
error: timed out
finished
```

## CONTEXT
- **Read first:**
  - decision 45 (host functions bound by the host) and the retired decision 27 (the host's clock
    in the journal);
  - `src/host.la`, `src/call_log.la`, `examples/host.la`.
- **New:**
  - `src/timers.la`: `Timers`, `Timer`, `TimerError`;
  - `test/timers_test.la`;
  - `examples/waits.dasm`, rewritten.
- **Changed:**
  - `call_log`: the waiting call keeps when it started waiting, and the bytes become version 2;
  - `host`: `start`, `answer`, `tick` and `late` take timers and the time; `Waiting` says when its
    call is due;
  - `examples/host.la`: `tick`, `DIESEL_NOW` and `DIESEL_TIMERS`;
  - `test/call_log_test.la`, `test/host_test.la`, `test/compound_test.la`.
- **Principles:**
  - **The VM core touches nothing outside itself.** It never reads a clock and knows nothing of
    deadlines; the host library and the log do.
  - **Errors are values.** A timeout reaches the program as an error value, like any failure.
- **Decisions:** follows 45. Records a new one, "Deadlines are the host's: set by binding,
  recorded in the call log". None it depends on is open.

## REQUIREMENTS

### Must Do
- **`Timers`,** a builder in `timers.la`:
  - `Timers.new()`;
  - `.after(name, seconds, answer)`: the call is answered `answer` `seconds` after it starts
    waiting;
  - `.from_arg(name, position, answer)`: the same, the seconds read from argument `position`.
- **Checking timers against the program and bindings,** before anything runs. A
  `TimerError`, given as `Refusal.Timer`:
  - `Undeclared(name)`: a timer for a function the program doesn't declare;
  - `Inline(name)`: a timer for a function bound inline, which never waits;
  - `NoArgument(name, position)`: `from_arg` past the function's arguments;
  - `Negative(name, seconds)`: `after` with fewer than 0 seconds.
- **The time a call starts waiting goes in the call log:** `CallLog.wait(c, at)`, kept as
  `waiting_since`. Every recovery sees the same deadline.
- **`host.start(text, b, t, now)`,** `host.answer(text, b, t, run, log, seq, value, now)` and
  `host.tick(text, b, t, run, log, now)`:
  - each new wait is recorded at `now`;
  - `Waiting.due` is when its call is answered by its timer, or -1 when it has none.
- **`tick`:** past the waiting call's deadline (`now >= due`), the call is answered with its
  timer's answer, and the run goes on; before it, nothing changes and the wait is given back.
- **An answer at or after the deadline is taken as the timer's answer.** The log decides, so
  every recovery sees the same outcome. `host.late(t, log, seq, now)` says whether an answer would
  be late, for a host to report.
- **A deadline already passed when the call starts waiting** (`after(name, 0, …)` or `sleep(0)`)
  is answered at once, and the run goes on.
- **A `from_arg` argument that isn't a whole number of seconds, 0 or more,** is answered at once
  with an error, "sleep needs a whole number of seconds, 0 or more, as argument 0".
- **The example host:**
  - `tick PROGRAM RUN`;
  - the time from `DIESEL_NOW` when it is set, otherwise the system clock;
  - timers from `DIESEL_TIMERS`: `NAME=SECONDS` is answered `error: timed out`, and `NAME=argN`
    is answered `nil`;
  - the wait line names when it is due;
  - an answer that came late is reported as such.
- **`examples/waits.dasm`:** the objective's program.

### Must NOT Do
- **No clock in the VM, and no deadline in the program text or its fingerprint.** A deadline is
  how the host answers, like a binding.
- **No timers for inline calls,** which never wait.
- **No time for answered calls in the log.** Only the waiting call's start matters to its
  deadline.
- **No waiting on several calls at once.** Concurrency stays open.
- **No calendars, time zones or clock skew.** Time is whole seconds since 1970, the host's.

## DESIGN
- **`Timers`** holds a `Map<string, Timer>`, where `Timer` is
  `{ seconds: i64, arg: i64, answer: Value }` and `arg` is -1 for `after`.
  - `timers.check(l, b, t) -> Result<(), TimerError>`;
  - `t.due(c: Call, since: i64) -> Option<Result<i64, string>>`: `None` when the call has no
    timer, the deadline, or why its argument can't be one.
- **`CallLog`** gains `waiting_since: i64`, 0 when nothing waits. Its bytes are version 2, the
  time written after the waiting call.
- **`host`:**
  - after a call is logged as waiting, `go` checks its deadline, answering it at once when it has
    passed;
  - `answer` swaps a late answer for the timer's before logging it;
  - `tick` is `answer` with the timer's answer, when due.
- **The example host's `DIESEL_TIMERS`** is a space-separated list. A bad entry exits 2 with the
  entry named.

## TESTS
- [ ] `test/timers_test.la`:
  - `after` and `from_arg` deadlines;
  - each `TimerError`, and its sentence;
  - a bad deadline argument.
- [ ] `test/call_log_test.la`: `waiting_since` saves and restores; a version 1 log is refused.
- [ ] `test/host_test.la`:
  - `tick` before the deadline changes nothing, and after it answers and carries on;
  - an answer after the deadline is the timer's;
  - `late`;
  - a zero deadline answers at once;
  - `sleep(n)` from an argument;
  - a deadline survives a rebuilt run;
  - timers that don't fit are refused.
- [ ] `test/compound_test.la`, and the other host tests: updated for the new signatures.

## ACCEPTANCE
- [ ] The objective's commands give the output shown.
- [ ] `src/vm.la`, `src/bind.la` and `src/snapshot.la` are unchanged.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [ ] Every `public` item documented; CHANGELOG, and CLAUDE.md's commands, updated.

## CALLS MADE IN DISCOVERY (for review)
- **The user chose deadlines set by the host, by binding:** a fixed duration, or one read from an
  argument (for `sleep`).
- **A timer gives its own answer:** `error: timed out` for a wait, `nil` for a sleep. The host
  decides what a timeout means, as it decides every answer.
- **Timers live in the host library, not in `Bindings`.** The VM never needs them, so `bind.la`
  stays the VM's.
- **Due means `now >= deadline`,** so `sleep(0)` answers at once. An answer at the deadline itself
  is late.
- **The log keeps only when the waiting call started:** it is all a deadline needs, and answered
  calls' times would be durability policy the log doesn't do.
- **A timer for a function bound inline is refused,** not ignored, since it shows a confused host.
- **The example host takes timers from `DIESEL_TIMERS`.** Its every function yields, and an
  environment variable keeps each command's arguments as they are. Its answers are fixed (an error
  for a duration, `nil` for an argument), since it is a demonstration.
- **`now()` needs nothing new:** an inline host function, logged, replays exactly.

## CHANGES MADE WHILE BUILDING (for review)
- **`TimerError.BadAnswer(name, why)`:** a timer's answer that breaks a rule values keep is refused
  with the other checks, since the host records it in the log without the VM seeing it first.
- **A deadline past the last representable second is never,** rather than overflowing.
- **Recording a waiting call again keeps its first start,** so a run rebuilt after a crash keeps
  its deadline.
