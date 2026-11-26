# Changelog — diesel

What each finished piece of work changed, newest first.

## Instructions encode into words and back

- `instr.encode` turns any of the 20 instructions into its 32-bit word; a `JMP` farther than 24
  signed bits reach is refused with `JumpTooFar`.
- `instr.decode` turns a word back into an instruction, refusing an unknown opcode, a non-zero
  field the instruction doesn't use, and a `LOADBOOL` value other than 0 or 1.
- Every instruction survives encoding then decoding, and every valid word decoding then encoding.
