# Discovery Interview Protocol

Use when a feature request arrives without a PRP: any time a feature is described in a sentence or two without saying what it produces, how it fails, what it touches, and which open decisions it depends on.

Before the interview, make sure the user understands the idea behind the feature (see "Explain before code" in CLAUDE.md). The interview is for deciding, not teaching.

## Questions

Ask one question at a time and wait for the answer. Every question comes with a recommended answer, the reason for it, and the realistic alternatives, so the user can accept with one word (the AskUserQuestion tool, the recommendation first). Skip what the request or the code already settles, and decide yourself every question where your own judgement is the best guide (consistency with existing rules, naming, scope that follows from them): record each such call, with its reason, in the PRP so the user reviews them at approval. Ask only what is genuinely the user's call: taste, priorities, scope they must choose.

Cover, in order:
1. What it does: the instructions, call or command, and what it produces
2. Who uses it and when: the VM, the compiler, a person writing bytecode
3. How it fails: the VM error on each failure path
4. Edge cases: empty programs, deep recursion, bad jump targets, wrong operand types
5. Which existing files it reads or changes, and what it must never touch
6. Which entries in DESIGN.md and DECISIONS.md it depends on
7. How success is verified: which tests and commands prove it

## After the interview

Write the PRP to `PRPs/prp-{NNN}-{feature_name}.md` from `TEMPLATE.md`, present it, and wait for explicit approval before writing any code.
