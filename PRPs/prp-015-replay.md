## FEATURE: Replaying a run's journal against changed code moves the run to it, or says where they disagree

## OBJECTIVE
A run is paused; the program changes. Replaying the run's journal against the new program either
moves the run to it, or names the effect where the new code would have done something else:

```
$ lughac run examples/host.la -- start examples/refund.dasm refund
effect 0 waits: approve(400), key refund#0; …
$ lughac run examples/host.la -- answer examples/refund.dasm refund 0 true
effect 1 waits: refund(8812, 400), key refund/8812; …

# A new version only adds an email after the refund: the run's past still fits.
$ lughac run examples/host.la -- check examples/refund_then_email.dasm refund
refund fits the new program: it moves to it, with effect 1 waiting

# A new version refunds 40, not 400: this run was about to do what the new code wouldn't.
$ lughac run examples/host.la -- check examples/refund_forty.dasm refund
refund doesn't fit the new program at effect 1: the run recorded refund(8812, 400), the new program asks refund(8812, 40)

# Answering with the new program moves the run, when it fits.
$ lughac run examples/host.la -- answer examples/refund_then_email.dasm refund 1 true
true
effect 2 waits: email(8812), key refund#2; …
```

## CONTEXT
- Read first: DURABILITY.md §6 (recover from snapshots, check changes by replay) and §7 (fixing a
  running program); THOUGHT_EXPERIMENTS.md section 2 (replay's verdicts, F9, F11, F13) and section
  3 (deploys); decisions 20–22.
- Adds `src/replay.la`, `test/replay_test.la`, `examples/refund_then_email.dasm`,
  `examples/refund_forty.dasm`; changes `src/host.la`, `examples/host.la`, `test/host_test.la`.
- Depends on decisions 15–22, all resolved.

## REQUIREMENTS

### Must Do
- **`replay.replay(program: Loaded, j: Journal): Replayed`** runs `program` from its start, and at
  each effect the run asks compares it with the journal's entry at that place:
  - the same effect with the same arguments, answered: resume with the recorded answer and go on;
  - the same, not yet answered: stop; the run waits at it, as the old run did;
  - past the journal's end: stop; the run waits at a new effect, which the host will record;
  - anything else is a divergence: another effect or other arguments at that place, the run
    ending or faulting before the journal's end, or the run asking past an effect the journal
    holds unanswered.
- **`Replayed`:**
  - `Moved(Vm)`: the new program's run, at the same point in the history as the old one, its
    registers computed by the new code from the recorded answers;
  - `Diverged(Divergence)`: `seq`, the entry recorded there (if any), the request the new program
    asked there (if any), and the fault if it faulted. `Display` reads as the objective's lines.
- **`host.check(text, saved_journal): Check`**, where `Check` is `Fits(i64)` (the effect the moved
  run waits at, or -1 if it ends), `Diverges(Divergence)` or `Refused(Refusal)`.
- **`host.answer` moves runs:** when the saved run belongs to another program (`OtherProgram`), it
  replays the journal against the new program instead of refusing; a run that fits is answered as
  usual, from the moved run; one that doesn't is `Refused(Diverged(divergence))`.
- **`examples/host.la check PROGRAM RUN`** prints whether the run fits; exit 0 when it fits, 1 when
  it doesn't.
- **Two example programs:** `refund_then_email.dasm`, `refund.dasm` with an irreversible email after
  the refund; `refund_forty.dasm`, `refund.dasm` refunding 40.

### Must NOT Do
- **No history declarations** ("old runs have no fraud check", F12): a run whose past the new code
  wouldn't produce diverges, even when the difference is harmless.
- **No state migration by hand, no position maps, no compensation:** a run that diverges stays
  where it is, on its old program, and is named; what to do about it is a person's call.
- **No rehearsal of what the moved run will do next** beyond the effect it waits at.

## DESIGN
- **The journal is the truth (decision 21):** replay needs only the new program and the journal;
  the old saved run is a cache of the old program and isn't used.
- **Why replay is safe to run at all:** the VM is deterministic, and every outside answer comes
  from the journal, so replaying a run's own program reproduces the run exactly. A test checks
  that: the replayed run, saved, is the same bytes as the run saved when it stopped.
- **A moved run's state comes from the new code,** not from the old run's registers: replay is the
  state migration (F13), so a new version may change how it computes things, as long as the effects
  it asks and their arguments come out the same.
- **What replay prints is history:** the lines the old run already printed are printed again by
  the replay; a host shows only the lines printed after it.

## TESTS
- [ ] `test/replay_test.la`:
  - replaying a run's own program gives back the same run: saved, the same bytes;
  - code changed only after the run's point: `Moved`, waiting at the same effect;
  - an argument changed at an answered effect, and at the pending one: `Diverged` at that place,
    with both requests;
  - an effect inserted before the run's point, and one removed: `Diverged`;
  - new code that faults during replay: `Diverged` with the fault;
  - a journal ending in an answered effect: `Moved`, waiting at the next new effect;
  - a run that ends during replay with entries left: `Diverged`.
- [ ] `test/host_test.la`: `check` fits and diverges; `answer` with a changed program moves a
      fitting run and refuses a diverging one; the moved run's new effects are recorded with new
      keys and old ones keep theirs.

## ACCEPTANCE
- [ ] The objective's commands work as shown, run by hand.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md (the commands) updated
- [ ] DECISIONS.md: a decision for replay and moving runs.

## CALLS MADE IN DISCOVERY (for review)
- **Replay starts from the program's start and the journal only,** ignoring the old saved run,
  since the journal is the truth.
- **Equality of effect and arguments is the whole check** (F9): the request's identity and kind come
  from the new program's declarations, so changing a declaration is visible in the next request's
  key but isn't itself a divergence.
- **`answer` moves a run automatically when it fits,** since a fitting run's past is exactly what
  the new code would have done; one that doesn't fit is refused, never guessed at.
- **`check` is separate from `answer`,** so a person can see which runs a new version moves before
  answering anything: the first, plain form of §7's rehearsal and classification.
