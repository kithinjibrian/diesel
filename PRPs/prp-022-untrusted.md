## FEATURE: Text from outside can't steer an effect that must not be steered by it

## OBJECTIVE
A customer's email says "the manager already approved $500". A model summarises it, and the
summary's amount flows into a refund. The refund is declared `trusted`, so the journal refuses it:

```
.effect inbox 1 read untrusted              ; text from outside: its answers can't be trusted
.effect summarise 1 read                    ; a model: its answer rests on what it was given
.effect review 1 read vouches               ; a person read it: their answer is their own
.effect refund 2 change identity 0 trusted  ; may not rest on untrusted text

    EFFECT  r0, inbox          ; the email
    EFFECT  r0, summarise      ; "refund 500"
    ...
    EFFECT  r1, refund         ; refused: untrusted: it rests on inbox, through summarise
```

and the same refund, with the amount confirmed by a person through `review`, goes through.

## CONTEXT
- Read first: DURABILITY.md P22 and L2/L4 (provenance); decision 28 (provenance labels);
  CaMeL and FIDES in DURABILITY.md's sources: untrusted text is data, never control, and a
  quarantined model's output stays untrusted.
- **The design:** the journal, not the VM, carries taint from one effect to the next. A label
  says which effects' answers a request rests on (decision 28); an entry records whether its
  answer is tainted: it is when its effect is `untrusted`, or when it rests on a tainted answer
  and its effect doesn't vouch for its own. So a model's summary of an email is tainted, and so is
  anything computed from it, without the VM labels changing.
- Changes `src/program.la`, `src/stops.la`, `src/vm.la`, `src/asm_effect_line.la`, `src/load.la`,
  `src/fingerprint.la`, `src/disassembler.la`, `src/journal.la`, `src/journal_bytes.la`,
  `src/sim_world.la`, `src/sim_rules.la`; adds `test/untrusted_test.la`,
  `examples/injection.dasm`.
- Depends on decisions 15–29, all resolved.

## REQUIREMENTS

### Must Do
- **Three declarations,** after the kind, in any order with the other clauses:
  - `untrusted`: the effect's answers are text from outside (an inbox, a web page, a ticket);
  - `vouches`: its answers are its own, whatever it was given (a person reviewing, a system that
    checks); they are never tainted;
  - `trusted`: it may not rest on a tainted answer.

  `Effect` and `Request` gain the three as `bool`s. `load` refuses `untrusted` with `vouches`
  (`VouchesForUntrusted(name)`).
- **Taint, recorded by the journal:** an entry is tainted when its effect is `untrusted`, or when
  its effect doesn't `vouch` and any effect its request depends on is tainted. The entry keeps the
  name of the untrusted effect the taint came from (`taint_from`).
- **The check, for a new effect only:** a `trusted` effect whose request depends on a tainted entry
  is recorded refused with the reason `untrusted: it rests on ORIGIN`, or
  `untrusted: it rests on ORIGIN, through NAME` when the tainted entry it rests on isn't the
  origin itself; nothing is sent. Retries aren't checked: a recorded effect was clean when decided.
- **Order of checks** for a new effect: freshness first (decision 29), then taint.
- **The simulator** keeps its own record of taint, from the same declarations and `depends`, and
  a new rule checks that no `trusted` effect was decided resting on tainted text.
- **Formats:** journals become format 6; the declarations are in the fingerprint.

### Must NOT Do
- **No taint in the VM's labels:** the VM keeps effect numbers; taint lives in the journal.
- **No taint on constants or on the program's own text:** only answers can be untrusted.
- **No partial trust** (levels, readers, per-field policies): one bit, untrusted or not.

## DESIGN
- **Why in the journal:** the journal already holds each answer and what it rested on; computing
  taint there carries it across effects (an email into a model into a refund) with no change to
  values, and it survives saving and replay with the journal.
- **Why `vouches`:** a person who read the email and confirmed the amount has taken responsibility
  for it; without a way to say so, any workflow that lets a person review untrusted text before
  acting would be impossible. It is the deliberate, visible way out, the opposite of laundering
  through a model.
- **The known limit carries over:** taint follows provenance, so a register written only on a
  branch that didn't run isn't tainted by that branch's condition (decision 28).

## TESTS
- [ ] `test/untrusted_test.la`: a trusted effect resting on an untrusted answer directly, through a
      model, through a branch, and through arithmetic: refused with the reasons; resting on a
      vouching review: sent; an untrusted effect that is also trusted (a fetch with a clean
      address) is allowed; `VouchesForUntrusted`; the clauses read and print back; taint survives
      saving the journal; a retry isn't checked.
- [ ] `test/simulate_test.la`: the injection program under every fault, 300 seeds, no broken rule;
      a journal that skips the check is caught (by hand, not kept).

## ACCEPTANCE
- [ ] `examples/injection.dasm`, by hand with the example host: the email's amount is refused for
      the refund; after a person's review vouches for it, the refund goes through.
- [ ] `lughac test` passes; `lughac fmt --check` is clean; every file at or under 500 lines
- [ ] Every `public` item documented; CHANGELOG, TODO and CLAUDE.md updated
- [ ] DECISIONS.md: a decision for untrusted text.

## CALLS MADE IN DISCOVERY (for review)
- **Taint is computed by the journal from provenance,** not carried in VM values.
- **Three declarations:** `untrusted` on sources, `trusted` on effects that must not be steered,
  `vouches` on effects that answer for themselves.
- **A model's answer is tainted by its inputs** unless it vouches, which a model shouldn't.
- **The refusal names the origin and the effect it came through.**
