<!-- Save as PRPs/prp-{NNN}-{feature_name}.md — next unused 3-digit number, snake_case name -->

## FEATURE: [one sentence]

## OBJECTIVE
[What "done" looks like: a short bytecode program (or source program, once there is a compiler) and what it prints, or the command and what it does.]

## CONTEXT
- Files to read first, and the files this creates or changes.
- The design principles it follows (DESIGN.md): state them.
- Decisions it depends on (DECISIONS.md): none may be open.

## REQUIREMENTS

### Must Do
- [specific requirement]

### Must NOT Do
- [exclusion, and why]

## DESIGN
[Only what isn't obvious: new instructions (what each reads, writes and does to `ip`), new error variants, changes to the VM's state or frames.]

## TESTS
- [ ] [happy path, each error variant, edge cases; which test file each lives in]

## ACCEPTANCE
- [ ] [testable criterion]
- [ ] `lughac test` passes; `lughac fmt --check` is clean
- [ ] Every `public` item documented; CHANGELOG and CLAUDE.md updated where they change
