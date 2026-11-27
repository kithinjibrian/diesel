## FEATURE: A run that diverges from fixed code, without having acted on the world, is repaired: previewed, approved, then moved

## OBJECTIVE
A bug is fixed; some paused runs no longer fit the new code. Those whose divergent past never
changed anything outside are repaired, after a preview a person approves:

```
$ lughac run examples/host.la -- repair examples/waits_fixed.dasm w
w diverges at effect 1: the run recorded decision(8812), the fixed program asks refund(8812, 400)
repair: set aside effect 1, decision(8812), not yet answered; then refund(8812, 400) waits
run again with --apply to repair it.

$ lughac run examples/host.la -- repair examples/waits_fixed.dasm w --apply
effect 1 waits: refund(8812, 400), key refund/8812; saved to w.record
```

A run whose divergent past did change the world (a refund that was done) is refused, named, and
left for the next PRP, which adds compensations:
`w can't be repaired: effect 2, refund(8812, 400), was done, and only a compensation can undo it`.

## CONTEXT
- Read first: DURABILITY.md §7 (fixing a running program) and P14, P20, P23;
  THOUGHT_EXPERIMENTS.md F11–F13, F26–F28; decisions 23 (replay) and 31 (runs in a store).
- **The plan agreed in discussion:** repair in two PRPs. This one repairs runs whose divergence
  never acted on the world; the next adds declared compensations for those that did. One
  divergence at a time: repair the first, then the run is checked again.
- **What already works:** a run whose recorded effects all still fit moves by replay, its state
  recomputed by the new code (decision 23), which covers "behind, in state" when no effect was
  asked with the wrong value. This PRP covers "at the run's position" and divergences in effects
  that didn't change anything.
- Changes `src/journal.la`, `src/journal_bytes.la`, `src/host.la`, `src/runs.la`,
  `examples/host.la`; adds `src/repair.la`, `test/repair_test.la`, `examples/waits.dasm`,
  `examples/waits_fixed.dasm`.
- Depends on decisions 15–31, all resolved.

## REQUIREMENTS

### Must Do
- **`repair.plan(program, journal): Plan`**, which changes nothing:
  - `Fits`: the run's past fits the program; there is nothing to repair;
  - `Repair { at, set_aside, then }`: the run diverges at effect `at`, and every recorded entry
    from `at` on can be set aside, because none of them changed the world (below); `then` is
    what the moved run would do next: wait at a request, or end;
  - `NeedsCompensation { seq, entry }`: the first entry from `at` on that changed the world.
- **What can be set aside:** an entry that changed nothing outside: a `read`, answered or pending.
  Every other kind may have left a mark: a `set` may have written a value the fixed code never
  writes again, and a `change` or `irreversible` effect did something only a compensation can
  answer. Those, answered or pending, are `NeedsCompensation`.
- **`repair.apply(program, journal, now): Result<(Journal, Replayed), Plan>`** applies a `Repair` plan: the
  entries from `at` on move to the journal's **set-aside history** with the reason
  `repaired against the fixed program`, and the run is rebuilt by replay against the shortened
  journal, so its state is the fixed code's. Any other plan is returned unapplied.
- **The journal keeps what was set aside** (`history`), saved with it (format 7), so a run's
  journal still says everything it asked.
- **`host.repair(text, journal, apply, now)`** (the journal alone rebuilds the run) and **`runs.repair(store, …)`**, under the lease:
  without `apply` they return the plan's preview; with it, the repaired run and journal, saved
  fenced.
- **The example host:** `repair PROGRAM RUN` prints the preview; `repair PROGRAM RUN --apply`
  repairs. Running `--apply` is the approval.
- **`examples/waits.dasm` and `examples/waits_fixed.dasm`:** a refund that reads the order, waits
  for a manager's decision, and refunds; and the same with the rule fixed: refunds up to $500
  need no decision. A run waiting for a decision it no longer needs is repaired.

### Must NOT Do
- **No compensations,** for `set`, `change` or `irreversible` effects that were done or may have
  been: the next PRP.
- **No repair beyond the first divergence** in one step: after a repair, the run is checked again
  and may be repaired again.
- **No automatic repairs:** a person approves every one, by `--apply`.
- **No history declarations** ("old runs had no fraud check"): setting entries aside replaces them
  for runs this PRP can repair.

## DESIGN
- **Why setting aside is safe exactly for reads:** a read changed nothing, and the fixed code reads
  again what it needs. A set might seem safe too, since writing the right value replaces the wrong
  one, but only if the fixed code writes it again, which can't be known before it runs: a set the
  fixed code never repeats leaves the wrong value in the world. So sets wait for compensations.
- **Why entries after the divergence go too:** they were decided on the old code's path; the fixed
  code makes its own decisions from the divergence on, and replays its way there from the history
  that still fits.
- **Why the history is kept:** a run's journal must still say everything it asked, for inspection
  and audit.

## TESTS
- [x] `test/repair_test.la`: `Fits`; a run waiting at a read the fixed code doesn't ask, repaired
      and moved; a run past a changed read, repaired; a `set`, a pending `change`, a done `change`
      and a done `irreversible`: `NeedsCompensation` naming them; the history saved and restored; a repaired
      run replays against its new journal byte for byte; a second divergence after a repair is
      planned again.
- [x] `test/host_test.la` / `test/lease_test.la`: preview and apply through `host` and `runs`; a
      repair while another host holds the run is busy.

## ACCEPTANCE
- [x] The objective's two commands work by hand, and a run with a done refund is refused by name.
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [x] DECISIONS.md: a decision for repair by setting entries aside.

## CALLS MADE IN DISCOVERY (for review)
- **Only reads can be set aside;** every other kind, answered or pending, needs a compensation.
- **Everything from the divergence on is set aside together,** and the fixed code takes over from
  there.
- **Set-aside entries stay in the journal's history,** and a key one used gets the next attempt
  number when a new effect would use it.
- **Approval is running the repair with `--apply`** after seeing its preview.
