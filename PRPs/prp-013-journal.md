## FEATURE: A journal records every effect before and after it is performed, and says what a host may do after a crash

## OBJECTIVE
A host records each effect in a journal before sending it and after it's answered. After a crash
at any point, the run's saved state and the journal together say exactly what to do, and an
effect is never performed twice where its kind forbids it:

```lugha
let mut j = Journal.new("refund-8812");
// The run asks refund(8812, 400): a `change` identified by the order.
match j.begin(request) {
    .Ok(.Perform(intent)) => {
        // intent.key == "refund/8812", intent.args == [8812, 400]
        let reply = payments.refund(intent);     // the world
        j.finish(intent.seq, reply)?;
        machine.resume(reply)
    }
    .Ok(.Answered(v)) => machine.resume(v),      // already done: never sent again
    .Ok(.InDoubt(entry)) => ...,                 // an irreversible effect may have happened
    .Err(e) => ...,                              // the run and the journal disagree
}
```

A test crashes a host running the refund program at every point of every effect, restarts it
from what it had saved, and checks the world: one approval request, one refund, and the final
email sent at most once, with a doubt reported whenever it can't be known.

## CONTEXT
- Read first: THOUGHT_EXPERIMENTS.md section 1 (the protocol, crash points a–d) and findings F1,
  F2, F7, F31; DURABILITY.md L5; decisions 17, 19 and 20.
- `src/vm.la` is at 483 lines. This PRP first moves `Fault`, `RunError`, `Stop` and `Request` into
  a new `src/stop.la`, with no change in behaviour (imports in `src`, `test` and `examples` change
  from `vm` to `stop`).
- Adds `src/journal.la`, `test/journal_test.la` and `test/crash_test.la`; changes `src/vm.la`,
  `src/snapshot.la`.
- Depends on decisions 15–20, all resolved.

## REQUIREMENTS

### Must Do
- **The split, first and on its own,** with every test passing before anything is added.
- **A run counts its effects.** `Request` gains `seq: i64`: how many effects the run asked before
  this one. The count is part of a saved run, so the snapshot format becomes version 2.
  `Vm.request(): Option<Request>` gives back the request a waiting run is waiting on, so a host
  that restored a run can ask the journal about it again.
- **`journal.la`:**
  - `Journal { run: string, entries: Entry[] }`; `Journal.new(run)`; one entry per effect the run
    asked, in order, its position its `seq`.
  - `Entry`: the effect's name and kind, the request's arguments, its key, and its state:
    `Pending` (recorded, not yet answered) or `Done(Value)`.
  - **Keys** are made once, when the entry is recorded, and stored: `"{effect}/{identity values
    joined by /}"` when the effect has an identity, so one refund per order holds across runs;
    otherwise `"{run}/{seq}"`. A `read` gets a key too, though nothing needs it. Keys are never
    recomputed (F1).
  - `begin(mut self, r: Request): Result<Begin, JournalError>`:
    - `r.seq` past the end of the journal: `Gap(seq, len)` (the journal is behind the run: lost
      or old);
    - `r.seq` names an entry: its effect and arguments must equal the request's, or
      `Diverged(seq)`. A `Done` entry gives `Answered(value)`; a `Pending` one is a crash after it
      was recorded: `Perform(intent)` again with the stored key and arguments for `read`, `set`
      and `change`, and `InDoubt(entry)` for `irreversible`;
    - `r.seq` is the next entry: if the effect has an identity and an earlier entry of the same
      effect and identity is `Done`, the new entry is recorded `Done` with that value and
      `Answered(value)` is returned, sending nothing (F31). Otherwise it is recorded `Pending` and
      `Perform(intent)` is returned.
  - `Intent { seq, effect, kind, args, key }`: what to send, always taken from the entry, never
    from the request a second time (F2).
  - `finish(mut self, seq: i64, answer: Value): Result<(), JournalError>`: the entry must exist
    and be `Pending` (`NotPending(seq)` otherwise); it becomes `Done(answer)`.
  - `save(self): u8[]` and `journal.restore(bytes): Result<Journal, JournalRestoreError>`, in the
    style of saved runs: magic `DSLJ`, version 1, the run's name, then the entries; nothing
    trusted, nothing left over.
- **`JournalError`** with `Display`: `Gap`, `Diverged`, `NotPending`, each with its numbers.

### Must NOT Do
- **No files and no real world:** this is the library; a host using it on disk is the next PRP.
- **No retry limits, key lifetimes, timeouts or reply mapping** (done / not done / unknown):
  `finish` takes whatever value the host was answered with.
- **No doubt policy:** `InDoubt` hands the decision to the host; declaring it per effect (F4)
  comes later.
- **No replay against new code:** the request check here is against the same program. Replay is
  the PRP after next.

## DESIGN
- **Where crashes leave the journal:** a host saves the run when it yields, then records the
  intent, sends, records the result, resumes. The journal is therefore at most one entry ahead of
  the saved run, and the request's `seq` says which case it is (THOUGHT_EXPERIMENTS.md section 1,
  points a–d). A crash after resuming but before the next save restores the older run, which asks
  the same effect again and gets `Answered` from the journal.
- **The crash test's world** is a small fake in the test: an approvals service and a payments
  service that ignore a repeated key, and an email service that doesn't, each counting what it
  really did.

## TESTS
- [ ] After the split, before any new code: all 263 tests pass.
- [ ] `test/journal_test.la`: keys with and without identity; `begin` for a new effect, a finished
      one, a pending `change` (retried with the stored arguments) and a pending `irreversible`
      (`InDoubt`); identity answered from an earlier entry without sending; `Diverged`; `Gap`;
      `finish` twice is `NotPending`; save and restore round trip, and refused bytes.
- [ ] `test/crash_test.la`: the refund program with a third effect `email(8812)`, `irreversible`;
      a host loop in the test that saves the run and the journal as bytes where a real host would,
      and "crashes" by throwing away everything but those bytes. For every effect and every crash
      point (before the intent, after it, after sending, after the result, after resuming): the
      approvals service saw one request, the payments service refunded once, and the email was
      sent at most once, with `InDoubt` returned exactly when it may have been.
- [ ] `test/snapshot_test.la`: the effect count survives saving; version 1 bytes are refused.

## ACCEPTANCE
- [ ] The crash test passes for every point.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated where they change
- [ ] DECISIONS.md: a decision for the journal (entries, keys, `begin`'s rules).

## CALLS MADE IN DISCOVERY (for review)
- **The VM counts effects,** because only the run knows whether a request is a new effect or the
  same one asked again after a restore; a journal can't tell them apart on its own.
- **Identity keys leave out the run:** "one refund per order" must hold when the same order is
  refunded by a second run, which is P16's failure.
- **A pending `read`, `set` or `change` is retried; a pending `irreversible` is in doubt:** the
  kinds from decision 19, now doing their job.
- **An identity match answers from the journal and records an entry anyway,** so entry positions
  keep matching the run's effect count.
- **The journal's bytes follow the saved run's style** (magic, version, checked restore), using
  `bytes.la`.
- **`stop.la` takes the types a run gives back,** the part of `vm.la` that callers import, so the
  VM's file keeps only the machine.
