## FEATURE: Functions call each other and return

## OBJECTIVE
A program's functions call one another, recursion included, each call with registers of its own:

```lugha
// f0 main:  r0 = 10; r0 = fact(r0); print r0; return nil
// f1 fact:  n in r0
//   0: LOADK  r1, k1        r1 = 1
//   1: LE     r2, r0, r1    n <= 1 ?
//   2: JMPF   r2, +1
//   3: RET    r1            return 1
//   4: SUB    r2, r0, r1    r2 = n - 1
//   5: CALL   r2, f1        r2 = fact(n - 1)
//   6: MUL    r2, r0, r2    r2 = n * fact(n - 1)
//   7: RET    r2
let mut machine = Vm.new(loaded);
machine.run()        // Ok(Value.Nil)
machine.output()     // ["3628800"]
```

and a recursion that never ends stops with a fault rather than eating memory:
`function 1, instruction 0: more than 10000 calls deep`.

## CONTEXT
- Read first: DECISIONS.md decision 12 (calls and returns) and decision 7 (faults); DESIGN.md's
  machine; `src/vm.la`, which this changes.
- Changes `src/vm.la` and `test/vm_test.la`.
- Depends on no open decision.
- Lugha you'll need, beyond earlier PRPs: `pop` on arrays (`lughac skill library/collections`).

## REQUIREMENTS

### Must Do
- **`Frame` gains `result: u8`**: the caller's register waiting for this call's result. The entry
  frame's is never read.
- **`CALL rA, fN`**, for a function `N` taking `n` parameters, as decision 12 says:
  1. If the VM already holds as many frames as its limit, the fault `CallStackOverflow`.
  2. A window for `N` is added to the top of the stack, every register `nil`. It starts just above
     the caller's whole window: at the caller's `base` plus the caller's register count.
  3. The caller's registers `A` to `A + n - 1` are copied into the new window's `0` to `n - 1`.
  4. A frame is pushed: function `N`, `ip` 0, the new window's start, and `A` as `result`.
- **`RET rA` and `RETNIL`:**
  - in the entry function, the program ends with the value, as now;
  - in any other function, the value is taken, the frame popped, its window removed from the
    stack, and the value written into the caller's `result` register. The caller carries on after
    its `CALL`.
- **A frame limit:** `Vm.new(l)` allows 10 000 frames, the entry's included;
  `Vm.with_frame_limit(l, limit)` sets another. A limit below 1 is taken as 1, since the entry
  needs a frame of its own.
- **`Fault`:** `CallsNotRun` is gone; `CallStackOverflow(i64)` is new, holding the limit, and
  reads `more than {limit} calls deep`. It points at the `CALL` that would have gone too deep.
- A fault inside a called function names that function and its instruction.

### Must NOT Do
- No change to how any other instruction runs: they reach registers through `base` already.
- No new checks `load` makes: it already checks every `CALL`'s function and argument registers.
- No list of the calls that led to a fault (a stack trace): the `RunError` names the innermost
  function only. A trace can come later.
- No tail calls, no calls to functions chosen while running.

## DESIGN

**The stack, through `fact(3)`.** `main` has 1 register and `fact` has 3. Windows are separated by
`|`, the newest on the right:

| After | Stack | Frames, newest last |
| --- | --- | --- |
| start, `r0 = 3` | `[3]` | main {base 0} |
| `CALL r0, f1` | `[3 \| 3, nil, nil]` | main, fact {base 1, result r0} |
| … `CALL r2, f1` with `r2 = 2` | `[3 \| 3, 1, 2 \| 2, nil, nil]` | main, fact, fact {base 4, result r2} |
| … `CALL r2, f1` with `r2 = 1` | `[3 \| 3, 1, 2 \| 2, 1, 1 \| 1, nil, nil]` | 4 frames, deepest {base 7, result r2} |
| `RET r1` (1) | `[3 \| 3, 1, 2 \| 2, 1, 1]`, then `r2 = 1` | 3 frames |
| `MUL`, `RET r2` (2) | `[3 \| 3, 1, 2]`, then `r2 = 2` | 2 frames |
| `MUL`, `RET r2` (6) | `[6]` | main |

The deepest point holds 4 frames. Each return removes exactly the window its call added, so the
stack's length always equals the top frame's `base` plus its register count.

**Why the VM never overflows Lugha's own stack.** `run` is one loop; a diesel call pushes a
`Frame` onto an array, it doesn't make `run` call itself. So diesel's recursion is limited only by
the frame limit, never by the Lugha program's stack, and a runaway recursion is a fault, not a
crash.

**Removing a window:** Lugha arrays have no truncate, so `RET` pops the callee's registers one by
one (`let _ = self.stack.pop();` per register, `pop` returning an `Option` that isn't needed).

## TESTS
All in `test/vm_test.la`, with a helper that loads a program of several functions.

- [ ] `square(5)` returns 25 into the caller's register.
- [ ] `fact(10)` prints `3628800`; `fact(1)` returns from its base case.
- [ ] A call leaves the caller's other registers as they were.
- [ ] Arguments arrive in the callee's first registers; the callee's other registers start `nil`.
- [ ] `RETNIL` from a called function writes `nil` into the caller's register.
- [ ] A call to a function with no parameters.
- [ ] A chain of calls, `a` calling `b` calling `c`, unwinds back to `a`.
- [ ] Two functions calling each other: `is_even` and `is_odd` on 10.
- [ ] Output written inside a called function appears in order with the caller's.
- [ ] A recursion that never ends gives `CallStackOverflow(10000)` at its `CALL`.
- [ ] `with_frame_limit(l, 3)`: three frames deep runs, a fourth is refused; a limit of 0 acts as 1,
  so the entry runs but any call is refused.
- [ ] A fault inside a called function names the called function and its instruction.
- [ ] The fault's text: `more than 10000 calls deep`.
- [ ] The `CallsNotRun` test is replaced by the tests above.

## ACCEPTANCE
- [ ] Every test above passes with `lughac test`, and all earlier ones still do.
- [ ] `lughac fmt --check` is clean, with no warnings.
- [ ] Every `public` item has a `/** … */` doc comment.
- [ ] Every file is at most 500 lines. `test/vm_test.la` is near that; if the new tests push it
  over, calls get their own file, `test/calls_test.la`.
- [ ] Nothing a program does can make the VM panic: deep recursion included.

## CALLS MADE FOR REVIEW
- **The limit counts frames, the entry's included,** as decision 12 says, rather than stack
  slots: a frame is what a call costs, and it's what the error message can explain.
- **`with_frame_limit` beside `new`,** rather than a required argument: most callers want the
  default, and the tests want small limits.
- **A limit below 1 is taken as 1** rather than refused: the entry always needs its frame, and a
  `Result` from building a VM for one impossible number isn't worth it.
- **The fault points at the `CALL`** in the caller, since that's the instruction that couldn't do
  its work.
- **`result` lives in the callee's frame,** as DESIGN.md's frame record shows, rather than being
  read back from the caller's `CALL` instruction when returning.
- **No stack trace yet:** the innermost function is enough to find most faults, and a trace
  belongs with the disassembler, which can name functions.
