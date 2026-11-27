## FEATURE: A deterministic simulator runs a program through crashes, lost replies and torn files chosen by a seed, and checks the world afterwards

## OBJECTIVE
One command tries a program against a thousand different histories of failure, and any failure it
finds can be replayed exactly from its seed (the numbers below are illustrative):

```
$ lughac run examples/simulate.la -- examples/refund_then_email.dasm 1000
1000 seeds, 2731 crashes, 412 lost replies, 96 torn run files: no effect repeated, none lost

# With a deliberately broken host (retrying irreversible effects), it finds the bug and its seed:
seed 17 breaks a rule: email (key refund#2) was performed 2 times
  effect 0 approve: performed
  effect 1 refund: crash before recording the answer; recovered from the run file
  effect 1 refund: performed again with key refund/8812; the payments service ignored it
  effect 2 email: reply lost; recovered from the run file
  effect 2 email: performed again
```

## CONTEXT
- Read first: DURABILITY.md L7 (crash testing, deterministic simulation testing);
  THOUGHT_EXPERIMENTS.md section 1 (the crash points) and method 2's incidents; `test/crash_test.la`,
  which this generalises; decisions 20–23.
- Adds `src/simulate.la`, `examples/simulate.la`, `test/simulate_test.la`.
- Depends on decisions 15–23, all resolved.
- Lugha you'll need: `std.random`'s `random.seeded(seed)` (`lughac skill
  library/numbers-time-random`).

## REQUIREMENTS

### Must Do
- **A simulated world:** one service per effect. It answers every effect with a value from a table
  the caller gives (by effect name; `true` when it isn't listed), and counts what it really did.
  `read`, `set` and `change` services remember the keys they have seen and answer a repeat with the
  first answer, doing nothing; an `irreversible` service does it again.
- **A simulated host,** the host of decisions 21–22: it saves the run when it yields, records the
  intent, saves the journal, sends, records the answer, saves the journal, resumes. An effect in
  doubt is resolved by the world's own record: the host asks the service whether it was done (a
  test-only power, standing in for a person checking).
- **Faults, drawn from the seed** at each step of each effect, each with a probability the caller
  sets:
  - a crash at any of the host's five points (as in `crash_test.la`): everything but the saved
    bytes is lost, and the host starts again from them;
  - a lost reply: the service did it, the host never heard, and crashes;
  - a torn run file: the saved run is cut short; on recovery `restore` refuses it, and the host
    falls back to replaying the journal against the program (the journal is the truth);
  - a lost run file: the same fallback.

  At most `max_crashes` faults per run, so every run ends.
- **`simulate.run(text, seed, config): Report`:** the program run once under the faults its seed
  chooses. `Report` holds the seed, how many of each fault happened, how the run ended, what the
  world did per key, the effects reported in doubt, a trace of events, and the **broken rules**:
  - the run didn't end the way a run with no faults ends (its result and the keys the world acted
    on);
  - a key of a `set` or `change` effect the world acted on more than once;
  - an `irreversible` effect done more than once, or not done and not reported in doubt.
- **`simulate.explore(text, seeds, config): Summary`:** runs each seed, adds up the faults, and
  keeps the first report that broke a rule.
- **`examples/simulate.la PROGRAM [SEEDS]`** prints the summary, or the failing seed and its trace;
  exit 0 when no rule broke, 1 when one did.

### Must NOT Do
- **No changing programs during a simulation** (deploys): replay against a new program is tested
  by `replay_test.la`; mixing deploys in is later work.
- **No concurrency:** one host at a time, so no two-worker races; those need leases.
- **No timing:** waits, timeouts and freshness aren't simulated, since the VM has no clock yet.

## DESIGN
- **Why deterministic:** the VM is deterministic, the world is a value, and every fault comes from
  `random.seeded(seed)`, so a seed is a complete description of a history. A failing seed is a bug
  report anyone can rerun.
- **Recovering from a torn run file by replay** is the first use of the journal as the source of
  truth for recovery, not only for checking changed code: the saved run is a cache that can be
  rebuilt.
- **`crash_test.la` stays:** its fixed fifteen scenarios are the readable specification; the
  simulator covers what nobody would write by hand.

## TESTS
- [ ] `test/simulate_test.la`:
  - the same seed gives the same report, twice;
  - with no faults, the report matches a plain run;
  - the refund program with an email: 500 seeds, every fault turned on, no broken rule;
  - a torn run file is recovered by replay, and the run ends as a fault-free one does;
  - an effect left in doubt by a crash is resolved and reported;
  - a program that faults by itself is reported as ending in that fault, not as a broken rule.
- [ ] By hand, not kept as a test: breaking the journal on purpose makes some seed fail, and its
      trace shows how.

## ACCEPTANCE
- [ ] `lughac run examples/simulate.la -- examples/refund_then_email.dasm 1000` reports no broken
      rule, run by hand.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md (the commands) updated
- [ ] DECISIONS.md: a decision for the simulator (its world, its faults, the rules it checks).

## CALLS MADE IN DISCOVERY (for review)
- **Faults are drawn per step with set probabilities,** with a cap per run, rather than walking
  every combination: combinations grow too fast, and a seed is enough to reproduce any one.
- **The world resolves doubts in the simulation:** a person would check whether the email went;
  the simulator, which knows, plays that person, so a run can end and be checked.
- **The rules are judged against a fault-free run of the same program,** so the simulator needs no
  knowledge of what a program is meant to do.
- **A torn or lost run file falls back to replay,** using the journal as decision 21 intended.
