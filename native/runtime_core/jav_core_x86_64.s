# JAV v2.3.0 Freestanding Linux x86-64 Core Runtime (ABI v9-compatible)
# Assembled ONLY by JAV's custom x86-64 assembler (ZERO GCC, ZERO GNU as/ld, ZERO libc).
#
# Single-threaded freestanding runtime (atomic refcounting deferred; documented).
# Supports:
#   - _start -> main -> jav_rt_shutdown -> Linux exit(rc)
#   - mmap (syscall 9) / munmap (syscall 11) managed allocator with header magic,
#     alignment/low-pointer validation, munmap error check, and bounded 64-slot freed ring
#   - JavStr ARC retain/release (immortal refcount = 0x7fffffffffffffff)
#   - JavList ABI v9: new, retain, release, append, get, set, pop, len, clear, show
#     with intrusive doubly-linked live object list (gc_prev/gc_next),
#     dynamic capacity growth, overflow & bounds checking, refcount overflow guard,
#     handle validation, cyclic list support, and cycle-aware display (`[...]`)
#   - Freestanding Bacon-Rajan / trial-deletion cycle collector:
#       jav_core_gc_collect, jav_core_gc_stats, jav_core_gc_enable,
#       jav_core_gc_disable, jav_core_gc_set_threshold,
#       jav_core_root_register, jav_core_root_unregister
#   - write(1, buf, len) stdout output for none, bool, i64, JavStr*, JavList*
#   - write(2, buf, len) stderr error reporting + exit(1) on fatal runtime errors

.rodata
.Lcore_true:
    .byte 116, 114, 117, 101
.Lcore_false:
    .byte 102, 97, 108, 115, 101
.Lcore_nothing:
    .byte 110, 111, 116, 104, 105, 110, 103
.Lcore_nl:
    .byte 10
.Lcore_lbrack:
    .byte 91
.Lcore_rbrack:
    .byte 93
.Lcore_comma_sp:
    .byte 44, 32
.Lcore_squote:
    .byte 39
.Lcore_ellipsis:
    .byte 91, 46, 46, 46, 93    # "[...]"
.Lerr_oob:
    .byte 69, 114, 114, 111, 114, 58, 32, 108, 105, 115, 116, 32, 105, 110, 100, 101, 120, 32, 111, 117, 116, 32, 111, 102, 32, 98, 111, 117, 110, 100, 115, 10
.Lerr_empty:
    .byte 69, 114, 114, 111, 114, 58, 32, 99, 97, 110, 110, 111, 116, 32, 112, 111, 112, 32, 102, 114, 111, 109, 32, 101, 109, 112, 116, 121, 32, 108, 105, 115, 116, 10
.Lerr_oom:
    .byte 69, 114, 114, 111, 114, 58, 32, 111, 117, 116, 32, 111, 102, 32, 109, 101, 109, 111, 114, 121, 10
.Lerr_dblfree:
    .byte 69, 114, 114, 111, 114, 58, 32, 100, 111, 117, 98, 108, 101, 32, 114, 101, 108, 101, 97, 115, 101, 32, 111, 114, 32, 105, 110, 118, 97, 108, 105, 100, 32, 104, 97, 110, 100, 108, 101, 10
.Lerr_gcref:
    .byte 69, 114, 114, 111, 114, 58, 32, 99, 111, 114, 114, 117, 112, 116, 32, 103, 99, 32, 114, 101, 102, 99, 111, 117, 110, 116, 32, 105, 110, 118, 97, 114, 105, 97, 110, 116, 10

.bss
.p2align 3
.globl jav_core_alloc_count
jav_core_alloc_count:
    .zero 8
.globl jav_core_free_count
jav_core_free_count:
    .zero 8
.globl jav_core_live_objects
jav_core_live_objects:
    .zero 8
.globl jav_core_live_bytes
jav_core_live_bytes:
    .zero 8
.globl jav_core_peak_bytes
jav_core_peak_bytes:
    .zero 8
.globl jav_core_freed_ring
jav_core_freed_ring:
    .zero 512               # 64 recently-freed pointers (bounded double-free guard)
.globl jav_core_freed_idx
jav_core_freed_idx:
    .zero 8

# Cycle-aware show stack (64 entries)
.globl jav_core_show_depth
jav_core_show_depth:
    .zero 8
.globl jav_core_show_stack
jav_core_show_stack:
    .zero 512               # 64 * 8 bytes

# Freestanding trial-deletion cycle GC globals
.globl jav_core_gc_head
jav_core_gc_head:
    .zero 8                 # head of intrusive doubly-linked list of live JavList*
.globl jav_core_gc_enabled
jav_core_gc_enabled:
    .zero 8                 # initialized to 1 in jav_rt_init / _start
.globl jav_core_gc_threshold
jav_core_gc_threshold:
    .zero 8                 # auto-collect after N non-zero releases (default 64)
.globl jav_core_gc_rel_pending
jav_core_gc_rel_pending:
    .zero 8                 # releases with remaining refcount > 0 since last collect
.globl jav_core_gc_in_progress
jav_core_gc_in_progress:
    .zero 8                 # re-entrancy guard (1 while collecting)
.globl jav_core_gc_collections
jav_core_gc_collections:
    .zero 8
.globl jav_core_gc_last_examined
jav_core_gc_last_examined:
    .zero 8
.globl jav_core_gc_last_candidates
jav_core_gc_last_candidates:
    .zero 8
.globl jav_core_gc_last_reachable
jav_core_gc_last_reachable:
    .zero 8
.globl jav_core_gc_last_cyclic
jav_core_gc_last_cyclic:
    .zero 8
.globl jav_core_gc_total_reclaimed
jav_core_gc_total_reclaimed:
    .zero 8
.globl jav_core_gc_total_bytes_reclaimed
jav_core_gc_total_bytes_reclaimed:
    .zero 8
.globl jav_core_gc_last_duration_ns
jav_core_gc_last_duration_ns:
    .zero 8
.globl jav_core_gc_ts_start
jav_core_gc_ts_start:
    .zero 16                # struct timespec { tv_sec, tv_nsec }
.globl jav_core_gc_ts_end
jav_core_gc_ts_end:
    .zero 16

.text
.globl _start
.type _start, @function
_start:
    xorq %rbp, %rbp
    andq $-16, %rsp
    movq $1, jav_core_gc_enabled(%rip)
    movq $64, jav_core_gc_threshold(%rip)
    call main
    pushq %rax
    subq $8, %rsp
    call jav_rt_shutdown
    addq $8, %rsp
    popq %rdi
    movq $60, %rax
    syscall

.globl jav_rt_init
.type jav_rt_init, @function
jav_rt_init:
    movq jav_core_gc_threshold(%rip), %rax
    testq %rax, %rax
    jne .Linit_done
    movq $1, jav_core_gc_enabled(%rip)
    movq $64, jav_core_gc_threshold(%rip)
.Linit_done:
    ret

.globl jav_rt_shutdown
.type jav_rt_shutdown, @function
jav_rt_shutdown:
    movq jav_core_gc_enabled(%rip), %rax
    testq %rax, %rax
    je .Lshut_done
    call jav_core_gc_collect
.Lshut_done:
    ret

.globl jav_rt_exc_has
.type jav_rt_exc_has, @function
jav_rt_exc_has:
    xorq %rax, %rax
    ret

# Internal panic helper: %rdi = msg_ptr, %rsi = msg_len
.Lcore_die:
    movq %rsi, %rdx
    movq %rdi, %rsi
    movq $2, %rdi
    movq $1, %rax
    syscall
    movq $1, %rdi
    movq $60, %rax
    syscall

# Managed allocator header (16 bytes immediately before returned ptr):
#   0(raw): magic = 0x4A41564D454D3232 ("JAVMEM22")
#   8(raw): mapped_size (page-rounded >= 4096)
.globl jav_core_alloc
.type jav_core_alloc, @function
jav_core_alloc:
    pushq %rbp
    movq %rsp, %rbp
    testq %rdi, %rdi
    jle .Lalloc_oom
    # Overflow check: reject > 256 MiB
    movabsq $268435456, %rax
    cmpq %rax, %rdi
    jg .Lalloc_oom
    # total = align_up(size + 16, 4096)
    movq %rdi, %rsi
    addq $16, %rsi
    addq $4095, %rsi
    andq $-4096, %rsi
    pushq %rsi
    subq $8, %rsp
    xorq %rdi, %rdi
    movq $3, %rdx           # PROT_READ | PROT_WRITE
    movq $34, %r10          # MAP_PRIVATE | MAP_ANONYMOUS
    movq $-1, %r8
    xorq %r9, %r9
    movq $9, %rax           # SYS_mmap
    syscall
    addq $8, %rsp
    popq %rsi
    movq $-4095, %rcx
    cmpq %rcx, %rax
    jae .Lalloc_oom
    # Write header
    movabsq $5350655712881685042, %rcx   # 0x4A41564D454D3232
    movq %rcx, 0(%rax)
    movq %rsi, 8(%rax)
    # Remove from freed ring if OS reused the same mmap address
    movq %rax, %r8
    addq $16, %r8
    leaq jav_core_freed_ring(%rip), %rdx
    xorq %rcx, %rcx
.Lalloc_clr_ring:
    cmpq $64, %rcx
    jge .Lalloc_stats
    movq %rcx, %r9
    shlq $3, %r9
    movq %rdx, %r10
    addq %r9, %r10
    movq 0(%r10), %r11
    cmpq %r8, %r11
    jne .Lalloc_clr_next
    xorq %r11, %r11
    movq %r11, 0(%r10)
.Lalloc_clr_next:
    addq $1, %rcx
    jmp .Lalloc_clr_ring
.Lalloc_stats:
    movq jav_core_alloc_count(%rip), %rcx
    addq $1, %rcx
    movq %rcx, jav_core_alloc_count(%rip)
    movq jav_core_live_objects(%rip), %rcx
    addq $1, %rcx
    movq %rcx, jav_core_live_objects(%rip)
    movq jav_core_live_bytes(%rip), %rcx
    addq %rsi, %rcx
    movq %rcx, jav_core_live_bytes(%rip)
    movq jav_core_peak_bytes(%rip), %rdx
    cmpq %rdx, %rcx
    jle .Lalloc_ret
    movq %rcx, jav_core_peak_bytes(%rip)
.Lalloc_ret:
    addq $16, %rax
    popq %rbp
    ret
.Lalloc_oom:
    leaq .Lerr_oom(%rip), %rdi
    movq $20, %rsi
    jmp .Lcore_die

.globl jav_core_free
.type jav_core_free, @function
jav_core_free:
    testq %rdi, %rdi
    je .Lfree_done
    cmpq $4096, %rdi
    jb .Lfree_bad
    movq %rdi, %rcx
    andq $15, %rcx
    jne .Lfree_bad
    # Check bounded 64-slot freed ring BEFORE dereferencing header
    leaq jav_core_freed_ring(%rip), %rdx
    xorq %rcx, %rcx
.Lfree_chk_ring:
    cmpq $64, %rcx
    jge .Lfree_ring_ok
    movq %rcx, %r8
    shlq $3, %r8
    movq %rdx, %r9
    addq %r8, %r9
    movq 0(%r9), %r10
    cmpq %rdi, %r10
    je .Lfree_bad
    addq $1, %rcx
    jmp .Lfree_chk_ring
.Lfree_ring_ok:
    subq $16, %rdi
    movq 0(%rdi), %rax
    movabsq $5350655712881685042, %rcx
    cmpq %rcx, %rax
    jne .Lfree_bad
    movq 8(%rdi), %rsi
    cmpq $4096, %rsi
    jb .Lfree_bad
    movq %rsi, %rcx
    andq $4095, %rcx
    jne .Lfree_bad
    movabsq $268439552, %rcx
    cmpq %rcx, %rsi
    jg .Lfree_bad
    # Clear magic
    xorq %rcx, %rcx
    movq %rcx, 0(%rdi)
    # Update stats
    movq jav_core_free_count(%rip), %rcx
    addq $1, %rcx
    movq %rcx, jav_core_free_count(%rip)
    movq jav_core_live_objects(%rip), %rcx
    subq $1, %rcx
    movq %rcx, jav_core_live_objects(%rip)
    movq jav_core_live_bytes(%rip), %rcx
    subq %rsi, %rcx
    movq %rcx, jav_core_live_bytes(%rip)
    # Record freed user pointer in bounded 64-slot ring buffer
    movq %rdi, %r8
    addq $16, %r8
    movq jav_core_freed_idx(%rip), %rcx
    andq $63, %rcx
    movq %rcx, %r9
    shlq $3, %r9
    leaq jav_core_freed_ring(%rip), %rdx
    addq %r9, %rdx
    movq %r8, 0(%rdx)
    addq $1, %rcx
    movq %rcx, jav_core_freed_idx(%rip)
    movq $11, %rax          # SYS_munmap
    syscall
    testq %rax, %rax
    jne .Lfree_bad
.Lfree_done:
    ret
.Lfree_bad:
    leaq .Lerr_dblfree(%rip), %rdi
    movq $39, %rsi
    jmp .Lcore_die

.globl jav_core_mmap
.type jav_core_mmap, @function
jav_core_mmap:
    jmp jav_core_alloc

.globl jav_core_munmap
.type jav_core_munmap, @function
jav_core_munmap:
    jmp jav_core_free

# Internal helper: unlink JavList* (%rdi) from jav_core_gc_head
# Preserves %rdi. Clobbers %rax, %rcx.
.Lgc_unlink:
    movq 32(%rdi), %rax     # prev
    movq 40(%rdi), %rcx     # next
    testq %rax, %rax
    je .Lgc_unl_head
    movq %rcx, 40(%rax)     # prev->next = next
    jmp .Lgc_unl_next
.Lgc_unl_head:
    movq %rcx, jav_core_gc_head(%rip)
.Lgc_unl_next:
    testq %rcx, %rcx
    je .Lgc_unl_done
    movq %rax, 32(%rcx)     # next->prev = prev
.Lgc_unl_done:
    xorq %rax, %rax
    movq %rax, 32(%rdi)
    movq %rax, 40(%rdi)
    ret

# Internal handle validator for JavList*
.Lchk_list_handle:
    cmpq $4096, %rdi
    jb .Lfree_bad
    movq %rdi, %rcx
    andq $15, %rcx
    jne .Lfree_bad
    leaq jav_core_freed_ring(%rip), %rdx
    xorq %rcx, %rcx
.Lchkl_ring:
    cmpq $64, %rcx
    jge .Lchkl_meta
    movq %rcx, %r8
    shlq $3, %r8
    movq %rdx, %r9
    addq %r8, %r9
    movq 0(%r9), %r10
    cmpq %rdi, %r10
    je .Lfree_bad
    addq $1, %rcx
    jmp .Lchkl_ring
.Lchkl_meta:
    movq 16(%rdi), %rax
    cmpq $5, %rax
    jne .Lfree_bad
    movq 24(%rdi), %rax
    cmpq $1, %rax
    jne .Lfree_bad
    movq 0(%rdi), %rax
    testq %rax, %rax
    jle .Lfree_bad
    ret

# ---------- Retain / Release (JavStr tag=4, JavList tag=5) ----------

.globl jav_rt_retain_val
.type jav_rt_retain_val, @function
jav_rt_retain_val:
    testq %rdi, %rdi
    je .Lcore_ret_done
    cmpq $4, %rsi
    je .Lret_str
    cmpq $5, %rsi
    je jav_rt_list_retain
    ret
.Lret_str:
    movq 0(%rdi), %rax
    movabsq $9223372036854775807, %rcx
    cmpq %rcx, %rax
    je .Lcore_ret_done
    addq $1, %rax
    movq %rax, 0(%rdi)
.Lcore_ret_done:
    ret

.globl jav_rt_release_val
.type jav_rt_release_val, @function
jav_rt_release_val:
    testq %rdi, %rdi
    je .Lcore_rel_done
    cmpq $4, %rsi
    je .Lrel_str
    cmpq $5, %rsi
    je jav_rt_list_release
    ret
.Lrel_str:
    movq 0(%rdi), %rax
    movabsq $9223372036854775807, %rcx
    cmpq %rcx, %rax
    je .Lcore_rel_done
    testq %rax, %rax
    jle .Lcore_rel_done
    subq $1, %rax
    movq %rax, 0(%rdi)
.Lcore_rel_done:
    ret

# Explicit root registration helpers (auditable external root ownership)
.globl jav_core_root_register
.type jav_core_root_register, @function
jav_core_root_register:
    jmp jav_rt_list_retain

.globl jav_core_root_unregister
.type jav_core_root_unregister, @function
jav_core_root_unregister:
    jmp jav_rt_list_release

# ---------- Freestanding Trial-Deletion Cycle Collector (Bacon-Rajan style) ----------
# States (JavGCHeader.gc_state at offset 24):
#   1 = LIVE (idle / unmarked)
#   2 = DYING (being freed)
#   3 = FRONTIER (proven reachable, children not yet expanded)
#   4 = REACHABLE (proven reachable, children expanded)
#   5 = UNREACHABLE (isolated cyclic garbage; will be reclaimed)

.globl jav_core_gc_enable
.type jav_core_gc_enable, @function
jav_core_gc_enable:
    movq $1, jav_core_gc_enabled(%rip)
    ret

.globl jav_core_gc_disable
.type jav_core_gc_disable, @function
jav_core_gc_disable:
    xorq %rax, %rax
    movq %rax, jav_core_gc_enabled(%rip)
    ret

.globl jav_core_gc_set_threshold
.type jav_core_gc_set_threshold, @function
jav_core_gc_set_threshold:
    testq %rdi, %rdi
    jle .Lgcth_done
    movq %rdi, jav_core_gc_threshold(%rip)
.Lgcth_done:
    ret

.globl jav_core_gc_stats
.type jav_core_gc_stats, @function
# jav_core_gc_stats(out_ptr=%rdi) -> total_reclaimed in %rax
# Writes 8 int64 fields if out_ptr != 0:
#   0: collections, 8: last_examined, 16: last_candidates, 24: last_reachable,
#   32: last_cyclic, 40: total_reclaimed, 48: total_bytes_reclaimed, 56: last_duration_ns
jav_core_gc_stats:
    testq %rdi, %rdi
    je .Lgcst_ret
    movq jav_core_gc_collections(%rip), %rax
    movq %rax, 0(%rdi)
    movq jav_core_gc_last_examined(%rip), %rax
    movq %rax, 8(%rdi)
    movq jav_core_gc_last_candidates(%rip), %rax
    movq %rax, 16(%rdi)
    movq jav_core_gc_last_reachable(%rip), %rax
    movq %rax, 24(%rdi)
    movq jav_core_gc_last_cyclic(%rip), %rax
    movq %rax, 32(%rdi)
    movq jav_core_gc_total_reclaimed(%rip), %rax
    movq %rax, 40(%rdi)
    movq jav_core_gc_total_bytes_reclaimed(%rip), %rax
    movq %rax, 48(%rdi)
    movq jav_core_gc_last_duration_ns(%rip), %rax
    movq %rax, 56(%rdi)
.Lgcst_ret:
    movq jav_core_gc_total_reclaimed(%rip), %rax
    ret

.globl jav_core_gc_collect
.type jav_core_gc_collect, @function
jav_core_gc_collect:
    # Check enabled & re-entrancy guard
    movq jav_core_gc_enabled(%rip), %rax
    testq %rax, %rax
    je .Lgc_noop
    movq jav_core_gc_in_progress(%rip), %rax
    testq %rax, %rax
    jne .Lgc_noop
    movq jav_core_gc_head(%rip), %rax
    testq %rax, %rax
    je .Lgc_noop

    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    pushq %r13
    pushq %r14
    pushq %r15

    movq $1, jav_core_gc_in_progress(%rip)
    xorq %rax, %rax
    movq %rax, jav_core_gc_rel_pending(%rip)

    # Record start time (SYS_clock_gettime = 228, CLOCK_MONOTONIC = 1)
    movq $1, %rdi
    leaq jav_core_gc_ts_start(%rip), %rsi
    movq $228, %rax
    syscall

    # Phase 1: initialize gc_refs = refcount, gc_state = 1, count examined
    xorq %r12, %r12         # examined = 0
    movq jav_core_gc_head(%rip), %rbx
.Lgc_p1:
    testq %rbx, %rbx
    je .Lgc_p2_init
    movq 0(%rbx), %rax      # refcount
    movq %rax, 8(%rbx)      # gc_refs = refcount
    movq $1, 24(%rbx)       # gc_state = 1 (LIVE / unmarked)
    addq $1, %r12
    movq 40(%rbx), %rbx
    jmp .Lgc_p1

    # Phase 2: subtract internal JAV_TAG_LIST edges
.Lgc_p2_init:
    movq jav_core_gc_head(%rip), %rbx
.Lgc_p2_node:
    testq %rbx, %rbx
    je .Lgc_p3_seed
    xorq %r13, %r13         # i = 0
.Lgc_p2_item:
    movq 48(%rbx), %rax     # length
    cmpq %rax, %r13
    jge .Lgc_p2_next
    movq 64(%rbx), %rcx     # items
    movq %r13, %rdx
    shlq $4, %rdx
    addq %rdx, %rcx
    movq 0(%rcx), %rax      # tag
    cmpq $5, %rax
    jne .Lgc_p2_inext
    movq 8(%rcx), %rdx      # child JavList*
    testq %rdx, %rdx
    je .Lgc_p2_inext
    movq 8(%rdx), %rax      # child->gc_refs
    subq $1, %rax
    movq %rax, 8(%rdx)
.Lgc_p2_inext:
    addq $1, %r13
    jmp .Lgc_p2_item
.Lgc_p2_next:
    movq 40(%rbx), %rbx
    jmp .Lgc_p2_node

    # Phase 3a: validate gc_refs >= 0, count candidates (gc_refs == 0), seed FRONTIER (gc_refs > 0)
.Lgc_p3_seed:
    xorq %r14, %r14         # candidates = 0
    movq jav_core_gc_head(%rip), %rbx
.Lgc_p3s_loop:
    testq %rbx, %rbx
    je .Lgc_p3_prop
    movq 8(%rbx), %rax      # gc_refs
    testq %rax, %rax
    js .Lgc_bad_ref
    jne .Lgc_p3s_root
    addq $1, %r14           # gc_refs == 0 -> candidate
    jmp .Lgc_p3s_next
.Lgc_p3s_root:
    movq $3, 24(%rbx)       # FRONTIER
.Lgc_p3s_next:
    movq 40(%rbx), %rbx
    jmp .Lgc_p3s_loop

    # Phase 3b: iterative O(1)-stack fixed-point reachability propagation
.Lgc_p3_prop:
    xorq %r15, %r15         # changed = 0
    movq jav_core_gc_head(%rip), %rbx
.Lgc_p3p_node:
    testq %rbx, %rbx
    je .Lgc_p3_check
    movq 24(%rbx), %rax
    cmpq $3, %rax           # FRONTIER?
    jne .Lgc_p3p_next
    movq $4, 24(%rbx)       # mark REACHABLE (expanded)
    xorq %r13, %r13
.Lgc_p3p_item:
    movq 48(%rbx), %rax
    cmpq %rax, %r13
    jge .Lgc_p3p_next
    movq 64(%rbx), %rcx
    movq %r13, %rdx
    shlq $4, %rdx
    addq %rdx, %rcx
    movq 0(%rcx), %rax
    cmpq $5, %rax
    jne .Lgc_p3p_inext
    movq 8(%rcx), %rdx      # child
    testq %rdx, %rdx
    je .Lgc_p3p_inext
    movq 24(%rdx), %rax
    cmpq $1, %rax           # unmarked?
    jne .Lgc_p3p_inext
    movq $3, 24(%rdx)       # push to FRONTIER
    movq $1, %r15           # changed = 1
.Lgc_p3p_inext:
    addq $1, %r13
    jmp .Lgc_p3p_item
.Lgc_p3p_next:
    movq 40(%rbx), %rbx
    jmp .Lgc_p3p_node
.Lgc_p3_check:
    testq %r15, %r15
    jne .Lgc_p3_prop

    # Save examined & candidates; count reachable (4) vs unreachable cyclic (1 -> 5)
    movq %r12, jav_core_gc_last_examined(%rip)
    movq %r14, jav_core_gc_last_candidates(%rip)
    xorq %r12, %r12         # reachable = 0
    xorq %r14, %r14         # cyclic = 0
    movq jav_core_gc_head(%rip), %rbx
.Lgc_classify:
    testq %rbx, %rbx
    je .Lgc_p4a_init
    movq 24(%rbx), %rax
    cmpq $4, %rax
    jne .Lgc_cls_unreach
    addq $1, %r12
    jmp .Lgc_cls_next
.Lgc_cls_unreach:
    movq $5, 24(%rbx)       # UNREACHABLE
    addq $1, %r14
.Lgc_cls_next:
    movq 40(%rbx), %rbx
    jmp .Lgc_classify

    # Phase 4a: sever edges from unreachable nodes (5) and release non-list children
.Lgc_p4a_init:
    movq %r12, jav_core_gc_last_reachable(%rip)
    movq %r14, jav_core_gc_last_cyclic(%rip)
    movq jav_core_gc_head(%rip), %rbx
.Lgc_p4a_node:
    testq %rbx, %rbx
    je .Lgc_p4b_init
    movq 24(%rbx), %rax
    cmpq $5, %rax
    jne .Lgc_p4a_next
    xorq %r13, %r13
.Lgc_p4a_item:
    movq 48(%rbx), %rax
    cmpq %rax, %r13
    jge .Lgc_p4a_clear_len
    movq 64(%rbx), %rcx
    movq %r13, %rdx
    shlq $4, %rdx
    addq %rdx, %rcx
    movq 0(%rcx), %rsi      # tag
    movq 8(%rcx), %rdi      # bits
    # Zero slot first (no stale pointer during traversal/teardown)
    xorq %rdx, %rdx
    movq %rdx, 0(%rcx)
    movq %rdx, 8(%rcx)
    cmpq $5, %rsi
    jne .Lgc_p4a_nonlist
    # If unreachable node pointed to a REACHABLE (4) list, decrement its refcount!
    testq %rdi, %rdi
    je .Lgc_p4a_inext
    movq 24(%rdi), %rax
    cmpq $4, %rax
    jne .Lgc_p4a_inext
    movq 0(%rdi), %rax
    testq %rax, %rax
    jle .Lgc_bad_ref
    subq $1, %rax
    movq %rax, 0(%rdi)
    jmp .Lgc_p4a_inext
.Lgc_p4a_nonlist:
    call jav_rt_release_val
.Lgc_p4a_inext:
    addq $1, %r13
    jmp .Lgc_p4a_item
.Lgc_p4a_clear_len:
    xorq %rax, %rax
    movq %rax, 48(%rbx)
.Lgc_p4a_next:
    movq 40(%rbx), %rbx
    jmp .Lgc_p4a_node

    # Phase 4b: restore reachable nodes (4 -> 1), unlink & free unreachable nodes (5)
.Lgc_p4b_init:
    xorq %r14, %r14         # reclaimed_objects = 0
    xorq %r15, %r15         # reclaimed_bytes = 0
    movq jav_core_gc_head(%rip), %rbx
.Lgc_p4b_node:
    testq %rbx, %rbx
    je .Lgc_finish
    movq 40(%rbx), %r12     # save next BEFORE unlinking/freeing!
    movq 24(%rbx), %rax
    cmpq $5, %rax
    je .Lgc_p4b_free
    # Survivor: restore LIVE state
    movq $1, 24(%rbx)
    xorq %rax, %rax
    movq %rax, 8(%rbx)
    movq %r12, %rbx
    jmp .Lgc_p4b_node
.Lgc_p4b_free:
    movq $2, 24(%rbx)       # DYING
    movq %rbx, %rdi
    call .Lgc_unlink
    # Accumulate mapped bytes for items and JavList header
    movq 64(%rbx), %rdi
    subq $16, %rdi
    movq 8(%rdi), %rax
    addq %rax, %r15
    movq %rbx, %rdi
    subq $16, %rdi
    movq 8(%rdi), %rax
    addq %rax, %r15
    # Free items, then JavList
    movq 64(%rbx), %rdi
    call jav_core_free
    movq %rbx, %rdi
    call jav_core_free
    addq $1, %r14
    movq %r12, %rbx
    jmp .Lgc_p4b_node

.Lgc_finish:
    # Record end time
    movq $1, %rdi
    leaq jav_core_gc_ts_end(%rip), %rsi
    movq $228, %rax
    syscall
    # duration_ns = (end.sec - start.sec)*1e9 + (end.nsec - start.nsec)
    leaq jav_core_gc_ts_start(%rip), %rcx
    leaq jav_core_gc_ts_end(%rip), %rdx
    movq 0(%rdx), %rax
    movq 0(%rcx), %r9
    subq %r9, %rax
    movq $1000000000, %r8
    imulq %r8, %rax
    movq 8(%rdx), %r9
    addq %r9, %rax
    movq 8(%rcx), %r9
    subq %r9, %rax
    movq %rax, jav_core_gc_last_duration_ns(%rip)

    movq jav_core_gc_collections(%rip), %rax
    addq $1, %rax
    movq %rax, jav_core_gc_collections(%rip)
    movq jav_core_gc_total_reclaimed(%rip), %rax
    addq %r14, %rax
    movq %rax, jav_core_gc_total_reclaimed(%rip)
    movq jav_core_gc_total_bytes_reclaimed(%rip), %rax
    addq %r15, %rax
    movq %rax, jav_core_gc_total_bytes_reclaimed(%rip)

    xorq %rax, %rax
    movq %rax, jav_core_gc_in_progress(%rip)
    movq %r14, %rax         # return reclaimed count

    popq %r15
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret

.Lgc_noop:
    xorq %rax, %rax
    ret

.Lgc_bad_ref:
    xorq %rax, %rax
    movq %rax, jav_core_gc_in_progress(%rip)
    leaq .Lerr_gcref(%rip), %rdi
    movq $37, %rsi
    jmp .Lcore_die

# ---------- Native List ABI v9 ----------
# JavList (72 bytes):
#   0: refcount, 8: gc_refs, 16: gc_kind(5), 24: gc_state(1=live,2=dying,3..5=gc)
#   32: gc_prev, 40: gc_next, 48: length, 56: capacity, 64: items (JavBox*)

.globl jav_rt_list_new
.type jav_rt_list_new, @function
jav_rt_list_new:
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    movq %rdi, %r12         # requested capacity
    cmpq $4, %r12
    jge .Llnew_cap_ok
    movq $4, %r12
.Llnew_cap_ok:
    movabsq $16777216, %rax
    cmpq %rax, %r12
    jg .Lalloc_oom
    movq $72, %rdi
    call jav_core_alloc
    movq %rax, %rbx         # %rbx = JavList*
    movq $1, 0(%rbx)        # refcount = 1
    xorq %rax, %rax
    movq %rax, 8(%rbx)      # gc_refs = 0
    movq $5, 16(%rbx)       # gc_kind = JAV_TAG_LIST
    movq $1, 24(%rbx)       # gc_state = 1 (live)
    movq %rax, 32(%rbx)     # gc_prev = NULL
    # Insert at head of intrusive doubly-linked list
    movq jav_core_gc_head(%rip), %rcx
    movq %rcx, 40(%rbx)     # gc_next = old_head
    testq %rcx, %rcx
    je .Llnew_head_ok
    movq %rbx, 32(%rcx)     # old_head->prev = self
.Llnew_head_ok:
    movq %rbx, jav_core_gc_head(%rip)
    movq %rax, 48(%rbx)     # length = 0
    movq %r12, 56(%rbx)     # capacity = %r12
    movq %r12, %rdi
    shlq $4, %rdi           # bytes = capacity * 16
    call jav_core_alloc
    movq %rax, 64(%rbx)     # items = ptr
    movq %rbx, %rax
    popq %r12
    popq %rbx
    popq %rbp
    ret

.globl jav_rt_list_retain
.type jav_rt_list_retain, @function
jav_rt_list_retain:
    testq %rdi, %rdi
    je .Llret_done
    call .Lchk_list_handle
    movq 0(%rdi), %rax
    movabsq $9223372036854775807, %rcx
    cmpq %rcx, %rax
    je .Lalloc_oom
    addq $1, %rax
    movq %rax, 0(%rdi)
    movq %rdi, %rax
.Llret_done:
    ret

.globl jav_rt_list_release
.type jav_rt_list_release, @function
jav_rt_list_release:
    testq %rdi, %rdi
    je .Llrel_done
    call .Lchk_list_handle
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    movq %rdi, %rbx
    movq 0(%rbx), %rax
    subq $1, %rax
    movq %rax, 0(%rbx)
    testq %rax, %rax
    jne .Llrel_nonzero
    # refcount hit 0 -> mark dying, unlink, release elements, free
    movq $2, 24(%rbx)
    movq %rbx, %rdi
    call .Lgc_unlink
    xorq %r12, %r12
.Llrel_loop:
    movq 48(%rbx), %rcx
    cmpq %rcx, %r12
    jge .Llrel_free
    movq 64(%rbx), %rax
    movq %r12, %rdx
    shlq $4, %rdx
    addq %rdx, %rax
    movq 8(%rax), %rdi      # bits
    movq 0(%rax), %rsi      # tag
    xorq %rdx, %rdx
    movq %rdx, 0(%rax)
    movq %rdx, 8(%rax)
    call jav_rt_release_val
    addq $1, %r12
    jmp .Llrel_loop
.Llrel_free:
    movq 64(%rbx), %rdi
    call jav_core_free
    movq %rbx, %rdi
    call jav_core_free
    jmp .Llrel_pop
.Llrel_nonzero:
    # Release left refcount > 0: possible cycle candidate; auto-collect at threshold
    movq jav_core_gc_enabled(%rip), %rax
    testq %rax, %rax
    je .Llrel_pop
    movq jav_core_gc_in_progress(%rip), %rax
    testq %rax, %rax
    jne .Llrel_pop
    movq jav_core_gc_rel_pending(%rip), %rax
    addq $1, %rax
    movq %rax, jav_core_gc_rel_pending(%rip)
    movq jav_core_gc_threshold(%rip), %rcx
    cmpq %rcx, %rax
    jl .Llrel_pop
    call jav_core_gc_collect
.Llrel_pop:
    popq %r12
    popq %rbx
    popq %rbp
.Llrel_done:
    ret

.globl jav_rt_list_len
.type jav_rt_list_len, @function
jav_rt_list_len:
    testq %rdi, %rdi
    je .Llen_zero
    movq 48(%rdi), %rax
    ret
.Llen_zero:
    xorq %rax, %rax
    ret

.globl jav_rt_list_append
.type jav_rt_list_append, @function
# jav_rt_list_append(list=%rdi, bits=%rsi, tag=%rdx)
jav_rt_list_append:
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %rbx         # list
    movq %rsi, %r12         # bits
    movq %rdx, %r13         # tag
    call .Lchk_list_handle
    cmpq $5, %r13
    jne .Lapp_chk_cap
    movq %r12, %rdi
    call .Lchk_list_handle
.Lapp_chk_cap:
    movq 48(%rbx), %rax     # length
    movq 56(%rbx), %rcx     # capacity
    cmpq %rcx, %rax
    jl .Lapp_store
    movq %rcx, %r14
    addq %rcx, %r14
    testq %r14, %r14
    jle .Lalloc_oom
    movabsq $16777216, %rax
    cmpq %rax, %r14
    jg .Lalloc_oom
    movq %r14, %rdi
    shlq $4, %rdi
    call jav_core_alloc
    movq %rax, %rdi         # new_items
    movq 64(%rbx), %rsi     # old_items
    xorq %rcx, %rcx
.Lapp_copy:
    movq 48(%rbx), %rax
    cmpq %rax, %rcx
    jge .Lapp_copied
    movq %rcx, %rdx
    shlq $4, %rdx
    movq %rsi, %r8
    addq %rdx, %r8
    movq %rdi, %r9
    addq %rdx, %r9
    movq 0(%r8), %rax
    movq %rax, 0(%r9)
    movq 8(%r8), %rax
    movq %rax, 8(%r9)
    addq $1, %rcx
    jmp .Lapp_copy
.Lapp_copied:
    pushq %rdi
    subq $8, %rsp
    movq 64(%rbx), %rdi
    call jav_core_free
    addq $8, %rsp
    popq %rdi
    movq %rdi, 64(%rbx)
    movq %r14, 56(%rbx)
.Lapp_store:
    movq %r12, %rdi
    movq %r13, %rsi
    call jav_rt_retain_val
    movq 48(%rbx), %rax
    movq 64(%rbx), %rcx
    movq %rax, %rdx
    shlq $4, %rdx
    addq %rdx, %rcx
    movq %r13, 0(%rcx)      # tag
    movq %r12, 8(%rcx)      # bits
    addq $1, %rax
    movq %rax, 48(%rbx)
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret

.globl jav_rt_list_get
.type jav_rt_list_get, @function
# jav_rt_list_get(list=%rdi, index=%rsi, expected_tag=%rdx, file=%rcx, line=%r8) -> bits
jav_rt_list_get:
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    movq %rsi, %r12
    call .Lchk_list_handle
    movq %r12, %rsi
    movq 48(%rdi), %rax     # len
    testq %rsi, %rsi
    jge .Llget_chk
    addq %rax, %rsi         # negative index
.Llget_chk:
    testq %rsi, %rsi
    jl .Llget_oob
    cmpq %rax, %rsi
    jge .Llget_oob
    movq 64(%rdi), %rcx
    shlq $4, %rsi
    addq %rsi, %rcx
    movq 8(%rcx), %rbx      # bits
    movq 0(%rcx), %rsi      # actual tag
    movq %rbx, %rdi
    call jav_rt_retain_val
    movq %rbx, %rax
    popq %r12
    popq %rbx
    popq %rbp
    ret
.Llget_oob:
    leaq .Lerr_oob(%rip), %rdi
    movq $32, %rsi
    jmp .Lcore_die

.globl jav_rt_list_set
.type jav_rt_list_set, @function
# jav_rt_list_set(list=%rdi, index=%rsi, bits=%rdx, tag=%rcx, file=%r8, line=%r9)
jav_rt_list_set:
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %rbx         # list
    movq %rdx, %r12         # new bits
    movq %rcx, %r13         # new tag
    pushq %rsi
    call .Lchk_list_handle
    cmpq $5, %r13
    jne .Llset_nc
    movq %r12, %rdi
    call .Lchk_list_handle
.Llset_nc:
    popq %rsi
    movq 48(%rbx), %rax
    testq %rsi, %rsi
    jge .Llset_chk
    addq %rax, %rsi
.Llset_chk:
    testq %rsi, %rsi
    jl .Llget_oob
    cmpq %rax, %rsi
    jge .Llget_oob
    movq 64(%rbx), %r14
    shlq $4, %rsi
    addq %rsi, %r14         # &items[idx]
    movq %r12, %rdi
    movq %r13, %rsi
    call jav_rt_retain_val
    movq 8(%r14), %rdi      # old bits
    movq 0(%r14), %rsi      # old tag
    movq %r13, 0(%r14)
    movq %r12, 8(%r14)
    call jav_rt_release_val
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret

.globl jav_rt_list_pop
.type jav_rt_list_pop, @function
jav_rt_list_pop:
    call .Lchk_list_handle
    movq 48(%rdi), %rax
    testq %rax, %rax
    jle .Llpop_empty
    subq $1, %rax
    movq %rax, 48(%rdi)
    movq 64(%rdi), %rcx
    shlq $4, %rax
    addq %rax, %rcx
    movq 8(%rcx), %rax
    xorq %rdx, %rdx
    movq %rdx, 0(%rcx)
    movq %rdx, 8(%rcx)
    ret
.Llpop_empty:
    leaq .Lerr_empty(%rip), %rdi
    movq $34, %rsi
    jmp .Lcore_die

.globl jav_rt_list_clear
.type jav_rt_list_clear, @function
jav_rt_list_clear:
    call .Lchk_list_handle
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    movq %rdi, %rbx
    xorq %r12, %r12
.Llclr_loop:
    movq 48(%rbx), %rcx
    cmpq %rcx, %r12
    jge .Llclr_done
    movq 64(%rbx), %rax
    movq %r12, %rdx
    shlq $4, %rdx
    addq %rdx, %rax
    movq 8(%rax), %rdi
    movq 0(%rax), %rsi
    xorq %rdx, %rdx
    movq %rdx, 0(%rax)
    movq %rdx, 8(%rax)
    call jav_rt_release_val
    addq $1, %r12
    jmp .Llclr_loop
.Llclr_done:
    xorq %rax, %rax
    movq %rax, 48(%rbx)
    popq %r12
    popq %rbx
    popq %rbp
    ret

# ---------- Printing (none, bool, i64, JavStr*, cycle-aware JavList*) ----------

.globl jav_rt_show_nl
.type jav_rt_show_nl, @function
jav_rt_show_nl:
    movq $1, %rdi
    leaq .Lcore_nl(%rip), %rsi
    movq $1, %rdx
    movq $1, %rax
    syscall
    ret

.globl jav_rt_show_item
.type jav_rt_show_item, @function
jav_rt_show_item:
    pushq %rbp
    movq %rsp, %rbp
    subq $48, %rsp

    cmpq $0, %rsi
    je .Lshow_none
    cmpq $1, %rsi
    je .Lshow_bool
    cmpq $2, %rsi
    je .Lshow_i64
    cmpq $4, %rsi
    je .Lshow_str
    cmpq $5, %rsi
    je .Lshow_list
    jmp .Lshow_done

.Lshow_none:
    movq $1, %rdi
    leaq .Lcore_nothing(%rip), %rsi
    movq $7, %rdx
    movq $1, %rax
    syscall
    jmp .Lshow_done

.Lshow_bool:
    testq %rdi, %rdi
    je .Lshow_false
    movq $1, %rdi
    leaq .Lcore_true(%rip), %rsi
    movq $4, %rdx
    movq $1, %rax
    syscall
    jmp .Lshow_done
.Lshow_false:
    movq $1, %rdi
    leaq .Lcore_false(%rip), %rsi
    movq $5, %rdx
    movq $1, %rax
    syscall
    jmp .Lshow_done

.Lshow_str:
    testq %rdi, %rdi
    je .Lshow_none
    movq 8(%rdi), %rdx
    movq 16(%rdi), %rsi
    movq $1, %rdi
    movq $1, %rax
    syscall
    jmp .Lshow_done

.Lshow_list:
    # Cycle-aware display: if ptr is already on jav_core_show_stack or depth >= 64, print "[...]"
    movq jav_core_show_depth(%rip), %rax
    cmpq $64, %rax
    jge .Lshow_ellipsis
    leaq jav_core_show_stack(%rip), %rdx
    xorq %rcx, %rcx
.Lshl_chk:
    cmpq %rax, %rcx
    jge .Lshl_push
    movq %rcx, %r8
    shlq $3, %r8
    movq %rdx, %r9
    addq %r8, %r9
    movq 0(%r9), %r10
    cmpq %rdi, %r10
    je .Lshow_ellipsis
    addq $1, %rcx
    jmp .Lshl_chk
.Lshow_ellipsis:
    movq $1, %rdi
    leaq .Lcore_ellipsis(%rip), %rsi
    movq $5, %rdx
    movq $1, %rax
    syscall
    jmp .Lshow_done
.Lshl_push:
    movq %rax, %r8
    shlq $3, %r8
    addq %r8, %rdx
    movq %rdi, 0(%rdx)
    addq $1, %rax
    movq %rax, jav_core_show_depth(%rip)
    pushq %rbx
    pushq %r12
    movq %rdi, %rbx
    movq $1, %rdi
    leaq .Lcore_lbrack(%rip), %rsi
    movq $1, %rdx
    movq $1, %rax
    syscall
    xorq %r12, %r12
.Lshl_loop:
    movq 48(%rbx), %rcx
    cmpq %rcx, %r12
    jge .Lshl_end
    testq %r12, %r12
    je .Lshl_item
    movq $1, %rdi
    leaq .Lcore_comma_sp(%rip), %rsi
    movq $2, %rdx
    movq $1, %rax
    syscall
.Lshl_item:
    movq 64(%rbx), %rax
    movq %r12, %rdx
    shlq $4, %rdx
    addq %rdx, %rax
    movq 8(%rax), %rdi
    movq 0(%rax), %rsi
    cmpq $4, %rsi
    jne .Lshl_plain
    pushq %rdi
    pushq %rsi
    movq $1, %rdi
    leaq .Lcore_squote(%rip), %rsi
    movq $1, %rdx
    movq $1, %rax
    syscall
    popq %rsi
    popq %rdi
    call jav_rt_show_item
    movq $1, %rdi
    leaq .Lcore_squote(%rip), %rsi
    movq $1, %rdx
    movq $1, %rax
    syscall
    jmp .Lshl_next
.Lshl_plain:
    call jav_rt_show_item
.Lshl_next:
    addq $1, %r12
    jmp .Lshl_loop
.Lshl_end:
    movq $1, %rdi
    leaq .Lcore_rbrack(%rip), %rsi
    movq $1, %rdx
    movq $1, %rax
    syscall
    popq %r12
    popq %rbx
    movq jav_core_show_depth(%rip), %rax
    subq $1, %rax
    movq %rax, jav_core_show_depth(%rip)
    jmp .Lshow_done

.Lshow_i64:
    movq %rdi, %rax
    xorq %r10, %r10
    testq %rax, %rax
    jns .Lfmt_pos
    movq $1, %r10
    negq %rax
.Lfmt_pos:
    movq %rbp, %r9
    movq $10, %r8
.Lfmt_loop:
    xorq %rdx, %rdx
    idivq %r8
    addq $48, %rdx
    subq $1, %r9
    movq %rdx, %rcx
    movb %cl, 0(%r9)
    testq %rax, %rax
    jne .Lfmt_loop
    testq %r10, %r10
    je .Lfmt_emit
    subq $1, %r9
    movq $45, %rcx
    movb %cl, 0(%r9)
.Lfmt_emit:
    movq %rbp, %rdx
    subq %r9, %rdx
    movq %r9, %rsi
    movq $1, %rdi
    movq $1, %rax
    syscall

.Lshow_done:
    movq %rbp, %rsp
    popq %rbp
    ret
