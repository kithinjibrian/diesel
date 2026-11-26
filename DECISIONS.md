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
