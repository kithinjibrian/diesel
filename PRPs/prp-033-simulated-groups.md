## FEATURE: The simulator runs programs that GATHER: every ask sent at once, each answered on its own timeline, under faults

## OBJECTIVE
A program that gathers can be tried under the simulator's faults, and its scripted world answers
the asks side by side rather than one after another:

```
let mut c = simulate.every_fault();
// Sent together at t: acme answers at t+20m, bolt at t+50m, cord never.
c.scripts["quote"] = [
    Scripted { after: 20 * MINUTE, reply: Some(Value.Int(900)) },
    Scripted { after: 50 * MINUTE, reply: Some(Value.Int(850)) },
    Scripted { after: 0, reply: None },
];
let r = simulate.run(gather_quotes, 1, simulate.no_faults(c));
// r.calls: note([900, 850, refused: timed out]); bolt's answer is in time,
// though it would have come at 70 minutes had the asks gone one by one.
let s = simulate.explore(gather_quotes, 300, c);   // no rule broken
```

```
$ lughac run examples/simulate.la -- examples/gather.dasm 300
```

Today a run that gathers ends `Stuck("GATHER isn't simulated yet")`, so neither the graders nor
the fault search can judge one. Round 4's quotes task can't be rerun with GATHER until this works.

## CONTEXT
- Read first:
  - decision 40 (groups) and decision 39 (scripted answers);
  - decisions 20 and 24 (the simulator and its faults);
  - `src/sim_host.la` (`drive`), `src/sim_world.la` (`respond`, `scripted`),
    `src/host_group.la` (`gathered`).
- Changes:
  - `src/sim_host.la`: a `YieldGroup` goes to the new module instead of ending `Stuck`.
  - New `src/sim_group.la`: one round of a group (record, send, deliver, resume). `sim_host.la`
    is at 332 lines, and a group's round is about as long as the single effect's.
  - `Disk` moves to `src/sim_world.la` (or `sim_group.la`), so both modules can save to it
    without importing each other.
  - `test/host_group_test.la`: the test that the simulator refuses groups goes.
- New tests: `test/sim_gather_test.la`.
- Depends on decisions 15–40, all resolved.
- After this PRP, outside it (experiment code): rerun round 4's quotes task with GATHER in the
  dasm guide, the grader asking for the 850 order.

## REQUIREMENTS

### Must Do
- **A group is sent at once:**
  - On a `YieldGroup`, the host saves the run, records every ask in the journal with one `begin`
    each (`host_group.gathered`), and saves the journal.
  - Every ask still waiting is then sent at the same moment.
  - Asks the journal already answered aren't sent.
- **Each ask on its own timeline:**
  - Each reply is worked out from the shared send time: a scripted ask answers at send time +
    `after`, an unscripted wait an hour after the send, a lookup at once.
  - The replies are then delivered in the order they arrive, the clock moving to each in turn.
  - A late or missing answer moves the clock past the shared deadline, so the journal times the
    ask out, as for a single wait.
  - An ask with no deadline and no answer ends the run `Stuck`, naming the effect.
- **The run resumes once:** when every ask has its answer or refusal, with the answers in place
  order (`resume_all`). The clock then stands at the last delivery.
- **Faults keep their meaning, per ask:**
  - A crash can come before the run is saved, while the run file is torn or lost, before the group
    is recorded, before it is sent, before any one reply is recorded, or before the run resumes.
  - A lost reply to one ask is a crash after the asks before it were recorded.
  - An unknown reply sends that ask again with its key, at the moment it arrived.
  - After a crash, recovery restores the run waiting on the group. Answers already recorded come
    from the journal; the rest are sent again.
  - A scripted ask keeps its script entry and its first send time across retries and crashes, so
    a fault never moves an arrival or the deadline.
  - An outage moves the clock on, and asks still waiting after it time out.
- **Repairs:** a repair's pause at place `until` pauses before recording a group that holds that
  place.
- **Determinism:** a seed and a config still describe one history.

### Must NOT Do
- **No change to the simulator's rules.** They judge each effect by its key and the run by its
  ending; a group's asks are ordinary effects, and a timed-out ask already marks the run as told
  of a timeout.
- **No scripts keyed by argument:** the nth distinct ask, in place order, as now. A group asks in
  place order, so the nth supplier gets the nth entry.
- **No faults between sending one ask and the next:** a group goes out at one moment. Partial
  sends are a crash before sending, after which every ask is sent again.

## DESIGN
- **Why the replies are worked out first and delivered after:** `respond` moves the world's clock
  to when an answer comes. Working each reply out from the shared send time and then sorting by
  arrival makes asks overlap in time, which is what GATHER is for, without changing `respond`.
- **Why recording goes through `host_group.gathered`:** the simulated host keeps a group exactly
  as the real one does, so the simulator checks the real code.

## TESTS
- [x] `test/sim_gather_test.la`:
  - answers at 20 and 50 minutes and one never, under an hour's deadline: the program sees
    `[900, 850, refused: timed out]`;
  - answers arriving in reverse order land in place order;
  - an unscripted group: every ask is answered and the run finishes;
  - a group with no deadline and an ask never answered ends `Stuck`, naming the effect;
  - a lost reply to one ask: the same answers as with no faults, and no other ask answered twice
    from the world after it was recorded;
  - an outage while the group waits: the asks still waiting time out;
  - 300 seeds of every fault on the quotes program break no rule, and every finished run saw
    either the faultless array or one with timeouts;
  - the same seed gives the same report;
  - a repair of a run that gathered before its divergence.
- [x] `test/host_group_test.la`: the test that the simulator refuses groups is removed.
- [x] Every existing simulator test passes unchanged.

## ACCEPTANCE
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] `lughac run examples/simulate.la -- examples/gather.dasm 300` breaks no rule
- [x] Every `public` item documented; CHANGELOG updated
- [x] DECISIONS.md: decision 40's "groups in the simulator" exclusion is struck, with a line
      saying how the simulator sends groups

## CHANGES MADE WHILE BUILDING (for review)
- **`Disk` stayed in `sim_host.la`:** the group's round takes the journal file as `mut
  disk.journal`, so nothing had to move.

## CALLS MADE IN DISCOVERY (for review)
- **Replies are worked out from the shared send time, then delivered by arrival:** asks overlap
  in time with no change to how the world replies.
- **Faults per ask after the group goes out, none during the send:** a group leaves at one moment.
- **No new simulator rules:** a group's asks are effects the existing rules already judge.
- **The quotes rerun is experiment work after this PRP,** as earlier rounds were.
