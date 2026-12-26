# Native Debugging & DWARF Information

Compile with `--debug` to emit GNU DWARF line tables and debug symbols:

```bash
jav build app.jav --debug -o app_dbg
```

## What `--debug` Emits

- Forces `-O0` when no explicit optimization level (`-O1`/`-O2`) is supplied.
- Emits DWARF `.file <id> "<path>"` table covering the entry file and linked modules.
- Emits `.loc <id> <line> <col>` directives before every IR instruction.
- Assembles with `as -g` and compiles the C11 runtime with `-O0 -g`.
- Links with `gcc -g`.

## Inspecting Debug Info

```bash
readelf --debug-dump=decodedline app_dbg
addr2line -e app_dbg <address>
objdump -d -l app_dbg
```

Verified on Linux x86-64: `readelf --debug-dump=decodedline` reports exact `.jav` source filenames and line numbers.

## Limitations

- Full DWARF variable-location expressions (for inspecting local variables inside `gdb`) are not yet emitted.
- `gdb` and `valgrind` are not installed in this environment; memory checks use GCC AddressSanitizer + LeakSanitizer (`-fsanitize=address`).
