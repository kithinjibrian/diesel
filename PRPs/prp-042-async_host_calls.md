## FEATURE: A script starts several host calls and collects their answers in whatever order they arrive

## OBJECTIVE
The script declares ordinary host operations:

```
.host fetch 1
.host next 0

.function main 0 3
    LOADK   r0, "a.com"
    PERFORM r0, fetch           ; started: r0 = 0, its ticket
    LOADK   r1, "b.com"
    PERFORM r1, fetch           ; started: r1 = 1; both are in flight
    PERFORM r2, next            ; whichever finishes first
    PRINT   r2
    PERFORM r2, next            ; the other
    PRINT   r2
    RETNIL
```

The host says which operations are started and which one collects:

```lugha
let a = Async.new().started("fetch").collector("next");
let w = host.start(text, b, t, a, now);    // waits on next; w.pending: fetch 0 and fetch 1
```

With the example host:

```
DIESEL_STARTED='fetch' DIESEL_NEXT='next' lughac run examples/host.la -- start examples/fetch.dasm w
call 2 waits: next(); started: 0 fetch(a.com), 1 fetch(b.com); saved to w.log and w.run
DIESEL_STARTED='fetch' DIESEL_NEXT='next' lughac run examples/host.la -- answer examples/fetch.dasm w 1 '"B"'
{ticket: 1, value: "B"}
call 3 waits: next(); started: 0 fetch(a.com); saved to w.log and w.run
DIESEL_STARTED='fetch' DIESEL_NEXT='next' lughac run examples/host.la -- answer examples/fetch.dasm w 0 '"A"'
{ticket: 0, value: "A"}
finished
```

`examples/fibers.dasm` shows the same calls behind a scheduler built from handlers: two workers
each perform `get`, written as if it waited, and never see a ticket.

## CONTEXT
- **Read first:**
  - decisions 45, 46, 49 and 51, and the open question "Waiting on several host calls at once";
  - `src/host.la`, `src/timers.la`, `src/call_log.la`, `examples/host.la`.
- **New:**
  - `src/async_calls.la`: `Async`, `AsyncError`, checking them against a program and its
    bindings, and finding the started calls still in flight in a log. It keeps `host.la`
    (420 lines) under 500;
  - `test/async_calls_test.la`;
  - `examples/fetch.dasm` (the objective) and `examples/fibers.dasm`.
- **Changed:**
  - `host`: `start`, `answer` and `tick` take an `Async` after the timers; `Waiting` gains
    `pending`; a call is answered by its number, started or not;
  - `examples/host.la`: `DIESEL_STARTED` and `DIESEL_NEXT`, and the started calls on the wait line;
  - the tests that call `host.start`, `answer` or `tick`, and `docs/DASM_GUIDE.md`.
- **Principles:**
  - **The VM holds mechanisms, the host holds policies.** Which calls are started is the host's
    choice, as deadlines are; the script calls the same way either way.
  - **A run is one thread** (decision 51): the host does the work in parallel, and the script
    takes the answers one at a time.
- **Decisions:** settles the open question "Waiting on several host calls at once" as a new
  decision. Depends on 45, 46 and 51, all resolved.

## REQUIREMENTS

### Must Do
- **`Async`,** a builder in `async_calls.la`:
  - `Async.new()`;
  - `.started(name)`: performing `name` starts its work in the host and answers at once with a
    ticket, the call's own number;
  - `.collector(name)`: performing `name` waits until a started call is answered, and answers
    `{ticket: N, value: V}`.
- **Checked before anything runs.** An `AsyncError`, given as `Refusal.Async`:
  - `Undeclared(name)`: a name the program doesn't declare as `.host`;
  - `Inline(name)`: a started call or collector bound inline, since the host answers it itself;
  - `NoCollector`: started calls, and no collector to take their answers;
  - `CollectorTakesArguments(name, n)`: a collector that takes arguments;
  - `Both(name)`: one operation both started and the collector;
  - `Timed(name)`: a deadline on a started call, not supported yet. A deadline on the collector
    is allowed, and answers it with the timer's answer itself.
- **Starting:** when the run performs a started call, the host library logs it, answers it with
  its number, and runs on, all in the same step.
- **Collecting:** when the run performs the collector,
  - with started calls in flight, the run waits, and `Waiting.pending` lists them in order;
  - with none in flight, it is answered at once with the error "nothing started is waiting for an
    answer".
- **Answering:** `host.answer(…, seq, value, …)` while the run waits on the collector:
  - `seq` must be a started call in flight; the collector is answered `{ticket: seq, value}`, and
    that call is no longer in flight;
  - any other `seq`, the collector's own included, is `Refusal.NotStarted(seq)`.

  An answer that breaks a rule values keep is refused as before.
- **The call log** holds the started calls with their tickets, and the collector's answers in the
  order they came, in its current format. The calls in flight are found from the log alone, so a
  rebuilt or replayed run has the same ones.
- **The example host:** `DIESEL_STARTED` (space-separated names) and `DIESEL_NEXT` (one name); the
  wait line lists the started calls in flight.

### Must NOT Do
- **No change to the VM, the bindings or the formats of saved runs and logs.** Started calls are
  bound to yield, like any call the host answers itself.
- **No deadlines on started calls,** by the user's choice: a later PRP.
- **No cancelling a started call,** and no way for a script to ask which calls are in flight: a
  script keeps its own tickets.
- **No parallelism in the script** (decision 51).

## DESIGN
- **`Async`** holds `started: Set<string>` and `collector: string` (empty for none).
  - `async_calls.check(l, b, t, a) -> Result<(), AsyncError>`;
  - `a.in_flight(log) -> Call[]`: the started calls in the log, by their number, less those whose
    ticket a collector's answer names.
- **Tickets are call numbers,** which the VM already gives every call and replay reproduces, and
  which the host already answers calls by.
- **`host.go`** gains two cases before the deadline check: a started call is answered with its
  number; a collector with nothing in flight is answered with the error. Both carry on in the same
  step. A run restored or rebuilt at such a call is carried on the same way.
- **`answer`** wraps the value in `{ticket, value}` when the run waits on the collector.
- **The signatures:** `start(text, b, t, a, now)`, `answer(text, b, t, a, run, log, seq, value,
  now)`, `tick(text, b, t, a, run, log, now)`. Every host policy so far is a separate argument;
  a struct holding them waits until a third arrives.

## TESTS
- [x] `test/async_calls_test.la`:
  - the objective: two calls started, answered in the other order, collected in that order;
  - `pending` as calls start and are collected;
  - the collector with nothing in flight answers with the error;
  - answering a call not in flight, and the collector itself, is `NotStarted`;
  - the calls in flight survive a run rebuilt from its log;
  - a deadline on the collector answers it;
  - each `AsyncError`, and its sentence;
  - `examples/fibers.dasm`'s program: both workers' fetches are in flight at once, and each
    worker carries on with its own answer.
- [x] `test/host_test.la`, `test/timers_test.la`, `test/compound_test.la`: updated for the new
  argument.

## ACCEPTANCE
- [x] The objective's commands give the output shown.
- [x] `src/vm.la`, `src/bind.la`, `src/snapshot.la` and `src/call_log.la` are unchanged.
- [x] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [x] Every `public` item documented; CHANGELOG, `docs/DASM_GUIDE.md`, TODO, CLAUDE.md's commands
  and DECISIONS updated.

## CALLS MADE IN DISCOVERY (for review)
- **Deadlines on started calls come later,** by the user's choice; one is refused, not ignored.
- **The script declares ordinary `.host` operations, and the host says which are started,** as it
  says which have deadlines: the program text holds no policy, and a script can move between
  started and waiting calls without changing.
- **Tickets are call numbers,** so a host answers every call by its number, started or not.
- **The collector answers a record `{ticket, value}`:** one value, as every operation gives, and
  the fields a script reads by name.
- **A collector with nothing in flight answers an error value,** not a fault: errors are values,
  and a script can check with `ISERR`.
- **A collector bound to yield and answered by the library,** as timers answer calls: no new kind
  of binding, so the VM and `bind` stay as they are.
- **A new argument rather than a policy struct,** until a third host policy shows what such a
  struct should hold.
- **`async_calls.la` beside `host.la`,** as `timers.la` is.

## CHANGES MADE WHILE BUILDING (for review)
- **The wait line shows a started call's arguments as the wait line already shows a waiting
  call's: strings unquoted,** `fetch(a.com)`, not `fetch("a.com")` as the objective first showed.
  Quoting only the started calls would make one line disagree with itself; quoting both changes
  the example host's existing output, which is outside this PRP.
- **`host.late` takes the `Async` too:** while the collector waits, an answer to a started call
  can come after the collector's deadline, and must be reported the same way.
- **`a.in_flight` takes the program as well as the log,** to give each call its operation number.
- **An extra test:** a call that waits with no `Async` lists nothing pending.
- **The order of work:** `async_calls.la` and the `host` changes were written before
  `test/async_calls_test.la`, not after it; every behaviour the PRP lists is now tested.
- **TODO** gains "Deadlines on started host calls", the part the PRP leaves for later.
- **Decision 52** settles the open question "Waiting on several host calls at once", which is
  removed from the open list.
