# Decisions — diesel

Every design decision and its why. The principles they follow are in DESIGN.md.

Rules:
- An open decision blocks the code it affects: nothing that depends on it is built.
- A resolved decision is followed, not argued again. Changing one is a new decision that says what
  it replaces and why.
- Decisions are numbered in the order they are made; numbers are never reused.

---

## OPEN

Open questions have no number; a question gets the next decision number when it is resolved.

Nothing is open.

---

## DEFERRED

Questions set aside on purpose, each with why and what would bring it back. Nothing is built on
them until they are reopened.

None at present.

---

## RESOLVED

### 1. The first values are int, bool and nil

**Decision:** A register holds one of three kinds of value: `int` (a signed 64-bit whole number),
`bool` (`true` or `false`) or `nil` (no value). Floats and strings come later, each in a round of
its own.

**Why:** These are enough to run real programs, with arithmetic, comparisons and loops, and each
fits in a register directly, with no heap. Adding a kind of value later is cheap: a new variant,
and a rule for what each instruction does with it.

`nil` is in because a cheap primitive some languages need goes into the VM: a language without
`nil` never emits it. It also has jobs in the VM itself: every register of a new frame holds `nil`
until it is written, and a function that returns nothing returns `nil`.

**Rules out, for now:** floats, strings, and anything needing the heap.

**Amended by:** decision 2, on whether an `int` is signed.

---

### 2. An integer's width and signedness live in the instruction

**Decision:** An `int` value is 64 bits of storage, nothing more. Whether those bits are treated as
32 or 64 bits wide, signed or unsigned, is said by each instruction, never by the value. The first
instruction set has only 64-bit signed operations; others come later as new instructions, such as
`ADD32` (add as 32 bits) or `LTU` (compare as unsigned).

This replaces decision 1's "a signed 64-bit whole number": the value has no sign of its own; the
first instructions all read it as signed.

**Why:** Many languages have sized integers (32 and 64 bits, signed and unsigned). On a VM with
only one integer kind, their compilers would add a truncation or check after every operation; by
the rule that cheap primitives languages need go in, the VM should offer sized operations.

Putting the width in the value instead (`i32`, `i64` and `u32` as kinds of value) would make every
instruction decide what to do with every mix of kinds, and the rules grow with each new kind. In
the instruction, there is nothing to mix: the instruction decides, every time. This is how real
CPUs, WebAssembly and the JVM do it. Signedness comes almost free, since it matters only for
comparing, dividing and shifting right, not for adding or subtracting.

Staging keeps the first instruction set small: sized operations are added without changing values,
registers or anything already built.

**Rules out:** kinds of value for specific integer widths. Unlimited-size integers, if they ever
come, are a separate kind of value on the heap, not a width.

---

### 3. A program is made of sections; constants live in one of them

**Decision:** A program is a set of sections, each holding one kind of thing:

- **constants:** every constant the program uses, numbered from 0;
- **functions:** every function, numbered from 0, each with the number of registers it needs and
  its code;
- **entry:** the number of the function that runs first.

More sections are added as they are needed, such as names for debugging, strings or globals.

Constants are loaded by number from the constants section: `LOADK rA, kN` sets `rA` to constant
`N`, whichever function runs it. `nil` and the booleans need no constant: `LOADNIL rA` sets `rA`
to `nil`, and `LOADBOOL rA, true|false` sets it to a boolean.

**Why:** One way to load any constant, of any size: an instruction holds only a small number, so it
stays the same size whatever the constant is, and strings and functions, once they come, use the
same mechanism. A constant used by many functions is stored once.

Sections give the program a clear image, the way real executables (ELF) and WebAssembly modules are
laid out: one thing a loader reads, the VM checks and a disassembler prints. They also say where
functions live: `CALL` will name a function by its number in the functions section, as `LOADK`
names a constant.

`nil` and the booleans get their own instructions because there are only three of them: a pool
entry would cost more than the value.

**Rules out, for now:** constants written inside an instruction, and a constant pool per function.
Small integers loaded straight from the instruction (`LOADI`) may come later as a speed-up, a new
instruction that changes nothing else. If a program ever has more constants than an instruction's
field can number, a wider form of `LOADK` is added then.

---

### 4. A function declares its register count; the encoding sets the ceiling

**Decision:** Each function in the functions section says how many registers it needs. Every
register an instruction names must be less than its function's count. The VM has no limit of its
own: the largest count a function may declare is set by the instruction encoding, once it is
chosen, by how large a number an operand field holds (likely 256). A compiler that would need more
reports an error.

**Why:** The only real limit on registers comes from how instructions are stored, so it is decided
with the encoding, not guessed before it. This keeps to the rule that each function has as many
registers as it needs, and blocks nothing now. 256 is plenty for code people write; Lua has had
that limit for twenty years.

**Rules out, for now:** a VM-wide register limit chosen apart from the encoding, and spilling
values out of registers when a function needs more than the ceiling. Spilling waits until a real
program needs it.

---

### 5. Jumps move by a signed distance, counted in instructions

**Decision:** A jump says how far to move, not where to land: a signed number of instructions,
counted from the instruction after the jump. The VM does `ip = ip + offset`, since the fetch has
already moved `ip` past the jump. `JMP +2` skips two instructions; `JMP -4` goes four back, as a
loop does. A jump stays inside its own function: leaving a function is what calls and returns are
for. A jump landing outside the function's code is an error.

The disassembler prints the landing position beside the distance (`JMPF r2, +2  ; → 6`), so
reading bytecode never needs the sum done by hand.

**Why:** A block of code whose jumps stay inside it works wherever it is placed, so code can be
moved or copied without rewriting its jumps. Most jumps are short, so their distances stay small
and fit a small operand field once the encoding is chosen. Real CPUs count jumps this way too.
Counting in instructions rather than bytes keeps the meaning independent of the encoding.

**Rules out:** absolute jump targets, and jumps from one function into another.

---

### 6. The first arithmetic and comparisons

**Decision:** The first instruction set has, besides the loads of decision 3 and the jumps of
decision 5:

| Instruction | Does |
| --- | --- |
| `MOVE rA, rB` | `rA = rB` |
| `ADD rA, rB, rC` | `rA = rB + rC` |
| `SUB rA, rB, rC` | `rA = rB - rC` |
| `MUL rA, rB, rC` | `rA = rB * rC` |
| `DIV rA, rB, rC` | `rA = rB / rC`, rounded toward zero |
| `MOD rA, rB, rC` | `rA = rB % rC`, with the sign of `rB` |
| `NEG rA, rB` | `rA = -rB` |
| `EQ rA, rB, rC` | `rA = (rB == rC)` |
| `LT rA, rB, rC` | `rA = (rB < rC)` |
| `LE rA, rB, rC` | `rA = (rB <= rC)` |
| `NOT rA, rB` | `rA = true` when `rB` is false by decision 8, else `false` |

All arithmetic and ordering read ints as signed 64-bit numbers.

- **Only `EQ`, `LT` and `LE` compare.** The compiler gets the rest for free: `a > b` is `LT` with
  its operands swapped, `a >= b` is `LE` swapped, and `a != b` is `EQ` followed by `NOT`.
- **`EQ` compares any two values and never fails:** values of different kinds are simply not equal,
  so `5 == true` is `false`.
- **Division rounds toward zero,** as in C, Java, Rust, Go and JavaScript: `-7 / 2` is `-3` and
  `-7 % 2` is `-1`.

**Why:** A small set is less to build and test, and swapping operands costs the compiler nothing;
Lua has used the same three comparisons for decades. An `EQ` that never fails is what dynamic
languages need, and static languages never compare values of different kinds anyway. Rounding
toward zero is what most languages and every CPU's division do.

**Rules out, for now:** `GT`, `GE` and `NE`; bitwise operations and shifts, which come with the
sized operations of decision 2 since shifts depend on width and sign; division that rounds down
(Python, Ruby, Lua), which comes later as new instructions (`FDIV`, `FMOD`) rather than being
faked by compilers. `and` and `or` are never instructions: they skip their right side, so the
compiler builds them from jumps.

---

### 7. When an instruction can't do its work, the program stops with an error

**Decision:** These stop the program with an error naming the function, the instruction's position
and what went wrong:

- **Overflow:** a result of `ADD`, `SUB`, `MUL`, `NEG` or `DIV` that doesn't fit in a signed 64-bit
  int (`DIV` overflows only for the smallest int divided by `-1`).
- **Division by zero,** in `DIV` and `MOD`.
- **An operand of the wrong kind:** arithmetic, `LT` or `LE` given anything but ints.

A program can't catch these errors: the run ends, and the VM returns the error to whoever started
it.

**Why:** A wrapped-around number is a wrong answer that looks right, so the first arithmetic stops
instead, as Lugha and Rust do. Languages that want wrapping, such as C, Java and Go, get it from
wrapping instructions (`ADDW` and the like) added later beside these, by the same rule as sized
operations: a property of the instruction, not of the value. An operand of the wrong kind is a bug
in the program or the compiler, and saying so plainly is what typed values are for.

**Rules out, for now:** catching errors inside a program. Exceptions are a whole model; if a
language needs them, the question is what smaller primitive lets it build them.

---

### 8. Only `false` and `nil` count as false

**Decision:** Where an instruction needs a yes or no (`JMPF`, `NOT`), `false` and `nil` count as
false, and every other value counts as true, `0` included. `JMPF rA, offset` jumps when `rA` is
false by this rule.

**Why:** It is the smallest rule that serves every kind of language. Static languages only ever test
booleans, so the rule costs them nothing. Dynamic languages that treat `nil` as false (Lua, Ruby)
need nothing extra. A language where `0` is also false (Python, C) adds a comparison before its
test, which is a cost to that language only, and a small one.

**Rules out:** refusing to test anything but a boolean, which would make every dynamic language
convert before each test, and counting `0` as false, which would force the static languages'
compilers to guard against it.

---

### 9. `PRINT` writes to the VM's output

**Decision:** `PRINT rA` adds the text of `rA` as a line to the VM's output: an int in decimal,
`true` or `false`, or `nil`. The VM only collects the lines; the program that started the VM
decides where they go, such as the console or, in a test, a list to compare.

**Why:** Programs need to show something long before calls to built-in functions exist, and one
instruction is the least that does it. Collecting output instead of writing it keeps the VM free of
the console, so tests can read exactly what a program printed.

**Rules out, for now:** any other input or output. Once there are calls, built-in functions for
input and output are designed then, and `PRINT` stays or goes with them.

---

### 10. A program is checked once, when it is loaded

**Decision:** Before anything runs, the VM checks the whole program, and refuses it with an error if
any check fails:

- the entry names a function that exists;
- every register an instruction names is below its function's register count;
- every constant number names a constant that exists;
- every jump lands inside its own function's code.

What can only be known while running (an operand's kind, overflow, division by zero) is checked
when the instruction runs, by decision 7.

**Why:** These checks are about the program's shape, which never changes while it runs, so making
them once is enough. A program that passes can't make the VM read outside a register window or the
code, so the run loop doesn't check again on every step: inside a loop that runs a million times,
the checks run once. A bad program is refused with a clear reason before it does anything, never
halfway through. The JVM's bytecode verifier and WebAssembly's validation work the same way.

**Rules out:** running a program the VM hasn't checked.

---

### 11. Every instruction is one 32-bit word

**Decision:** A function's code is a list of 32-bit words, one per instruction. The lowest 8 bits
hold the opcode, which says which instruction it is; the other 24 bits hold its operands, laid out
in one of four formats:

```
 bits:   31      24 23      16 15       8 7        0
ABC     |    C     |    B     |    A     |  opcode  |
ABx     |         Bx          |    A     |  opcode  |
AsBx    |        sBx          |    A     |  opcode  |
sJ      |              sJ                |  opcode  |
```

- `A`, `B` and `C` are 8-bit unsigned numbers: registers, from 0 to 255.
- `Bx` is a 16-bit unsigned number: a constant's number, from 0 to 65 535.
- `sBx` (16 bits) and `sJ` (24 bits) are signed jump distances in two's complement: from −32 768
  to 32 767, and from −8 388 608 to 8 388 607.

The opcodes, numbered for good:

| Opcode | Instruction | Format | Operands |
| --- | --- | --- | --- |
| 0 | *never valid* | | |
| 1 | `MOVE` | ABC | `A = B`; `C` unused |
| 2 | `LOADK` | ABx | `A = constant Bx` |
| 3 | `LOADNIL` | ABC | `A = nil`; `B`, `C` unused |
| 4 | `LOADBOOL` | ABC | `A = (B == 1)`; `B` is 0 or 1, `C` unused |
| 5 | `ADD` | ABC | `A = B + C` |
| 6 | `SUB` | ABC | `A = B - C` |
| 7 | `MUL` | ABC | `A = B * C` |
| 8 | `DIV` | ABC | `A = B / C` |
| 9 | `MOD` | ABC | `A = B % C` |
| 10 | `NEG` | ABC | `A = -B`; `C` unused |
| 11 | `EQ` | ABC | `A = (B == C)` |
| 12 | `LT` | ABC | `A = (B < C)` |
| 13 | `LE` | ABC | `A = (B <= C)` |
| 14 | `NOT` | ABC | `A = not B`; `C` unused |
| 15 | `JMP` | sJ | `ip += sJ` |
| 16 | `JMPF` | AsBx | `ip += sBx` when `A` is false |
| 17 | `PRINT` | ABC | prints `A`; `B`, `C` unused |

New instructions take the next unused number; a number is never reused or changed. The load-time
check of decision 10 also refuses an unknown opcode, an unused field that isn't zero, and a
`LOADBOOL` whose `B` is neither 0 nor 1.

This sets decision 4's ceiling: a function declares at most 256 registers.

**Why:** Encoding is what makes bytecode bytecode, and fixed-size words are its simplest form:
every instruction is the same size, so `ip` counts instructions, a jump distance counts words, and
any instruction can be found without reading the ones before it. Lua stores its instructions the
same way.

The opcode sits in the lowest bits so decoding starts with one mask, `word & 0xFF`. Opcode 0 is
never valid, so a word left at zero by mistake is refused rather than run. Jumps get the widest
fields their format allows: `JMP` names no register, so its distance takes all 24 bits.

Two's complement is how every CPU stores negative numbers, so decoding a jump means sign-extending
its field, as hardware does.

**Rules out, for now:** variable-length instructions, and a program with more than 65 536
constants or a conditional jump farther than 32 767 instructions; if either is ever needed, a wider
instruction is added then. The byte order of a word written to a file is decided with the file
format.

---

### 12. Calls copy their arguments into a fresh window above the caller's

**Decision:** Each function in the functions section also says how many parameters it takes. Three
instructions call and return:

| Opcode | Instruction | Format | Does |
| --- | --- | --- | --- |
| 18 | `CALL` | ABx | calls function `Bx`; its arguments are the caller's registers from `A` on, and its result lands in `A` |
| 19 | `RET` | ABC | returns the value of `A`; `B`, `C` unused |
| 20 | `RETNIL` | ABC | returns `nil`; `A`, `B`, `C` unused |

`CALL rA, fN`, for a function `N` taking `n` parameters:

1. A new frame is pushed. Its window starts just above the caller's whole window, and every one of
   its registers is `nil`.
2. The caller's registers `A` to `A + n - 1` are copied into the new frame's registers `0` to
   `n - 1`.
3. The frame records the function, where it is in its code, where its window starts, and the
   caller's register `A` waiting for the result.
4. The callee runs from its first instruction.

`RET rA` takes the value of the callee's `rA`, pops the callee's frame and its window, writes the
value into the register the caller is waiting on, and the caller carries on after its `CALL`.
`RETNIL` does the same with `nil`.

**The program ends** when the entry function returns. Its result is what the VM gives back to
whoever ran it. The entry function takes no parameters. There is no halt instruction.

**Running off the end** of a function can't happen: the load-time check of decision 10 also
requires every function's last instruction to be `JMP`, `RET` or `RETNIL`, and checks that each
`CALL` names a function that exists and that its argument registers, `A` to `A + n - 1`, are inside
the caller's window. A function takes at most as many parameters as it has registers.

**Recursion has a limit:** a call that would make more frames than the VM allows stops the program
with a call stack overflow error, as decision 7's errors do. The limit is set by whoever starts
the VM, 10 000 frames unless it says otherwise.

**Why:** Copying the arguments into a window above the caller's means the callee can never touch a
caller's register, whatever the compiler does: the caller's registers are exactly as they were
when the call returns. Copying costs one move per argument, which is little next to the call
itself. Lua avoids the copy by letting the callee's window start on the caller's argument
registers, which saves the moves but asks the compiler to keep everything above them free; that
is a speed-up worth revisiting once there is a compiler to measure.

The result going back into `A` keeps `CALL` to one register operand, so the function's number gets
the 16-bit field and a program can have 65 536 functions. One result is what most languages need;
a language with several results can return them in one value once there are values that hold
several.

Ending the program by returning from the entry function, rather than with a halt instruction, means
a program ends the same way as every function, and its result has somewhere to go.

**Rules out, for now:** several results from one call; calling a function chosen while running;
functions with a variable number of arguments; and tail calls, which reuse the caller's frame.

---

### 13. Assembly text uses names and labels; a names section keeps function names

**Decision:** diesel programs are written as text that the assembler turns into a `Program`, and
the disassembler prints a `Program` back as the same text.

```
; fact(10), printed
.function main 0 1
    LOADK  r0, 10
    CALL   r0, fact
    PRINT  r0
    RETNIL

.function fact 1 3
    LOADK  r1, 1
    LE     r2, r0, r1
    JMPF   r2, recurse
    RET    r1
recurse:
    SUB    r2, r0, r1
    CALL   r2, fact
    MUL    r2, r0, r2
    RET    r2
```

- **Lines:** one instruction, label or directive per line. `;` starts a comment that runs to the
  end of the line; blank lines are ignored. Indentation means nothing.
- **Functions:** `.function NAME PARAMS REGISTERS` starts a function; its instructions follow, up
  to the next `.function`. Functions are numbered in the order written.
- **The entry** is the function named `main`, unless `.entry NAME` names another.
- **Instructions:** the mnemonics of decision 11, in capitals, then operands separated by commas.
  - registers are `r0` to `r255`;
  - `LOADK` takes a value: an integer (`10`, `-3`), `true`, `false` or `nil`. The assembler builds
    the constants section from them, each different value once, in the order first used;
  - `LOADBOOL` takes `true` or `false`;
  - `CALL` takes a function's name, or `fN` for function number `N`;
  - `JMP` and `JMPF` take a label, or a signed distance written with its sign (`+3`, `-5`).
- **Labels:** `NAME:` on a line of its own marks the next instruction. A label belongs to its
  function: two functions may use the same label, one function can't use it twice.
- **Names** are letters, digits and `_`, not starting with a digit. Names shaped like an operand
  (`r1`, `f2`) are not allowed, so an operand never means two things.
- **The names section:** a `Program` gains `names: string[]`, the name of each function by its
  number. It is for people only: `load` and the VM ignore it, and a function without a name (the
  list is shorter, or the name is empty) prints as `fN`.
- **The disassembler** prints the same form: constants as values, calls by name (or `fN`), and a
  label `LN:` before every instruction a jump lands on, `N` being that instruction's position.

**Why:** Writing `k3` or `+4` by hand means keeping a count that changes whenever code is added;
values, names and labels let the assembler keep the counts. Numbers stay allowed where they are
plain (`fN`, `+N`), so any program, including one with a jump the disassembler can't label, can be
written down. A label printed where a jump lands shows where it goes without arithmetic, which is
what decision 5 asked of the disassembler.

Names need somewhere to live once the text is gone, so they get the section decision 3 left room
for. Keeping them out of `load` and the VM means a program without names runs exactly as before.

**Rules out, for now:** `kN` in the text (constants are always written as values), lower-case
mnemonics, macros, and several instructions on one line.

---

### 14. `fN` names function `N` everywhere in assembly text

**Decision:** Wherever assembly text names a function, `fN` means function number `N`:

- `CALL rA, fN` calls it, as decision 13 already says;
- `.function fN PARAMS REGISTERS` starts a function with no name, and is accepted only when `N` is
  the number that function gets, its position among the functions; its entry in the names section
  is empty;
- `.entry fN` makes function `N` the entry.

The disassembler prints a function as `fN` when it has no name the text can use: no name at all,
an empty one, one that isn't a valid name (such as `r1` or `two words`), or one an earlier function
already printed.

This completes decision 13, whose disassembler printed unnamed functions as `fN` while its
assembler refused `fN` as a function's name.

**Why:** A program built without names, as every program in the VM's tests is, must still print as
text that assembles back to the same program. Writing `fN` for "the function numbered `N`" in
every place keeps one meaning for it, and accepting `.function fN` only at position `N` means the
text can never say one number and mean another. The names section of a reassembled program is
then exactly what it was: empty where there was no name.

**Rules out:** inventing names for unnamed functions, which would change the names section on
every round trip and could clash with real names.

### 15. diesel is a VM for durable programs

*Retired by decision 47.*

**Decision:** diesel exists to run durable programs: programs that survive crashes, long waits and
deploys, written mostly by agents. Three rules follow, and every later decision is checked against
them:

- **every rule about effects is enforced by the machine,** not left to documentation: what an
  effect is, what identifies it, what its replies mean, and who may perform it;
- **the journal of effects is the truth;** a saved run is a cache of it, and replaying the journal
  against new code is how a change is checked;
- **the VM is deterministic,** whichever way runs recover.

It stays a learning project first: the work is built as a thin slice that proves these rules end
to end (the VM yields effects, effects are declared, runs are saved, effects are journaled,
journals are replayed, runs are simulated), with everything else studied and recorded, not built.

**Why:** A study of durability, tested against hand-walked crash scenarios, 23 public incidents and
refund agents written by three coding agents, found that the mechanics are well served by today's
engines and well learned by agents. What goes wrong is what effects mean: all three agent-written
programs could refund twice without breaking any documented rule. A VM can enforce those rules for
any bytecode, which a library in a general-purpose language can't, and its determinism makes whole
runs testable by simulation.

**Rules out:** a general-purpose VM competing on speed or ecosystem, and claims of exactly-once
that the other side of an effect can't back.

### 16. The VM computes and yields; a host library does everything else

*Amended by decision 45: inline host functions run within an instruction, and the VM no longer knows what a call does.*

**Decision:** The work is split three ways.

- **The VM** runs instructions deterministically, and holds all of a run's state in one value that
  can be saved, checked and restored. It never touches the outside world: when a program needs an
  effect, the VM stops and hands the request to its caller, and continues when it's given the
  result. A run waiting for anything (a reply, a person, a timer) is a stopped VM.
- **The program format and loader** carry the program's declarations about its effects and check
  them before anything runs, so the rules hold for bytecode from any source.
- **A host library,** also written in Lugha, performs effects and keeps the journal: keys, stored
  requests, replies, retries, time, and later the inbox and leases.

The languages that target diesel and the tools built on it (inspection, migration, reconciliation)
sit outside both.

**Why:** A guarantee that matters must hold at the lowest layer that can enforce it, and the VM
can't trust whatever produced its bytecode. Keeping the outside world out of the VM keeps it
deterministic and testable, extends the rule that the VM core takes no capabilities, and lets the
same run be driven live, from a journal, or by a simulator, by changing only the host.

**Rules out:** I/O instructions in the VM, and the VM calling back into host code while it runs.

### 17. `EFFECT` asks for an effect, and the VM yields until it gets the answer

*Replaced by decision 45.*

**Decision:** A program has an effects section: each effect has a name, required and unique, and a
parameter count; its number is its position. One instruction asks for one:

| Opcode | Instruction | Format | Does |
| --- | --- | --- | --- |
| 21 | `EFFECT` | ABx | asks for effect `Bx`; its arguments are registers `A` onwards, and the answer lands in `A` |

At `EFFECT`, the VM copies the arguments into a request (the effect's number, name and
arguments), remembers which register waits, moves past the instruction and stops. `run` and
`resume` give back either `Done` with what the entry function returned, or `Yield` with the
request. `resume(answer)` puts the answer in the waiting register and runs on. Resuming when
nothing waits, or running while something does, is a fault that leaves the VM as it was.

`load` checks that every effect is named, that no two share a name, that each `EFFECT` names an
effect that exists, and that its arguments stay inside the function's registers.

**Why:** It is decision 16 made concrete. Copying `CALL`'s shape means one way of passing
arguments to learn, and room for 65 536 effects. The name is required, unlike a function's,
because a host can't perform an effect it can't identify, and it travels in the request so a host
needs only the request. Stopping costs nothing because calls keep their frames as data: the VM's
whole state is in the `Vm` value at every instruction, so yielding is returning from the run loop.

**Rules out, for now:** a host saying an effect failed, rather than giving a value; checking the
kind of the answer; and limits on how often a program yields.

### 18. Assembly text declares effects with `.effect` and names them in `EFFECT`

*Replaced by decision 45.*

**Decision:** `.effect NAME PARAMS` declares an effect; effects are numbered in the order their
lines come, from 0. The line may come anywhere in the text, and doesn't end the function being
read. `EFFECT rA, NAME` names the effect it asks for, which may be declared on a later line. An
effect's name follows the same rule as a function's, and effects and functions have separate
names. The disassembler prints every `.effect` line together, after any `.entry` line and before
the first function. There is no `eN` form.

**Why:** It mirrors `.function` and `CALL`, so there is one way to declare and one way to name.
An effect belongs to the program, not to a function, so where its line goes doesn't matter, and
printing them together makes the text read the same way every time. Every effect has a name
(decision 17), so a number form would only be a second way to say the same thing.

**Rules out:** effect names the text can't write; decision 19 makes `load` refuse them.

### 19. Every effect declares its kind, and may declare its identity

*Replaced by decision 45.*

**Decision:** An effect has one of four kinds:

| Kind | Means | What a host may do |
| --- | --- | --- |
| `read` | changes nothing outside | repeat it freely |
| `set` | writes a value | repeat it with its key; a fix repairs it by writing again |
| `change` | changes by an amount, or creates something | repeat it only with its key; only a compensation repairs it |
| `irreversible` | can't be recognised as a repeat | never repeat it |

and an identity: the positions of the arguments whose values make one use of it the same as
another, in order, or none. A `read` has no identity. In text: `.effect NAME PARAMS KIND`, then
optionally `identity` and the positions. The kind is required.

`load` checks that identity positions are arguments the effect takes, each named once, and that an
effect's name follows the same rule as a function's, so every program it accepts prints back as
text. The request a program yields carries the kind and the identity's values.

**Why:** The durability study found the rules agents break are about what an effect is: whether
it can be repeated, what counts as the same effect, how a mistake is repaired. Declaring them is
the first step to enforcing them, and making them required means a program can't stay silent.
`set` and `change` are split because the split decides how a bug is repaired. Identity as argument
positions is the smallest form that says "one refund per order", with no expressions in a
declaration. The request carries both so a host can key and journal an effect from the request
alone.

**Rules out, for now:** enforcing anything while running, which is the journal's job; identities
made from anything but whole arguments; and the other declarations the study lists (undo, what to
do in doubt, reply mapping, freshness, authority, key lifetime), each added when something uses it.

### 20. A saved run names its program by fingerprint, and is checked when restored

**Decision:** `snapshot.save` writes a run that hasn't started or is waiting for an effect as
bytes, little-endian: the magic `DSLR`, a format version (1), the program's fingerprint, the
state, the frame limit, the frames, the registers (each value tagged) and the printed lines. The
waiting register and effect aren't stored: they follow from the `EFFECT` before the top frame's
`ip`. A finished run, one that returned or stopped at a fault, can't be saved, and running or
resuming one is the fault `Finished`.

A program's fingerprint is the SHA-256 of its constants, functions, effects and entry, in a fixed
order; function names aren't in it. `load` computes it.

`snapshot.restore(program, bytes)` accepts only a state the VM could have reached with that
program: the right magic, version and fingerprint; known tags; UTF-8 lines; nothing missing or
left over; frames that start at the entry and stack window on window; every frame but the top
paused just after a `CALL` of the frame above it, whose result register that `CALL` names; a run
not yet started at its first instruction with every register `nil`; a waiting run just after an
`EFFECT`.

**Why:** Yielding made a waiting run a value; saving it makes waiting cost a file, not a process.
A fingerprint instead of a copy of the program keeps saved runs small and pins each run to the
exact code it started with, which is what replay will check new code against. A saved run is
input from outside, like a program, so it gets a load check of its own (decision 10's rule):
every index the run loop uses then comes from fields that were checked. Storing nothing that can
be derived means a saved run can't disagree with itself.

**Rules out, for now:** migrating a run to another program, encryption and signatures (tampering
is detected later by the journal's hash chain), and saving a run in any other state.

### 21. A journal records each effect before and after it is performed

*Replaced by decision 45.*

**Decision:** A host keeps a journal per run: one entry per effect the run asks, in order, its
position the run's count of effects before it (`Request.seq`, which saved runs keep). An entry
holds the effect, its kind, its arguments, its key and whether it is answered. The key is made
once, when the entry is recorded: from the effect and its identity's values (`refund/8812`) when
it has an identity, and from the run's name and the entry's position (`refund-8812#0`) otherwise.

`begin(request)` decides:
- a request past the end of the journal is a `Gap`: the journal is lost or old;
- a request at a recorded place must be the effect and arguments recorded there, or it has
  `Diverged`; answered, it is `Answered` from the journal; not answered, it is sent again with the
  recorded key and arguments, unless it is `irreversible`, which is `InDoubt`;
- a new request whose identity an earlier answered entry has is `Answered` with that entry's
  value, recorded, and never sent; any other new request is recorded and sent.

`finish(seq, answer)` records the answer. A journal saves as bytes in the style of saved runs.

**Why:** It is what the hand-walked crash scenarios required: what was sent is a fact, recorded
before sending and never recomputed, and the kind decides what may be sent again. The run counts
its effects because only it can tell a new effect from the same one asked again after a restore.
Identity keys leave out the run so "one refund per order" holds when a second run asks for the
same refund. A host that saves the run when it yields and the journal around each send is at most
one entry apart from its saved run, and a test crashes such a host at every point to check it.

**Rules out, for now:** retry limits, key lifetimes and mapping replies to done, not done or
unknown; a doubt policy declared per effect; and checking requests against new code (replay).

### 22. A host keeps the journal first, and an answer names the effect it answers

*Replaced by decision 45.*

**Decision:** A host records each effect in the run's journal before it shows or performs it, and
saves the journal before the run, so the journal is never behind the run. Answering a saved run:
1. while the journal holds the answer to the effect the run waits on, the run resumes with it;
2. the effect then waiting must be the one the answer names by its place (`seq`), or the answer is
   refused: `AlreadyAnswered` when that effect has its answer, `NotWaiting` otherwise;
3. the answer is recorded, and the run resumes with it.

The journal adds a rule to decision 21's: a new effect is refused as `Unanswered` while an earlier
one has no answer, since a run only gets past an effect by being given its answer.

**Why:** Without a named effect, a repeated answer meant for one effect silently answers the next
one. Naming it turns a repeat into a refusal and makes the person, or later a service, say which
request they answer. Writing the journal first means a crash between the two writes leaves the
run behind its journal, which step 1 repairs, and never ahead of it, which nothing could. The new
rule caught a journal from another run paired with a run file, which the earlier rules accepted.

**Rules out, for now:** locks between two hosts answering at once, atomic file writes, and the
journal naming the program or run it belongs to.

### 23. A run moves to changed code by replaying its journal

*Amended by decision 45: the call log takes the journal's place; replay answers every call from it.*

**Decision:** `replay.replay(program, journal)` runs the program from its start and, at each
effect it asks, compares it with the journal's entry at that place. The same effect with the same
arguments, answered, resumes with the recorded answer; the same, unanswered, or a new effect past
the journal's end, stops there: the run has moved, and the VM is the new program's run at the same
point. Anything else diverges, and the divergence names the place, what was recorded and what the
program asked, or the fault it stopped at.

A host restoring a saved run against a program whose fingerprint differs replays the journal
instead of refusing: a run that fits moves and is answered as usual; one that diverges is refused
and stays on its old program. A host can check whether a run fits a program without answering it.

**Why:** It is the split the durability study arrived at: snapshots for crashes, replay for change.
The journal is the truth, so replay needs nothing but the new program and the journal; the old
saved run is a cache of the old program. Because the VM is deterministic and every outside answer
comes from the journal, replaying a run's own program reproduces it exactly, and replaying a
changed one recomputes the run's state with the new code, so a fitting run needs no hand-written
state migration. A run that diverges has done, or was about to do, something the new code
wouldn't: that is exactly the run a person must look at.

**Rules out, for now:** declarations that a known difference in history is harmless, position
maps, state migration by hand, and compensation for what a diverged run already did.

### 24. A deterministic simulator checks runs under failure, by seed

*Retired by decision 47.*

**Decision:** `simulate.run(text, seed, config)` runs a program with a simulated host, following
decisions 21–22, and a simulated world: one service per effect, which for `read`, `set` and
`change` effects ignores a key it has seen, and for `irreversible` ones does it again, counting
what it really did. Faults are drawn from `random.seeded(seed)` at each step of each effect, with
chances the config sets and a cap per run: a crash at any of the host's five points, a lost
reply, a torn run file, a lost run file. After a crash the host starts again from what it saved,
replaying the journal when the run file is missing or refused. An effect left in doubt is resolved
by the world, which plays the person who would check. The run is then judged against the same
program run with no faults: it must end the same way and act on the same keys, never twice for a
`set`, `change` or `irreversible` effect.

Replaying a journal whose every effect is answered may run the program to its end:
`Replayed.Ended(vm, value)` says so, and a host finishes the run instead of refusing it.

**Why:** It is the deterministic simulation testing the durability study pointed to: the VM is
deterministic, the world is a value and every fault comes from the seed, so a seed is a complete,
rerunnable description of one history of failure. Judging against a fault-free run needs no
knowledge of what a program means. On its first run it found a real gap, the replay that finished
a run without saying how, which no hand-written scenario had covered.

**Rules out, for now:** deploys, concurrent hosts and timing inside a simulation.

### 25. Strings are values, compared by bytes and limited to 1 MiB

**Decision:** A register may hold a string: UTF-8 text of at most 1 MiB, written in constants and
in assembly text as `"…"` with the escapes `\"`, `\\`, `\n` and `\t`. Its kind is `string`; it
prints as its text; it is true, like every value but `false` and `nil`. This adds the strings that
decision 1 left for later.

| Opcode | Instruction | Format | Does |
| --- | --- | --- | --- |
| 22 | `CONCAT` | ABC | `rA = rB` joined with `rC`, both strings |
| 23 | `LEN` | ABC | `rA` = the number of characters (Unicode scalar values) in the string `rB` |
| 24 | `STR` | ABC | `rA` = the text of any value `rB`, as `PRINT` writes it |

`LT` and `LE` order two ints, or two strings byte by byte; any other pair is `WrongKinds`. `EQ`
compares any values, as before. Arithmetic stays ints only, and nothing converts a value to text
but `STR`. A string over 1 MiB made by `CONCAT` or `STR` is the fault `TooLong`; a constant over
it is refused by `load`, and a saved run holding one by `restore`.

A string is tagged 4 wherever values are saved, so saved runs become format 3 and journals
format 2.

**Why:** Programs must say what they did and send text to the world. Each rule is the same on
every machine: byte order, which for UTF-8 is also code point order; characters counted as scalar
values; and a fixed size limit, so a loop that grows a string stops at the same instruction
everywhere instead of when one machine's memory runs out. Three instructions are the fewest that
build and send a message; `ADD` stays numeric so one instruction never means two things.

**Rules out, for now:** indexing, slicing, searching and changing case; parsing numbers from text;
Unicode escapes in literals.

### 26. A reply is done, not done or unknown, and unknown never reaches the program

*Replaced by decision 45.*

**Decision:** A host records what the world replied to an effect: `Done(value)`, `NotDone(reason)`
or `Unknown`. The journal records the first two as final and says what to do:
- done: resume with the value;
- not done: resume with a refusal, `Value.Refused(reason)`, a new kind of value that prints as
  `refused: {reason}`, is true like every value but `false` and `nil`, and is tested by
  `REFUSED rA, rB` (opcode 25);
- unknown: nothing is recorded. A `read`, `set` or `change` effect is sent again with its recorded
  key and arguments. An `irreversible` effect follows its doubt policy, declared after its kind:
  `doubt ask`, the default, leaves it in doubt for a person; `doubt skip` records it refused with
  the reason `in doubt`. The same policy applies to an irreversible effect found pending after a
  crash. A doubt policy on any other kind is refused by `load`.

An identity whose earlier use was refused isn't answered from it: the new use is sent, under the
key with an attempt number (`refund/8812~1`). Refusals are value tag 5; saved runs become format
4 and journals format 3; the doubt policy is in the fingerprint.

**Why:** Two of three agent-written programs read a replayed error as "no money moved", and real
incidents show the same shape. Keeping unknown out of the program means the decision whether to
retry is made from the effect's kind by the machine, never guessed by a program. A refusal as a
value lets a program tell it from every real answer without a second result register, and using it
as a number already faults. A refused attempt happened nowhere, so trying again is allowed, but the
other side remembers the refusal under its key, so the new attempt needs a key of its own. The
simulator, given unknown replies, catches a journal that takes them as not done.

**Rules out, for now:** mapping raw service replies to the three (an adapter's job), retry limits
and key lifetimes (they need a clock), and compensation as a doubt policy.

### 27. The host's clock is recorded in the journal; waits time out and keys expire

*Replaced by decision 45.*

**Decision:** The host passes its time, in whole seconds since 1970 (UTC), to every journal call
that records something, and each entry keeps when it was first sent. Nothing in the VM reads a
clock; a program that needs the time asks for it as a `read` effect.

Two declarations follow the kind:
- `timeout N UNIT` on a `read` effect: past `sent_at + timeout`, the wait is recorded refused,
  `timed out`, and the run resumes with that refusal; an answer recorded after the deadline is
  taken the same way. `host.tick` expires a passed deadline. On any other kind it is refused.
- `keys N UNIT` on a `set` or `change` effect: a retry, after an unknown reply or a crash, later
  than `sent_at + keys` isn't sent; the effect is in doubt. On any other kind it is refused.

`UNIT` is `seconds`, `minutes`, `hours` or `days`. Both are in the fingerprint and the journal
(format 4).

**Why:** Agents wait days, so time is part of every durable run. One clock, the host's, recorded
in the journal, means every recovery sees the same times and the journal alone decides whether an
answer beat its deadline. A timeout belongs only on a wait for the world, a read: a write that
"times out" may have happened, which is an unknown reply. Past a key's lifetime the other side
treats it as new, so a resend could do the effect twice: the first thought experiment's double
refund after a two-day outage, which the simulator now reproduces against a journal that ignores
lifetimes, and doesn't against this one.

**Rules out, for now:** freshness of the facts a decision rests on, timers a program sets itself,
clock skew between hosts, calendars and time zones.

### 28. Every value carries the set of effects it depends on, through branches until they meet

*Retired by decision 47.*

**Decision:** The VM keeps a label beside every register: the set of effects, by their place in
the run (`Request.seq`), whose answers its value depends on. An answer is labelled with its own
effect; every other instruction that writes a register gives it the union of the labels of the
registers it read; constants and fresh registers have none.

A `JMPF` on a labelled value adds that label to the frame's branch label until the two paths meet
again, at the branch's immediate post-dominator, which `load` computes for every `JMPF`. Every
register written under a branch label, and every answer, is joined with it. A branch meeting where
the innermost open one does joins it instead of stacking. A callee starts under its caller's
branch label; its return value carries the callee's.

A request's `depends` is the union of its arguments' labels and the branch label: what the effect
rests on. Labels and open branches are saved with runs (format 5) and checked on restore; replay
reproduces them exactly. Nothing is refused because of a label yet: freshness and untrusted text
come next.

**Why:** Chosen over declaring each effect's dependencies, so a dependency can't be forgotten, and
because the same labels serve untrusted text. Branches must count, since the inputs that matter,
like a manager's decision, often decide whether an effect runs rather than being its arguments;
ending a branch's influence where its paths meet keeps one early decision from tainting the rest
of the run. Labels are effect numbers, not times, so the VM still has no clock; the journal knows
when each was answered.

**Known limit (closed by decision 36):** a register written only on a branch that didn't run kept
its old label, though its value still depended on the branch's condition.

**Rules out, for now:** any policy on labels, and labels with times or names in them.

### 29. An effect declares how old the facts it rests on may be; the journal checks when it decides

*Retired by decision 47.*

**Decision:** An effect may declare `fresh NAME N UNIT`, once per named effect, and `fresh N
UNIT`, once, for anything else. When the journal records a new effect, it takes the effects its
request depends on (decision 28), and for each named effect the newest answer among them; if
that answer is older at the host's time than the limit for its name, or the catch-all, the new
effect is recorded refused with the reason `stale: NAME was observed AGE ago` and the run resumes
with that refusal. Nothing is sent. Entries record when they were answered.

A retry of an effect already recorded is never checked: after a crash or an unknown reply it may
already have happened, and refusing it could abandon it. So an effect decided on fresh facts can
still go out later, after a crash before it was sent: freshness is judged when the decision is
made, the intent recorded.

**Why:** During recovery a program is rightly handed its own past, so only the journal, which
knows when each answer was recorded and what time it is, can tell that Monday's facts are being
used on Thursday. Provenance supplies what an effect rests on, so a dependency through a branch
is checked without being named in the program's arguments. Only the newest answer of each effect
counts: a program that looked again, in a loop that stays inside the branch of the first look,
must be able to succeed. The simulator, given outages, found that judging staleness at the moment
of sending rather than of deciding contradicts the never-abandon rule, which is why the rule is
stated at decision time.

**Rules out, for now:** re-observing automatically, and freshness for effects that declare none.

### 30. Untrusted text taints what rests on it, and a trusted effect may not rest on it

*Retired by decision 47.*

**Decision:** An effect may declare `untrusted` (its answers are text from outside), `vouches`
(its answers are its own, whatever it was given) and `trusted` (it may not rest on untrusted
text); `untrusted` with `vouches` is refused by `load`. The journal records for each entry
whether its answer is tainted: it is when its effect is `untrusted`, or when its effect doesn't
vouch and an effect its request depends on (decision 28) is tainted; the entry keeps the name of
the untrusted effect it came from. A new `trusted` effect resting on a tainted entry is recorded
refused, `untrusted: it rests on ORIGIN[, through NAME]`, and nothing is sent. Freshness is
checked first; retries aren't checked. Journals become format 6.

**Why:** Agents read text that can carry instructions, and durability makes that worse: the text
is saved and acted on days later. The working defences track where values came from at run time;
here provenance says what an effect rests on, and the journal carries the taint from one effect
to the next, so a model that summarises an email can't launder it: its answer rests on the email.
`vouches` is the deliberate, visible way out for a person who read the text and takes
responsibility. A branch on untrusted text taints what it decides, which is strict: a program that
branches on whether a tainted attempt was refused can't then act on the other path, so such
programs keep their review before the decision.

**Rules out, for now:** levels or kinds of trust, and policies per argument. (Taint through
branches that didn't run came with decision 36.)

### 31. Runs live in a store behind an interface, held by leases, every write fenced

*Retired by decision 47.*

**Decision:** A `Store` offers two operations: `get(key)`, a record with its version, and
`put_if(key, bytes, expected)`, which writes only when the version is still `expected` (0 for
none) and returns the new one. Everything that keeps runs uses only these, so a database that
offers compare-and-set can stand behind it with no other change. `MemoryStore` implements it; the
example host's folder store does too, its compare-and-set made atomic across processes by a lock
folder that `make_dir` creates only if it doesn't exist.

A run is one record: its lease (holder, token, until), its saved run and its journal. A host takes
the lease for a command, when it is free, has ended, or is its own, a new holder getting a token
one above the last; it writes the record by compare-and-set on the version it read, and releases
the lease. A host whose lease was taken over finds the record changed, and its write is refused
(`Fenced`). Before sending an effect, a host confirms its lease with a fenced write of the record
unchanged (`touch`); if refused, it sends nothing. A run waiting days holds no lease.

**Why:** The user's condition was that a real store later must not mean changing this code; two
operations are the least any database has. One record per run means one compare-and-set orders
every writer and no stale writer can leave half its work. Tokens that only grow are Kleppmann's
fencing; confirming just before a send narrows a host's window to the moment between that and the
send. The rest belongs to the other side: a remote service that doesn't check tokens may receive
an effect from a host that has just lost its lease. Keys make that harmless for keyed effects; for
irreversible ones it is the exposure P9 records.

**Rules out, for now:** renewing a lease within a command, a real database, races in the
simulator, and clearing a lock folder left by a host that died while writing.

### 32. A run that diverges is repaired by setting aside its reads from the divergence on

*Retired by decision 47.*

**Decision:** When a run's past no longer fits a fixed program, `repair.plan` finds where they
first disagree. If every entry from there on is a read, answered or not, the plan is to set them
aside: they move from the journal's entries to its history, with the reason and the time, and the
run is rebuilt by replaying what is left against the fixed program, which takes over from the
divergence. If any entry from there on is of another kind, answered or not, the plan names it as
needing a compensation, and nothing is repaired. A preview changes nothing; applying it, under the
run's lease, is the approval, and nothing applies it automatically. One divergence at a time: the
repaired run is checked again.

A key is never used again for a different effect: a new effect at a place, or with an identity,
that a set-aside entry used gets the next attempt number (`r#1~1`), as a refused use does.

**Why:** A read changed nothing, and the fixed code reads again what it needs, so setting it aside
loses nothing. A set looks as safe, since writing the right value replaces the wrong one, but only
if the fixed code writes it again, which nothing guarantees before it runs; a change or an
irreversible effect did something only a compensation can answer. A pending effect of those kinds
may have happened, so it counts as done. Entries after the divergence go too, because they were
decided on the old code's path. The history is kept because a run's journal must still say
everything it asked, for audit and so keys stay unique.

**Rules out, for now:** compensations (the next step), repairing several divergences at once,
automatic repairs, and declaring what old runs lacked instead of setting entries aside.

### 33. What a diverging run did is compensated first, by an effect the fixed program declares

*Retired by decision 47.*

**Decision:** A `set`, `change` or `irreversible` effect may declare `compensate NAME`: another
effect that changes something, given the effect's arguments and then its answer. When a repair
finds, from the divergence on, an entry that was done, the fixed program's compensation for it is
sent before the run goes on, last done first, and the entry is then set aside like a read. An
entry that was refused changed nothing and is set aside without one. A done entry without a
declared compensation still stops the repair (`NeedsCompensation`), and one that may or may not
have happened stops it until it is answered (`NeedsAnswer`).

Compensations are recorded in the journal before they are sent, keyed `undo:` and the key of what
they answer. Their replies follow the rules for any effect: unknown sends again with the key, in
doubt past its lifetime or for an irreversible one; a refused compensation is in doubt, for a
person. They carry no freshness or trust checks. While one waits, the run is kept by its journal
alone and its own effects can't be answered (`Undoing`); after the last, the repaired run, rebuilt
by replay, goes on.

**Why:** The fixed program declares them because whoever fixes the bug knows what the old code did
wrong, and the old program may be gone. The answer is an argument because undoing usually needs
it (a refund's id). Compensating something that may not have happened could do harm, such as
charging a customer, so its answer comes first. Everything waits for the compensations because
the fixed code may redo what is being undone. A refused compensation leaves the wrong effect done,
which only a person can make right. The run is kept by its journal, not a saved run, so a fixed
program that ends right after the divergence still gets its compensations sent.

**Rules out, for now:** compensating a compensation, compensations in the simulator, answering a
doubtful entry automatically, and partial repairs.

### 34. A repaired run is judged by what the world holds, against the fixed program run from the start

*Retired by decision 47.*

**Decision:** The simulator repairs a run at an effect the caller names: the old program runs under
faults until it asks that effect, the host restarts from its disk and repairs the run to the fixed
program (crashing, maybe, before or after applying it), sends the compensations under the same
faults as any effect, and runs the repaired run on. Besides the rules every run keeps, every
compensation must be done exactly once, and the world's net calls (each call done, reads left
out, less each compensated call and its compensation) must equal those of the fixed program run
from the start with no faults, ending the same way. A plan that refuses ends the run `Stuck`,
breaking no rule. The world remembers each key's call to compare them.

**Why:** A repaired run redoes effects under new keys, so comparing keys would flag the fix itself;
what must hold is what the world ends up with. The fixed program run cleanly from the start is
what the repair claims to reach. A given point makes a failing seed one history, and a restart
before planning means a journal that wasn't saved can't hide.

**Rules out, for now:** repairs at random points, races between hosts, and repairs of runs with
an effect pending.

### 35. A saved run that can't be read is rebuilt from its journal, and the host says so

*Amended by decision 45: the run is rebuilt from its call log.*

**Decision:** When a host can't restore a saved run for any reason (torn, damaged, empty, or in a
format this VM doesn't read), it replays the run's journal against the program, as it does when
the program has changed. A run that waits after a rebuild carries why its file couldn't be read
(`Waiting.rebuilt`), and the example host prints it; a run moved to a changed program isn't
reported. A journal that can't be read is still refused. `Refusal.Restoring` is gone.

**Why:** A saved run is a cache of its journal (decision 23), and replay is as safe here as for a
changed program. Refusing stranded runs whose truth was intact, including every run saved in a
format the VM has since moved past. Saying so lets a person notice a disk that damages files.

**Rules out, for now:** repairing the file in place (the next save writes a good one), and noting
a rebuild on a run that ends at once (it is over, and its output says what it did).

### 36. A branch's label reaches every register it could have written, where its paths meet

*Retired by decision 47.*

**Decision:** When a program loads, each function gets, for every point where branches' paths meet
again, the registers any branch meeting there could write before it: instructions' destinations,
and the result registers of `EFFECT` and `CALL`. When the run reaches that point and the branch's
scope closes, each of those registers has the branch's label joined into it, whether the path that
ran wrote it or not. Nothing saved changes: the sets come from the code.

**Why:** A branch decides by not running too. Untrusted text could steer a trusted effect by not
triggering a check (`safe = true; if email says STOP { safe = false }`), and a stale fraud check
that didn't lower a limit left the limit resting on nothing. The meeting point is where the scope
already closes and where the two paths are the same again, so marking there costs a join per
register and keeps programs running, unlike refusing writes inside such branches. One set per
meeting point, since scopes meeting at one point are joined, is never less than needed.

**The cost:** registers written in a branch and read after it, unwritten, depend on the branch,
which is right; temporaries written again lose the mark. Labels grow somewhat, so freshness and
taint checks are sometimes stricter than they need be, never looser.

**Rules out, for now:** narrower sets from finer analysis, and fields of records, which will need
the same rule.

### 37. Records and arrays are values, immutable, records found by name

**Decision:** Two new kinds of value: arrays, found by position, and records, found by name, their
fields kept sorted by name with each name once. Both are immutable: `APPEND`, `SETI` and `SETF`
give a new value, so nothing recorded in the journal changes after. Eight instructions build, read
and change them (`NEWARR`, `APPEND`, `GETI`, `SETI`, `NEWREC`, `SETF`, `GETF`, `HASF`), field
names coming from string registers; `LEN`, `EQ`, `STR` and `PRINT` take them too. Limits: 65 536
elements, 1 024 fields, 32 deep, checked when running and when restoring. One provenance label
covers a whole value. JSON is the boundary format: objects become records, arrays arrays, a
fraction is refused.

**Why records, not only arrays:** values cross versions in diesel. The journal keeps answers and
arguments as recorded and replay gives them to code fixed later. By position, a field added in a
new version shifts an old answer's elements and the new code reads the wrong one silently; by name
it finds the field or faults, and `HASF` lets it handle an answer that predates the field. Arrays
are for lists. Immutability keeps the journal's values fixed; sorted fields make equal records
equal and save to the same bytes. Names come from registers because an instruction has no room to
name a constant.

**Rules out, for now:** labels per field or element (safe but coarse), maps, sum types (a record
with a `tag` field serves), field paths in `identity`, record and array constants, and shapes
declared on effects.

### 38. Whether an answer was refused counts for freshness, never for taint

*Retired by decision 47.*

**Decision:** A label holds, besides effect numbers ("rests on what effect `s` said"), refusal
marks: `-(s + 1)` for "rests only on whether effect `s` was refused". `REFUSED` turns its
operand's effect numbers into marks. Marks move through writes, branches, calls and meeting points
like numbers. Freshness counts a mark as its effect; taint ignores marks. No saved format changes:
marks are integers in labels already saved.

**Why:** Found by agents (round 2 of the experiments): all three checked whether reading an
untrusted inbox was refused, as the guide teaches for every answer, and that check made the rest
of the program rest on the email, so a trusted refund decided by a person's review was refused.
Whether an answer was refused is decided by the host (a timeout, a stale fact, the VM's own
refusal) or by the service failing, not by the text it would have held. Acting on it is still
acting on the fact as of when it was asked, so freshness keeps counting it. Marks in the same
label, rather than a second label, leave every rule that moves labels unchanged.

**The exposure left:** a party that can make an untrusted service refuse, say by making a fetch
fail, can choose which way a refusal check goes, though not what any value says.

### 39. The simulator's world can answer on a timeline

*Retired by decision 47.*

**Decision:** A simulation's config may script an effect, by name: a list of answers, each after a
delay counted from the ask's first send, or no answer at all. The nth distinct ask of the effect
in a run gets the nth entry, the last repeating; retries of one ask get the same entry. An answer
later than a wait's deadline, or none, moves the clock past the deadline, and the journal times
the wait out as for any late answer; a wait with no deadline and no answer ends the run `Stuck`.
Unscripted effects behave as before.

**Why:** Programs whose behaviour depends on time (several answers arriving at different times,
a fact that changes, someone who never answers) couldn't be simulated; every service answered the
same at once. Keying by the distinct ask keeps faults from changing what the world did; going
through the journal keeps one rule for which came first, an answer or a deadline (decision 27).

**Rules out, for now:** scripts keyed by an effect's arguments, and any concurrency in the VM.

### 40. Several asks of one read go out at once, as a group under one deadline

*Replaced by decision 45.*

**Decision:** `GATHER rA, effect` asks a `read` once per argument list in the array `rA`. The VM
stops once with all the requests, at consecutive places, and resumes once with every answer as an
array in `rA`, in the order asked. The host records the group's asks together, so they share a send
time and so the effect's deadline; answers are recorded as they come, in any order, and an ask still
waiting at the deadline is timed out. Each ask is an ordinary journal entry, marked with its group,
and a group's asks may be pending together. Only reads gather, one effect per group, at most 64
asks; an empty array gives an empty array without stopping. A saved run waiting at a `GATHER`
rebuilds its group from the register, which holds the asks until they are answered.

**Why:** Round 4 of the experiments found the one task diesel couldn't express: asking several
suppliers and taking the best within an hour. One stop with several requests keeps the VM running
one thing at a time: no code runs while asks are pending, so the order answers arrive in can't
change what the program does, and replay stays deterministic. The journal already tracked each
effect on its own, so keys, freshness and taint needed no change. One effect per group lets the
shared deadline come from the effect's own timeout. Only reads, because what needs to run side by
side is waiting; sends and changes are quick and stay one at a time, so doubt about a send is
never spread across a group.

**Rules out, for now:** threads of control in a run, waiting for the first of several, and mixing
effects or giving absolute deadlines in one group (all deferred or left to later tasks).

**In the simulator:** a group is recorded as the real host records it, and every ask still waiting
is sent at one moment. Each reply is worked out from that moment, scripted answers after their own
delay, then delivered in the order they arrive, a fault possible before each is recorded, so the
asks overlap in time as they would in the world. No fault falls in the middle of the send. The
simulator's rules are unchanged: a group's asks are effects like any other.

### 41. The simulator's world forgets keys when the scenario says, not when the program says

*Retired by decision 47.*

**Decision:** A simulation's config may say, by effect name, how long the other side really
remembers a key (`Config.remembers`, in seconds). The simulated world then treats a key past that
as new, and does the effect again, whatever the effect declares in `keys N UNIT`, or if it declares
nothing. An effect the config doesn't name is remembered as before: for its declared lifetime, or
for ever. The host and the journal are unchanged: the program's `keys` still decides what the host
retries.

**Why:** The world remembered keys for as long as the program declared, so the simulator judged a
program against its own claim, and a wrong claim could never fail. The experiments found it: agents
declared 7 and 30 days for a payment provider that remembers keys for one, and passed. How long a
provider keeps a key is a fact about the provider; the program's declaration is its belief, and the
simulator exists to catch a wrong belief. No default lifetime for unnamed effects, so every
existing scenario keeps its meaning; no new rule, since an effect done twice already breaks one.

### 42. A key whose lifetime isn't stated is never trusted for a resend

*Retired by decision 47.*

**Decision:** A `set` or `change` without a `keys` clause has an unknown key lifetime: after a
crash or an unknown reply it is in doubt, not sent again, and a person checks it by its key. `keys
forever` says the other side keeps keys for good, and such an effect is sent again at any time.
`keys N UNIT` is unchanged. Compensations follow the same rule. Reads are asked again and
irreversible effects never sent twice, as before. The lifetime stays an `i64`: 0 is unknown, -1 for
ever, anything else positive; load refuses any other value. This amends decision 27, where no
clause meant for ever.

**Why:** Silence about a key's lifetime was read as "kept for ever", the one reading under which a
resend can do an effect twice. The experiments found it: programs that gave no lifetime refunded
twice when an outage outlived the provider's day, on every platform tried. Read as unknown, the
worst a silent program can do is put a retry in doubt. The same lesson as the durable-platform
rounds: the question that decides whether a retry is safe shouldn't have a dangerous default.
`keys forever` exists because some services do keep keys for good, and a program that knows it
gets its resends back. 0 for unknown means journals and fingerprints keep their formats, and old
journals are read the cautious way.

**Rules out:** catching a lifetime stated wrongly (that is the simulator's job, decision 41), and
a separate `keys unknown` keyword.

### 43. The simulator stops a run that asks too many effects

*Retired by decision 47.*

**Decision:** A simulation's config sets the most effects a run may ask, counted by place
(`max_effects`, 500 by default). A run that reaches it ends `Stuck("asked N effects without
ending")`, nothing more is sent, and it breaks a rule, even when the same program without faults
never ends either. Repairs go through the same loop and get the same rule. Real hosts have no such
limit.

**Why:** A program that kept asking, such as one retrying an effect refused as stale, hung the
simulator, and with it every grader. A place is the one count crashes and replays can't change, so
the limit falls at the same ask in every history and a seed still describes one history. A runaway
breaks a rule on its own, since comparing it with a runaway without faults would find them agree.
500 is well above what the tasks so far ask (under 150) and, as the simulator stands, a runaway
seed takes about ten seconds; its cost grows much faster than a run's length, which is to be fixed
separately.

**Rules out, for now:** a limit on instructions between stops (an open question), and any limit
in a real host.

### 44. diesel is a tool for agents: its rules go where agents work, and diesel is where they are tried

*Retired by decision 47.*

**Decision:** diesel's goal is a tool that helps agents write correct durable programs, not a VM
built to learn from. Its rules, stated in `RULES.md`, are delivered first as a library over a
durable-execution platform agents already use: Temporal's Python SDK. diesel itself stays as the
laboratory: a rule is tried in diesel and its simulator first, kept only with an experiment behind
it, and then carried to the library. A language of diesel's own is built only if an experiment
shows agents need something a library can't give.

**Why:**
- **The rules are what helped, and they were portable.** In twelve rounds, the help came from
  declared effect kinds, identity keys, an unknown key lifetime as the safe default, and
  freshness. A library on a durable platform carried each one nearly as well.
- **Real Temporal was close.** On the same tasks it scored 9 of 15, with the remaining failures
  judgement calls the rules remove.
- **The VM-only feature hasn't helped yet.** Tracking what an effect rests on has helped no agent.
  Repair and state as a value are untested.
- **Agents already know Python and Temporal, and that knowledge showed.** A new language starts
  them from nothing.

**Rules out, for now:** a front end for diesel, and more VM features, except where they serve an
experiment.

### 45. Host functions are bound by the host: inline or yielding

**Decision:** A program declares the host functions it calls, `.host NAME N`, and calls one with
`CALLH rA, h`, the arguments in `rA` onwards and the answer landing in `rA`. The host binds every
declared function when it makes the VM: to a closure the VM runs within the instruction
(`Inline`), or to a stop that hands the call to the host until it resumes the VM (`Yield`). A
declared function left unbound, or a binding naming none, is refused before the program runs. A
failure is answered as an error value, `Value.Err`, which counts as false and is found with
`ISERR`. Every call, inline or not, goes in the call log with its answer, and replay answers every
call from the log, calling no closure. It replaces decisions 17, 18, 19, 21, 22, 26, 27 and 40, and
amends 16 and 35: the VM no longer knows what a call does to the world.

**Why:**
- **Calling the host is what every embedded language needs,** and whether an answer is ready at
  once is something only the host knows. The script calls both kinds the same way, so a host can
  change one into the other without touching the program.
- **Refusing a mismatch at bind time** finds a host's typo before the script reaches the call.
- **Logging inline answers** keeps replay and hot reload exact whatever the host's functions do,
  since none is called twice for a call the log holds.
- **An error that counts as false** gives errors as values without exceptions in the VM, and
  removes the trap where a refusal counted as true.

**Rules out, for now:** effect kinds, keys, doubt and retries in the VM or the log; time in the
VM; calls from the host into the script; more than one call waiting at once.

### 46. Deadlines are the host's: set by binding, recorded in the call log

**Decision:** A host gives a yielding function a deadline, as it binds it: a fixed number of
seconds, or the seconds in one of the call's arguments (for `sleep`), and the answer the call gets
when its time is up. The call log records when the waiting call started waiting, in the host's
seconds since 1970; `host.tick` answers a call past its deadline, and an answer given at or after
it is recorded as the timer's answer instead. A deadline already passed when the call starts
waiting is answered at once. Deadlines that name an undeclared function, a function bound inline,
or an argument it doesn't take are refused before anything runs. The VM has no clock, and the
program text says nothing about time.

**Why:** Whether a call should give up, and what giving up means, is the host's call, as every
other answer is. The script sees a timeout as an error value like any failure. One clock, the
host's, recorded in the log, means every recovery sees the same deadline, and the log alone
decides whether an answer beat it.

**Rules out, for now:** deadlines in the program text or fingerprint, timers for inline calls,
times for answered calls, calendars, time zones and clock skew.

### 47. diesel is a Lua for Lugha

**Decision:** diesel is a small embeddable scripting VM for Lugha programs, as Lua is for C ones: a
register VM a Lugha host runs scripts on, with host functions bound inline or yielding, runs that
save and restore as values, a call log that rebuilds a run and moves it to changed code, and
deadlines kept by the host. It replaces decisions 15 and 44. The durability policies built on top
of effects (effect kinds, keys and doubt, provenance, freshness and taint, leases, repair and
compensations, the simulator, groups, and the rules library for Temporal) are retired, with the
decisions that made them: 24, 28 to 34, 36, 38, 39 and 41 to 43. Decisions 16, 20, 23, 25, 35 and
37 stand, amended where noted; 45 and 46 follow from this one.

**Why:** The durability work ended after thirteen rounds of experiments: the rules that helped
agents were portable, and a library on Temporal carried them nearly as well, so they no longer need
a VM of their own. What remains useful for any language is the general machinery: calling the host,
saving a run as a value, replaying a log, and changing a program under a paused run. Policies about
what a call does to the world belong to hosts, not to the VM.

**Rules out, for now:** durability rules in the VM or its host library, and a front end until a
language needs one. The retired work is kept in git, tagged `durable-lab`.

### 48. diesel is Lugha's laboratory for ideas Lugha doesn't allow

**Decision:** diesel stays an embeddable scripting VM for Lugha, and is also where Lugha's
developer tries ideas Lugha's own design keeps out: more expressive primitives, such as effect
handlers and continuations as values. When two primitives would serve, diesel prefers the more
expressive one. This replaces the purpose of decision 47, a Lua for Lugha and nothing more; its
machinery (host calls, saved runs, replay, moving runs to changed code, deadlines) stands.

**Why:** Lugha is small and plain on purpose, and that restraint is right for it. A VM written in
Lugha, with no users to break, is the cheapest place to find out what the things Lugha leaves out
are worth, and what a language built on them would feel like.

**Rules out, for now:** a front end until an experiment needs one; any primitive that can't be
checked at load or that would let bad bytecode crash the VM.

### 49. A script handles operations with deep, multi-shot effect handlers; the host is the outermost handler

**Decision:** A program declares operations, `.effect NAME N` for those its own handlers take and
`.host NAME N` for those the host takes when no handler does, in one section. `HANDLE rA, h` calls
handler `h`'s body with the handler around it. `PERFORM rA, op` finds the nearest frame whose
handler has a clause for `op`; that frame and every frame above it become a continuation, a value,
and the clause function runs in their place, given the operation's arguments and the
continuation, its result landing where `HANDLE`'s would. `RESUME rA` puts the continuation's frames
back, still under their handler (deep), with the value in `rA+1`; the continuation is unchanged,
so it can be resumed again (multi-shot). An `.effect` no handler takes is a fault; a `.host` one
goes to the host's binding as before. A continuation may not reach the host, and a run holding one
can't be saved yet. This amends decision 45: `CALLH` becomes `PERFORM`, and host functions become
host operations.

**Why:**
- **One primitive gives many models:** exceptions (a clause that never resumes), generators and
  coroutines (a clause that keeps the continuation), backtracking (resuming more than once), and
  mocks of host calls (a handler on a `.host` operation), each built by a language, not the VM.
- **Deep handlers,** as in OCaml and Koka, so a resumed computation's later operations reach the
  same handler without reinstalling it.
- **Multi-shot is nearly free here:** values never change, so resuming twice copies frames and
  registers, nothing more.
- **The host as the outermost handler** keeps one way to perform an operation, whoever answers it,
  and keeps host bindings checked before the program runs.

**Rules out, for now:** closures as clauses, return clauses, shallow handlers, saving
continuations (they need their frames checked on restore), and any change to the call log or
replay.

### 50. A saved run holds its continuations, each checked frame by frame on restore

**Decision:** A run whose registers hold continuations saves like any other, the continuations
written in full: their frames, registers and waiting register. Restoring accepts a continuation
only if the VM could have cut it: its first frame runs its handler's body, each frame above was
started by the one below as the VM starts frames, its top frame is paused just after a `PERFORM`
that its first frame's handler takes and no frame above it takes, and its registers fit its
frames. Continuations nest at most 32 deep in a saved run. The call log still never holds one.
This lifts decision 49's "can't be saved yet".

**Why:** A clause that keeps its continuation while the host answers is the point of handlers in
an embedded VM, and such a run has to survive a restart as every waiting run does. A restored
continuation becomes frames of the run when resumed, so it must be trusted no more than the
run's own frames. The VM doesn't limit how deep continuations nest while running, so the limit
is set where bytes from outside are read.

**Rules out, for now:** continuations to or from the host, and sharing a continuation stored
twice in the bytes.

### 51. A diesel program runs on one thread; parallelism belongs to the host

**Decision:** A run is one thread of control. Concurrency inside a script is fibers it builds from
effect handlers, which interleave and never run at once. Waiting on several host calls at once is
done through the host, which may run the work behind them in parallel on its own tasks; the
script collects the answers one at a time, in an order the call log records. A script can't run
its own code on several cores, and diesel adds no threads, shared memory or locks.

**Why:**
- **Exact replay, saved runs and moving a run to changed code** all rest on a run being one
  deterministic sequence. Threads inside a run would make timing an input everywhere, not only at
  the host boundary.
- **Embedded scripts mostly wait** on fetches, people and files. Parallel waiting in the host, in
  Lugha with its tasks, is where cores pay off, as in Lua, JavaScript and asyncio.
- **Fibers from handlers** give interleaving, the interesting part of concurrency, without data
  races, and building them from one primitive is what diesel is for.
- **It can be widened later without breaking anything:** separate runs that share nothing and pass
  values through the host could be added without changing what one run means. Taking shared-memory
  threads away later would break every program that relied on them.

**The trade:** a single script can't speed up its own heavy computation across cores; it must ask
the host to do the work, or the host runs several scripts. Right for a scripting VM, wrong for a
numerical language.

**Rules out, for now:** threads, shared memory or locks in the VM, and parallel runs started by a
script.

### 52. Several host calls wait at once through started calls and one collector, kept by the host

**Decision:** A host says which `.host` operations are started and which one collects, as it says
which have deadlines; the program declares ordinary host operations either way. Performing a
started call logs it and answers it at once with a ticket, its own call number, in the same step.
Performing the collector waits until the host answers one started call in flight, by that call's
number, and answers `{ticket: N, value: V}`; with nothing in flight it answers the error value
"nothing started is waiting for an answer". Both are bound to yield and answered by the host
library, so the VM, the bindings and the formats of saved runs and logs are unchanged. The calls
in flight are read from the call log alone: the started calls less those a collector's answer
names.

**Why:**
- **One thread per run** (decision 51): the host does the work in parallel, and the script takes
  the answers one at a time, in an order the call log records, so replay stays exact.
- **The policy is the host's:** a script can move between started and waiting calls without
  changing, and the program text holds no host policy, as with deadlines (decision 46).
- **Call numbers as tickets** are already given to every call and reproduced by replay, and a host
  already answers calls by them; no new counter has to be saved.
- **No state outside the log:** every recovery, rebuild or replay finds the same calls in flight.
- **A record answer** is one value, as every operation gives, with fields a script reads by name;
  an empty collector answers an error value, since errors are values a script can check.
- **Fibers from handlers** hide the tickets: a clause starts the call and parks the continuation,
  and a scheduler resumes whichever comes back (`examples/fibers.dasm`).

**The trade:** started calls can't have deadlines yet, and are refused if given one; a deadline on
the collector is allowed and answers it itself. A started call can't be cancelled, and a script
keeps its own tickets: it can't ask which calls are in flight.

**Rules out, for now:** a new kind of binding for asynchronous calls, and any VM instruction for
them.

### 53. A host may give each run or resume a budget of instructions; the run pauses when it is used

**Decision:** `vm.set_budget(Some(n))` lets each `run` or `resume` run at most `n` instructions,
below 1 taken as 1. When they are used up and the program has neither returned, waited nor
faulted, the call returns `Stop.Budget`: a pause, not a fault. `run` carries the run on with the
budget counted afresh; a host that won't carry on drops the run. There is no budget by default.
Every instruction counts, in any frame; an inline host call counts as its `PERFORM`. A paused run
can't be saved: a host carries it on to its next host call first.

**Why:**
- **The VM holds mechanisms, the host holds policies:** counting and pausing are the mechanism;
  whether a long computation is legitimate, and how long to let it go, is the host's call, made
  at every pause. A hard limit is a host that never carries on.
- **Instructions, not time:** the count is deterministic, so a run paused and carried on behaves
  exactly as one never paused, and replay and saved runs are unaffected.
- **Per call, not per run:** a host sees each pause and can keep a total itself.
- **No default:** nothing that runs today changes.
- **Not saveable yet:** a saved run is one not started or waiting at a call, and a third kind
  would change the format, for little: carrying on to the next call is work the script does
  anyway.

**The trade:** a host that wants to save a script stuck in a loop can't; it can only drop it. The
host library's steps take no budget yet.

**Rules out, for now:** a time limit in the VM, and a count kept across a whole run.

### 54. The call log records when each answered call started waiting, so started calls have deadlines

**Decision:** Amends decision 46's "rules out times for answered calls". The call log keeps, beside
each answered call, when it started waiting by the host's clock (-1 for an inline call, which never
waits); logs are format 3, and older ones are refused. A started call's deadline counts from when it
started. While the collector waits, it can be answered by the earliest of its own deadline and those
of the started calls in flight, ties to the lower call number; a started call's gives the collector
`{ticket: N, value: <timer's answer>}`. One deadline is taken per wait, and others already passed
are taken at once as the collector waits again. An answer at or after that deadline is taken as the
timer's, as 46 says for one call: if the deadline is another call's, the answered call stays in
flight, and the host answers it again.

**Why:**
- **A started call is answered at once with its ticket,** so the time it started is the time of an
  answered call; without it in the log, recoveries would disagree on its deadline.
- **One time per answered call,** whatever its kind, keeps the log one shape and leaves what the VM
  records unchanged.
- **The order comes from the log alone** (time, then call number), so every recovery takes the same
  deadline first.
- **Taking the timer's answer for a late answer** is 46's rule; keeping an overtaken call in flight
  records nothing the host didn't say.

**The trade:** a host whose answer was overtaken must give it again, and call logs written before
this can't be read.

**Rules out, for now:** cancelling a started call, and deadlines on inline calls.

### 55. Functions are values, and a closure is a function with its first arguments bound, by copy

**Decision:** `Value.Fn` holds a function's number and the values bound to its first parameters.
`FUNC rA, name` makes one with nothing bound; `BIND rA, rB, n` binds `n` more, copied from
registers; `APPLY rA, n` calls one with its bound arguments followed by `n` from `rA+1`, in a frame
of its own, the result in `rA`. A closure holds copies: there are no shared mutable cells. A
function value prints as `<function>`, is equal to another holding the same function and equal
bound values, nests like an array, saves with a run (tag 9, snapshot version 11) and is checked on
restore, and never crosses to the host.

**Why:**
- **Values never change** in diesel, so a copy loses nothing, saved runs stay trees with no sharing
  or cycles, and replay and restore checks stay as they are. State shared between functions is an
  effect handler's job.
- **Bound arguments instead of declared captures:** a compiler lifts a closure's free variables into
  its first parameters, so `.function` lines don't change, and `BIND` is partial application too.
- **`APPLY` carries the count,** so `load` checks every register it reads, and the result lands
  where `CALL`, `HANDLE` and `RESUME` put theirs.
- **Not to the host yet:** a host has no way to call one until calls from the host into the script
  exist.

**The trade:** a closure can't see a variable change after it was made; a language with mutable
captured variables compiles them to a handler's state or passes them explicitly.

**Rules out, for now:** shared mutable cells, function values to or from the host, and tail calls.

### 56. A host calls a script's function by name, as a run of its own

**Decision:** `Vm.calling(l, b, name, args)` and `host.call` start a run at the function a host
names, with exactly as many arguments as it takes, each a value a host may give. The run is like
any other: it calls the host, waits, saves, takes a budget, is rebuilt from its log and moves to a
changed script. The call log records where the run started (`Start { name, args }`, `None` for the
entry), by name; logs are format 4. A saved run's first frame may run any function, and one not yet
started holds the start's arguments in its parameters; saved runs keep their format.

**Why:**
- **A script has no global state:** everything lives in frames and values, so a call needs nothing
  from a paused run, and a fresh run is the whole of it.
- **By name, in the log:** the log rebuilds a run and moves it to a changed script, where a
  function's number may change but its name is what the host called.
- **Arguments are checked as answers are,** since they come from the host.

**The trade:** a call can't share state with another run except through the host, which is the
point.

**Rules out, for now:** function values handed to the host, and calls into a running VM; both stay
open.

### 57. A function value names its function by name, and crosses to the host as a callback

**Decision:** amends decision 55. `Value.Fn` holds its function's **name**, not its number, and
`APPLY` and `BIND` find the function by it. `FUNC` must name a function with a name of its own
(`load` refuses `Unnamed` otherwise). Function values cross to the host in host call arguments,
answers, results and call arguments; one from the host is checked against the program (the name
exists, no more bound than it takes). `Vm.calling_value(l, b, f, args)` and `host.call_value`
call one: the same as calling its name with its bound arguments first, logged so. It prints as
`<function NAME>`; saved as tag 9 with its name (snapshot version 12); a call log may hold one
(format 4 unchanged, since no earlier log held tag 9). Continuations still never cross (`ToHost`).

**Why:**
- **Callbacks first,** by the user's choice: a host keeps a script's handler and calls it when
  something happens, which calls by name alone can't express with bound state.
- **One representation, by name:** equal across a changed script, readable in a log with no
  program, and found again whatever the function's number became, as calls by name are.
- **Calling a value is calling a name,** so the call log's start needs nothing new.

**The trade:** a map lookup on every `APPLY` and `BIND`, and a hand-built program can't make a
function value of a nameless function.

**Rules out, for now:** reentrant calls, which stay open.

### 58. An inline host function calls back into the script, each callback a run of its own that runs to its end

**Decision:** a host function bound with `Bindings.calling_back` is given a `Script`;
`script.call(f, args)` runs function value `f` as a fresh run of the same program and bindings,
to its end, and gives its result or a `CallbackError` (`Call`, `Fault`, `Waited`, `Budget`,
`TooDeep`). A callback may call inline and calling-back host functions; a yielding one ends it
with `Waited`. Its instructions count against the budget of the `run` or `resume` that made the
outer call, and running out ends it with `Budget`. Callbacks nest at most 16 deep. What a
callback prints joins the run's output at the outer call, and is kept with the call's record
(`Logged.printed`), in the call log (format 5) and in saved runs' untaken inline calls (version
13). `BindError` moved from `bind` to `stops`.

**Why:**
- **Inline host functions only, inside a callback,** by the user's choice: Lugha can't suspend a
  host closure halfway, so a callback can't wait or pause, and errors are the honest answer.
- **A run of its own:** a script has no global state, so a callback needs nothing from the run
  that waits, as calls by name need nothing (decision 56).
- **Printed lines in the log:** replay answers inline calls from the log without running them,
  so the lines must come from there for a rebuilt run to print the same.
- **Budget shared:** a runaway callback is still bounded by what the host gave the run.
- **`BindError` in `stops`:** `bind` now names `Script`, whose errors hold `stops`' types, and
  `stops` named `BindError`, an import cycle.

**The trade:** a callback can't wait on the host or be saved halfway; a host needing that makes
the operation yielding and calls the function value with `host.call_value` instead.

**Rules out, for now:** a callback sharing registers with the waiting run, and pausing inside one.

### 59. Tail calls are explicit instructions that replace the running frame

**Decision:** `TCALL rA, f` (opcode 39) and `TAPPLY rA, n` (opcode 40) read their arguments as
`CALL` and `APPLY` do, then end the running function and start the callee in its frame: same
base, the callee's window, the frame's result register and handler kept. No frame is added, so a
tail call never meets the frame limit. Both end a function safely for `load`. Restore checks no
longer require a frame to run the function the instruction below started, nor a continuation's
first frame to run its handler's body: only the result register, the handler and the windows. The
host library compares a restored run's first function with its log's start only before the run
has started. Saved runs and call logs keep their formats.

**Why:**
- **Explicit, by the user's choice:** the compiler says where it wants a tail call, `CALL` keeps
  its exact meaning, and frames in saved runs are what the program asked for.
- **Both forms,** since function values are first-class and continuation-passing code needs the
  tail form of `APPLY` most.
- **The handler stays with the frame:** `handle { return f() }` keeps `f` inside the handler, in
  constant space.
- **Checks loosen only as far as tail calls reach:** what a frame runs can now differ from what
  started it, but where it returns and under which handler cannot.

**The trade:** restore can no longer catch a saved run whose frame runs a function its caller
never called; such a run is still one the VM can run safely.

**Rules out, for now:** automatic tail calls, and tail forms of `HANDLE` and `RESUME`.

### 60. Front ends build a nested, structured, untyped expression tree, which diesel lowers in one pass

**Decision:** an IR in `src/ir/`: `Module { functions }`, `Fn { name, params, body }`, and
`Expr`: values, `Var`, `Let`, `Prim`, `Call`, `If`, and for statement languages `Set`, `Seq`,
`While`, `Break`, `Continue` and `Return`. Every node is an expression with a value; statements
have the value `nil`. Arguments are evaluated left to right. `lower.lower` gives a `Program`,
giving out registers like a stack and putting a call's arguments in a row; a call in tail
position (found from the tree's shape) lowers to `TCALL`. Errors are `LowerError` values.

**Why:**
- **Both styles from the first slice,** by the user's choice: a C-like language must be able to
  target diesel as well as a functional one, and assignment and loops decide the shape of
  lowering (jump targets, where a return lands).
- **A nested tree** keeps front ends trivial and lowering one pass; A-normal form would push
  flattening into every front end, CPS would rebuild the continuations and tail calls diesel
  already has, and an SSA control-flow graph serves optimisation diesel doesn't do yet.
- **Structured control only,** as WebAssembly: every jump target is known from the tree.
- **Untyped:** diesel's values carry their kinds; a typed language checks before it builds IR.
- **Registers as a stack:** a scope's registers come back when it ends, and arguments land in a
  row, as `CALL` reads them.

**The trade:** the tree is close to a language's own syntax tree for now; its worth grows as
closures, handlers and the rest are lowered here, once, for every language. An A-normal pass
can go inside lowering later without changing what front ends build.

**Rules out, for now:** `goto`, an IR text form, and optimisation beyond tail calls.

### 61. The IR gives records and arrays as the VM's values; each language keeps its own rules

**Decision:** the IR gains `Arr(exprs)` and `Rec(members)` literals, a record's member names
fixed in the tree and each given once, and seven primitives, one per instruction of decision 37:
`Len`, `Index`, `Append`, `SetIndex`, `Field`, `HasField` and `SetField`. A change gives a new
value, as the VM's does. A field's name in a primitive is any expression. A statement language
writes `x.f = v` as `Set(x, SetField(Var x, …))`, which lowers to the instruction on `x`'s own
register. Records and arrays came before closures, by the user's choice: a host needed them
first.

**Why:**
- **Neither one language nor one host shapes the IR,** by the user's choice: the primitives are
  the VM's, named for what they do, and a language with stricter rules (indexes from 1, `nil` for
  a missing element, fixed record shapes) keeps them in its own front end. The guide lists what
  each adds.
- **Values, not places:** Moto's plain values and C-like assignment both lower onto a change that
  gives a new value; the call log's values stay fixed.
- **Names as expressions:** the VM reads them from registers, and a constant name costs one
  constant; a fixed name in a literal is what lets lowering refuse a duplicate.
- **Literals as nodes:** they take any number of values, which a primitive's arity can't say.

**The trade:** a value passed to a call stays in the caller's register too, so building a list by
tail recursion copies it at every step. Moving a variable's value at its last use would end that,
and is an optimisation decision 60 rules out for now.

**Rules out, for now:** references and values shared and changed through any holder, removing a
field, a record's names, slicing and maps.
