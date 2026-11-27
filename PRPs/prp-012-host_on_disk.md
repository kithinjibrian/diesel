## FEATURE: An example host lets a run wait on disk, with no process, between its effects

## OBJECTIVE
A program asks for an effect, the host saves the run to a file and exits; later, a second command
gives the answer and the run carries on:

```
$ lughac run examples/host.la -- start examples/refund.dasm refund.run
waiting for approve(400); saved to refund.run

$ lughac run examples/host.la -- answer examples/refund.dasm refund.run true
waiting for refund(8812, 400); saved to refund.run

$ lughac run examples/host.la -- answer examples/refund.dasm refund.run true
refunded
finished; refund.run removed
```

and a run file changed by hand is refused, never run:
`refund.run: the VM can't be in this state: a waiting run isn't just after an EFFECT`.

## CONTEXT
- Read first: decisions 17 (yielding) and 20 (saved runs); `src/runner.la`, `examples/run.la`.
- Changes `src/runner.la` (two pure functions for a host); adds `examples/host.la`,
  `examples/refund.dasm` and `test/host_test.la`; changes `test/examples_test.la`.
- Depends on decisions 15–20, all resolved.
- Lugha you'll need: `Dir.read_bytes`, `write_bytes`, `remove_file` (`lughac skill
  library/console-and-files`); `parse_i64`.

## REQUIREMENTS

### Must Do
- **Two pure functions in `runner`,** taking no capabilities, so the work is testable and the
  example only reads and writes files:
  - `start_text(text: string): Step` assembles, loads and runs a program's text;
  - `answer_text(text: string, saved: u8[], answer: Value): Step` assembles and loads the text,
    restores the saved run against it, and resumes it with the answer.

  ```lugha
  public enum Step {
      Waiting(Waiting),            // the run asked for an effect and is saved
      Ended(Outcome),              // it returned or failed; nothing is saved
  }
  public struct Waiting {
      public request: Request,     // what it asked for
      public saved: u8[],          // the run, saved
      public printed: string[],    // lines printed since the run started or was restored
  }
  ```

  `Outcome.output` is likewise only the lines printed since the run started or was restored, so a
  host never prints a line twice.
- **`Failure.Restoring(RestoreError)`:** saved bytes that `restore` refuses.
- **`examples/host.la`**, with `Fs` and `Console`:
  - `start PROGRAM RUN` runs the program. Waiting: it prints the new lines, writes the run to `RUN`
    and prints `waiting for NAME(ARGS); saved to RUN`. Ended: it prints the lines and the result or
    failure, as `examples/run.la` does.
  - `answer PROGRAM RUN VALUE` reads `RUN`, answers with `VALUE` (`true`, `false`, `nil` or an
    integer), and then does as `start` does. When the run ends, it removes `RUN`, so the same run
    can't be answered twice, and prints `finished; RUN removed`.
  - Exit codes as `run.la`'s: 0 when the run waits or returned, 1 when a stage refused it, 2 for
    wrong arguments, an answer that isn't a value, or a file that can't be read or written.
- **`examples/refund.dasm`:** asks `approve(400)`, a `change`; if approved, asks
  `refund(8812, 400)`, a `change` identified by the order; prints `refunded` or `declined`.

### Must NOT Do
- **No journal, keys or retries:** the host answers what it's told. Remembering what was sent, and
  never sending it twice, is the next PRP.
- **No protection against two processes answering at once,** or a copy of the run file being
  answered twice: removing the file on the end is a courtesy, not a guarantee. Leases and fencing
  come later.
- **No answering effects automatically** from a table or by calling anything real.

## DESIGN
- **Printing only new lines:** the saved run holds every line printed so far; the pure functions
  remember how many lines there were when the run started or was restored and return only the
  rest.
- **Writing the run file whole each time** (`write_bytes` replaces the file): a crash in the middle
  of a write can leave a torn file, which `restore` then refuses. Writing to a temporary file and
  renaming it is the usual fix, and belongs with the journal.

## TESTS
- [ ] `test/host_test.la`:
  - the refund program, start to finish through `start_text` and `answer_text` with the bytes
    passed along, `approve` then `refund`, ending with `refunded` printed once;
  - answering `false` ends with `declined`;
  - lines printed before a wait aren't printed again after it;
  - a run answered against another program's text is `Restoring(OtherProgram)`;
  - bytes changed by hand are `Restoring(Impossible(...))`;
  - a program that ends without asking anything is `Ended` straight from `start_text`.
- [ ] `test/examples_test.la`: `refund.dasm` assembles and loads.

## ACCEPTANCE
- [ ] The objective's three commands work as shown, run by hand, and corrupting the run file gives
      a refusal.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md (the commands) updated

## CALLS MADE IN DISCOVERY (for review)
- **The host's logic lives in `runner` as pure functions,** so it is tested without files; the
  example is only arguments and file I/O.
- **The run file is removed when the run ends,** the simplest guard against answering a finished
  run's file again, and honest that it isn't a real guard.
- **Output counts from the last restore,** so a host printing as it goes never repeats a line.
- **Answers are typed on the command line** as values the assembler already reads: `true`,
  `false`, `nil`, integers.
