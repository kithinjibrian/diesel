# Changelog — diesel

What each finished piece of work changed, newest first.

## The VM runs a program's entry function

- `Vm.new` starts a loaded program's entry function with every register `nil`; `run` runs it
  until it returns and gives back what it returned; `output` gives every line `PRINT` wrote.
- Every instruction runs except `CALL`: loads, arithmetic, `EQ`, `LT`, `LE`, `NOT`, jumps,
  `PRINT`, `RET` and `RETNIL`. Only `false` and `nil` count as false.
- Overflow, division by zero and operands that aren't ints stop the program with a `RunError`
  naming the function, the instruction and the fault; lines printed before it are kept.
- `CALL` stops the program with a fault until calls are run.

## Programs are built from sections and checked before they run

- `Value` holds an int, a bool or nil, and prints as `PRINT` will write it.
- `Program` lays a program out as its constants, its functions (each with its parameter and
  register counts and its code) and the function that runs first.
- `load` checks a whole program before anything runs: the entry, register and parameter counts,
  every word, register, constant, jump and call, and that no function can run off its end. It
  gives back a `Loaded` that only it can build, holding the decoded instructions, or a `LoadError`
  saying which function, which instruction and what is wrong.

## Instructions encode into words and back

- `instr.encode` turns any of the 20 instructions into its 32-bit word; a `JMP` farther than 24
  signed bits reach is refused with `JumpTooFar`.
- `instr.decode` turns a word back into an instruction, refusing an unknown opcode, a non-zero
  field the instruction doesn't use, and a `LOADBOOL` value other than 0 or 1.
- Every instruction survives encoding then decoding, and every valid word decoding then encoding.
