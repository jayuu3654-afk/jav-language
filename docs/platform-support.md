# JAV v1.0.0 Platform Support Policy

| Target | Triple | Status | Toolchain Dependencies | Notes |
|---|---|---|---|---|
| **Linux x86-64** | `x86_64-linux-sysv` | **Stable (primary)** | `gcc`, `as`, `ar`, `ld`, OpenSSL 3 (`-lssl -lcrypto`), `libm`, `libc` | Full ELF64 native executables, ARC + cycle GC, exceptions, closures, async/await, concurrency, HTTP/TLS, DWARF `.debug_line` + CFI frames |
| **Linux ARM64** | `aarch64-linux-aapcs64` | **Experimental / Partial** | `aarch64-linux-gnu-as`, `aarch64-linux-gnu-gcc` (absent on dev host) | Stage A assembly emission (`--arch arm64 --emit-asm`) & `x19`–`x28` regalloc work; not end-to-end executed on host |
| **Windows** | `x86_64-windows-win64` | **Unsupported (native)** | — | Interpreter/VM run via Python 3.12+; native COFF64 backend not yet implemented |
| **macOS** | `arm64-darwin-macho` | **Unsupported (native)** | — | Interpreter/VM run via Python 3.12+; native Mach-O backend not yet implemented |

Architecture-independent compiler stages (`compiler/`, `bytecode/`, `native/ir/`, `native/ownership/`, `native/modules/`) are kept strictly separate from target-specific backends (`native/backend/x86_64_sysv.py`, `native/backend/arm64_aapcs64.py`).
