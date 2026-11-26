# Decisions — diesel

Every design decision and its why. The principles they follow are in DESIGN.md.

Rules:
- An open decision blocks the code it affects: nothing that depends on it is built.
- A resolved decision is followed, not argued again. Changing one is a new decision that says what
  it replaces and why.
- Decisions are numbered in the order they are made; numbers are never reused.

---

## OPEN

None.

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
