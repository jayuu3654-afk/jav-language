# JAV v2.0.0 — Custom x86-64 Assembler, ELF64 Writer, Archive & Linker

## Overview

JAV v2.0.0 introduces a genuine, zero-GNU custom native toolchain package under `native/toolchain/`:

- **`x86_assembler.py`**: Two-pass AT&T x86-64 assembler covering the instruction subset emitted by `X86_64SysVBackend` (plus `syscall`, `andq`, `orq`, `cqto`, `idivq`, full `setCC`/`jCC`, and SSE2 scalar doubles).
- **`elf_writer.py`**: Genuine System V AMD64 ELF64 `ET_REL` writer & reader (`.text`, `.rodata`, `.data`, `.bss`, `.symtab`, `.strtab`, `.rela.*`, `.shstrtab`).
- **`archive.py`**: Genuine GNU `ar` (`!<arch>\n`) static archive writer & reader with long filename support (`//`).
- **`elf_linker.py`**: Genuine static Linux x86-64 ELF64 linker (`ET_REL` + `.a` → runnable `ET_EXEC` with RX & RW `PT_LOAD` segments, duplicate/undefined/overflow checks, **zero GNU `ld` or GCC calls**).

## Supported Relocations (System V AMD64)

- `R_X86_64_64` (1): `S + A`
- `R_X86_64_PC32` (2): `S + A - P`
- `R_X86_64_PLT32` (4): `S + A - P` (static)
- `R_X86_64_32` (10): `S + A` (unsigned 32-bit overflow check)
- `R_X86_64_32S` (11): `S + A` (signed 32-bit overflow check)

## CLI Commands

```bash
python3 jav.py toolchain info
python3 jav.py toolchain check
python3 jav.py toolchain doctor
python3 jav.py toolchain verify
python3 jav.py assemble file.s -o file.o
python3 jav.py assemble file.jav -o file.o
python3 jav.py link file.o -o out
python3 jav.py build file.jav --toolchain jav -o out
```

## Honest Independence Status

| Component | Status in v2.0.0 |
|---|---|
| x86-64 Assembler | Independent (`jav-x86_64-assembler`) |
| ELF64 `ET_REL` Object Writer | Independent (`jav-elf64-writer`) |
| Static Archive Writer/Reader | Independent (`jav-ar-writer`) |
| Static `ET_EXEC` ELF64 Linker | Independent (`jav-elf64-linker`) |
| C Runtime Compilation (`libjav_rt.a`) | Transitional (`gcc/cc`) |
| Dynamic `libc.so.6` / Runtime Link | Transitional (`gcc/cc` driver) |
| Dynamic Loader | OS-provided (`/lib64/ld-linux-x86-64.so.2`) |
| Compiler Bootstrap Host | Python 3 |
