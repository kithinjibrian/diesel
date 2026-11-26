# TODO — diesel

What's next, in order. Each becomes a PRP when it's started.

1. **Values, the program's sections and the load-time check.** `Value` (int, bool, nil); a
   program of constants, functions and an entry; refusing a program whose registers, constant
   numbers, jumps or calls fall outside it.
2. **The run loop.** Loads, arithmetic, comparisons, jumps and `PRINT` in one function, with the
   errors of overflow, division by zero and operands of the wrong kind.
3. **Calls and returns.** Frames and register windows, `CALL`, `RET`, `RETNIL`, the frame limit,
   and the program ending when its entry function returns.
4. **Assembler and disassembler.** The text form of bytecode, decided then.
5. **A front end** for the language diesel runs.
