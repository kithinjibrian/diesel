# Changelog — diesel

What each finished piece of work changed, newest first.

## Records and arrays in the IR

- `Expr.Arr` and `Expr.Rec` build arrays and records; a record literal naming a member twice is
  `LowerError.TwoMembers`, and one over the VM's limits is `TooBig`.
- Seven primitives: `Len`, `Index`, `Append`, `SetIndex`, `Field`, `HasField`, `SetField`. A
  change gives a new value and leaves the one it was given as it was; a field's name is any
  expression.
- `x = append(x, v)` and the like change `x`'s own register, so appending to a variable in a loop
  grows the array in place.
- The guide says what a language adds to keep its own rules: indexes from 1, `nil` for a missing
  element, fixed record shapes.
- Not yet: removing a field, a record's names, slicing, references. Building a list by tail
  recursion still copies it at each step.

## Other packages can build, load and run programs

- `lower`, `load`, `runner`, `host.host`, `host.bind`, `json_values`, `assembler` and
  `disassembler` are opened to other packages, so `import diesel.ir.lower;` and the other paths
  the guides use work outside diesel. Before, another package could import diesel's types but no
  function that builds, loads or runs a program.
- Every other module stays internal. The types stay where they were: `import diesel { Bindings };`.

## An IR that front ends build and diesel lowers to bytecode

- A front end builds a tree (`Module`, `Fn`, `Expr`) and `lower.lower` turns it into a program
  `load` accepts (`docs/IR_GUIDE.md`).
- It serves expression languages and statement languages alike: `Let`, `If`, `Call` and the
  primitives, and `Set`, `Seq`, `While`, `Break`, `Continue` and `Return`.
- Arguments are evaluated left to right; a call in tail position becomes a tail call, so
  recursion there never meets the frame limit.
- A tree lowering can't take is a `LowerError`, naming the function it is in.
- Not yet: closures, records and arrays, `match`, effects, host calls, a text form.

## The modules live in a folder per stage

- `src/` is grouped into `program/`, `vm/`, `host/`, `saved/` and `asm/`; the `asm_` prefix is
  gone inside `asm/` (`asm_lexer` is `asm.lexer`).
- The public types are re-exported from the package: `import diesel { Vm, Bindings, Value };`.
- A module's functions are reached through its new path: `import diesel.host.host;`,
  `import diesel.saved.snapshot;`, `import diesel.program.instr;`. Old paths such as
  `diesel.vm { Vm }` no longer exist.

## A tail call replaces the frame that makes it, so recursion can loop in constant space

- `TCALL rA, name` and `TAPPLY rA, n` end the running function and call another in its place;
  recursion through them never meets the frame limit (`examples/sum.dasm`).
- The new function returns where the old one would have, under the same handler.
- `load` takes a function ending in a tail call. Restoring a saved run accepts frames a tail call
  replaced; saved runs and call logs keep their formats.
- `CALL` then `RET` is unchanged: the VM never makes a tail call by itself.

## An inline host function calls back into the script before it answers

- `Bindings.calling_back(name, f)` binds a host function that is given a `Script`;
  `script.call(f, args)` runs a script function value to its end, as a run of its own, and gives
  its result (`examples/sort.dasm`, `lughac run examples/sort.la -- examples/sort.dasm`).
- A callback may call inline host functions; one bound to yield, a fault, running out of the
  run's budget, or nesting over 16 deep is a `CallbackError` the host function sees.
- A callback's instructions count against the run's budget; its prints join the run's output.
- Inline calls keep what their callbacks printed, so a run rebuilt from its log prints it too.
  Call logs are format 5 and saved runs version 13; older ones are refused.
- `BindError` moved from `diesel.bind` to `diesel.stops`: import it from there.

## A script hands the host a function value, and the host calls it later

- A function value can go to the host: in a host call's arguments, as an answer, and as a result.
  `Vm.calling_value(l, b, f, args)` and `host.call_value(…)` call one, as calling its function's
  name with its bound arguments first (`examples/buttons.dasm`).
- A function value names its function by name, so it still works after the script changes and
  its function's number moves. It prints as `<function NAME>`.
- One from the host is checked against the program: a name it lacks, or more bound than the
  function takes, is `BadAnswer` or `BadArgument`; something that is no function is
  `CallError.NotAFunction`.
- `load` refuses a `FUNC` of a function without a name of its own (`Unnamed`); assembled programs
  always have one.
- Saved runs are version 12. A call log may hold function values; its format is unchanged.
- `ToHost` is now only for continuations. Not yet: calls into a running VM.

## A host calls a script's function by name, as a run of its own

- `Vm.calling(l, b, name, args)` makes a run that starts at function `name` with `args`; it waits
  on the host, saves, takes a budget and replays as any run. A name it doesn't know, the wrong
  number of arguments, or an argument a host may not give is a `CallError`.
- `host.call(…)` does the same in the host library (`Refusal.Call` on an error), and the example
  host takes `call PROGRAM RUN NAME [ARG…]` (`examples/orders.dasm`).
- The call log records where its run started, by name, so a run rebuilt from its log, or moved to
  a changed script, starts at the same function. Call logs are format 4; format 3 is refused.
- A saved run may start at any function; saved runs keep their format.
- `Step`, `Waiting` and `Refusal` moved from `diesel.host` to `diesel.steps`: import them from
  there.
- Not yet: function values handed to the host, and calls into a running VM.

## A register can hold a function, with some of its arguments bound

- `FUNC rA, name` puts a function in a register; `BIND rA, rB, n` binds its next `n` arguments,
  copied from `rB` onwards; `APPLY rA, n` calls it with its bound arguments and `n` more, the
  result in `rA`. A function with arguments bound is a closure (`examples/adder.dasm`,
  `examples/map.dasm`).
- A function value prints as `<function>`, compares by function and bound values, nests like an
  array, and can be stored, passed, returned, given to a handler and saved with a run. It can't
  be passed to the host (`ToHost`), nor be a host's answer.
- New faults: `NotAFunction`, and `Arity` for the wrong number of arguments.
- Saved runs are version 11: a function value is saved, and checked on restore, as is a frame an
  `APPLY` started. The call log never holds one.
- Inside the VM, its calls to the host moved into their own module.

## A started host call has a deadline of its own

- A started call can have a deadline (`NAME=SECONDS` or `NAME=argN`), counted from when it
  started. While the collector waits, its deadline is the earliest of its own and those of the
  calls in flight; when a started call's passes, the collector gets `{ticket: N, value: <timer's
  answer>}` and the call is no longer in flight. Earliest first, ties to the lower number; others
  already passed are taken at once as the collector waits again.
- An answer at or after that deadline is taken as the timer's that passed first. `host.late` now
  returns whose (a call number) instead of a bool; if it is another call's, the answered call
  stays in flight, and the example host says so.
- The call log records when each answered call started waiting (-1 for inline calls). Call logs
  are now format 3; logs of format 2 are refused.
- `AsyncError.Timed` is gone, and `async_calls.check` no longer takes the timers.

## A host gives a script a budget of instructions, and the run pauses when it is used up

- `vm.set_budget(Some(n))` lets each `run` or `resume` run at most `n` instructions. When they
  are used up, the call returns the new stop `Stop.Budget`; `run` carries the run on with a fresh
  budget, or the host drops it. No budget is set by default.
- Every instruction counts, handlers' clauses and resumed continuations included; an inline host
  call counts as one. A run paused and carried on behaves exactly as one never paused.
- A paused run can't be saved (`Unsaveable`); carried on to its next host call, it can.
- `runner.run_within(text, n)` fails a program that uses up its budget with `OverBudget`, and the
  example runner takes `--budget N` (`examples/forever.dasm`).
- Not yet: a budget in the host library's steps.

## A script starts several host calls and collects their answers as they arrive

- A host can mark `.host` operations as started: performing one starts its work in the host and
  answers at once with a ticket, the call's own number, and the run goes on.
- One operation is the collector: performing it waits until the host answers a started call in
  flight, by its number, and gives the script `{ticket: N, value: V}`. With nothing in flight it
  answers the error "nothing started is waiting for an answer".
- `host.start`, `answer` and `tick` take an `Async` (built with `Async.new().started(…)
  .collector(…)`) after the timers; `Waiting.pending` lists the started calls not yet collected.
  Answering any other call while the collector waits is `Refusal.NotStarted`; an `Async` that
  doesn't fit the program, its bindings or deadlines is `Refusal.Async`.
- The calls in flight are read from the call log, so a run rebuilt or replayed has the same ones.
  The VM, the bindings and the formats of saved runs and logs are unchanged.
- The example host takes `DIESEL_STARTED` and `DIESEL_NEXT`, and lists the started calls in
  flight on its wait line (`examples/fetch.dasm`). `examples/fibers.dasm` hides the tickets
  behind a scheduler built from handlers.
- Not yet: deadlines on started calls (refused), and cancelling one.

## A run holding a continuation saves and restores like any other

- A handler's clause can keep its continuation while the run waits on the host: the run saves
  with the continuation inside it, and carries on in another process (`examples/later.dasm`).
- Restoring checks every continuation against the program as strictly as the run's own frames: a
  handled frame first, each frame above started by the one below, the top one paused at the
  `PERFORM` its handler took, nearest first, and registers that fit. Anything else is refused.
- Continuations nest at most 32 deep in a saved run; deeper, `save` gives `Unsaveable`. Saved
  runs are version 10. The call log still never holds a continuation.
- Fixed on the way: a string over 1 MiB inside an array or record of a saved run is now refused,
  not only one directly in a register.

## A script handles operations itself, with effect handlers

- A program declares operations: `.effect NAME N` for those its own handlers take, `.host NAME N`
  for those the host takes when no handler does. `PERFORM rA, NAME` replaces `CALLH`.
- `.handler NAME BODY` and its `.on OP FUNCTION` lines declare a handler; `HANDLE rA, NAME` calls
  its body under it. An operation performed inside goes to the nearest handler with a clause for
  it, whose function gets the arguments and the paused rest of the computation, a continuation.
- `RESUME rA` carries a continuation on with the value in `rA+1`; what the handled body returns
  lands in `rA`. A continuation can be resumed once, later, never (an exception) or many times
  (`examples/choose.dasm`), and later operations reach the same handler.
- A handler can take a `.host` operation, so a script can mock its host. An `.effect` no handler
  takes is the fault `Unhandled`.
- Continuations print as `<continuation>`, can't be passed to the host (`ToHost`), and can't be
  saved yet: `snapshot.save` gives `Unsaveable`, and the host library refuses the step. Saved runs
  are version 9 and keep each frame's handler.
- Binding an `.effect`, or giving it a deadline, is refused (`NotHost`). Renamed: `Host` to `Op`,
  `hosts()` to `ops()`, `Call.host` to `Call.op`, and the load and assembly errors with them.

## A host gives yielding calls deadlines

- `Timers` set how long a yielding call may wait, and what it gets when its time is up:
  `.after("decision", 3 * DAY, Value.Err("timed out"))`, or `.from_arg("sleep", 0, Value.Nil)` for
  a deadline read from the call's argument. They are checked against the program and its bindings
  before anything runs.
- The call log records when the waiting call started waiting, so every recovery sees the same
  deadline; its bytes are version 2.
- `host.tick` answers a call past its deadline and carries on. An answer given at or after the
  deadline becomes the timer's answer (`host.late` says so), and a deadline already passed is
  answered at once. `host.start`, `answer` and `tick` take the deadlines and the time; each wait
  says when it is `due`.
- The example host has `tick` again, the time from `DIESEL_NOW` or the clock, and deadlines from
  `DIESEL_TIMERS` (`decision=259200 sleep=arg0`). `examples/waits.dasm` shows a wait timing out.

## A script calls functions its host provides, inline or by stopping

- A program declares the functions its host provides with `.host NAME N` and calls them with
  `CALLH rA, NAME`. The host binds each when it makes the VM: a closure answered within the
  instruction, or a stop that hands the call over until `resume`. Every declared function must be
  bound, and every binding declared.
- Errors are values: a host answers a failure with `Value.Err`, which prints as `error: why`,
  counts as false to `JMPF` and `NOT`, and is found with `ISERR`.
- Every call and its answer goes in the call log (`call_log`), inline calls included through
  `Vm.take_calls`. Replay answers every call from the log and calls no closure for a call it holds.
  Snapshots save host functions by name; the host binds them again on restore.
- The example host answers `VALUE` or `error REASON`, and keeps `RUN.log` and `RUN.run`.
- Gone: effect declarations and their kinds, keys and doubt, the journal, `GATHER`, `REFUSED`,
  timeouts and `tick`. Old saved runs and journals no longer load.

## diesel's rules for Temporal: declared effects, keyed and retried by kind

- `diesel_temporal`, a Python library for Temporal workflows. Every effect is declared once with
  its kind, its identity and how long the service remembers a key, and called only through `call`.
- Keys come from the identity, the same in every run and retry. Reads and writes whose keys are
  kept for good are retried until they answer. A write is retried only while its key lasts, and
  not at all when the lifetime is unknown. An irreversible effect is sent once.
- An unknown outcome that can't safely be retried raises `InDoubt` with the key, for a person to
  check. A service's definite "no" (`NotDone`) is returned as `Refused`.

## The simulator stops a run that never ends

- A simulated run that asks 500 effects without ending is stopped as stuck and breaks a rule, "the
  run asked 500 effects without ending", even when the run without faults never ends either. A
  program that kept asking used to hang the simulator for good. The limit is `Config.max_effects`,
  or `--max-effects=N` to the example.
- A program that loops without asking anything still runs for ever; whether the VM should limit
  that is an open question.

## Fix: the simulator did an effect the world refuses when settling a doubt

- When an effect was in doubt and had not been done, the simulator's stand-in for a person did it
  regardless of the world's refusals, so a run broke the rule "performed, though a run with no
  faults never performs it". The person now goes through the same service and is refused too, as
  the run without faults was. Compensations a person makes right by hand are unchanged.

## A key whose lifetime isn't stated is never trusted for a resend

- A `set` or `change` with no `keys` clause has an unknown lifetime: after a crash or an unknown
  reply it isn't sent again but is in doubt, for a person to check by its key. Before, leaving the
  clause out meant the key was kept for ever and the effect was resent at any time, which refunded
  twice when an outage outlived the provider's memory.
- `keys forever` says the other side keeps keys for good, and gets resends back. `keys N UNIT`
  behaves as before. Compensations follow the same rule.
- A key lifetime other than a positive number, unknown or for ever is refused when a program loads.
- Journals written before read an unstated lifetime as unknown: an effect in flight is in doubt
  instead of being sent again.

## Fix: a program that faults was reported stuck after a crash

- A simulated run whose program stops at its own fault ended `Faulted` with no faults, but after a
  crash, when the host replayed the journal, it ended `Stuck("replaying the journal diverged…")`
  and broke a rule. A fault reached by replaying the same program is where the run itself faulted,
  so it now ends `Faulted` either way, as a repaired run already did.

## The simulator's world forgets keys on its own schedule

- A simulation can say how long a service really remembers a key (`Config.remembers`, or
  `keys.NAME=SECONDS` to the example), and the world forgets it then, whatever the program
  declares. A program claiming `keys 30 days` for a provider that keeps keys a day is caught
  refunding twice after an outage; one declaring `keys 24 hours` puts the retry in doubt instead.
- An effect the simulation doesn't name is remembered as before, for its declared lifetime.

## The simulator runs programs that gather

- A run that gathers is simulated instead of ending as stuck: the asks are recorded together and
  sent at one moment, each answered on its own timeline, scripted answers after their own delay,
  and the replies delivered in the order they arrive. Two quotes scripted at 20 and 50 minutes both
  come within an hour, as they would in the world.
- Faults fall per ask once the group has gone out: a crash before any reply is recorded, a lost or
  unknown reply, an outage while the group waits. After a crash, the answers already recorded come
  from the journal and the rest are sent again, keeping their place in the script and their send
  time, so a fault never moves an arrival or the deadline.

## Asking several at once, under one deadline

- `GATHER rA, effect` asks a read once for each argument list in the array `rA`, all at once. The
  asks are recorded together, so they share the effect's timeout; when every ask is answered or
  timed out, `rA` holds the answers as an array, in the order asked, with a refusal where one didn't
  come.
- A host answers the asks in any order and the run goes on once, when the group is complete; a
  crash between answers loses nothing, and `tick` times out every ask still waiting at the
  deadline. A host's wait now lists every effect waiting (`Waiting.intents`), and the example host
  prints one line each.
- Replay, repair and saved runs handle groups; the journal's format moved to 10. The simulator
  doesn't simulate groups yet: a run that gathers ends as stuck, saying so.
- Found in round 4 of the experiments, where every agent split a deadline into fixed shares and
  missed the cheaper quote. `examples/gather.dasm` shows it.

## The simulated world answers on a timeline

- A simulation can script how an effect is answered over time: a list of answers, each after its
  own delay, or no answer at all; the nth time a run asks gets the nth, the last repeating, and a
  retry gets the same answer as its first send.
- An answer that comes after a wait's deadline, or never, times the wait out through the journal;
  a wait with no deadline that is never answered ends the run as stuck.

## Checking whether an answer was refused doesn't taint what follows

- A program may check whether reading untrusted text was refused and still act afterwards on a
  person's review: the check rests on whether the read was refused, decided by the host, not on
  what the text said. Freshness still counts it.
- Found by agents in the second round of experiments, where it made all three refunds decided
  by a review be refused. `examples/checked_inbox.dasm` shows it.

## Records and arrays

- Two new kinds of value: arrays, found by position, and records, found by name. Both are
  immutable, so a value in the journal never changes after it is recorded, and records with the
  same fields are equal however they were built.
- Eight instructions: `NEWARR`, `APPEND`, `GETI`, `SETI`, `NEWREC`, `SETF`, `GETF` and `HASF`;
  `LEN`, `EQ`, `STR` and `PRINT` take arrays and records too. Wrong kinds, an index out of range,
  a missing field and the size limits are faults, never panics, and saved runs and journals
  holding values that break the limits are refused.
- Answers can be records: the example host reads an answer starting with `{` or `[` as JSON. An
  old answer is read by name after the program changes: `examples/order_fields.dasm` and
  `order_fields_v2.dasm` show a run moving to a version that reads a field the answer lacks.
- Saved runs and journals move to their next formats.

## A branch decides by not running too

- Where a branch's paths meet again, every register either path could have written now depends
  on the branch, whichever path ran. Before, a register left unwritten kept its old label, so an
  email could steer a trusted refund by not saying STOP, and a stale fraud check that didn't
  lower a limit wasn't counted.
- `examples/unless_stop.dasm` refunds unless an untrusted email says STOP; the refund is now
  refused whatever the email says.
- Saved runs and replay are unchanged: what each branch could write is worked out when the
  program loads.

## A saved run that can't be read is rebuilt from its journal

- When a saved run is torn, damaged, empty or in a format this VM no longer reads, the host
  rebuilds it by replaying its journal instead of refusing, and says why:
  `the saved run couldn't be read (…); rebuilt from its journal`. Runs saved in an old format
  carry on after the format changes.
- A journal that can't be read is still refused: there is nothing to rebuild from.

## Repairs tested under failure

- The simulator repairs runs: the old program runs until a given effect, the fixed one is
  deployed, the run is repaired to it, its compensations are sent and it goes on, with crashes,
  lost and unknown replies, torn and lost run files and outages throughout.
- A repaired run must do every compensation exactly once and leave the world holding what the
  fixed program, run from the start with no faults, would: the same calls, once each, after
  reversals. Reusing an old key for a new refund, forgetting a compensation, or sending one again
  under a new key are each caught by a seed.
- `examples/simulate.la repair OLD FIXED AT [SEEDS]`; both modes take `NAME=INT` for the world's
  answer to an effect, and the totals count outages.

## Compensating what a diverging run already did

- An effect may declare `compensate NAME`: the effect that answers it when a repair finds it was
  done wrongly, given its arguments and then its answer. `load` refuses one on a read, one that
  isn't declared, the effect itself, a read, and one that doesn't take one more argument.
- A repair now covers runs whose divergent past did something: each done effect with a
  compensation is answered by it, last done first, before the fixed code takes over. A refused
  effect is set aside freely; one that may or may not have happened must be answered first.
- Compensations are effects like any other, recorded before they are sent and keyed `undo:` and
  the key of what they answer; a refused one is in doubt, for a person. The run's own effects wait
  until they are done.
- The example host answers them with `answer PROGRAM RUN undo SEQ VALUE`.
  `examples/restock.dasm` refunds the whole order; `examples/restock_fixed.dasm` keeps a 50
  restocking fee: a run repaired to it reverses the refund, then refunds 350 under a new key.
- Journals keep their compensations (format 8).

## Repairing a run that diverges without having acted on the world

- A run whose past no longer fits a fixed program can be repaired, when everything from where
  they first disagree is a read: those entries are set aside into the journal's history, and the
  fixed program takes over from there, its state rebuilt by replay.
- A run whose divergent past holds anything else, done or maybe done (a refund, a set, an email),
  isn't repaired: the plan names the effect, which needs a compensation.
- The example host previews with `repair PROGRAM RUN` and repairs with `--apply`, under the run's
  lease. `examples/waits.dasm` makes every refund wait for a manager; `examples/waits_fixed.dasm`
  doesn't for refunds up to 500, and a run waiting for a decision it no longer needs moves on.
- Journals keep what was set aside (format 7), and a key a set-aside entry used is never used
  again for another effect.

## One run, one host

- Runs live in a store behind an interface with two operations: read a record with its version,
  and write it only if the version is unchanged. A real database can stand behind it later with
  no other change; `MemoryStore` keeps runs in memory, and the example host keeps them in a
  folder, one `RUN.record` each, made atomic across processes by a lock folder.
- A run's lease, saved run and journal share one record. A host takes the lease for a command and
  releases it after; a new holder's token is always higher than any before. A write by a host
  whose lease was taken over is refused, and `runs.touch` lets a host confirm its lease just
  before sending an effect, so it sends nothing once it has lost it.
- The example host names itself with `DIESEL_HOST`; a run held by another host is busy until its
  lease ends. `DIESEL_DIE_HOLDING` shows it, by taking the lease and stopping.
- A race test pauses one host at each point of sending an effect while a second takes over: the
  refund is done once each time. A host that lost its lease after confirming it may still send;
  the other side's key keeps that to once, and irreversible effects remain the exposure.

## Text from outside can't steer an effect that must not be steered

- Effects declare their trust: `untrusted` for answers that are text from outside (an inbox, a
  web page), `vouches` for answers that are their own whatever they were given (a person
  reviewing), and `trusted` for effects that may not rest on untrusted text (a refund).
- The journal records whether each answer is tainted: an untrusted effect's is, and so is any
  answer resting on a tainted one, unless its effect vouches. A model's summary of an email is
  tainted; so is anything computed from it, or decided by a branch on it.
- A trusted effect resting on a tainted answer isn't sent: the program gets
  `refused: untrusted: it rests on inbox, through summarise`.
- `examples/injection.dasm` refuses a refund for the amount a model read in an email;
  `examples/injection_reviewed.dasm` lets it through after a person reviews it.
- The simulator reckons taint on its own and catches a journal that skips the check. Journals are
  format 6; the journal's checks moved into `journal_checks`.

## An effect isn't sent on facts older than it allows

- `fresh NAME N UNIT` says how old what an effect rests on from effect `NAME` may be; `fresh N
  UNIT` covers anything else. What it rests on comes from provenance, branches included.
- When the journal records a new effect, it looks up when each effect it rests on was last
  answered; if the newest answer of one is too old at the host's time, nothing is sent and the
  program gets `refused: stale: decision was observed 8 days ago`, to look again. A retry of an
  effect already recorded is never checked, since it may already have happened.
- Entries record when they were answered. `examples/fresh_refund.dasm` asks again after an
  eight-day gap and then refunds, under a new attempt key.
- The simulator checks that no effect is decided on facts older than it allows; a journal that
  skips the check is caught. Journals are format 5; the journal's bytes and the simulator's rules
  moved into modules of their own.

## Every value remembers which effects it came from

- The VM labels every register with the effects whose answers its value depends on: an answer is
  labelled with its own effect, and an instruction's result with the labels of what it read.
- Branches count too: after `JMPF` on a labelled value, everything written until the two paths
  meet again carries the condition's label, so a refund that only runs because a decision said
  yes depends on the decision. Where the paths meet is found once, when the program loads.
- A request says what its effect rests on: `Request.depends`, the effects behind its arguments
  and the branches that led to it.
- Labels are saved with runs (format 5) and checked on restore, and replay reproduces them.
- Known limit: a register written only on a branch that didn't run keeps its old label.
- Integer arithmetic moved into `numbers`, and the frame record into `stops`.

## The journal knows the time: waits time out, and forgotten keys aren't sent again

- The host's clock, in seconds since 1970, is passed to every journal call and recorded: each
  entry keeps when it was first sent. Nothing in the VM reads a clock.
- `timeout N UNIT` on a `read` effect makes it a wait that gives up: past its deadline it resumes
  the program with `refused: timed out`, and an answer that comes later is taken as timed out,
  the journal deciding which came first. `load` refuses a timeout on a write.
- `keys N UNIT` on a `set` or `change` effect says how long the other side remembers its key: a
  retry after that isn't sent but put in doubt, since the other side would take the key as new
  and could pay twice. `load` refuses it on any other kind.
- `lughac run examples/host.la -- tick PROGRAM RUN` lets time pass; `DIESEL_NOW` sets the time for
  a demonstration. `examples/approval.dasm` waits three days for a manager.
- The simulator has a clock and two-day outages, and its world forgets keys after their lifetime,
  as Stripe does; a journal that resends a forgotten key is caught. Journals are format 4.

## An effect's reply is done, not done or unknown

- A host tells the journal what the world replied: `Done(value)`, `NotDone(reason)` or `Unknown`.
  `finish` says what to do next: resume, send again with the same key, or follow the effect's
  doubt policy.
- Not done reaches the program as a refusal, a new kind of value: it prints as
  `refused: card expired`, and `REFUSED rA, rB` tests for it. It is never sent again.
- Unknown never reaches the program and is never taken as not done: a keyed effect is sent again
  with its recorded key and arguments; an irreversible one follows its declared policy,
  `doubt ask` (a person decides, the default) or `doubt skip` (taken as not sent, with the
  reason `in doubt`).
- A refused identity may be tried again, under a new key (`refund/8812~1`), since the other side
  remembers the refusal under the old one.
- `examples/host.la answer … SEQ refused REASON` and `… SEQ unknown`; string answers in quotes.
  `examples/refund_refusable.dasm` handles both.
- The simulator replies unknown and refuses effects; a journal that takes an unknown reply as not
  done is caught by it. Saved runs are format 4, journals format 3.

## Text is a value

- Registers hold strings: UTF-8 text, at most 1 MiB. `LOADK` loads a string constant, written
  `"…"` in assembly with the escapes `\"`, `\\`, `\n` and `\t`.
- `CONCAT rA, rB, rC` joins two strings, `LEN rA, rB` counts a string's characters, and
  `STR rA, rB` turns any value into the text `PRINT` would write. `LT` and `LE` order two strings
  byte by byte, as well as two ints; anything else is the new fault `WrongKinds`.
- A string past 1 MiB is the fault `TooLong`, the same on every machine; a constant that long is
  refused by `load`.
- Strings go wherever values go: effect arguments, identity keys (`email/ann@example.com`),
  saved runs (now format 3) and journals (now format 2).
- `examples/message.dasm` builds and prints "Refunded $400", then asks to email it.

## A deterministic simulator tries a program against a thousand histories of failure

- `lughac run examples/simulate.la -- PROGRAM [SEEDS]` runs a program with a simulated host and
  world under crashes, lost replies and torn or lost run files, each chosen by a seed, and checks
  after each run that no keyed effect was repeated, no irreversible one repeated or lost without
  being reported, and the run ended as one with no faults does. A seed that breaks a rule is
  printed with what happened, and the same seed always does the same.
- A torn or lost run file is recovered by replaying the journal against the program.
- Fix, found by the simulator on its first run: when every effect of a run had its answer and the
  run file was lost, replaying the journal finished the run but couldn't say how it ended.
  `Replayed.Ended(vm, value)` now does, and the host finishes such a run instead of refusing it.

## Replay moves a paused run to changed code, or says where they disagree

- `replay.replay(program, journal)` runs a program from its start, answering each effect from the
  run's journal. If every effect it asks matches what the run recorded, the run moves to the
  program, its state computed by the new code; otherwise it names the effect where they disagree:
  `at effect 1: the run recorded refund(8812, 400), the new program asks refund(8812, 40)`.
- `lughac run examples/host.la -- check PROGRAM RUN` says whether a run fits a new version, and
  `answer` with a changed program moves a run that fits and refuses one that doesn't.
- Examples: `refund_then_email.dasm` (adds an email after the refund: runs fit it) and
  `refund_forty.dasm` (refunds 40: a run that recorded 400 doesn't).
- Replaying a run's own program gives back the same run, byte for byte.

## The example host keeps a journal, and an answer names its effect

- `lughac run examples/host.la -- start PROGRAM RUN` and `answer PROGRAM RUN SEQ VALUE` keep
  `RUN.run` and `RUN.journal`, writing the journal first. Each waiting effect is shown with its
  number and key; an answer names the effect it answers, so answering one twice is refused
  instead of answering the next.
- A host killed between writing the journal and the run catches up on the next answer: effects the
  journal already answered are answered from it, not asked again. An irreversible effect recorded
  but never answered is shown in doubt.
- `host.start` and `host.answer` do the work without files; `runner` keeps only `run_text`.
- The journal refuses a run that is past an effect it never saw answered (`Unanswered`), which
  catches a journal paired with the wrong run file.

## A journal records every effect, and says what a host may do after a crash

- `journal.Journal` records each effect a run asks for before it is sent and again when it is
  answered. `begin(request)` says what a host may do: `Perform` it with a key and arguments made
  once and stored, take it as `Answered` from the journal, or report it `InDoubt` when it is
  irreversible and may have happened. `finish` records the answer. Journals save as bytes and
  restore, checked.
- Keys come from the effect's identity when it has one (`refund/8812`), so one refund per order
  holds across runs, and from the run and the effect's place otherwise (`refund-8812#0`). A second
  use of an identity already done is answered from the journal and never sent.
- A test crashes a host at every point of every effect of a refund program and checks the world:
  one approval, one refund, the email at most once and reported in doubt exactly when it may
  have gone.
- Runs count the effects they ask: `Request.seq`, kept in saved runs (format 2), and
  `Vm.request()` gives a restored run's request back.
- `Fault`, `RunError`, `Stop` and `Request` moved from `vm` to `stops`.

## A run waits on disk between its effects

- `lughac run examples/host.la -- start PROGRAM RUN` runs a program until it asks for an effect,
  saves the run to the file `RUN` and exits. `answer PROGRAM RUN VALUE` restores it, gives the
  effect `VALUE` and carries on; when the run ends, `RUN` is removed. A run file changed by hand is
  refused.
- `examples/refund.dasm` asks a manager to approve a refund, then refunds once per order.
- `runner.start_text` and `runner.answer_text` do the work without files: each returns the run
  waiting, with its request and saved bytes, or ended. A saved run that can't be restored is the
  new `Failure.Restoring`.
- The host answers what it's told: it remembers nothing it sent, and nothing stops two processes
  answering the same run.

## A run can be saved as bytes and restored, checked

- `snapshot.save(vm)` turns a run that hasn't started, or is waiting for an effect, into bytes:
  a few dozen for a small program. `snapshot.restore(program, bytes)` gives it back, and
  `resume` carries on as if it had never stopped.
- A saved run names its program by fingerprint, the SHA-256 of everything that decides how it
  runs (not function names): `Loaded.fingerprint()`. It restores only against that program.
- `restore` trusts no byte. It accepts only a state the VM could have reached: frames that stack
  exactly, each paused just after a call, a waiting run just after an `EFFECT`. Anything else is a
  `RestoreError`, never a panic; a test changes every byte of a saved run to make sure.
- Fix: running or resuming a program that had returned read past the end of its code and
  panicked. It is now the fault `Finished`, as it is after a fault.

## Effects declare their kind and identity

- Every effect has a kind: `read`, `set`, `change` or `irreversible`, written after its parameter
  count, and required. An effect may name the arguments that identify one use of it:
  `.effect refund 2 change identity 0`.
- `load` refuses an identity argument the effect doesn't take or names twice, a `read` with an
  identity, and an effect name the text can't write, so every loadable program prints back.
- The request a program yields carries the kind and the identity's values.
- Nothing is enforced while running yet; that is the journal's job.

## Assembly text declares effects and asks for them

- `.effect NAME PARAMS` declares an effect, numbered in the order the lines come; the line may go
  anywhere, since an effect belongs to the program. `EFFECT rA, NAME` asks for one, which may be
  declared later. Errors: `BadEffectLine`, `DuplicateEffect`, `UnknownEffect`.
- The disassembler prints the `.effect` lines before the first function and `EFFECT` by name, so a
  program with effects prints back as text that assembles to the same program.
- `examples/approve.dasm` asks for an effect; the runner, which performs none, refuses it:
  `lughac run examples/run.la -- examples/approve.dasm`.
- The assembler's readers of single operands moved to `asm_operands`.

## Programs ask for effects, and the VM yields

- A program has an effects section: each effect a name, required and unique, and a parameter
  count. `load` checks it, and `Loaded.effects()` gives it back.
- `EFFECT rA, eN` (opcode 21) asks for effect `N` with the arguments in `rA` onwards. The VM never
  performs it: `run` stops and returns `Stop.Yield(Request)`, with the effect's number, name and
  arguments. `resume(answer)` puts the answer in `rA` and runs on.
- `run` and `resume` return `Stop.Done(value)` when the entry function returns. Resuming when
  nothing waits, or running while something does, is an error that leaves the VM unchanged.
- The runner performs no effects: a program that asks for one fails with `Unanswered`.
- Assembly text can't declare or ask for effects yet; the disassembler prints `EFFECT rA, eN`.

## A runner runs assembly files

- `lughac run examples/run.la -- FILE` assembles, loads and runs a diesel assembly file, printing
  its output, then any failure as `FILE: <error>`. It exits 0 when the program ran, 1 when it
  didn't assemble, didn't load or faulted, and 2 for wrong arguments or an unreadable file.
  `--disassemble FILE` prints the file back through the disassembler instead.
- `runner.run_text` does the same from text, with no files or console: it gives the lines printed
  and the result, or the `Failure` saying which stage refused the program.
- Example programs: `fact.dasm`, `count.dasm`, `parity.dasm`, and `broken.dasm` to show an error.

## Programs print back as assembly text

- `disassembler.disassemble` prints a program as the text the assembler reads: an `.entry` line
  when the entry isn't `main`, each function's instructions with constants as values and calls by
  name, and a label `LN:` wherever a jump lands. Assembling the text gives back the same program.
- A program that doesn't load gives its `LoadError` instead.
- `fN` names function `N` in `.function` and `.entry` lines too, so functions without a usable
  name print and assemble back by number.
- The rule for what words can be names is shared by the assembler and the disassembler, in
  `asm_names`.

## Programs can be written as assembly text

- `assembler.assemble` turns text into a `Program`: `.function NAME PARAMS REGISTERS` lines,
  instructions with registers, values, function names and labels, `;` comments, and `.entry` to
  choose an entry other than `main`. The constants section is built from `LOADK` values, and jump
  distances from labels.
- Text that isn't a program is refused with the line, the column and the reason, such as
  `line 11, column 16: no label "recurse" in function fact`.
- The text is read by a lexer, `asm_lexer.Lexer`, an iterator of tokens; `asm_lexer.lex` collects
  them.
- `Program` gains a names section holding each function's name; running ignores it.
- `Value` can be a map key, and `Program` and `Function` can be compared with `==`.

## Functions call each other and return

- `CALL` starts a function in a window of its own above the caller's, its arguments copied into
  its first registers and the rest `nil`; `RET` and `RETNIL` remove that window and write the
  value into the caller's waiting register. Recursion works, mutual recursion included.
- A VM allows 10 000 frames at once unless `Vm.with_frame_limit` says otherwise; a call past the
  limit stops the program with `CallStackOverflow` instead of using up memory.
- A fault inside a called function names that function and instruction.
- `CALL` no longer stops the program with `CallsNotRun`.

## The VM runs a program's entry function

- `Vm.new` starts a loaded program's entry function with every register `nil`; `run` runs it
  until it returns and gives back what it returned; `output` gives every line `PRINT` wrote.
- Every instruction runs except `CALL`: loads, arithmetic, `EQ`, `LT`, `LE`, `NOT`, jumps,
  `PRINT`, `RET` and `RETNIL`. Only `false` and `nil` count as false.
- Overflow, division by zero and operands that aren't ints stop the program with a `RunError`
  naming the function, the instruction and the fault; lines printed before it are kept.
- `CALL` stops the program with a fault until calls are run.

## Programs are built from sections and checked before they run

- `Value` holds an int, a bool or nil, and prints as `PRINT` will write it.
- `Program` lays a program out as its constants, its functions (each with its parameter and
  register counts and its code) and the function that runs first.
- `load` checks a whole program before anything runs: the entry, register and parameter counts,
  every word, register, constant, jump and call, and that no function can run off its end. It
  gives back a `Loaded` that only it can build, holding the decoded instructions, or a `LoadError`
  saying which function, which instruction and what is wrong.

## Instructions encode into words and back

- `instr.encode` turns any of the 20 instructions into its 32-bit word; a `JMP` farther than 24
  signed bits reach is refused with `JumpTooFar`.
- `instr.decode` turns a word back into an instruction, refusing an unknown opcode, a non-zero
  field the instruction doesn't use, and a `LOADBOOL` value other than 0 or 1.
- Every instruction survives encoding then decoding, and every valid word decoding then encoding.
