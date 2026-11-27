## FEATURE: A branch's decision reaches every register it could have written, whichever path ran

## OBJECTIVE
An email that steers a refund by *not* triggering a check is caught, as one that triggers it is:

```
.effect inbox 1 read untrusted
.effect refund 2 change identity 0 trusted

.function main 0 4
    LOADBOOL r2, true          ; safe = true
    LOADK    r0, 8812
    EFFECT   r0, inbox         ; effect 0: the email, untrusted
    ...                        ; r3 = whether it says STOP
    JMPF     r3, meet
    LOADBOOL r2, false         ; safe = false, only if it said STOP
meet:
    JMPF     r2, done          ; if safe: refund
    ...
    EFFECT   r0, refund
done:
    RETNIL
```

When the email doesn't say STOP, `r2` is never written, but its value was still decided by the
email. Today the refund rests on nothing and goes out; after this, `r2` carries the email's label
at `meet` on both paths, and the trusted refund is refused:
`refused: untrusted: it rests on inbox`.

## CONTEXT
- Read first: decision 28 (provenance, and the known limit this closes), 29 (freshness), 30
  (untrusted text); `src/flow.la`, `src/labels.la`; `test/provenance_test.la`'s known-limit test.
- **Explained and agreed in discussion:** load works out, for every meeting point, which
  registers any branch meeting there could write; when the run reaches it and the branch's scope
  closes, those registers take the branch's label, written or not.
- `src/vm.la` is at 497 lines and changes by one call. If it passes 500, stop and propose a split.
- Changes `src/flow.la`, `src/labels.la`, `src/load.la`, `src/vm.la`, `test/provenance_test.la`;
  adds `examples/unless_stop.dasm`, `test/untaken_test.la`.
- Depends on decisions 15–35, all resolved.

## REQUIREMENTS

### Must Do
- **At load:** for each function, for every meeting point of a `JMPF`, the registers written by any
  instruction on a path from such a `JMPF` before its meeting point: an ordinary instruction's
  destination, an `EFFECT`'s result register, a `CALL`'s result register. One set per meeting
  point, the union over every `JMPF` meeting there, since their scopes are joined at run time.
- **At run time:** when a scope closes at its meeting point, every register in that point's set,
  in the running frame, has the scope's label joined into it.
- **Unchanged:** a write still replaces a register's label (so a temporary written again after
  the branch loses the mark); a branch on an unlabelled condition opens no scope and marks
  nothing; a branch whose paths only meet at the function's end marks nothing more (its
  registers end with the frame, and the return value already carries the branch label).
- **No format changes:** the sets come from the code, so saved runs, fingerprints and replay are
  as they were.
- **`examples/unless_stop.dasm`:** the objective's program, refused on both paths.

### Must NOT Do
- **No refusing writes in branches** (the "no-sensitive-upgrade" approach): marking at the meeting
  point gives the same safety without stopping programs.
- **No narrower sets by finer analysis** (registers dead after the meeting point, and so on):
  the extra marks are harmless while a later write clears them.
- **No records:** when they come, fields written in a branch need the same treatment.

## DESIGN
- **Why mark at the meeting point:** it is where the scope already closes, and where the two paths
  are the same again: every register either path could have changed now depends on which path
  ran. Doing it there keeps the run loop to the push and pop it has.
- **Why one set per meeting point:** scopes with the same meeting point are joined, so the closing
  scope may hold several branches' labels; the union of their sets is never less than needed.
- **The cost:** registers written inside a branch and read after it without being written again
  depend on the branch, as they should. Temporaries rewritten later lose the mark. Labels can grow
  somewhat larger, which freshness and taint checks read as more dependencies: safe, sometimes
  stricter than needed.

## TESTS
- [x] `test/provenance_test.la`: the known-limit test now gives `[0]` on both paths; the objective
      program refused on both paths; a fraud flag that lowers a limit, stale on the path that
      doesn't lower it, refused as stale; nested branches each marking their own set; a loop on a
      labelled counter; a temporary written again after the branch losing the mark; a branch on
      an unlabelled condition marking nothing; a register written only by a `CALL` or an `EFFECT`
      inside the branch; a replayed run saving to the same bytes.
- [x] `test/untaken_test.la`: the sets of an if, an if/else, a loop, and two
      branches sharing a meeting point.
- [x] Every existing test passes, the simulator's included.

## ACCEPTANCE
- [x] `examples/unless_stop.dasm` refused on both paths by hand with the example host.
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] Every `public` item documented; CHANGELOG and TODO updated
- [x] DECISIONS.md: decision 28's known limit marked closed, and a decision for marking at the
      meeting point.

## CALLS MADE IN DISCOVERY (for review)
- **Marked at the meeting point, from sets computed at load,** rather than refusing writes.
- **One set per meeting point,** the union of the branches that meet there.
- **Calls and effects count as writes of their result register;** a callee's own registers don't.
- **No change to any saved format.**
