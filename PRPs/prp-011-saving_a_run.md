## FEATURE: A run can be saved as bytes and restored, and a restored run is checked like a program

## OBJECTIVE
A run waiting for an effect becomes bytes, the bytes become a run again, and the run carries on as
if nothing had happened:

```lugha
let loaded = load.load(approve_program).unwrap();
let mut machine = Vm.new(loaded);
machine.run()                      // Ok(Stop.Yield(approve, [500]))
let bytes = machine.save().unwrap();   // a few dozen bytes; the process could exit here

// later, anywhere:
let mut again = snapshot.restore(loaded, bytes).unwrap();
again.resume(Value.Bool(true))     // Ok(Stop.Done(Nil))
again.output()                     // ["true"]
```

Bytes that don't describe a state the VM could have reached are refused, never run and never a
panic: restoring against another program gives `this run belongs to another program`, and
changing any byte of a saved run either gives an error or a run that is still sound.

## CONTEXT
- Read first: DECISIONS.md decisions 10 (check once, when loaded), 16 and 17; `src/vm.la`,
  `src/load.la`; DURABILITY.md P21 (tampering) and L4 (validation on restore).
- Adds `src/snapshot.la` (saving and restoring) and `src/fingerprint.la` (a program's
  fingerprint); changes `src/vm.la` and `src/load.la`; adds `test/snapshot_test.la` and
  `test/fingerprint_test.la`.
- Depends on decisions 15–19, all resolved.
- Lugha you'll need: `u8[]`, shifts and masks to write and read little-endian numbers, `to_bytes()`
  and `string_from_utf8` (`lughac skill library/text`), and `crypto.sha256` from `std.crypto`
  (`lughac skill library/tls-and-crypto`).

## REQUIREMENTS

### Must Do
- **A program's fingerprint.** `fingerprint.of(p: Program): u8[]` is the SHA-256 of everything that
  decides how the program runs, encoded in a fixed order: constants, functions (parameters,
  registers, code), effects (name, parameters, kind, identity) and the entry. Function names
  aren't in it: renaming a function doesn't change how a run continues. `load` computes it once,
  and `Loaded.fingerprint()` gives it back.
- **A finished run says so.** `run` or `resume` after the entry function has returned is the new
  fault `Finished`, reading `the program has already finished`, instead of reading past the end of
  the code. The VM is unchanged by it.
- **`Vm.save(self): Result<u8[], Fault>`** writes a run that hasn't finished; a finished one gives
  `Finished`. The bytes, all numbers little-endian:

  | Part | Bytes |
  | --- | --- |
  | magic `DSLR` | 4 |
  | format version, 1 | 1 |
  | the program's fingerprint | 32 |
  | state: 0 not yet run, 1 waiting for an effect | 1 |
  | frame limit | 8 |
  | frames: count, then each frame's function (2), `ip` (4), `base` (4), result register (1) | 4 + 11 each |
  | stack: count, then each value: tag (0 nil, 1 false, 2 true, 3 int) and, for an int, 8 bytes | 4 + 1 or 9 each |
  | output: count, then each line's length (4) and its UTF-8 bytes | 4 + … |

  The waiting register and the effect's name aren't stored: both follow from the `EFFECT` just
  before the top frame's `ip`, so there's nothing to keep consistent.
- **`snapshot.restore(program: Loaded, bytes: u8[]): Result<Vm, RestoreError>`** rebuilds the run,
  accepting only a state the VM could have reached:
  - the magic, the version, a known state and known value tags; every line valid UTF-8; nothing
    missing and nothing left over;
  - the fingerprint equals `program.fingerprint()`;
  - the frame limit is at least 1, and there are at least 1 and at most that many frames;
  - every frame names a function that exists, and the windows stack exactly: the first `base` is
    0, each next one is the previous `base` plus the previous function's registers, and the stack
    holds exactly all the windows;
  - the first frame runs the entry; every frame but the top is paused just after a `CALL` of the
    next frame's function, its result register being that `CALL`'s `A`;
  - **not yet run:** one frame, at `ip` 0, every register `nil`, no output;
  - **waiting:** the top frame's `ip` is just after an `EFFECT`, which gives the waiting register
    and the effect.
- **`RestoreError`**, with `Eq` and `Display`:
  - `NotASnapshot`: `these bytes aren't a saved run`;
  - `UnknownVersion(u8)`: `saved runs of format {v} can't be read`;
  - `OtherProgram`: `this run belongs to another program`;
  - `Truncated`: `the saved run ends too soon`;
  - `TrailingBytes(i64)`: `{n} bytes follow the end of the saved run`;
  - `BadTag(string, u8)`: `{what} has the unknown tag {tag}` (a state or a value);
  - `BadText`: `a printed line isn't UTF-8`;
  - `Impossible(string)`: `the VM can't be in this state: {why}`, for every failed check of the
    run's shape, with the reason.
- **The VM opens its state to `snapshot` only:** package-level (not `public`) functions to read its
  parts and to build a `Vm` from parts `snapshot` has checked.

### Must NOT Do
- **No files:** bytes in, bytes out. A host that writes them to disk is the next PRP.
- **No saving a finished run,** and no saving in the middle of a run: a VM can only be saved
  between `run`/`resume` calls, which is the only time a caller holds it.
- **No compression, encryption or signatures.** Encryption and access control are the operator's
  (DURABILITY.md L7); a signature to detect tampering comes with the journal's hash chain.
- **No migration:** a run restores only against the exact program it was saved from.

## DESIGN
- **Why the fingerprint, not a copy of the program:** saved runs stay small, a run is pinned to the
  exact code it started with, and the fingerprint is the handle replay will use to check a run
  against new code.
- **The check is a load check for runs:** the same principle as decision 10. Every index the run
  loop uses comes from fields `restore` has checked, so a restored `Vm` can't read outside its
  program or stack.
- **A reader with a position** (`Reader { bytes, at }`, with `u8()`, `u16()`, `u32()`, `i64()`,
  `bytes(n)`) turns every read past the end into `Truncated`, so parsing code has no length checks
  of its own.

## TESTS
- [ ] `test/fingerprint_test.la`: the same program gives the same fingerprint; changing a constant,
      an instruction, a register count, an effect's kind or the entry changes it; renaming a
      function doesn't.
- [ ] `test/snapshot_test.la`:
  - the objective, end to end;
  - a run not yet started saves and restores, and runs as a fresh one would;
  - a run waiting inside a called function, two calls deep, restores and finishes with the same
    result and output as one that was never saved;
  - saving twice gives the same bytes; restoring and saving again gives the same bytes;
  - each `RestoreError`, from bytes made wrong on purpose;
  - **no byte is trusted:** for the waiting run of the call test, every single-byte change of the
    saved bytes (each byte set to a few values) either fails to restore or restores to a run whose
    `resume` returns without panicking; and every truncation is `Truncated`.
- [ ] `test/effects_test.la` or `test/vm_test.la`: `run` and `resume` after the end give `Finished`.

## ACCEPTANCE
- [ ] The objective runs as shown, in a test.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated where they change
- [ ] DECISIONS.md: a decision for saved runs (the fingerprint, the format, the checks).

## CALLS MADE IN DISCOVERY (for review)
- **A fingerprint instead of the program:** small saved runs, pinned to exact code, ready for
  replay.
- **SHA-256 from the standard library** for the fingerprint, rather than a hash written by hand:
  two different programs must never share one.
- **Function names left out of the fingerprint,** since they don't change how a run continues.
- **Derived facts aren't stored:** the waiting register and effect come from the code, so a saved
  run can't disagree with itself about them.
- **Only two states can be saved,** not yet run and waiting: the only states a caller ever holds
  that can continue.
- **`Finished` fixes a gap found while designing this:** `run` after the end read past the code.
- **One `Impossible(reason)` error for all shape checks,** rather than one variant each: a host
  can't do anything different per reason, and the reason is there for people.
