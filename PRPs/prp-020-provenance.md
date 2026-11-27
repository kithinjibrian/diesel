## FEATURE: Every value remembers which effects' answers it came from, including through the branches that decided it

## OBJECTIVE
The VM tracks, for every register, the set of effects whose answers it depends on, so that when a
program asks for an effect, the request says exactly what that effect rests on:

```
.effect order 1 read
.effect decision 1 read
.effect refund 2 change identity 0

.function main 0 3
    LOADK   r0, 8812
    EFFECT  r0, order           ; effect 0: r0 now depends on {0}
    LOADK   r1, 8812
    EFFECT  r1, decision        ; effect 1: r1 depends on {1}
    JMPF    r1, declined        ; everything until the branches meet depends on {1}
    LOADK   r2, 400
    EFFECT  r0, refund          ; refund(order, 400) rests on {0, 1}: its argument, and the branch
declined:
    RETNIL
```

The refund's request carries `depends: {0, 1}`: the order through its argument, and the decision
because the refund only happens on the branch the decision chose. This is the machinery; using it
to refuse stale facts (freshness) and untrusted text are the next two PRPs.

## CONTEXT
- Read first: DURABILITY.md P12, P22 and L2/L4 (provenance labels); THOUGHT_EXPERIMENTS.md F17;
  CaMeL and FIDES in DURABILITY.md's sources, which track provenance at run time.
- **Why this way (decided in discussion):** declared dependencies were the simpler choice, but
  they can be forgotten; tracking where values come from makes it automatic, and the same labels
  serve untrusted text later. Its two hard parts are taken on here: implicit flows (the decision
  isn't an argument of the refund) and over-tainting (a branch must not taint the rest of the run).
- **The plan:** PRP-020 provenance (this); PRP-021 freshness, using it; PRP-022 untrusted text,
  using it.
- `src/vm.la` is at 474 lines: labels and the branch scopes go in a new `src/labels.la`, and the
  load-time analysis of where branches meet in a new `src/flow.la`.
- Changes `src/vm.la`, `src/load.la`, `src/snapshot.la`, `src/stops.la`; adds `src/labels.la`,
  `src/flow.la`, `test/provenance_test.la`.
- Depends on decisions 15–27, all resolved.

## REQUIREMENTS

### Must Do
- **A label** is a set of effect numbers: the places in the run (`Request.seq`) of the effects
  whose answers a value depends on. A constant, and every fresh register, has the empty label.
  Labels hold no times: the journal knows when each effect was answered, so the VM stays without a
  clock.
- **Explicit flows:** every instruction that writes a register gives it the union of the labels
  of the registers it read (`MOVE` copies one; `ADD` joins two; `LOADK`, `LOADNIL`, `LOADBOOL` give
  the empty label), joined with the current branch label (below).
- **Answers:** `resume` labels the answer with the effect's own place, `{seq}`, joined with the
  branch label at the `EFFECT`.
- **Implicit flows:** `JMPF rA` makes the label of `rA` part of the *branch label* until the two
  paths meet again: the instruction that post-dominates the `JMPF`, computed by `load` for every
  `JMPF` (its immediate post-dominator, or the function's end). Every register written while the
  branch label is non-empty is joined with it. Nested branches stack; a branch label whose meeting
  point is already on top is joined into it rather than stacked again, so loops don't grow the
  stack.
- **Calls:** a callee starts with the caller's branch label; its return value is joined with the
  callee's branch label at `RET`.
- **Requests** gain `depends: i64[]`: the union of the labels of the effect's arguments and the
  branch label at the `EFFECT`, in ascending order.
- **Saved runs** keep every register's label and every frame's branch scopes (format 5); `restore`
  checks that every label names only effects the run has asked (below `asked`) and that every
  meeting point is in its function.
- **Determinism:** labels are part of the run's state, so replay reproduces them exactly; a test
  checks that a replayed run saves to the same bytes.

### Must NOT Do
- **No policy:** nothing is refused because of a label yet. Freshness and untrusted text are
  PRP-021 and PRP-022.
- **No times in the VM:** labels are effect numbers only.
- **No tracking through branches not taken** ("no-sensitive-upgrade" checks): a register written
  only on the branch that didn't run keeps its old label. Documented as a known limit, with the
  example that shows it.

## DESIGN
- **Why post-dominators:** a branch on the decision affects exactly the instructions that run
  because of which way it went, which ends where every path from the branch must pass again. That
  point is the branch's immediate post-dominator. Computing it once per function at load time keeps
  the run loop to a push and a pop, and stops a decision made early in a run from tainting
  everything after it.
- **Labels as effect numbers, not times:** the VM can't know when an answer was observed without a
  clock, which decision 27 keeps out; the journal can, by looking the numbers up.
- **The known limit, stated plainly:** `x = 0; if decision { x = 1 }; refund(x)`, run when the
  decision is false, gives `x` the empty label: the branch that would have set it didn't run. Full
  information-flow control closes this by refusing writes in such branches; it is left out for now
  because freshness, the first use, only constrains effects that do run.

## TESTS
- [ ] `test/provenance_test.la`: the objective's request (`depends: [0, 1]`); explicit flows
      through `MOVE`, `ADD`, `CONCAT`; constants unlabelled; a branch's label ending where the paths
      meet (an effect after an if/else doesn't depend on its condition); nested branches; a loop
      branching on a labelled value many times without the scope stack growing; a call made inside
      a branch, and a value returned from one; the known limit's example, as documented.
- [ ] `test/load_test.la` or `test/flow_test.la`: meeting points of an if, an if/else, a loop, a
      branch whose paths only meet at the end.
- [ ] `test/snapshot_test.la`: labels survive saving; a label naming an effect not yet asked is
      refused; format 4 is refused; every one-byte change still restores soundly or is refused.
- [ ] `test/replay_test.la`: a replayed run saves to the same bytes, labels included.

## ACCEPTANCE
- [ ] The objective's program yields the request shown, in a test.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [ ] DECISIONS.md: a decision for provenance labels, their flows and the known limit.

## CALLS MADE IN DISCOVERY (for review)
- **Labels are sets of effect numbers,** not times or names: small, deterministic, clock-free.
- **Implicit flows end at the branch's immediate post-dominator,** computed at load time.
- **Branch scopes with the same meeting point join rather than stack,** so loops stay bounded.
- **Calls inherit the caller's branch label; returns carry the callee's.**
- **No no-sensitive-upgrade checks yet,** with the limit documented.
