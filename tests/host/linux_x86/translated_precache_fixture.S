// SPDX-License-Identifier: GPL-3.0-or-later
.global _start
.global unsupported_conditional
.text
_start:
    mov x7, #31
    add x7, x7, #9
    b 1f
1:  sub x7, x7, #5
    mov x3, #22
    nop
    b 2f
2:  add x3, x3, #13
    b unsupported_conditional
unsupported_conditional:
    yield
    cmp x7, #35
    b.ne fail
    cmp x3, #35
    b.ne fail
    mov x0, #1
    adr x1, message
    mov x2, #3
    mov x8, #64
    svc #0
    mov x0, #0
    mov x8, #93
    svc #0
fail:
    mov x0, #1
    mov x8, #93
    svc #0
.section .rodata
message:
    .ascii "OK\n"
