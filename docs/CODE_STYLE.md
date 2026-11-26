# Code Style — diesel

How diesel's Lugha code is written and commented. Read this before writing any function, type or
module.

Formatting is not a style choice: `lughac fmt` decides it. Run it, and don't argue with it.

---

## What a comment is for

A comment says what the code can't: what an item is for, and why a line is the way it is. It is
read long after the conversation that produced it, by someone who has only the code. So it stands
on its own:

- **No history.** Never name a version, a PRP, a decision number, a session or who asked for
  something. "Was", "now", "no longer" and "used to" are history too. DECISIONS.md and git record
  how the code got here; the comment says why it is right now.
- **No documents.** Never point at a `.md` file. Documents are rewritten and the pointer goes
  stale. If a rule from the design matters here, state the rule.
- **Full sentences.** Plain words, nothing dropped to save space.
- **Delete rather than repeat.** A comment that says what the next line says is removed, not
  reworded.

---

## Doc comments (what this is)

Every `public` function, struct, enum, interface and method gets a `/** … */` doc comment; private
items only when their purpose isn't obvious. The language server shows them on hover.

Start with one sentence saying what the item is or does, from the caller's side, starting with a
verb: "Runs", "Returns", "Decodes". Never "This function…". Add more only for what a caller needs:

- **Units**, every time: instructions or bytes, slots or values.
- **Errors**: for a `Result`, every error variant and when it comes back.
- **Panics**: for a function that can panic, the invariant that makes it panic.
- **Surprises:** anything the name and type don't suggest.

```lugha
/**
 * Runs the program until it halts.
 *
 * Errors: `StackUnderflow` when an instruction needs more values than the
 * stack holds; `TypeMismatch` when an operand has the wrong type.
 */
public fun run(mut self): Result<(), VmError> { ... }
```

For an instruction set, each instruction's variant says what it reads, what it writes and how it
moves `ip`.

---

## Inline comments (why this is)

Inline `//` comments explain decisions, not code. Put the comment above the line it explains, never
trailing.

Comment when:
- a number appears whose value isn't self-explanatory,
- a guard prevents a bug that isn't obvious,
- a performance trade-off was made,
- the code works around something missing in Lugha or its standard library.

A workaround names what's missing: `// Lugha has no X yet, so …`. That is how it's found and
removed once the gap is fixed.

If code needs a comment to say *what* it does, rewrite the code.

**Good:**

```lugha
// Jump targets are absolute, so a target past the end is caught here rather than on the next fetch.
if target >= self.code.len { … }
```

**Bad:**

```lugha
// added in PRP 3 (see DESIGN.md)
if target >= self.code.len { … }
```

The bad one says when the line arrived and where it's written down; it never says why.

---

## Module comments

Every `.la` file starts with a `/** … */` block saying what the module is responsible for, and what
it isn't:

```lugha
/**
 * Runs bytecode: the fetch-decode-execute loop and the call frames.
 *
 * Doesn't build bytecode: that's the compiler.
 */
```

Don't list imports or importers: the imports and a search already say that, and a list goes stale.

---

## Pointing at other code

A comment may name another module, type or function when that's where the rest of the story lives.
Write it as code would, in backticks: `` `vm.Frame` ``, `` `Op.JumpIfFalse` ``. Never a file path.
Don't use pointers to list who calls what.

---

## TODOs

Don't leave them. Work that isn't done goes in TODO.md.

---

## Anti-patterns

1. **Describing the code.** The code is the description.
2. **History.** Versions, PRPs, decision numbers, "since", "now", "no longer".
3. **References to documents.** Any `.md` file.
4. **Stale comments.** Change the comment in the same edit as the code.
5. **Over-documenting.** Obvious helpers need no comment; most items need one sentence.
6. **Under-documenting the error contract.** Every `Result` names its errors.
