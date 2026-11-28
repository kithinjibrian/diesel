# diesel assembly: reference

The language reference for diesel assembly (`.dasm`): what a program is, its instructions, and how
effects are declared.

## What a diesel program is

A diesel program can run for days. It can wait for a person's decision, survive crashes, and be
moved to a fixed version of its code while it is paused. It does that because everything it does
outside itself goes through **effects**: a refund, an email, reading an order, waiting for an
approval. The program never touches the world directly. It **asks** for an effect, and the host
running it performs the effect and gives back the answer.

The host records every effect in a **journal** before sending it. After a crash, the run
continues from the journal: effects already answered are not sent again, and effects that may or
may not have happened are handled safely.

## The shape of a program

```
; A comment runs from ; to the end of the line.
.effect order 1 read                   ; effects come first: name, arguments, kind, clauses
.effect refund 2 change identity 0

.function main 0 4                     ; name, parameters, registers
    LOADK   r0, 8812                   ; registers r0 to r3
    EFFECT  r0, order                  ; ask; the answer lands in r0
    MOVE    r1, r0
    LOADK   r0, 8812
    EFFECT  r0, refund                 ; refund(r0, r1): two arguments from r0
    RETNIL
```

- `.function NAME PARAMS REGISTERS`: a function with `REGISTERS` registers, `r0` up to at most
  `r255`. Its parameters arrive in `r0` onwards. The program starts at `main`, which takes no
  parameters. Every function must end with a return or a jump; running past the end is refused.
- Registers start as `nil`. Each function has its own registers; a call can't see the caller's.
- Labels name a place to jump to: `done:` on its own line, then `JMP done`.
- Constants: integers (`400`, `-5`), strings in double quotes (`"EUR"`, with `\n`, `\t`, `\"`,
  `\\`). `true` and `false` are loaded with `LOADBOOL`.

## Values

A register holds one of: an integer (64-bit), `true` or `false`, a string, `nil`, an **array**
(values by position), a **record** (values by name), or a **refusal** (an effect that certainly
didn't happen, with its reason).

Only `false` and `nil` count as false in a test. `0`, `""` and a refusal count as true.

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
| `NOT rA, rB` | `rA` = whether `rB` is false or nil |
| `JMP label` | jump |
| `JMPF rA, label` | jump if `rA` is `false` or `nil` |
| `CALL rA, name` | call function `name` with arguments from `rA` onwards (as many as it takes); the result lands in `rA` |
| `RET rA` / `RETNIL` | return `rA` / return `nil` |
| `PRINT rA` | write `rA` as a line of output |
| `CONCAT rA, rB, rC` | join two strings |
| `LEN rA, rB` | characters in a string, elements in an array, or fields in a record |
| `STR rA, rB` | `rB` as text, as `PRINT` writes it |
| `REFUSED rA, rB` | `rA` = whether `rB` is a refusal |
| `EFFECT rA, name` | ask for effect `name` with its arguments from `rA` onwards; the answer lands in `rA` |
| `NEWARR rA` | `rA` = an empty array |
| `APPEND rA, rB` | `rA` = `rA` with `rB` added at the end |
| `GETI rA, rB, rC` | `rA` = element `rC` (from 0) of array `rB` |
| `SETI rA, rB, rC` | `rA` = `rA` with element `rB` replaced by `rC` |
| `NEWREC rA` | `rA` = an empty record |
| `SETF rA, rB, rC` | `rA` = `rA` with the field named by string `rB` set to `rC` |
| `GETF rA, rB, rC` | `rA` = the field named by string `rC` of record `rB`; a missing field stops the program |
| `HASF rA, rB, rC` | `rA` = whether record `rB` has a field named by string `rC` |

Field names are strings in registers: `LOADK r2, "amount"` then `GETF r1, r0, r2`.

## Declaring effects

```
.effect NAME ARGUMENTS KIND [clauses]
```

**The kind** says what the effect does to the world, and so what the host may do after a crash:

| Kind | Means | After a failure |
| --- | --- | --- |
| `read` | changes nothing | asked again freely |
| `set` | writes a value | sent again with the same key; the other side ignores a key it has seen |
| `change` | changes by an amount or creates something | sent again with the same key, never without one |
| `irreversible` | can't be recognised as a repeat | never sent twice: in doubt, a person decides |

**Clauses**, in any order:

- `identity P …`: the argument positions (from 0) that identify one real-world use of the
  effect. With an identity, its key is the same in every run and
  every retry (the effect's name and the identifying arguments), so the other side, which ignores a key it has seen, does it **once
  per identity**. Without one, the effect is keyed by its place in this run only, and another run
  asking the same thing would do it again. A `read` takes none.
- `timeout N UNIT` (reads only): wait at most this long. `UNIT` is `seconds`, `minutes`, `hours`
  or `days`. When it passes, the answer is the refusal `timed out`.
- `keys N UNIT` (sets and changes only): how long the other side remembers a key. Past it, a retry is put in doubt for a person instead of being sent again, since it
  could happen twice. `keys forever` says the other side keeps keys for good: a retry is always
  sent again. Without a `keys` clause the lifetime is unknown, so a retry is never sent: after a
  crash or an unknown reply the effect is in doubt, for a person to check by its key.
- `doubt ask` or `doubt skip` (irreversible only): when the reply is unknown, `ask` (the default)
  stops for a person; `skip` treats it as not sent and answers `in doubt`, for effects where
  missing one is better than sending two.
- `fresh NAME N UNIT`: this effect may not go ahead when the answer of effect `NAME` it rests on
  is older than that. `fresh N UNIT` covers everything else it rests on. If something is too old,
  the answer is a refusal starting with `stale:`.
- `untrusted`: its answers are text from outside.
- `trusted`: it may not rest on untrusted text. If it does, it isn't sent and the answer is a
  refusal starting with `untrusted:`.
- `vouches`: its answer is its own whatever it was given.
  What rests on its answer is no longer tainted by what the reviewer read.
- `compensate NAME` (sets, changes, irreversible): the effect that undoes this one if the program
  is fixed later and this was done wrongly. `NAME` must be declared, change something, and take
  this effect's arguments **plus one**: its answer, last.

**What "rests on" means:** an effect rests on every answer its arguments were computed from,
**and** on every answer that decided, by a branch, whether it runs. You don't track this; the VM
does. It is why `fresh` and `trusted` work even when the fact only steered a `JMPF`.

## Mistakes the VM refuses before running

- An effect named twice, or an `EFFECT` naming an undeclared effect.
- `identity` on a read; `timeout` on anything but a read; `keys` on anything but a set or a
  change; `doubt` on anything but irreversible.
- A `fresh` clause naming an effect that doesn't exist, or the effect itself.
- `untrusted` and `vouches` on the same effect.
- A `compensate` that is undeclared, a read, the effect itself, or without one more argument.
- A register past the function's count, or a call or effect whose arguments run past it.
- A function that can run past its last instruction.

## Mistakes that stop a running program

Arithmetic overflow or division by zero; `LT` on values that aren't two integers or two
strings; a string over 1 MiB; the wrong kind of value for an array or record instruction; an
index outside an array; `GETF` on a missing field; an array over 65 536 elements, a record over
1 024 fields, or values nested over 32 deep.
