## FEATURE: A runner that runs an assembly file

## OBJECTIVE
diesel becomes something you can point at a file:

```
$ lughac run examples/run.la -- examples/fact.dasm
3628800

$ lughac run examples/run.la -- examples/broken.dasm
examples/broken.dasm: line 11, column 16: no label "recurse" in function fact
$ echo $?
1

$ lughac run examples/run.la -- --disassemble examples/fact.dasm
.function main 0 1
    LOADK    r0, 10
    …
```

The work happens in the library, where tests can reach it; the example only reads the file and
prints:

```lugha
let outcome = runner.run_text(text);
outcome.output     // ["3628800"]
outcome.result     // Ok(Value.Nil), or Err(Failure.Assembly(…)), .Loading(…), .Running(…)
```

## CONTEXT
- Read first: CLAUDE.md's ARCHITECTURE rule 1 (the VM core touches nothing outside itself);
  `src/assembler.la`, `src/load.la`, `src/vm.la`, `src/disassembler.la`, which this joins up;
  `lughac skill tasks/command-line-tool`, which this follows.
- Creates `src/runner.la`, `test/runner_test.la`, `examples/run.la`, and the example programs
  `examples/fact.dasm`, `examples/count.dasm`, `examples/parity.dasm` and `examples/broken.dasm`.
- Depends on no open decision.
- Lugha you'll need, beyond earlier PRPs: `main` taking `args`, `Console` and `Fs` and returning
  an exit code; `console.println` and `eprintln`; `fs.cwd().read_only().read_file`
  (`lughac skill concepts/10-capabilities`, `library/console-and-files`).

## REQUIREMENTS

### Must Do
- **`src/runner.la`, taking no capabilities:**
  - `public fun run_text(text: string): Outcome`: assembles, loads and runs a program's text;
  - `public struct Outcome { output: string[], result: Result<Value, Failure> }`: the lines
    `PRINT` wrote, even when the run stopped at a fault, and how it ended;
  - `public enum Failure { Assembly(AsmError), Loading(LoadError), Running(RunError) }`, with a
    `Display` that is the inner error's text.
- **`examples/run.la`**, a program taking `args`, `Console` and `Fs`:
  - `run.la FILE` runs the file: prints each output line to standard output, then, if the run
    failed, `FILE: <failure>` to standard error;
  - `run.la --disassemble FILE` prints the assembled program's text instead of running it;
  - exit codes: **0** the program ran and returned; **1** the text didn't assemble, the program
    didn't load, or it stopped at a fault; **2** wrong arguments, or a file that can't be read.
    Wrong arguments print a usage line to standard error.
- **Example programs** in `examples/`, each starting with a comment saying what it does and what
  it prints: `fact.dasm` (prints 3628800), `count.dasm` (prints 1 to 10 with a loop),
  `parity.dasm` (`is_even`/`is_odd` calling each other), and `broken.dasm` (an unknown label, to
  show an error).

### Must NOT Do
- No capability in `src/`: `runner` returns what happened, and only the example prints or reads
  files (ARCHITECTURE rule 1).
- No change to the assembler, `load`, the VM or the disassembler.
- No printing of the entry function's result: `PRINT` is how a program shows things.
- No reading from standard input, no running several files at once, no other options.

## DESIGN

**Why the runner is split in two.** Everything that can go wrong, from text to fault, is decided
in `runner.run_text`, which is pure: text in, `Outcome` out. Tests check it without files or a
console. `examples/run.la` is then just I/O: read a file, call `run_text`, print, pick an exit
code. That's the shape of ARCHITECTURE rule 1, and of the find-text example in Lugha's skill.

**`--disassemble` assembles, then disassembles,** so it prints what the assembler made of the
file, in the disassembler's tidy layout, with labels named by position. An assembly error is
printed and exits 1, as when running.

**Errors name the file:** `examples/broken.dasm: line 11, column 16: …`, the shape most tools use,
so an editor can jump to the place.

**The file extension is `.dasm`**, diesel assembly. Nothing reads the extension; it's for people
and editors.

## TESTS
In `test/runner_test.la`:

- [ ] A program that prints and returns gives its output and `Ok` with its result.
- [ ] Text that doesn't assemble gives no output and `Failure.Assembly` with the `AsmError`.
- [ ] A program that assembles but doesn't load (a register past its function's count) gives
  `Failure.Loading`.
- [ ] A program that faults gives the output before the fault and `Failure.Running`.
- [ ] Each `Failure` reads as its inner error.
- [ ] The text of every file in `examples/` runs as its comment says: the test holds the same
  text as the file, since tests can't read files. (The example files are checked by hand with the
  commands in ACCEPTANCE.)

## ACCEPTANCE
- [ ] Every test above passes with `lughac test`, and all earlier ones still do.
- [ ] `lughac fmt --check` is clean, with no warnings.
- [ ] These commands do what OBJECTIVE shows, with the exit codes it lists:
  - `lughac run examples/run.la -- examples/fact.dasm`, `count.dasm`, `parity.dasm`;
  - `lughac run examples/run.la -- examples/broken.dasm` exits 1;
  - `lughac run examples/run.la -- --disassemble examples/fact.dasm`;
  - `lughac run examples/run.la` and `lughac run examples/run.la -- missing.dasm` exit 2.
- [ ] Every `public` item has a `/** … */` doc comment; each new `.la` file starts with a module
  comment.
- [ ] No module in `src/` takes a capability.

## CALLS MADE FOR REVIEW
- **`run_text` in the library, I/O in the example,** so the whole path from text to fault is
  tested without files: reasons in DESIGN.
- **`Outcome` keeps output beside the result** rather than inside it, as the VM does, so the lines
  printed before a failure are never lost.
- **One `Failure` enum** naming the stage that failed, rather than a string, so tests can check
  which stage refused the program and with which error.
- **Exit codes 0, 1 and 2,** as `grep` and Lugha's own tools use them: the program's failure is 1,
  the runner's misuse is 2.
- **The entry's result isn't printed:** a program that wants to show something uses `PRINT`, and
  the runner's output is then exactly the program's.
- **`.dasm` for diesel assembly files.**
