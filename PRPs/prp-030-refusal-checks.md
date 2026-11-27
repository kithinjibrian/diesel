## FEATURE: Checking whether an untrusted answer was refused doesn't taint what follows

## OBJECTIVE
A program may check whether reading untrusted text was refused, and still act on a person's
review afterwards:

```
.effect inbox 1 read untrusted
.effect review 1 read vouches timeout 1 days
.effect refund 2 change identity 0 trusted

.function main 0 4
    LOADK   r0, 77
    EFFECT  r0, inbox             ; untrusted text
    REFUSED r1, r0
    JMPF    r1, have_mail         ; was it refused? decided by the host, not the text
    RETNIL
have_mail:
    EFFECT  r0, review            ; a person decides
    ...
    EFFECT  r0, refund            ; today: refused, "untrusted: it rests on inbox"
```

Today the refund is refused: the branch on `REFUSED` makes everything after it rest on the inbox,
since its paths only meet at the function's end. After this, the refund goes ahead: the check
rests on whether the inbox read was refused, which counts for freshness but not for taint.

## CONTEXT
- Read first: decisions 28 and 36 (provenance and branches), 29 (freshness), 30 (untrusted text);
  the open question "Whether a refusal of an untrusted answer taints what follows";
  EXPERIMENTS.md round 2, where all three diesel `amount` programs failed this way.
- **Decided by the user:** untaint the check; freshness still counts it.
- **Why it's sound for taint:** `untrusted` marks the text an effect returns. Whether it was
  refused is decided by the host (a timeout, a stale fact, a refusal of the VM's own) or by the
  service failing, not by the text's content. The remaining exposure, recorded in the decision:
  a party that can make the service refuse can choose which branch runs, though not what any
  value says.
- Changes `src/labels.la`, `src/vm.la` (if needed), `src/snapshot.la` (restore's label check),
  `src/journal_checks.la`, `src/sim_world.la`, `docs/DASM_GUIDE.md`; tests in
  `test/refusal_test.la`; adds `examples/checked_inbox.dasm`.
- Depends on decisions 15–37; resolves the open question.

## REQUIREMENTS

### Must Do
- **A second kind of dependence, in the same label:** a label holds effect numbers, as now, for
  "rests on what effect `s` said", and **refusal marks**, for "rests only on whether effect `s`
  was refused". A refusal mark for effect `s` is written `-(s + 1)`, so labels stay sorted sets of
  integers and every existing union, branch and call rule carries marks unchanged.
- **`REFUSED rA, rB`:** `rA`'s label is `rB`'s label with every effect number turned into its
  refusal mark (marks already there stay), joined with the branch label as for any write.
- **Freshness counts both:** a refusal mark for `s` is checked against `s`'s age like the effect
  number itself.
- **Taint counts only effect numbers:** a refusal mark never makes an answer tainted, nor a
  trusted effect refused.
- **Requests and journal entries** carry the marks in `depends` as they come (negative numbers
  first, ascending); the journal's checks, the simulator's world and restore's label check read
  them as above. A mark naming an effect not yet asked is refused on restore, as for a number.
- **The guide:** says that checking an answer for refusal is always safe, even an untrusted one.
- **Example:** `examples/injection_reviewed.dasm` or a new `examples/checked_inbox.dasm`: the
  objective, refunding after the review.

### Must NOT Do
- **No change for values:** an untrusted answer's value, and anything computed from it, still
  taints exactly as now.
- **No new saved format:** marks are integers in labels, which saved runs and journals already
  hold; old saved runs have none, so they read the same.

## DESIGN
- **Why marks in the same label rather than a second label:** every rule that moves labels
  (writes, branches, calls, returns, the marking at meeting points) carries them unchanged, so
  only the two places that judge labels, freshness and taint, learn the difference.
- **Why freshness still counts a mark:** acting because a fact was or wasn't refused is still
  acting on it as of when it was asked.

## TESTS
- [x] `test/untrusted_test.la`: the objective refunds after the review; branching on an untrusted
      answer's value is still refused; a value computed from a refusal check (`NOT`, `MOVE`) is
      untainted too; a refusal mark through a branch not taken (decision 36) stays a mark.
- [x] `test/provenance_test.la`: `REFUSED`'s label holds marks; a mark through a call and a
      return.
- [x] `test/fresh_test.la`: a branch on whether a stale fact was refused still stops the effect.
- [x] `test/snapshot_test.la`: a run holding marks saves and restores; a mark naming an effect not
      asked is refused.
- [x] Rerun the three round 2 diesel `amount` programs: all pass.

## ACCEPTANCE
- [x] The objective by hand; the three `amount` programs pass the grader unchanged.
- [x] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [x] Every `public` item documented; CHANGELOG, TODO and EXPERIMENTS.md updated
- [x] DECISIONS.md: the open question resolved as a numbered decision, with the remaining exposure.

## CALLS MADE IN DISCOVERY (for review)
- **Refusal marks are negative numbers in the same label,** `-(s + 1)`.
- **Freshness counts marks; taint ignores them.**
- **No saved format changes.**
