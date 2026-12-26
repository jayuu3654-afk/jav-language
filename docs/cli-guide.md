# JAV Simple English CLI Guide (`v0.8.0`)

JAV uses simple, beginner-friendly English commands from CMD or terminal.

## Everyday Commands

```bash
jav run hello.jav                        # Run using the default interpreter
jav run hello.jav --engine native -O2    # Compile & run as native machine code
jav run hello.jav --engine vm --optimize # Run on the optimized bytecode VM
jav build hello.jav                      # Build a standalone ELF64 native executable
jav build app.jav -o my_app -O2          # Build with custom output name
jav test                                 # Run all discovered JAV tests
jav test myfile.jav --verbose            # Test a specific file
jav check app.jav                        # Check syntax without executing
jav format app.jav --write               # Auto-format code (preserves comments)
jav analyze app.jav --strict             # Static analysis without executing
```

## Memory & GC Diagnostics

```bash
jav memory                                              # Python logical heap summary
jav memory --native --stats --leaks --gc --gc-stats     # Native ABI v3 ARC + cycle GC stats
```

## Help & Inspection

```bash
jav help                 # Full command overview
jav help build           # Examples for `jav build`
jav help run             # Examples for `jav run`
jav help test            # Examples for `jav test`
jav help memory          # Examples for `jav memory`
jav version              # Print JAV version
jav inspect-ir app.jav   # Print verified JAV IR
jav inspect-native app   # Inspect ELF64 binary, ldd deps & .javbuild.json
jav targets              # Show supported targets and detected toolchain
```
