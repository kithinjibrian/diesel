## FEATURE: A started host call has a deadline of its own, and the collector gets its timer's answer when it passes

## OBJECTIVE
`examples/fetch.dasm` starts two fetches and collects both. With a 30-second deadline on `fetch`:

```
export DIESEL_STARTED='fetch' DIESEL_NEXT='next' DIESEL_TIMERS='fetch=30'
DIESEL_NOW=0 lughac run examples/host.la -- start examples/fetch.dasm w
call 2 waits: next(), until 30; started: 0 fetch(a.com), 1 fetch(b.com); saved to w.log and w.run
DIESEL_NOW=10 lughac run examples/host.la -- answer examples/fetch.dasm w 1 '"B"'
{ticket: 1, value: "B"}
call 3 waits: next(), until 30; started: 0 fetch(a.com); saved to w.log and w.run
DIESEL_NOW=30 lughac run examples/host.la -- tick examples/fetch.dasm w
{ticket: 0, value: error: timed out}
finished
```

Today `DIESEL_TIMERS='fetch=30'` is refused: "fetch is started, and started calls can't have
deadlines yet".

## CONTEXT
- **Read first:**
  - decisions 46 and 52;
  - `src/host.la`, `src/async_calls.la`, `src/timers.la`, `src/call_log.la`.
- **New:** `src/overdue.la`, which timer's answer a waiting run gets and when, moved out of
  `host.la` (496 lines) with what this PRP adds to it:
  - from `host.la`: `timed_out`, `next_of`, `collecting`, and the due time `waiting` computes;
  - new: the earliest deadline among the calls in flight.

  `host.la` keeps its public functions and calls these; it should end near 450 lines.
- **Changed:**
  - `call_log`: format 3, recording when each answered call started waiting;
  - `async_calls`: started calls may have deadlines; `AsyncError.Timed` goes;
  - `host`: `answer`, `tick` and the step a collector starts waiting in take started calls'
    deadlines into account; `late` says which call's timer won;
  - `examples/host.la`: the wait line and the late message;
  - `test/call_log_test.la`, `test/async_calls_test.la`, `test/timers_test.la`,
    `docs/DASM_GUIDE.md`.
- **Principles:**
  - **One clock, the host's, recorded in the log,** so every recovery sees the same deadlines.
  - **The VM holds mechanisms, the host holds policies:** the VM is unchanged.
- **Decisions:** a new decision amends 46's "rules out times for answered calls", by the user's
  choice. Depends on 46 and 52, both resolved.

## REQUIREMENTS

### Must Do
- **The call log records when each answered call started waiting:** `CallLog.began: i64[]`, one
  per call in `calls`. A yielding call's is its `waiting_since`; an inline call, which never
  waits, gets -1. A started call is logged waiting and answered in the same step, so its time is
  that step's `now`.
- **Format 3:** each call is written with its time. A log of format 2 is refused as an unknown
  format, as old saved runs are.
- **A started call's deadline** comes from `Timers` as any call's does (`NAME=SECONDS` or
  `NAME=argN`), counted from when it started.
- **While the collector waits,** its deadline is the earliest of its own and those of the
  started calls in flight; `Waiting.due` gives it.
- **When that deadline passes** (`tick`, or a collector that starts waiting after it):
  - a started call's: the collector is answered `{ticket: N, value: its timer's answer}`, and the
    call is no longer in flight;
  - the collector's own: it is answered its timer's answer, as now.
  - Ties go to the lower call number. One deadline is taken per wait; a collector the run
    performs again takes the next already passed at once, in the same step.
- **An answer at or after the collector's deadline** is taken as the timer's that passed first,
  as decision 46 does for one call:
  - if it is the answered call's own, that call's answer is dropped: it timed out;
  - if it is another's, the run takes that timer's answer instead, and the answered call stays in
    flight: the host answers it again when the collector next waits.
- **`host.late(…)`** returns `Option<i64>`: the call whose timer's answer the run takes instead
  of the one given, or `None` when the answer is taken.
- **The example host** says which: "call 0 reached its deadline first; the run took its timer's
  answer, not call 1's" or, for the answered call's own, as now.

### Must NOT Do
- **No change to the VM, the bindings or the saved run's format.**
- **No cancelling a started call:** one past its deadline is only no longer in flight for the
  script; the host may drop its work.
- **No deadline on inline calls,** as before.

## DESIGN
- **`call_log`:** `answer` pushes `waiting_since` to `began`; `add` pushes -1. `save` writes each
  call's time after its answer; `restore` reads it.
- **`overdue.la`:**
  - `next_of(log)` and `collecting(a, log)`, moved;
  - `due(l, log, t, a) -> Option<(i64, i64)>`: the waiting call's deadline and whose it is (a
    call number), the earliest of the waiting call's and, while it is the collector, each
    started call's in flight, ties to the lower number;
  - `timed_out(l, log, t, a, now) -> Option<(i64, Value)>`: that call and the answer the waiting
    call gets once `due` has passed: the timer's answer, wrapped `{ticket, value}` for a started
    call. A deadline that can't be read (`argN` not an integer) is passed at once, with the
    reason as an error value, as now.
- **`host`:** `answer`, `tick`, `go` and `late` use `overdue.timed_out`; `waiting` uses
  `overdue.due`.

## TESTS
- [x] `test/call_log_test.la`: times round-trip; an inline call's is -1; a format 2 log is refused.
- [x] `test/async_calls_test.la`:
  - the objective: one fetch answered, the other timed out by `tick`;
  - `due` is the earliest deadline in flight, and moves on when that call is collected;
  - a deadline from an argument (`argN`) on a started call;
  - two started calls past their deadlines are taken in order, the second at once when the
    collector waits again;
  - a tie goes to the lower call number;
  - the collector's own deadline, earlier than every started call's, answers it as before;
  - an answer after the answered call's own deadline is dropped, and `late` names it;
  - an answer after another call's deadline gives the run that timer's answer, `late` names the
    other call, and the answered call is still in flight and can be answered again;
  - deadlines survive a run rebuilt from its log;
  - the `Timed` test and sentence go.
- [x] `test/timers_test.la`: `late` returns the call number.

## ACCEPTANCE
- [x] The objective's commands give the output shown.
- [x] `src/vm.la`, `src/bind.la` and `src/snapshot.la` are unchanged.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, `docs/DASM_GUIDE.md`, TODO and DECISIONS updated.

## CALLS MADE IN DISCOVERY (for review)
- **Start times go in the log,** by the user's choice, amending decision 46.
- **A time for every answered call, -1 for inline ones,** rather than for started calls alone:
  one list beside `calls`, the same for every kind, and `Logged`, which the VM makes, is
  unchanged.
- **Format 2 logs are refused,** as older saved runs are; diesel keeps no runs across versions.
- **Earliest deadline first, ties to the lower number,** so the order is the log's alone.
- **One deadline per wait,** as `tick` answers one call now; the rest are taken at once as the
  collector waits again, since a deadline already passed is answered at once (decision 46).
- **An answer after another call's deadline gives the run that timer's answer** and keeps the
  answered call in flight, instead of refusing it: the same rule as one call, an answer at or
  after the waiting call's deadline is the timer's, and nothing the host gave is recorded wrongly.
  The host learns it from `late` and answers again.
- **`late` returns the call number** instead of a bool, so a host can say which timer won.
- **The split into `overdue.la`,** to keep `host.la` under 500 lines.

## CHANGES MADE WHILE BUILDING (for review)
- **The example host's message for an overtaken answer** says "…the run took its timer's answer,
  not call 1's" instead of "…and call 1 is still in flight": when the answered call's own deadline
  has passed too, it times out in the same step, so "still in flight" wasn't always true.
- **`async_calls.check` no longer takes the timers,** since the only check that used them
  (`Timed`) is gone; `host.prepared` calls it without them.
- **`Timers` gained `due_of(name, args, since)`,** package-visible, so `overdue` reads a started
  call's deadline from the log without the program; `due` calls it.
- **`Async` gained `flying(log)`,** package-visible: the numbers of the calls in flight, which
  `in_flight` and `overdue` share.
- **`overdue.la` holds `next_of`, `collecting`, `earliest`, `timed_out` and `due`;** `host.la`
  ends at 475 lines.
- **The tests live in a new `test/started_deadlines_test.la`** (11 tests), beside
  `async_calls_test.la`, rather than in it.
- **Decision 54** records the amendment to 46.
