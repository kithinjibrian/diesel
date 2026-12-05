# Design — diesel

diesel is a small scripting VM for Lugha programs, as Lua is for C ones. A Lugha host loads a
script, binds the functions the script may call, runs it, and may save a stopped run and carry it
on later, in another process or under a changed script.

It is also Lugha's laboratory: the place to try ideas Lugha's own restraint keeps out of it, such
as effect handlers and continuations as values.

The principles every design choice in diesel follows. A decision that doesn't fit them is either
wrong or a reason to change a principle here first, on purpose.

---

## The rules

### Real CPUs: take what explains, leave what is hardware

diesel is a virtual machine: a CPU written as a program. Real CPUs are shaped by physical limits:
silicon is expensive, so registers are few; memory is just bytes, so return addresses sit beside
integers. diesel has none of those limits.

> **Take an idea from real CPUs when it explains how computation works. Leave it out when it only
> exists because of hardware limits.**

### Languages: the VM serves them, not the language it is written in

diesel is written in Lugha, but Lugha is only the tool. Whether Lugha has a feature says nothing
about whether the VM should.

> **The VM is shaped by what languages need. A cheap, fundamental primitive that some languages
> need goes in, because a language that doesn't need it simply never uses it.**

The cost is lopsided. A compiler for a language without `nil` ignores the VM's `nil` for free; a
compiler for a language with `nil`, on a VM without one, fakes it with sentinels and checks
everywhere.

The limit: this holds for primitives, such as a kind of value or a basic operation. It does not
hold for whole models, such as classes or exceptions, which other languages would have to fight
against. For those, ask whether a smaller primitive lets a language build the model itself.

### Prefer the more expressive primitive

Lugha is deliberately small and plain. diesel is where that restraint doesn't apply: when two
primitives would serve, diesel takes the one that lets a language build more on top of it.

> **Between a narrow primitive and a more expressive one that costs about the same, take the more
> expressive one.** Effect handlers, not exceptions; multi-shot continuations, not one-shot.

The limit is the one above: a primitive, not a whole model, and still checked at load and never a
crash.

### The host decides what touches the world

The VM computes; everything outside it is a host function, and the host decides what each one
does and when it answers. That keeps the VM deterministic and testable, and lets one script run
under very different hosts.

> **The VM holds mechanisms, never policies about the world.** Calling the host, saving a run,
> replaying a log: yes. Retries, keys, deadlines, what an answer means: the host's.

---

## What we take

| Idea | Why |
| --- | --- |
| The fetch-decode-execute loop and an instruction pointer (`ip`) | It is how any program runs: fetch the instruction at `ip`, move `ip` on, do it. |
| Registers, named by three-address instructions (`ADD r2, r0, r1`) | Operands are explicit, so programs need fewer instructions than on a stack machine. |
| Jumps for all control flow | `if`, loops and `break` all come down to changing `ip`. |
| Call frames on a stack | Every call gets its own registers and remembers where to return, which is what makes recursion work. |
| Registers living in a window of one stack (`rN` = `stack[base + N]`) | Each call's registers are private, with no fixed limit and nothing to save or restore around a call. |

## What we leave

| Idea | Why not | What diesel does instead |
| --- | --- | --- |
| A fixed, small number of registers | A limit of silicon, not of computation. | Each function has as many registers as it needs. |
| A flags register | A hardware trick for cheap comparisons. | A comparison writes a boolean into a register; a conditional jump tests that register. |
| Return addresses and saved base pointers on the value stack | Only there because hardware has one flat memory. Mixed in, a bad write can corrupt where a call returns. | A separate list of frame records, each `{ function, ip, base }`. The value stack holds only the program's values. |
| Functions building their own frames (prologue and epilogue) | Realism with no benefit to the language. Every function would have to get it exactly right. | `CALL` pushes a frame and `RET` pops it: the VM does the bookkeeping. |
| Untyped bytes in memory | Type mistakes become garbage values or crashes. | Typed values: an operand of the wrong type is a clear VM error. |
| An accumulator | A style choice for shorter instructions. | Every operand is a named register. |

---

## The machine, as it follows from this

```
VM
├── code     the instructions
├── stack    the values: every frame's registers, one window per call
└── frames   one record per active call: { function, ip, base, result, handler }
             the current ip and base are the top frame's;
             result is the caller's register waiting for the return value;
             handler is the handler the frame runs under, when HANDLE started it
```

- A frame's registers are a window of the stack starting at its `base`.
- `CALL` pushes a frame whose `base` is past the caller's registers; `RET` pops it, and the caller
  carries on at its saved `ip` with its registers untouched.
- The bytecode can't name `ip`, `base` or the frames: only jumps, calls and returns change them.
- `HANDLE` calls a function under a handler. `PERFORM` performs an operation: the nearest frame
  whose handler takes it, and every frame above it, become a continuation, a value, and the
  handler's clause runs in their place. `RESUME` puts a continuation's frames back on top of the
  running one; resuming a copy again runs the rest again.
- An operation no handler takes goes to the host, the outermost handler: an inline host function
  answers within the instruction; a yielding one stops the VM, which is then a value the host can
  save, and carries on when it is answered.
- A program the VM can't run (a bad register, a jump outside the code, an operand of the wrong
  type) stops with an error saying what and where, never a crash.
