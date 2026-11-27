## FEATURE: The journal knows the time: waits time out, and a key is never sent again after the other side has forgotten it

## OBJECTIVE
Effects declare how long they may wait and how long the other side remembers their key, and the
host's clock, recorded in the journal, enforces both:

```
.effect ask_manager 1 change identity 0         ; creates the approval request
.effect decision 1 read timeout 3 days          ; waits for it, at most 3 days
.effect refund 2 change identity 0 keys 24 hours  ; Stripe forgets keys after 24 hours
```

- A wait whose deadline passes resumes the program with `refused: timed out`; an answer that
  arrives after it is refused: `effect 1 came after its deadline; the run took it as timed out`.
- A refund whose reply was lost, retried within 24 hours, goes again with its key; retried after
  them, it isn't sent: it is in doubt, for a person to check, because sending it could pay twice.

## CONTEXT
- Read first: DURABILITY.md P7, P11, P40 and L5; THOUGHT_EXPERIMENTS.md F3, F5, F23, F46, and
  section 1's A6 (a double refund after a two-day outage); decisions 21, 22, 24 and 26.
- Changes `src/program.la`, `src/asm_effect_line.la`, `src/load.la`, `src/fingerprint.la`,
  `src/stops.la`, `src/vm.la`, `src/journal.la`, `src/host.la`, `src/simulate.la`,
  `src/sim_world.la`, `src/disassembler.la`, `examples/host.la`.
- Depends on decisions 15–26, all resolved. Freshness, checked when an intent is recorded, is the
  next PRP; it builds on the times recorded here.

## REQUIREMENTS

### Must Do
- **Time is the host's,** in whole seconds since 1970 (UTC), passed to the journal by every call
  that records something: `begin(r, now)` and `finish(seq, reply, now)`. There is one clock: the
  journal's entries record the host's time, and nothing in the VM reads a clock. A program that
  needs the time asks for it as a `read` effect, which the journal already records like any other.
- **An entry records when it was first sent** (`sent_at`), and keeps it on every retry.
- **Two declarations,** after the kind, in any order with `identity` and `doubt`:
  - `timeout N UNIT` on a `read` effect: a wait that gives up. `UNIT` is `seconds`, `minutes`,
    `hours` or `days`. On any other kind it is refused by `load` (`TimeoutOnWrite(name)`): a write
    that "times out" may have happened, which is an unknown reply, not a timeout.
  - `keys N UNIT` on a `set` or `change` effect: how long the other side remembers its key. On any
    other kind it is refused (`KeysOnUnkeyed(name)`).
- **Deadlines:** `journal.expire(seq, now)` records a wait past its deadline (`sent_at + timeout`)
  as `Refused("timed out")` and returns `Resume(Refused("timed out"))`; before the deadline, it
  returns nothing. `finish` on a wait past its deadline does the same, whatever the reply: the
  journal, not the reply's arrival, decides which came first.
- **Key lifetimes:** when a `set` or `change` effect would be sent again (`begin` on a pending
  entry, or `finish` with `Unknown`), and `now` is past `sent_at + keys`, it isn't: the answer is
  `InDoubt(entry)`, as for an irreversible effect under `doubt ask`.
- **The host:** `host.start`, `host.answer` and `host.check` take `now`; a new `host.tick(text,
  run, journal, now)` expires a passed deadline and runs on. `examples/host.la` reads the time
  from its `Clock` and has a `tick PROGRAM RUN` command; an answer after a deadline is reported.
- **The simulator** keeps a simulated clock that moves forward a seeded amount at each step, with a
  new fault, an outage, that moves it forward by days. Its world forgets keys after a lifetime
  (`key_memory`), as Stripe does, so a key sent after it is a new payment. Its rules add: no key
  sent again after its effect's declared lifetime, and no wait still waiting past its deadline.
- **Formats:** entries' `sent_at` and the declarations are saved (journals format 4); the
  declarations are in the fingerprint.

### Must NOT Do
- **No freshness of facts** (`Fresh`, ages of inputs): the next PRP.
- **No timers the program sets itself** (sleep, "every Monday"): a wait with a timeout covers
  waiting for the world; a program-set timer is a later step.
- **No clock skew handling between hosts:** with one host there is one clock; skew comes with
  leases.
- **No calendars or time zones:** seconds since 1970 only.

## DESIGN
- **Why waits are reads:** waiting for a decision asks the world a question and changes nothing;
  the request that started it, if any, is its own effect. Splitting them makes a timeout mean only
  "no answer came", never "the payment may or may not have happened".
- **Why the journal decides lateness:** the reply and the deadline race; whichever the journal
  records first wins, so every recovery of the run sees the same outcome (F5).
- **Why an expired key means doubt, not a resend:** past the lifetime, the other side treats the
  key as new, so a resend could do the effect twice. A person, or later an adapter that can look
  the effect up, must check first (A6, P7).

## TESTS
- [ ] `test/time_test.la`: a wait answered in time; expired by `expire`; answered late (refused as
      timed out, the late answer not recorded); a keyed retry inside its lifetime (sent again)
      and outside it (in doubt), both after a crash and after `Unknown`; `TimeoutOnWrite`,
      `KeysOnUnkeyed`; durations in each unit; declarations print back.
- [ ] `test/host_test.la`: `tick` before and after a deadline; a late answer.
- [ ] `test/simulate_test.la`: outages over 300 seeds, no broken rule; a journal that ignores key
      lifetimes is caught (by hand, not kept).
- [ ] Every existing test passes with `now` given.

## ACCEPTANCE
- [ ] The objective's two behaviours, by hand with the example host (with `tick` and a clock that
      the example can be told to move, for the demonstration).
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [ ] DECISIONS.md: a decision for time, timeouts and key lifetimes.

## CALLS MADE IN DISCOVERY (for review)
- **Seconds since 1970, from the host, recorded in the journal:** one clock (F46), and nothing in
  the VM that could read another.
- **Timeouts only on reads, key lifetimes only on keyed writes:** each declaration is refused where
  it would mean something unsafe.
- **Past a key's lifetime, a retry is in doubt rather than sent:** paying twice is worse than
  asking a person.
- **The journal decides whether an answer was late,** so recovery can't change the outcome.
- **The example host may be told the time** (`DIESEL_NOW`, seconds) so a demonstration can skip
  three days; without it, it uses its `Clock`.
