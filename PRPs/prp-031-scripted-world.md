## FEATURE: The simulator's world answers on a timeline: each service a sequence of answers, each after its own delay, or never

## OBJECTIVE
A simulation can say how the world behaves over time, so programs that depend on timing can be
tested:

```
let mut c = simulate.every_fault();
// Two suppliers answer at 20 and 50 minutes; the third never does.
c.scripts["quote"] = [
    Scripted { after: 20 * MINUTE, reply: Some(Value.Int(900)) },
    Scripted { after: 50 * MINUTE, reply: Some(Value.Int(850)) },
    Scripted { after: 0, reply: None },
];
// Unpaid at the first two looks, paid at the third.
c.scripts["paid"] = [
    Scripted { after: 0, reply: Some(Value.Bool(false)) },
    Scripted { after: 0, reply: Some(Value.Bool(false)) },
    Scripted { after: 0, reply: Some(Value.Bool(true)) },
];
```

Today every service gives the same answer each time it is asked, and a wait answers an hour later,
whatever the scenario. The next experiments need suppliers that answer at different times, an
invoice that becomes paid, a manager who never answers.

## CONTEXT
- Read first: decisions 20 and 24 (the simulator and its faults), 27 (time, timeouts); EXPERIMENTS.md
  "Next" and the discussion before round 4: tasks where diesel may fit poorly (fan-out under a
  deadline, recurring work, racing events) can't be expressed without this.
- Changes `src/simulate.la` (Config), `src/sim_world.la` (reply), `src/sim_host.la` (a wait that
  can never end); tests in `test/sim_script_test.la`.
- The Python control's harness gets the same scripts, outside this PRP (experiment code).
- Depends on decisions 15–38, all resolved.

## REQUIREMENTS

### Must Do
- **`Config.scripts: Map<string, Scripted[]>`**, by effect name; `Scripted { after: i64, reply:
  Option<Value> }`. The nth distinct ask of an effect in a run (a new place in the run, not a retry
  of one) gets the nth entry; past the last, the last repeats. Retries of one ask get the same
  entry. An effect with no script behaves as now.
- **`after`:** seconds from when the ask is first sent until the answer comes; the world's clock
  moves on by that much before the reply. Waits with no script keep today's hour.
- **`reply: None`:** no answer ever comes.
- **Against a wait's timeout:** when the answer would come later than the wait's deadline, or never,
  the world's clock moves past the deadline and the journal records the wait as timed out, as for
  any late answer: the program gets `refused: timed out`, and the run counts as told of a timeout
  (as the rules already treat timeouts).
- **A wait with no timeout and no answer** ends the run `Stuck("… waits for ever")`, naming the
  effect: not a broken rule of the world, but a run that can't finish.
- **Faults keep their meaning:** a lost or unknown reply to a scripted ask is the same answer when
  it is asked again; a crash before the answer comes doesn't move the script on.
- **Determinism:** a seed and a config still describe one history.

### Must NOT Do
- **No timelines keyed by argument:** the nth ask of an effect, whatever its arguments. Enough for
  the planned tasks; keyed scripts can come if a task needs them.
- **No concurrency in the VM:** this changes only how the simulated world answers.
- **No change to the simulator's rules.**

## DESIGN
- **Why the nth distinct ask, not the nth send:** a retry must get the answer its first send would
  have, or faults would change what the world did.
- **Why late answers become timeouts through the journal:** the journal already decides which came
  first, an answer or the deadline (decision 27); the simulator just moves the clock past it.

## TESTS
- [ ] `test/sim_script_test.la`: a sequence answered in order and the last repeating; a retry after
      a lost reply getting the same entry; a delay moving the clock (seen by a freshness limit); an
      answer later than the wait's deadline timing out; `None` on a wait with a timeout timing out;
      `None` with no timeout ending `Stuck`; an unscripted effect unchanged; 300 seeds of faults on
      a scripted program breaking no rule; the same seed giving the same report.
- [ ] Every existing simulator test passes unchanged.

## ACCEPTANCE
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG updated
- [ ] DECISIONS.md: a short decision for scripted answers.

## CALLS MADE IN DISCOVERY (for review)
- **Scripts by effect name, by the nth distinct ask,** the last repeating.
- **`after` counts from the first send;** late or missing answers on a wait become timeouts through
  the journal.
- **A wait that can never end is `Stuck`,** not a broken rule.
