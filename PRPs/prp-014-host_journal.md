## FEATURE: The example host keeps a journal, so neither a crash nor a repeated answer can repeat an effect

## OBJECTIVE
The host from PRP-012 records each effect in a journal file beside the run file. Each answer
names the effect it answers, so answering twice is refused instead of answering the next effect
by mistake:

```
$ lughac run examples/host.la -- start examples/refund.dasm refund
effect 0 waits: approve(400), key refund#0; saved to refund.run and refund.journal

$ lughac run examples/host.la -- answer examples/refund.dasm refund 0 true
effect 1 waits: refund(8812, 400), key refund/8812; saved to refund.run and refund.journal

$ lughac run examples/host.la -- answer examples/refund.dasm refund 0 true
refund: effect 0 was answered already; effect 1 waits

$ lughac run examples/host.la -- answer examples/refund.dasm refund 1 true
true
finished; refund.run and refund.journal removed
```

A host killed between writing the journal and writing the run catches up on the next command:
effects the journal already answered are answered from it, never asked again.

## CONTEXT
- Read first: decision 21 (the journal) and PRP-012 (the host); `src/runner.la`,
  `src/journal.la`, `examples/host.la`.
- Adds `src/host.la`, the start of decision 16's host library: pure functions a host calls, which
  keep a run and its journal together. Moves `start_text`, `answer_text` and their types out of
  `src/runner.la` into it. Changes `examples/host.la` and `test/host_test.la`; adds `*.journal`
  to `.gitignore`.
- Depends on decisions 15–21, all resolved.

## REQUIREMENTS

### Must Do
- **`host.start(text, run): Step`** assembles, loads and runs a program under the run name `run`
  (which names its journal's keys), until it ends or an effect waits to be sent.
- **`host.answer(text, saved_run, saved_journal, seq, value): Step`** restores both, then:
  1. **catches up:** while the journal holds the answer to the effect the run waits on, resumes the
     run with it (a crash after recording an answer but before saving the run);
  2. **answers:** the effect now waiting must be `seq`, recorded and not yet answered; the answer is
     recorded in the journal, and the run resumes with it;
  3. **runs on** to the next effect that waits to be sent, catching up the same way, or to the end.
- **An effect that waits** is one `begin` returned as `Perform` or `InDoubt` for: it is recorded in
  the journal before the host shows it, so its key is fixed from then on.
- **`Step`:**
  - `Waiting { intent: Intent, in_doubt: bool, run: u8[], journal: u8[], printed: string[] }`;
  - `Ended(Outcome)`, the lines printed since the start or the restore;
  - `Refused(Refusal)`, with nothing changed and nothing to save.
- **`Refusal`**, with `Display`:
  - `AlreadyAnswered(i64, i64)`: `effect {seq} was answered already; effect {next} waits`;
  - `NotWaiting(i64, i64)`: `effect {seq} doesn't wait; effect {next} does`;
  - `Restoring(RestoreError)`, `JournalRestoring(JournalRestoreError)`, `Journal(JournalError)`;
  - `Failed(Failure)`: the program didn't assemble, load or run.
- **`examples/host.la`:** `start PROGRAM RUN` and `answer PROGRAM RUN SEQ VALUE`, keeping `RUN.run`
  and `RUN.journal`. It writes the journal before the run, prints what waits with its key, says
  when an effect is in doubt, and removes both files when the run ends. Exit codes as before, with a
  refusal exiting 1.
- **`runner`** keeps `run_text` only: running a program's text with no host.

### Must NOT Do
- **No performing effects:** a person still answers each one. The host's part is remembering.
- **No locks:** two `answer` commands at the same moment can still both read the same files.
  Leases and fencing come later.
- **No atomic file writes:** a torn file is refused when read, not prevented.

## DESIGN
- **Why name the effect in each answer:** without it, a second `answer … true` meant for the
  approval silently answers the refund. Naming `seq` makes a repeated answer a refusal, and makes
  the person say which effect they mean, as a real service's reply names its request.
- **Writing order:** the journal is written before the run. A crash between the two leaves the
  journal ahead, which `answer` catches up on (step 1); the run is never ahead of the journal.
- **`in_doubt`:** after a crash between recording an irreversible effect and recording its
  answer, the effect is shown in doubt; the person's answer is their account of what happened,
  recorded like any other.

## TESTS
- [ ] `test/host_test.la` (moved from the runner's functions):
  - the objective's commands, as calls, start to finish;
  - answering effect 0 twice: `AlreadyAnswered(0, 1)`, and nothing changes;
  - answering an effect that isn't waiting yet: `NotWaiting(2, 1)`;
  - catching up: the journal saved after an answer but the run saved before it; `answer` for the
    next effect resumes the run from the journal first and accepts it;
  - an irreversible effect recorded but not answered is shown with `in_doubt`;
  - a run file and a journal of different runs or programs are refused;
  - the declined path, and a program with no effects.
- [ ] `test/runner_test.la`: `run_text` unchanged.

## ACCEPTANCE
- [ ] The objective's commands work as shown, run by hand, including the refused repeat.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md (the commands) updated

## CALLS MADE IN DISCOVERY (for review)
- **A `host` module** for what a host does with a run and its journal, rather than growing the
  runner, which stays "run text, no host".
- **Answers name their effect by its place (`seq`),** shown with each waiting effect.
- **The run file and journal file share a name** (`RUN.run`, `RUN.journal`), and the run name
  names the journal's keys.
- **The journal is written first,** so it is never behind the run.
