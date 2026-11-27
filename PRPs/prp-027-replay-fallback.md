## FEATURE: A saved run that can't be read is rebuilt from its journal

## OBJECTIVE
A run's saved file is a cache; its journal is the truth. When the saved run can't be read (torn,
damaged, empty, or saved in a format this VM no longer reads), the host rebuilds the run by
replaying its journal, as it already does when the program has changed, and says so:

```
$ lughac run examples/host.la -- answer examples/refund_then_email.dasm r 1 true
the saved run couldn't be read (the saved run ends too soon); rebuilt from its journal
effect 2 waits: email(8812), key r#2; saved to r.record
```

Before, the same command refused: `r: the saved run ends too soon`, and the run was stuck for good
though its journal held everything needed.

## CONTEXT
- Read first: decision 23 (replay; the journal is the truth, a saved run a cache of it);
  `src/host.la`'s `restored`; `src/sim_host.la`'s `recover`, which already does this.
- **Why it matters beyond torn files:** the saved-run format will change as the VM grows; with
  this, a run saved in an old format carries on by replay rather than being stranded.
- Changes `src/host.la`, `src/host_repair.la`, `examples/host.la`, `test/host_test.la`.
- Depends on decisions 15–34, all resolved.

## REQUIREMENTS

### Must Do
- **`host.answer` and `host.tick`:** when the saved run can't be restored for any reason, the run
  is rebuilt by replaying its journal against the program. Replay that diverges is refused as
  now (`Diverged`); replay that ends the run ends it, as now.
- **The host says so:** `Waiting` carries why the saved run was rebuilt (`rebuilt`, empty when it
  wasn't; a run that ends at once is over, and its output says what it did); the example host prints
  `the saved run couldn't be read (WHY); rebuilt from its journal`. A run moved to a changed
  program by replay isn't reported as rebuilt: that is ordinary.
- **`Refusal.Restoring` goes,** since nothing returns it any more.
- **A journal that can't be read is still refused** (`JournalRestoring`): there is nothing to
  rebuild from.

### Must NOT Do
- **No repair of the saved file in place:** the next save writes a good one.
- **No change to the simulator,** which already rebuilds this way.

## DESIGN
- **Why rebuild silently-but-said, not refuse:** replay is exactly as safe here as for a changed
  program: the VM is deterministic and every answer comes from the journal, so the rebuilt run is
  the run. Refusing strands a run whose truth is intact; saying so lets a person notice a disk
  that is damaging files.

## TESTS
- [x] `test/host_test.la`: a torn run, an empty one, and one of an unknown format each carry on by
      replay, saying why; a run that fits a changed program isn't reported rebuilt; a torn run
      whose journal can't be read is still refused; every one-byte change of a saved run still
      carries on or is refused, never panics.

## ACCEPTANCE
- [x] The objective's command, with the run's bytes in `r.record` damaged by hand.
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] Every `public` item documented; CHANGELOG and TODO updated
- [x] DECISIONS.md: decision 23 amended, or a short new one, for rebuilding unreadable runs.

## CALLS MADE IN DISCOVERY (for review)
- **Every reason a saved run can't be read falls back to replay,** not only torn files.
- **The host reports a rebuild;** a move to a changed program it doesn't.
- **`Refusal.Restoring` is removed** rather than left unused.
