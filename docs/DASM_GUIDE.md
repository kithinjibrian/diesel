# Writing diesel assembly

This guide is everything you need to write programs in diesel assembly (`.dasm`), and to run them
from a Lugha program. It covers what a program can do, how it calls the program running it, how it
handles its own operations, and the mistakes the VM will refuse.

## What a diesel program is

diesel is a small scripting VM for Lugha programs, as Lua is for C ones. A diesel program computes
with its own values and performs **host operations** for everything else: reading a file, asking a
person, fetching a page, getting the time. The program never touches the world directly. The Lugha
program running it, the **host**, decides what each host operation does. A program can also
handle operations itself, with **handlers** (see below).

The host can answer a call in two ways, and the script calls both the same way:
- **inline:** the host's function runs within the instruction, and the answer is there at once;
- **yielding:** the VM stops and hands the call to the host, which answers it whenever it can,
  seconds or days later. The run can be saved meanwhile, and carried on in another process.

## The shape of a program

```
; A comment runs from ; to the end of the line.
.host order 1                          ; host operations first: name, arguments
.host refund 2

.function main 0 4                     ; name, parameters, registers
    LOADK   r0, 8812                   ; registers r0 to r3
    PERFORM r0, order                  ; ask the host; the answer lands in r0
    MOVE    r1, r0
    LOADK   r0, 8812
    PERFORM r0, refund                 ; refund(r0, r1): two arguments from r0
    RETNIL
```

- `.host NAME ARGUMENTS`: an operation the host provides, taking 0 to 255 arguments. Its name is
  letters, digits and `_`. A `.host` line may come anywhere, but it belongs to the whole program.
- `.effect NAME ARGUMENTS`: an operation the program's own handlers take. `.effect` and `.host`
  names share one namespace.
- `.function NAME PARAMS REGISTERS`: a function with `REGISTERS` registers, `r0` up to at most
  `r255`. Its parameters arrive in `r0` onwards. The program starts at `main`, which takes no
  parameters, or at the function `.entry NAME` names. Every function must end with a return or a
  jump; running past the end is refused.
- Registers start as `nil`. Each function has its own registers; a call can't see the caller's.
- Labels name a place to jump to: `done:` on its own line, then `JMP done`.
- Constants: integers (`400`, `-5`), strings in double quotes (`"EUR"`, with `\n`, `\t`, `\"`,
  `\\`). `true` and `false` are loaded with `LOADBOOL`.

## Values

A register holds one of: an integer (64-bit), `true` or `false`, a string, `nil`, an **array**
(values by position), a **record** (values by name), an **error** (a failure, with its reason), or
a **continuation** (the paused rest of a computation, which only a handler is given; it prints as
`<continuation>`), or a **function** (a function with some of its arguments bound; it prints as
`<function NAME>`).

Only `false`, `nil` and errors count as false in a test. `0` and `""` count as true. An error
prints as `error: why`; find one with `ISERR` when the reason matters.

Arrays and records never change in place. `APPEND`, `SETI` and `SETF` give a new value in their
target register; any other register holding the old value still holds the old one.

## Instructions

`rA`, `rB`, `rC` are registers. The result goes in `rA`.

| Instruction | Does |
| --- | --- |
| `MOVE rA, rB` | `rA = rB` |
| `LOADK rA, K` | `rA` = the constant `K` (an integer or a string) |
| `LOADNIL rA` | `rA = nil` |
| `LOADBOOL rA, true` | `rA = true` (or `false`) |
| `ADD`, `SUB`, `MUL rA, rB, rC` | integer arithmetic; overflow stops the program |
| `DIV`, `MOD rA, rB, rC` | divides, rounding toward zero; by zero stops the program |
| `NEG rA, rB` | `rA = -rB` |
| `EQ rA, rB, rC` | `rA` = whether equal; values of different kinds are never equal |
| `LT`, `LE rA, rB, rC` | `<`, `<=` on two integers or two strings |
| `NOT rA, rB` | `rA` = whether `rB` is false, nil or an error |
| `JMP label` | jump |
| `JMPF rA, label` | jump if `rA` is `false`, `nil` or an error |
| `CALL rA, name` | call function `name` with arguments from `rA` onwards (as many as it takes); the result lands in `rA` |
| `RET rA` / `RETNIL` | return `rA` / return `nil` |
| `PERFORM rA, op` | perform operation `op` with arguments from `rA` onwards (as many as it declares): the nearest handler with a clause for it takes it, or else the host; the answer lands in `rA` |
| `HANDLE rA, h` | call handler `h`'s body with arguments from `rA` onwards, under the handler; the result lands in `rA` |
| `RESUME rA` | carry on the continuation in `rA` with the value in `rA+1`; what the handled body returns lands in `rA` |
| `FUNC rA, name` | `rA` = function `name` as a value, nothing bound |
| `BIND rA, rB, n` | `rA` = the function in `rA` with the `n` values from `rB` onwards bound after those it has |
| `APPLY rA, n` | call the function in `rA` with its bound arguments, then `n` from `rA+1` onwards; the result lands in `rA` |
| `TCALL rA, name` | tail call: end this function and call `name` in its place, arguments from `rA` onwards |
| `TAPPLY rA, n` | tail call: end this function and call the function in `rA` in its place, as `APPLY` would |
| `ISERR rA, rB` | `rA` = whether `rB` is an error |
| `PRINT rA` | write `rA` as a line of output |
| `CONCAT rA, rB, rC` | join two strings |
| `LEN rA, rB` | characters in a string, elements in an array, or fields in a record |
| `STR rA, rB` | `rB` as text, as `PRINT` writes it |
| `NEWARR rA` | `rA` = an empty array |
| `APPEND rA, rB` | `rA` = `rA` with `rB` added at the end |
| `GETI rA, rB, rC` | `rA` = element `rC` (from 0) of array `rB` |
| `SETI rA, rB, rC` | `rA` = `rA` with element `rB` replaced by `rC` |
| `NEWREC rA` | `rA` = an empty record |
| `SETF rA, rB, rC` | `rA` = `rA` with the field named by string `rB` set to `rC` |
| `GETF rA, rB, rC` | `rA` = the field named by string `rC` of record `rB`; a missing field stops the program |
| `HASF rA, rB, rC` | `rA` = whether record `rB` has a field named by string `rC` |

Field names are strings in registers: `LOADK r2, "amount"` then `GETF r1, r0, r2`.

## Handlers

A handler catches operations performed inside the function it runs, however deep, and decides how
each is answered.

```
.effect ask 1

.handler fixed greet                   ; a handler: its name, and the function it runs
.on ask fixed_ask                      ; ask performed inside it runs fixed_ask

.function main 0 1
    HANDLE  r0, fixed                  ; call greet with the handler around it
    PRINT   r0                         ; hi Ann
    RETNIL

.function greet 0 2
    LOADK   r0, "name?"
    PERFORM r0, ask                    ; greet pauses; fixed_ask runs
    LOADK   r1, "hi "
    CONCAT  r0, r1, r0
    RET     r0

.function fixed_ask 2 3                ; ask's argument, then the paused rest of greet
    LOADK   r2, "Ann"
    RESUME  r1                         ; greet carries on with "Ann"; r1 = what greet returned
    RET     r1                         ; HANDLE's result
```

- A clause's function takes the operation's arguments and then the **continuation**: one more
  parameter than the operation.
- **Resume it** with `RESUME`, putting the value in the register after it, and the body carries
  on as if `PERFORM` had answered. Operations it performs later reach the same handler.
- **Never resume it,** and the clause's result is `HANDLE`'s: an exception.
- **Resume it again:** the continuation doesn't change, so a copy of it runs the rest again from
  the same point. `examples/choose.dasm` resumes one three times.
- **Handlers nest:** the nearest one with a clause for the operation takes it. A clause runs
  outside its own handler, so an operation it performs goes to the handlers around it.
- **A handler can take a `.host` operation:** the host is never asked. That is how a script mocks
  its host in a test. An operation no handler takes goes to the host, the outermost handler; an
  `.effect` no handler takes stops the program.
- A continuation can't be passed to the host. A run holding one saves like any other, while a
  clause waits on the host with it (`examples/later.dasm`).

## Functions as values

`FUNC` puts a function in a register, `BIND` fixes its first arguments, and `APPLY` calls it. A
function with arguments bound is a closure:

```
.function make_adder 1 2        ; n in r0
    FUNC    r1, add
    BIND    r1, r0, 1           ; add with n bound as its first argument
    RET     r1                  ; the caller APPLYs it to one more argument
```

- **A closure holds copies.** Changing a register after `BIND` doesn't change what was bound. For
  state several functions share, use a handler.
- **To compile a closure,** make its free variables its first parameters, and bind them.
- `APPLY` stops the program with `NotAFunction` when the register holds no function, and with
  `Arity` when the arguments, bound and given, aren't as many as the function takes; `BIND` with
  `Arity` when it would bind more.
- A function value can be stored, passed, returned, given to a handler, saved with a run and handed
  to the host (see callbacks, below). It names its function by name, so two are equal when they
  name the same function and hold equal bound values, even across a changed script.
- `FUNC` needs a function with a name of its own: the assembler always gives one, so only a
  program built by hand can be refused for it (`Unnamed`).
- `examples/adder.dasm` and `examples/map.dasm`.

## Tail calls

`TCALL rA, name` and `TAPPLY rA, n` end the running function and start another in its place, so a
loop written as recursion runs in constant space:

```
.function sum 2 3               ; sum(n, acc)
    LOADK   r2, 0
    EQ      r2, r0, r2
    JMPF    r2, more
    RET     r1
more:
    ADD     r1, r1, r0
    LOADK   r2, 1
    SUB     r0, r0, r2
    TCALL   r0, sum             ; no new frame: 100 000 deep is fine
```

- **They read their arguments as `CALL` and `APPLY` do,** and end the function: nothing needs to
  follow them, and the function's result is what the new one returns.
- **The new function takes the old one's place:** its result goes where the old one's would, and
  it runs under the same handler, so a tail call inside a `HANDLE`'s body is still handled.
- **They never meet the frame limit;** an endless tail recursion runs until a budget stops it.
- **The VM never turns `CALL` then `RET` into a tail call:** a compiler writes `TCALL` where it
  wants one.
- `examples/sum.dasm`.

## Patterns

**Handle a failure, and its reason:**

```
.host fetch 1

.function main 0 2
    LOADK   r0, "https://example.com/rate"
    PERFORM r0, fetch             ; the page, or an error
    ISERR   r1, r0
    JMPF    r1, ok
    PRINT   r0                    ; error: offline
    RETNIL
ok:
    PRINT   r0
    RETNIL
```

An error counts as false, so `JMPF r0, failed` alone also skips on a failure; use `ISERR` when
the program must tell an error from `false` or `nil`.

**Wait for a person, with a deadline:** the program just calls; how long the call may wait is the
host's choice. When the time is up, the host answers with an error such as `error: timed out`.

```
.host signoff 1

    LOADK   r0, 3141              ; the contract's number
    PERFORM r0, signoff           ; true, false, or error: timed out
```

**Read an answer that is a record:** answers often come as records such as
`{total: 120, currency: "EUR"}`. Read fields by name. When a newer version of your program reads a
field older answers may lack, check with `HASF` first.

```
    LOADK   r2, "total"
    GETF    r1, r0, r2                ; r1 = r0.total
```

**Changing a program that is already running:** a paused run moves to a changed program when the
calls it made, in order, with the same arguments, are the calls the new program makes. Change what
comes after the run's point freely; change what comes before it, and the run is refused, naming
the first call that differs.

## Running a program from Lugha

```lugha
let l = runner.prepared(text)?;                    // assembled and loaded, or why not
let b = Bindings.new()
    .inline("square", fun(args: Value[]): Value = square(args[0]))
    .yielding("fetch");
let mut vm = Vm.new(l, b)?;                        // every .host bound, no .effect, or a BindError
match vm.run()? {
    .Call(c) => vm.resume(Value.Err("offline")),   // c.name, c.args, c.seq
    .Done(v) => ...,
}
```

- Every `.host` operation must be bound, every binding declared, and no `.effect` bound.
- `vm.take_calls()` gives the inline calls made since it was last asked, for the call log.
- `vm.set_budget(Some(n))` lets each `run` or `resume` run at most `n` instructions; when they
  are used up it returns `Stop.Budget`, and `run` carries the run on with a fresh budget. A script
  that loops without stopping is then the host's to carry on or drop. A paused run can't be saved
  until it reaches a host call. With the example runner: `--budget N`.
- `snapshot.save(vm)` and `snapshot.restore(l, b, bytes)` keep a run waiting at a call; closures
  are never saved, so the host binds again on restore. Continuations are saved with the run and
  checked frame by frame on restore; nested over 32 deep, `save` gives `Unsaveable`.
- The `host` module keeps a run and its call log together: `start`, `call`, `answer`, `tick`
  (with deadlines from `Timers`) and `check`, giving back a `steps.Step`. A run whose file is lost
  or behind is rebuilt by replaying its log, and no host function is called again for a call the
  log holds.

## Calling a script's function from the host

A script has no global state, so a host calls one of its functions as a run of its own, started
at that function with the host's arguments instead of at the entry:

```lugha
let mut vm = Vm.calling(l, b, "on_order", [order])?;   // or host.call(text, b, t, a, "on_order", [order], now)
match vm.run()? {
    .Done(v) => ...,                                    // what on_order returned
    .Call(c) => ...,                                    // it waits on the host, as any run can
}
```

- The function is found by its name, and must be given exactly as many arguments as it takes,
  each a value a host may give: otherwise `CallError` (`NoFunction`, `Arity`, `BadArgument`).
- The run waits, saves, takes a budget, and is rebuilt from its log like any other. The log
  records where it started, by name, so a run moved to a changed script starts at the same
  function; a script without it diverges.
- With the example host: `call PROGRAM RUN NAME [ARG…]` (`examples/orders.dasm`).
- An inline host function can call the script back before it answers: see reentrant calls,
  below.

## Callbacks

A script can hand the host a function value, and the host can call it later, as a run of its own:

```
.host subscribe 1

.function main 0 2
    FUNC    r0, on_click
    LOADK   r1, "ok"
    BIND    r0, r1, 1           ; on_click with the button's label bound
    PERFORM r0, subscribe       ; the host keeps it
    RETNIL

.function on_click 2 3          ; the label, then the event
    CONCAT  r2, r0, r1
    PRINT   r2
    RETNIL
```

```lugha
let f = call.args[0];                                         // <function on_click>
let mut vm = Vm.calling_value(l, b, f, [Value.Str(" clicked")])?;   // prints "ok clicked"
// or host.call_value(text, b, t, a, f, [Value.Str(" clicked")], now)
```

- Calling a function value is calling its function's name with its bound arguments first, so it
  is logged, saved and moved to a changed script as a call by name is.
- Function values cross to the host in a host call's arguments, in answers and in results; a
  continuation still never does (`ToHost`).
- One coming from the host is checked against the program: it must name a function the program
  has, binding no more arguments than it takes. Otherwise an answer is `BadAnswer` and an argument
  `BadArgument`; something that is no function is `CallError.NotAFunction`.
- With the example host: `start examples/buttons.dasm RUN` shows the call waiting with
  `<function on_click>`.

## Reentrant calls

A host function bound with `calling_back` is given a `Script`, and can call the script's function
values before it answers. A host `sort` that asks the script how to compare:

```lugha
let b = Bindings.new().calling_back("sort", fun(args: Value[], script: Script): Value {
    // script.call(args[1], [x, y]) runs the script's function to its end: Ok(what it returned)
    ...
});
```

- **Each callback is a run of its own,** on the same program and bindings: it never sees the
  waiting run's registers.
- **It runs to its end:** a host closure can't be paused halfway, so a callback can't wait.
  It may call inline and calling-back host functions; a host function bound to yield ends it
  with `CallbackError.Waited`.
- **The other errors** come back to the host function, which decides what to answer:
  - `Call`: not a function, or the wrong arguments;
  - `Fault`: the callback faulted;
  - `Budget`: its instructions used up the run's budget, which they count against;
  - `TooDeep`: callbacks nest at most 16 deep.
- **What a callback prints** joins the run's output where the host call happened. It is kept
  with the call in the call log, so a run rebuilt from its log prints it too, though the callback
  isn't run again.
- `examples/sort.dasm`, run with `lughac run examples/sort.la -- examples/sort.dasm`.

## Several host calls at once

A run is one thread, but the host can do several calls' work at once. The host says which `.host`
operations are **started** and which one is the **collector**; the program declares them as any
other host operation:

```
.host fetch 1
.host next 0

.function main 0 3
    LOADK   r0, "a.com"
    PERFORM r0, fetch           ; started: answered at once, r0 = 0, its ticket
    LOADK   r1, "b.com"
    PERFORM r1, fetch           ; r1 = 1; both are in flight
    PERFORM r2, next            ; {ticket: N, value: V}, whichever is answered first
    PRINT   r2
    PERFORM r2, next            ; the other
    PRINT   r2
    RETNIL
```

```lugha
let a = Async.new().started("fetch").collector("next");
let w = host.start(text, b, t, a, now);     // waits on next; w.pending: fetch 0 and fetch 1
host.answer(text, b, t, a, w.run, w.log, 1, Value.Str("B"), now);  // next gets {ticket: 1, …}
```

- A ticket is the started call's own number; the host answers a started call by it.
- The collector with nothing in flight answers the error "nothing started is waiting for an
  answer"; answering a call that isn't in flight is `Refusal.NotStarted`.
- Both must be declared `.host` and bound to yield; the collector takes no arguments; started
  calls need a collector.
- **Deadlines:** a started call's counts from when it started. While the collector waits, the
  earliest deadline among its own and those in flight is `Waiting.due`; when a started call's
  passes, the collector gets `{ticket: N, value: <timer's answer>}`, ties to the lower number. An
  answer at or after that deadline is taken as the timer's, and `host.late` says whose: if
  another call's, the answered call stays in flight and is answered again.
- With the example host: `DIESEL_STARTED='fetch' DIESEL_NEXT='next'` (`examples/fetch.dasm`).
- To hide the tickets, a handler's clause performs the started call and returns the continuation
  with its ticket; a scheduler resumes whichever continuation's answer comes back
  (`examples/fibers.dasm`).

## Mistakes the VM refuses before running

- An operation declared twice, a `PERFORM` naming an undeclared one, or a `.effect` or `.host`
  line that isn't a name and an argument count from 0 to 255.
- A `.handler` naming no function, an `.on` before any `.handler` or naming an unknown operation
  or function, one operation in two `.on` lines of a handler, a clause function that doesn't take
  the operation's arguments plus the continuation, or a `HANDLE` naming no handler.
- A `RESUME` whose register, or the one after it, is past the function's count.
- A register past the function's count, or a call whose arguments run past it.
- A function that can run past its last instruction.
- When binding: a `.host` operation left unbound, a binding naming none, or one naming an
  `.effect`.

## Mistakes that stop a running program

Arithmetic overflow or division by zero; `LT` on values that aren't two integers or two strings;
a string over 1 MiB; the wrong kind of value for an array or record instruction; an index outside
an array; `GETF` on a missing field; an array over 65 536 elements, a record over 1 024 fields, or
values nested over 32 deep; a host's answer that breaks one of those rules; an `.effect` no
handler takes; `RESUME` on anything but a continuation; a continuation passed to the host; calls
or resumed frames deeper than the frame limit.
