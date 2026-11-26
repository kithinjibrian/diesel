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

### The instruction set, still to settle

- **How an instruction is stored:** an enum, fixed-size words or variable-length bytes. Decided
  last, once the instructions and their operands are known.
- **How jump targets are written:** an absolute position in the code, or a distance from the jump.
- **Which arithmetic and comparisons** the first instruction set has.
- **What happens when arithmetic goes wrong:** overflow, division by zero, an operand of the wrong
  kind.
- **What counts as true** in a conditional jump: only `true`, or other values too.
- **How a program produces output:** a `PRINT` instruction, or calls to built-in functions.
- **How bytecode is written down for people:** the text form used in tests and by a disassembler.
- **When a program is checked:** each operand every time its instruction runs, or every register,
  constant number and jump target once, when the program is loaded, before anything runs.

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
