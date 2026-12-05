## FEATURE: A script calls functions its host provides, each bound by the host to run inline or to stop the VM until answered, and every answer goes in a call log

## OBJECTIVE
A program declares the host functions it calls, by name and arity, and calls them with `CALLH`:

```
.host sqrt 1
.host fetch 1

.function main 0 2
    LOADK   r0, 16
    CALLH   r0, sqrt          ; inline: answered within the instruction
    PRINT   r0                ; 4
    LOADK   r0, "https://example.com/rate"
    CALLH   r0, fetch         ; yielding: the VM stops here
    ISERR   r1, r0
    JMPF    r1, ok
    PRINT   r0                ; error: offline
    RETNIL
ok:
    PRINT   r0
    RETNIL
```

The host binds each one when it makes the VM:

```lugha
let mut b: Bindings = Map {};
b["sqrt"] = Binding.Inline(fun(args: Value[]): Value = square_root(args[0]));
b["fetch"] = Binding.Yield;
let mut vm = Vm.new(loaded, b)?;        // every declared function bound, or a BindError
match vm.run()? {
    .Call(c) => vm.resume(Value.Err("offline")),   // c.name == "fetch", c.seq == 1
    .Done(v) => ...,
}
```

It prints `4`, then `error: offline`. The call log holds both calls, `sqrt(16) = 4` and
`fetch("https://example.com/rate") = error: offline`. Replaying it against a changed program
answers both from the log, calling neither function again.

## CONTEXT
- **Read first:**
  - DESIGN.md, the rule "The VM is shaped by what languages need".
  - Decisions 16, 17, 18, 20, 23 and 35 (yielding, effects, saved runs, replay, rebuilding from
    the journal).
  - `src/vm.la`, `src/journal.la`, `src/host.la`, `src/replay.la`, `src/snapshot.la`,
    `src/runner.la`, `examples/host.la`.
- **New:**
  - `src/bind.la`: `Binding`, `Bindings`, `BindError`, and the check that binds a loaded program;
  - `src/call_log.la`: the log of every host call and its answer, and its bytes (replacing
    `journal.la` and `journal_bytes.la`);
  - `test/host_calls_test.la`, `test/call_log_test.la`.
- **Changed:**
  - `program`: an effects section becomes a hosts section;
  - `instr`: `EFFECT` becomes `CALLH`, `REFUSED` becomes `ISERR`, `GATHER` goes;
  - `value`: `Refused` becomes `Err`;
  - `stops`: `Yield` and `YieldGroup` become `Call`;
  - `vm`, `load`, `load_effects` (becoming `load_hosts`), `snapshot`, `fingerprint`, `bytes`,
    `json_values`, `text`, `replay`, `host`, `runner`, the assembler and disassembler,
    `examples/host.la`, `examples/run.la`, and every example and test using effects.
- **Removed:**
  - `src/gather.la`, `src/host_group.la`, `src/asm_effect_line.la`, `src/journal_bytes.la`;
  - `test/effects_test.la`, `keys_test`, `crash_test`, `replies_test`, `time_test`,
    `gather_test`, `host_group_test`;
  - `test/asm_effects_test.la`, rewritten as `test/asm_hosts_test.la`.
- **Principles:**
  - **The VM core takes no capabilities.** An inline binding is a closure the host made; the VM
    calls it, and whatever it captured stays the host's.
  - **A primitive goes in when languages need it.** Calling the host is how every embedded
    language does anything.
- **Decisions it supersedes:** 17, 18, 19, 21, 22, 26, 27 and 40. It amends 16 and 35. It records
  a new one, "Host functions are bound by the host: inline or yielding". None it depends on is
  open.

## REQUIREMENTS

### Must Do
- **Declaring:** `.host NAME N`, with `N` from 0 to 255 arguments. A program's hosts section
  holds each name once.
  - **Load refuses:**
    - a name declared twice (`HostNamedTwice`);
    - more than 65 536 declarations (`TooManyHosts`);
    - a `CALLH` naming a function past the section (`BadHost`);
    - argument registers past the function's window (`RegisterOutOfWindow`, as now).
- **`CALLH rA, h`** (ABx) calls host function `h` with the values in `rA` to `rA + N - 1`. The
  answer lands in `rA`.
- **Binding:** `Vm.new(l: Loaded, b: Bindings): Result<Vm, BindError>` takes
  `Bindings = Map<string, Binding>`, where `Binding` is `Inline(fun(Value[]): Value)` or `Yield`.
  - **Refuses with `Unbound(name)`:** a declared function with no binding.
  - **Refuses with `Undeclared(name)`:** a binding for a function the program doesn't declare,
    since a host's typo must not go unnoticed.
  - `bind.yield_all(l)` returns bindings that yield every declared function, for a host that
    answers everything itself.
- **Inline calls** run the closure with the arguments and put its answer in `rA` before the
  next instruction.
- **Yielding calls** stop the run with `Stop.Call(Call)`:

  ```
  Call { seq: i64, host: u16, name: string, args: Value[] }
  ```

  `Vm.resume(answer: Value)` carries on.
- **Every call has a place, `seq`:** how many host calls the run made before it, inline calls
  included.
- **Errors are values:**
  - `Value.Err(string)` replaces `Value.Refused`;
  - `ISERR rA, rB` sets `rA` to whether `rB` is an error, replacing `REFUSED`;
  - an error counts as **false**, unlike a refusal today, so `JMPF` on an answer skips on an
    error;
  - `PRINT` and `STR` write `error: why`;
  - a host answers a failure with `Value.Err`.
- **The call log records each call, inline ones included:** `Logged { name, args, answer }`, in
  `seq` order.
  - **Inline calls:** `Vm.take_calls()` returns the inline calls answered since it was last asked,
    each with its answer, for the host to append.
  - **Yielding calls:** the host appends one before showing it, and records its answer before
    resuming.
  - The log saves to bytes and restores, trusting no byte.
- **Snapshots:** `snapshot.restore(program, bindings, saved)` binds the restored VM, and checks
  that a waiting run's top frame is just after a `CALLH` of a yielding function.
- **Replay and hot reload:** `replay(program, bindings, log)` runs the program with every
  function yielding and answers each call from the log in order, calling no closure. It gives:
  - `Moved(vm)`: the run moved, now bound with `bindings`;
  - `Ended`;
  - `Diverged`: a call's name or arguments differ from the log's, or the program ends early.
- **The host library, `host.la`:** `start`, `answer` and `check` work on a run and its call log.
  - `answer` takes a `Value` (an error included);
  - a run file that can't be read is rebuilt from the log, as now.
- **The runner:** `runner.run_text` binds every function to yield, and fails a call with
  `Unanswered(name)`, as now.
- **The example host:** `answer PROGRAM RUN SEQ (VALUE | error REASON)`. `tick` and `unknown` go.

### Must NOT Do
- **No effect kinds, identity, keys, doubt or retries.** A host retries if it wants to; the VM
  and log don't know what a call does to the world.
- **No timeouts or clock in the VM or the log.** Host-side timers are the next PRP. `waits.dasm`
  is removed until then.
- **No concurrency:** `GATHER` goes. The question stays open in DECISIONS.md.
- **No calls from the host into the script.** That is possible later, while stopped, and not
  needed now.
- **No saved inline closures.** A snapshot holds names; the host binds again on restore.

## DESIGN
- **`CALLH`** takes `EFFECT`'s opcode slot (ABx). `ISERR` takes `REFUSED`'s, and `GATHER`'s slot
  becomes unused. Old bytecode doesn't load, by design: the instruction format is the same, but
  the sections differ, so the fingerprint and section check refuse it.
- **Errors count as false** because an error is the absence of an answer, as `nil` is.
  - Today a refusal counts as true: `waits.dasm` refunded on a timeout because of it.
  - A program that wants the reason reads it with `ISERR` and `STR`.
- **The VM's state gains `bindings`** (not saved) **and `inline: Logged[]`** (drained by
  `take_calls`, saved in a snapshot so a run saved after inline calls still hands them over).
  `waiting` becomes `Option<(i64, Call)>`.
- **Replay binds everything as `Yield`,** so every call, inline or not, stops and is answered
  from the log. That makes replay exact even for functions that aren't deterministic, and keeps
  a moved run from calling twice what the log already holds.
- **`BindError`:** `Unbound(string)`, `Undeclared(string)`.
- **`RunError` loses `WrongAnswers`** (from groups). `NotWaiting` and `Finished` stay.
- **Formats:**
  - **Snapshot:** version 8, holding the hosts section's names in the fingerprint and the
    undrained inline calls.
  - **Call log:** a new format, `DSLC` version 1, replacing the journal's.

## TESTS
- [ ] `test/host_calls_test.la`:
  - an inline call answers within the instruction;
  - a yielding call stops with its `seq`, name and arguments, and resumes;
  - `seq` counts inline calls;
  - an error answer lands as `Err`, prints as `error: why`, is false to `JMPF`, and is found by
    `ISERR`;
  - `Unbound` and `Undeclared`;
  - `yield_all` binds every declared function;
  - `resume` with nothing waiting is `NotWaiting`, and after the end, `Finished`;
  - `take_calls` returns each inline call once.
- [ ] `test/load_test.la`: `HostNamedTwice`, `BadHost`, and argument registers past the window.
- [ ] `test/asm_hosts_test.la`:
  - `.host` and `CALLH` assemble and print back;
  - a malformed `.host` line is refused with where and why;
  - `.effect` is now an unknown directive.
- [ ] `test/call_log_test.la`: a log with inline and yielding calls saves and restores; truncated,
      foreign and trailing bytes are refused; a bad tag is refused.
- [ ] `test/snapshot_test.la`:
  - a run waiting on a yielding call saves and restores with new bindings;
  - a run whose top frame isn't after a `CALLH` is refused;
  - undrained inline calls survive a save.
- [ ] `test/replay_test.la`:
  - a log replays against the same program to the same point, calling no closure;
  - a changed program that asks the same calls moves;
  - one that asks different arguments diverges, naming the place;
  - a log fully answered ends.
- [ ] `test/host_test.la`: start, answer and check through the host library; a damaged run file
      is rebuilt from the log; answering twice is refused.
- [ ] `test/vm_test.la`, `test/text_test.la`, `test/compound_test.la`, `test/examples_test.la`:
      updated from effects to host calls, keeping what they test.

## ACCEPTANCE
- [ ] The objective's program prints `4` then `error: offline`, and its log replays.
- [ ] No source file mentions effects, kinds, keys, doubt, journals or `GATHER`.
- [ ] `lughac run examples/host.la -- start …` and `answer …` work on an example program.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; files at or under 500 lines.
- [ ] Every `public` item documented; CHANGELOG, and CLAUDE.md's commands, updated.

## CALLS MADE IN DISCOVERY (for review)
- **Both kinds of binding, chosen by the host:**
  - **Inline vs yielding** depends on whether an answer is ready before the instruction ends.
    Only the host knows that, and the script calls both the same way.
- **Every declared function must be bound, and every binding declared.** A missing or misspelled
  function is found when the VM is made, not when the script reaches it. `yield_all` keeps
  that cheap for hosts that answer everything.
- **Inline answers are logged and replayed from the log,** so replay and hot reload are exact
  whatever the host's functions do.
- **An error is a value that counts as false.** That gives errors as values, as Lua's `nil, err`
  does, with no exceptions in the VM. It also fixes the trap where a refusal counted as true.
- **Names:**
  - `.host` and `CALLH`: "call host", short like `CALL`;
  - `ISERR` and `Err`;
  - `Binding` and `Bindings`;
  - the call log: `Logged`, `call_log`.
- **Timers and `tick` wait for the next PRP,** which puts deadlines in the host library, so this
  one removes the VM's notion of time whole.
- **One PRP for the switch,** since half-replacing effects would leave two ways to call the host
  in the tree at once.

## CHANGES MADE WHILE BUILDING (for review)
- **`Bindings` is a small builder, not a `Map`:** `Bindings.new().inline("sqrt", f).yielding("fetch")`.
  Lugha has no type aliases, and the builder reads as the objective's intent.
- **The load error is `NoHost(h)`,** matching `NoFunction` and `NoConstant`, not `BadHost`.
  `load_effects` was folded into `load.la` rather than becoming `load_hosts`, since the hosts check
  is twenty lines.
- **Answers are checked.** An answer that breaks a rule values keep (records out of order, too
  deep, too long) is refused: `Fault.BadAnswer` from a closure, leaving the VM unchanged from
  `resume`, and `Refusal.BadAnswer` from the host library. The check lives in `value.broken`.
- **`Call` and `Logged` live in `stops`,** beside `Stop`, so `vm` and `call_log` share them.
- **The call log holds one waiting call,** `waiting: Option<Call>`, since only one can wait. Its
  bytes are `DSLC` version 1; a waiting call that isn't at the next place is refused.
- **A saved run is used only when it is where the log says.** Otherwise (behind the log after a
  crash, unreadable, or another program) the host replays the log, so no closure runs twice.
- **Replay past the log's end runs with the host's bindings:** a new inline call is made and handed
  over with `take_calls`; a new yielding call ends the replay as `Moved`. `Divergence` names the
  call made as `made`.
- **Restoring refuses a run waiting on a function the new bindings answer inline** (nothing could
  answer the wait), and bindings that don't fit, as `RestoreError.Binding`.
- **The host library takes bindings:** `start(text, b)`, `answer(text, b, run, log, seq, value)`
  and `check(text, b, log)`. The example host binds every function to yield.
- **`.host` counts run 0 to 255,** refused otherwise with `BadHostLine`.
- **`approval.dasm` was removed** with `waits.dasm`, since both need timers;
  `refund_refusable.dasm` became `refund_or_error.dasm`.
