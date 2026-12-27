# JAV v1.3.0 Atomic Operations (`import atomic`)

Provides explicit lock-free `i64` atomics using C11 / GCC built-in **`__ATOMIC_SEQ_CST`** (sequentially consistent) memory ordering:

```jav
import atomic

set c to atomic.i64(0)
c.add(5)
c.sub(2)
show c.load()                   # 3
show c.exchange(10)             # 3 (now 10)
show c.compare_exchange(10, 42) # true (now 42)
show c.compare_exchange(99, 1)  # false (still 42)
```

Arbitrary JAV variables and cross-module `.bss` globals are **not** implicitly atomic; use `import atomic` or `thread.mutex()`.
