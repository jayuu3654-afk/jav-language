# JAV v2.1.0 Freestanding Linux x86-64 Core Runtime (ABI v9-compatible)
# Assembled ONLY by JAV's custom x86-64 assembler (ZERO GCC, ZERO GNU as/ld, ZERO libc).
#
# Supported core types/ops:
#   - _start -> main -> Linux exit(rc)
#   - mmap (syscall 9) / munmap (syscall 11) allocator helpers
#   - write(1, buf, len) stdout printing for none, bool, i64, JavStr*
#   - JavStr ARC retain/release (immortal refcount = 0x7fffffffffffffff)
#   - Exception state stub (jav_rt_exc_has = 0 in freestanding core profile)

.rodata
.Lcore_true:
    .byte 116, 114, 117, 101
.Lcore_false:
    .byte 102, 97, 108, 115, 101
.Lcore_nothing:
    .byte 110, 111, 116, 104, 105, 110, 103
.Lcore_nl:
    .byte 10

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

.globl jav_core_mmap
.type jav_core_mmap, @function
# jav_core_mmap(size) -> ptr (or 0 on failure)
jav_core_mmap:
    movq %rdi, %rsi         # length = size
    xorq %rdi, %rdi         # addr = NULL
    movq $3, %rdx           # PROT_READ | PROT_WRITE
    movq $34, %r10          # MAP_PRIVATE | MAP_ANONYMOUS
    movq $-1, %r8           # fd = -1
    xorq %r9, %r9           # offset = 0
    movq $9, %rax           # SYS_mmap
    syscall
    testq %rax, %rax
    jns .Lcore_mmap_ok
    xorq %rax, %rax
.Lcore_mmap_ok:
    ret

.globl jav_core_munmap
.type jav_core_munmap, @function
# jav_core_munmap(ptr, size) -> 0 on success
jav_core_munmap:
    movq $11, %rax          # SYS_munmap
    syscall
    ret

.globl jav_rt_retain_val
.type jav_rt_retain_val, @function
jav_rt_retain_val:
    # rdi = val_bits, rsi = tag
    cmpq $4, %rsi
    jne .Lcore_ret_done
    testq %rdi, %rdi
    je .Lcore_ret_done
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
    # rdi = val_bits, rsi = tag
    cmpq $4, %rsi
    jne .Lcore_rel_done
    testq %rdi, %rdi
    je .Lcore_rel_done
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
# jav_rt_show_item(val_bits=%rdi, tag=%rsi)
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
    movq 8(%rdi), %rdx      # length
    movq 16(%rdi), %rsi     # data ptr
    movq $1, %rdi           # fd = stdout
    movq $1, %rax           # SYS_write
    syscall
    jmp .Lshow_done

.Lshow_i64:
    # Convert signed int64 in %rdi to decimal ASCII in -48(%rbp)..-1(%rbp)
    movq %rdi, %rax
    xorq %r10, %r10         # neg flag = 0
    testq %rax, %rax
    jns .Lfmt_pos
    movq $1, %r10
    negq %rax
.Lfmt_pos:
    movq %rbp, %r9          # end ptr = %rbp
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
    subq %r9, %rdx          # len = end - cur
    movq %r9, %rsi          # buf = cur
    movq $1, %rdi           # fd = stdout
    movq $1, %rax           # SYS_write
    syscall

.Lshow_done:
    movq %rbp, %rsp
    popq %rbp
    ret
