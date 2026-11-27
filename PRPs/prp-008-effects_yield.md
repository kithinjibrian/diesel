## FEATURE: A program asks for effects, and the VM stops and hands each request to its caller

## OBJECTIVE
A program can ask the outside world for something. The VM never does it: it stops, says what was
asked, and carries on when it's given the answer.

```lugha
// effects:  e0 approve, taking 1 argument
// f0 main, 2 registers:
//   0: LOADK   r0, k0       r0 = 500
//   1: EFFECT  r0, e0       r0 = approve(r0)
//   2: JMPF    r0, +1
//   3: PRINT   r0
//   4: RETNIL
let mut machine = Vm.new(loaded);
machine.run()            // Ok(Stop.Yield(Request { effect: 0, name: "approve", args: [Int(500)] }))
machine.resume(Bool(true))  // Ok(Stop.Done(Nil))
machine.output()         // ["true"]
```

and a host that resumes a VM that isn't waiting gets an error, not a VM in a state nobody meant:
`function 0, instruction 0: resumed, but no effect is waiting`.

## CONTEXT
- Read first: DECISIONS.md decision 16 (the VM computes and yields) and decision 12 (calls, whose
  argument passing `EFFECT` copies); DESIGN.md's machine; `src/vm.la`, `src/program.la`,
  `src/load.la`, `src/instr.la`.
- Changes `src/instr.la`, `src/program.la`, `src/load.la`, `src/vm.la`, `src/runner.la`,
  `src/disassembler.la`, and their tests; every `Program { … }` in the tests gains `effects: []`.
- Depends on decisions 15 and 16, both resolved. It resolves part of the open question
  "Effects": how a program asks for one. How effects are declared beyond a name and a parameter
  count, and what becomes of `PRINT`, stay open.
- Lugha you'll need, beyond earlier PRPs: nothing new. `Option` for the waiting register.

## REQUIREMENTS

### Must Do
- **An effects section.** `Program` gains `effects: Effect[]`, after `functions`. An `Effect` has a
  `name: string` and `params: u16`, with `Eq`. An effect's number is its position in the section.
- **`EFFECT rA, Bx`**, opcode 21, format ABx, exactly like `CALL`: asks for effect `Bx`; its
  arguments are the registers `A` to `A + n - 1` for an effect taking `n` parameters, and the
  answer lands in `A`.
- **`load` checks effects:**
  - every effect's name is non-empty, and no two effects share a name, since the name is how the
    host knows what is asked: `EffectUnnamed(i64)` (holding the effect's number) and
    `EffectNamedTwice(string)`;
  - an `EFFECT` names an effect that exists: `NoEffect(u16)`;
  - its arguments stay inside the function's registers: the existing `ArgumentsOutside(u8, u16)`.
  Effect problems are reported before the entry's, with `function` set to -1 and no `at`.
- **`Loaded` gives the effects back:** `effects(): Effect[]`.
- **The VM stops at an effect.** `run` and the new `resume` return `Result<Stop, RunError>`, where:

  ```lugha
  public enum Stop {
      Done(Value),        // the entry function returned this
      Yield(Request),     // the program is waiting for an effect
  }
  public struct Request {
      public effect: u16,    // its number in the effects section
      public name: string,   // its name, so a host needn't look it up
      public args: Value[],  // the arguments, in order
  }
  ```

  At `EFFECT rA, eN`, the VM copies the arguments into a `Request`, remembers that `rA` (in the
  current frame) is waiting, moves `ip` past the instruction, and returns `Yield`.
- **`resume(answer: Value)`** writes `answer` into the waiting register, forgets it, and carries on
  running exactly as `run` does, until the next `Yield`, the end, or a fault.
- **Misuse is an error, never a corrupted VM.** Two new `Fault`s, pointing at the next instruction
  to run:
  - `NotWaiting`: `resume` when no effect is waiting. Reads `resumed, but no effect is waiting`.
  - `StillWaiting(string)`: `run` while an effect is waiting, holding its name. Reads
    `run again while waiting for effect "{name}"`.
  Neither changes the VM: after the error it is exactly as it was.
- **The runner has no host:** `run_text` treats a `Yield` as a failure, a new
  `Failure.Unanswered(string)` holding the effect's name, reading
  `the program asked for effect "{name}", and this runner performs none`.
- **The disassembler prints** `EFFECT rA, eN`. A program with effects doesn't print back as text that
  assembles yet; that is the next PRP's job.

### Must NOT Do
- **No assembly text for effects:** no `.effect` directive and no `EFFECT` mnemonic in the
  assembler. The assembler's reader is at 467 lines; adding them needs a split, which belongs in
  its own PRP.
- **No declarations beyond name and parameter count:** kinds, keys, replies and undo come later.
- **No change to `PRINT`.** Whether it becomes an effect stays open.
- **No saving a VM.** A waiting VM is a value in memory; turning it into bytes is a later PRP.
- **No way for the host to say an effect failed.** `resume` takes a value. How failures and
  unknown outcomes come back is for the journal's PRP.
- **No limit on how often a program yields,** and no check that a host resumes with a value of the
  right kind.

## DESIGN
- **Why stopping is cheap:** calls push frames as data, so the VM's whole state is in `Vm` at every
  instruction. Yielding is a `return` from the run loop; resuming is entering it again.
- **`Vm` gains `waiting: Option<i64>`**: the absolute stack position of the register waiting for an
  answer (`base + A` of the frame that asked). Storing the position, not `A`, means `resume` needs no
  frame lookup.
- **`Step` gains `Yield(Request)`.** `run` becomes: check nothing is waiting, then the loop.
  `resume`: check something is waiting, write the answer, clear `waiting`, then the same loop. The
  loop is one private function both call.
- **Effect problems belong to no function:** their `LoadError` has `function` -1 and no `at`, and
  prints as just its problem: `effect e1 has no name`.
- **Encoding:** opcode 21, `abx(OP_EFFECT, a, n)`; `decode` turns it into `Instr.Effect(u8, u16)`.

## TESTS
- [ ] `test/instr_test.la`: `EFFECT` encodes and decodes, at the largest `A` and `Bx`.
- [ ] `test/load_test.la`: an `EFFECT` naming no effect (`NoEffect`); arguments past the window
      (`ArgumentsOutside`); an unnamed effect; two effects with one name; a program whose effects
      are fine loads, and `effects()` returns them.
- [ ] `test/effects_test.la` (new):
  - the objective's program: `Yield` with the right request, then `Done` after `resume`, and the
    output;
  - an effect with no parameters, and one with three: the arguments in order;
  - two effects one after the other: two yields, each answer in its register;
  - an effect inside a called function: the answer lands in the callee's register, and the
    caller's registers are untouched;
  - `resume` before any `run`, and after `Done`: `NotWaiting`, and the VM unchanged;
  - `run` twice without `resume`: `StillWaiting("approve")`, and a `resume` afterwards still works;
  - a fault after a resume names the right function and instruction.
- [ ] `test/runner_test.la`: a program that yields gives `Failure.Unanswered("approve")`, with the
      lines printed before it.
- [ ] `test/disassembler_test.la`: `EFFECT r1, e0` prints as such.
- [ ] Every existing test still passes, with `run()`'s result read through `Stop.Done`.

## ACCEPTANCE
- [ ] The objective's program runs as shown, in a test.
- [ ] A host loop of a dozen lines, in a test, answers every request from a table and runs a
      program with three effects to the end.
- [ ] `lughac test` passes; `lughac fmt --check` is clean
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated where they change
- [ ] DECISIONS.md: a resolved decision for `EFFECT` and yielding, and the open question on effects
      narrowed to what is left.

## CALLS MADE IN DISCOVERY (for review)
- **`EFFECT` copies `CALL`'s shape** (arguments from `A`, answer into `A`, the number in `Bx`), so
  a reader who knows one knows the other, and a program can have 65 536 effects.
- **Effects get names in their own section, required and unique,** unlike function names, which
  are optional: a host can't perform an effect it can't identify.
- **The request carries the name as well as the number,** so a host needn't hold the program.
- **Misuse is a `Fault` like the program's own,** so a host has one error type to handle; it
  leaves the VM unchanged, so a confused host can't corrupt a run.
- **The runner refuses effects** rather than inventing answers: it has no host, and pretending
  would hide what a program asked for.
- **Assembly text is the next PRP,** together with the split of the assembler's reader, to keep
  this one small enough to write in a sitting.
