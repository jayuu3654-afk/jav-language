# JAV v2.2.1 Freestanding Linux x86-64 Core Runtime (ABI v9-compatible)
# Assembled ONLY by JAV's custom x86-64 assembler (ZERO GCC, ZERO GNU as/ld, ZERO libc).
#
# Single-threaded freestanding runtime (atomic refcounting deferred; documented).
# Supports:
#   - _start -> main -> Linux exit(rc)
#   - mmap (syscall 9) / munmap (syscall 11) managed allocator with header magic,
#     alignment/low-pointer validation, munmap error check, and bounded 64-slot freed ring
#   - JavStr ARC retain/release (immortal refcount = 0x7fffffffffffffff)
#   - JavList ABI v9: new, retain, release, append, get, set, pop, len, clear, show
#     with dynamic capacity growth, overflow & bounds checking, refcount overflow guard,
#     handle validation, direct + bounded indirect (depth 64) cycle rejection,
#     and show recursion depth limit (64)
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
.Lerr_oob:
    .byte 69, 114, 114, 111, 114, 58, 32, 108, 105, 115, 116, 32, 105, 110, 100, 101, 120, 32, 111, 117, 116, 32, 111, 102, 32, 98, 111, 117, 110, 100, 115, 10
.Lerr_cycle:
    .byte 69, 114, 114, 111, 114, 58, 32, 99, 121, 99, 108, 105, 99, 32, 108, 105, 115, 116, 32, 114, 101, 102, 101, 114, 101, 110, 99, 101, 32, 110, 111, 116, 32, 115, 117, 112, 112, 111, 114, 116, 101, 100, 32, 105, 110, 32, 110, 97, 116, 105, 118, 101, 45, 99, 111, 114, 101, 10
.Lerr_empty:
    .byte 69, 114, 114, 111, 114, 58, 32, 99, 97, 110, 110, 111, 116, 32, 112, 111, 112, 32, 102, 114, 111, 109, 32, 101, 109, 112, 116, 121, 32, 108, 105, 115, 116, 10
.Lerr_oom:
    .byte 69, 114, 114, 111, 114, 58, 32, 111, 117, 116, 32, 111, 102, 32, 109, 101, 109, 111, 114, 121, 10
.Lerr_dblfree:
    .byte 69, 114, 114, 111, 114, 58, 32, 100, 111, 117, 98, 108, 101, 32, 114, 101, 108, 101, 97, 115, 101, 32, 111, 114, 32, 105, 110, 118, 97, 108, 105, 100, 32, 104, 97, 110, 100, 108, 101, 10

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
    .zero 512               # 64 recently-freed pointers (double-free guard)
.globl jav_core_freed_idx
jav_core_freed_idx:
    .zero 8
.globl jav_core_show_depth
jav_core_show_depth:
    .zero 8

.text
.globl _start
.type _start, @function
_start:
    xorq %rbp, %rbp
    andq $-16, %rsp
    call main
    movq %rax, %rdi
    movq $60, %rax
    syscall

.globl jav_rt_init
.type jav_rt_init, @function
jav_rt_init:
    ret

.globl jav_rt_shutdown
.type jav_rt_shutdown, @function
jav_rt_shutdown:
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
    # Update stats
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
    # Validate low/null-page and 16-byte alignment before dereferencing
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
    # Validate page-rounded mapped_size >= 4096 and <= 256 MiB + 4096
    cmpq $4096, %rsi
    jb .Lfree_bad
    movq %rsi, %rcx
    andq $4095, %rcx
    jne .Lfree_bad
    movabsq $268439552, %rcx
    cmpq %rcx, %rsi
    jg .Lfree_bad
    # Clear magic to catch double free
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

# Internal handle validator for JavList*: checks alignment, low pointer,
# bounded 64-slot freed ring, gc_kind == 5, gc_state == 1, refcount > 0.
# Clobbers %rax, %rcx, %rdx, %r8, %r9, %r10. Preserves %rdi.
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

.globl jav_core_mmap
.type jav_core_mmap, @function
jav_core_mmap:
    jmp jav_core_alloc

.globl jav_core_munmap
.type jav_core_munmap, @function
jav_core_munmap:
    jmp jav_core_free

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

# ---------- Native List ABI v9 ----------
# JavList (72 bytes):
#   0: refcount, 8: gc_refs, 16: gc_kind(5), 24: gc_state(1=live,2=dying)
#   32: gc_prev(0), 40: gc_next(0), 48: length, 56: capacity, 64: items (JavBox*)
# JavBox (16 bytes):
#   0: tag, 8: bits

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
    # Overflow guard: max 16,777,216 elements (16,777,216 * 16 = 256 MiB)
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
    movq %rax, 32(%rbx)     # gc_prev = 0
    movq %rax, 40(%rbx)     # gc_next = 0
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
    jne .Llrel_pop
    # Mark dying (prevents re-entrant double free)
    movq $2, 24(%rbx)
    # Release all elements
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
    call jav_rt_release_val
    addq $1, %r12
    jmp .Llrel_loop
.Llrel_free:
    movq 64(%rbx), %rdi
    call jav_core_free
    movq %rbx, %rdi
    call jav_core_free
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

# Internal bounded DFS cycle detector:
# .Llist_contains(node=%rdi, target=%rsi, depth=%rdx) -> %rax (1 if reachable or depth >= 64)
.Llist_contains:
    cmpq %rsi, %rdi
    je .Lcyc_yes
    cmpq $64, %rdx
    jge .Lcyc_yes
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %rbx         # node
    movq %rsi, %r12         # target
    movq %rdx, %r13         # depth
    xorq %r14, %r14         # i = 0
.Lcyc_loop:
    movq 48(%rbx), %rax     # node->length
    cmpq %rax, %r14
    jge .Lcyc_no
    movq 64(%rbx), %rcx     # node->items
    movq %r14, %rdx
    shlq $4, %rdx
    addq %rdx, %rcx
    movq 0(%rcx), %rax      # item.tag
    cmpq $5, %rax
    jne .Lcyc_next
    movq 8(%rcx), %rdi      # child list
    movq %r12, %rsi         # target
    movq %r13, %rdx
    addq $1, %rdx           # depth + 1
    call .Llist_contains
    testq %rax, %rax
    jne .Lcyc_found
.Lcyc_next:
    addq $1, %r14
    jmp .Lcyc_loop
.Lcyc_found:
    movq $1, %rax
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret
.Lcyc_no:
    xorq %rax, %rax
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret
.Lcyc_yes:
    movq $1, %rax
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
    # Cycle guard: reject direct and bounded indirect (depth 64) cycles
    cmpq $5, %r13
    jne .Lapp_nocycle
    cmpq %rbx, %r12
    je .Lapp_cycle_err
    movq %r12, %rdi
    call .Lchk_list_handle
    movq %r12, %rdi
    movq %rbx, %rsi
    xorq %rdx, %rdx
    call .Llist_contains
    testq %rax, %rax
    jne .Lapp_cycle_err
.Lapp_nocycle:
    movq 48(%rbx), %rax     # length
    movq 56(%rbx), %rcx     # capacity
    cmpq %rcx, %rax
    jl .Lapp_store
    # Grow capacity * 2 with overflow guard (max 16,777,216 elements)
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
.Lapp_cycle_err:
    leaq .Lerr_cycle(%rip), %rdi
    movq $57, %rsi
    jmp .Lcore_die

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
    # Cycle guard: reject direct and bounded indirect (depth 64) cycles
    cmpq $5, %r13
    jne .Llset_nc
    cmpq %rbx, %r12
    je .Lapp_cycle_err
    movq %r12, %rdi
    call .Lchk_list_handle
    movq %r12, %rdi
    movq %rbx, %rsi
    xorq %rdx, %rdx
    call .Llist_contains
    testq %rax, %rax
    jne .Lapp_cycle_err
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
    call jav_rt_release_val
    movq %r13, 0(%r14)
    movq %r12, 8(%r14)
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
    # Clear popped slot to avoid stale pointers in unused tail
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

# ---------- Printing (none, bool, i64, JavStr*, JavList*) ----------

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
    movq jav_core_show_depth(%rip), %rax
    cmpq $64, %rax
    jge .Lapp_cycle_err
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
