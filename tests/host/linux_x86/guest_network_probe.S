// SPDX-License-Identifier: GPL-3.0-or-later
// Original Darwin syscall probe. Interface numbers: kernel/gen/trap_names.inc.
// Tests the resolver bridge and TCP443; does not perform TLS or libc resolution.
.text
.global _start
_start:
  adr x0, control
  mov x1, #(control_end-control-1)
  adr x2, addresses
  adr x3, capacity
  adr x4, hostname
  mov x5, #(hostname_end-hostname)
  mov x16, #274
  svc #0x80
  b.cs fail_dns
  adr x8, capacity
  ldr x8, [x8]
  cmp x8, #4
  b.lo fail_dns
  adr x8, addresses
  ldr w8, [x8]
  cbz w8, fail_dns
  mov x0, #1
  adr x1, dns_ok
  mov x2, #(dns_ok_end-dns_ok)
  mov x16, #4
  svc #0x80
  mov x0, #2
  mov x1, #1
  mov x2, #0
  mov x16, #97
  svc #0x80
  b.cs fail_tcp
  mov x19, x0
  adr x1, destination
  adr x8, addresses
  ldr w8, [x8]
  str w8, [x1, #4]
  mov x2, #16
  mov x16, #98
  svc #0x80
  b.cs fail_tcp
  mov x0, #1
  adr x1, tcp_ok
  mov x2, #(tcp_ok_end-tcp_ok)
  mov x16, #4
  svc #0x80
  mov x0, x19
  mov x16, #6
  svc #0x80
  mov x0, #0
  b finish
fail_dns:
  mov x0, #10
  b finish
fail_tcp:
  add x0, x0, #100
finish:
  mov x16, #1
  svc #0x80
control: .asciz "net.idroid.resolve4"
control_end:
hostname: .ascii "example.com."
hostname_end:
dns_ok: .ascii "IDROID_GUEST_RESOLVE4_OK\n"
dns_ok_end:
tcp_ok: .ascii "IDROID_GUEST_TCP443_OK\n"
tcp_ok_end:
.balign 8
capacity: .quad 64
addresses: .zero 64
destination: .byte 16, 2, 1, 187
 .zero 12
