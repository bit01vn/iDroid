// SPDX-License-Identifier: GPL-3.0-or-later
// Original fixture: two fork siblings translate then reuse FP/NEON/memory TBs.
.arch armv8.1-a
.global _start
.global fp_block, neon_helper_block, simd_memory_block, simd_store_block, atomic_block
.global scalar_memory_block, simd_compute
.text
_start:
    mov x20, #2
fork_child:
    mov x0, #17                  // clone(SIGCHLD, NULL, ...): independent VM
    mov x1, #0
    mov x2, #0
    mov x3, #0
    mov x4, #0
    mov x8, #220
    svc #0
    cbz x0, child
    tbnz x0, #63, fail
    sub sp, sp, #16
    mov x1, sp
    str wzr, [sp]
    mov x2, #0
    mov x3, #0
    mov x8, #260                 // wait4(child, &status, 0, NULL)
    svc #0
    tbnz x0, #63, fail
    ldr w9, [sp]
    add sp, sp, #16
    cbnz w9, fail
    subs x20, x20, #1
    b.ne fork_child
    mov x0, #1
    adr x1, message
    mov x2, #message_end - message
    mov x8, #64
    svc #0
    cmp x0, #message_end - message
    b.ne fail
    mov x0, #0
    b exit

child:
    adr x19, scratch
    fmov d0, #9.0
    fmov d1, #3.0
    b fp_block
fp_return:
    fmov x10, d1
    cmp x9, x10
    b.ne fail

    movi v0.16b, #0x5a
    movi v1.16b, #0
    b neon_helper_block
neon_return:
    umov x10, v0.d[0]
    cmp x9, x10
    b.ne fail

    movi v0.4s, #7
    str q0, [x19]
    b scalar_memory_block
scalar_return:
    umov x10, v0.d[0]
    cmp x9, x10
    b.ne fail
    b simd_memory_block
simd_return:
    movi v0.4s, #14
    umov x11, v0.d[0]
    cmp x9, x11
    b.ne fail
    cmp x10, x11
    b.ne fail

    mov x9, #5
    str x9, [x19]
    mov x10, #3
    b atomic_block
atomic_return:
    cmp x11, #5
    b.ne fail
    ldr x9, [x19]
    cmp x9, #8
    b.ne fail
    mov x0, #0
    b exit

// Separate aligned entries make trace assertions identify each actual TB.
.balign 128
fp_block:
    fdiv d2, d0, d1
    fmov x9, d2
    b fp_return
.balign 128
neon_helper_block:
    tbl v2.16b, {v0.16b}, v1.16b
    umov x9, v2.d[0]
    b neon_return
.balign 128
scalar_memory_block:
    ldr x9, [x19]
    b scalar_return
.balign 128
simd_memory_block:
    ldr q2, [x19]
    b simd_compute
.balign 128
simd_compute:
    add v2.4s, v2.4s, v2.4s
    b simd_store_block
.balign 128
simd_store_block:
    str q2, [x19]
    b simd_check
simd_check:
    ldp x9, x10, [x19]
    b simd_return
.balign 128
atomic_block:
    ldadd x10, x11, [x19]
    b atomic_return
fail:
    mov x0, #1
exit:
    mov x8, #93
    svc #0
.section .rodata
message:
    .ascii "HELPERS_OK\n"
message_end:
.bss
.balign 16
scratch:
    .skip 16
