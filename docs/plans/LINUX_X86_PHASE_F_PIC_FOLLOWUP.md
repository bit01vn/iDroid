<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Phase F PIC dispatch follow-up

## Hypothesis and scope

The existing automatic PIC performs the decoded BLR trace, returns to the C
driver, calls a generated target-PC dispatcher, then returns from the decoded
target trace to C. The hypothesis was that this per-iteration C/JIT boundary
cost is material. The isolated follow-up patches the decoded BLR trace's final
host `ret` into a tail transfer to a generated dispatcher. The dispatcher checks
the actual BLR exit tag and LR, compares the actual guest target PC, and jumps to
the existing decoder-generated target trace. A valid uncached target still uses
the existing bounds-checked ADD/RET decoder. The decoded target RET returns to
the original C caller.

This leaves one C-to-JIT entry per iteration instead of two in the old control.
The JSON `call_side_exits` and `return_side_exits` in the fused fixture are
logical decoded BLR/RET event counts; they are not counts of C side exits. The
BLR transition no longer returns to C. Runtime guards and architecture state
checks remain in the generated path.

The test uses the same target selector, C driver, iteration count, and A64 BLR
plus ADD/RET words as the control. It compares native C, QEMU Y translating the
static AArch64 C binary, the existing automatic PIC, and the fused PIC. This is
a **semantic workload comparison**, not a complete lifted A64 loop: target
selection and the outer iteration loop still execute as native C in both PIC
variants. The QEMU result translates that C loop. It cannot establish general
guest or boot speedup.

## Correctness checks

`test_indirect_pic_fused.py` passed with Clang `-O2 -Wall -Wextra -Werror` and
ASan/UBSan on the fused executable (LeakSanitizer disabled). For targets 1, 2,
4, 6, and 16 with capacity 1, 2, 4, or 6, the test compares checksums with the
native and old PIC controls and verifies the iteration/event/cache accounting.
The fused harness also checks these rejection cases before timing:

- An invalid target runs through the bounds-checked fallback, which rejects it
  without changing the post-BLR `GuestState`.
- A mutated LR is rejected by the generated dispatcher without changing its
  input `GuestState`.
- Target bodies and the BLR body are compiled with `lift_a64_trace`; expected
  checksums are not hardcoded into the generated path.

These are fixture checks for the existing narrow supported instruction set.
They do not establish signal/fault recovery, asynchronous interruption
behavior, or full architectural coverage.

## Interleaved measurements

One serial timing run was made after coordinating a clear CPU window. It ran
1,000,000 iterations, five repeats, all target counts 1/2/4/6/16 and capacities
1/2/4/6. Native, QEMU Y, control, and fused runs were adjacent per row; backend
order reversed on alternate repeats. Capacity 4 remains the primary comparable
screen, while all other capacities are retained as exploratory rows. All
checksums matched in every run.

Median wall time in milliseconds; `Y/fused` and `control/fused` are ratios of
the corresponding medians. Fallback counts are from one deterministic run;
every configuration had 1,000,000 host-to-JIT entries in fused mode.

| Targets | Capacity | Control ms | Fused ms | Y / fused | Control / fused | Fused fallback calls |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 8.659 | 5.555 | 3.76x | 1.56x | 1 |
| 1 | 2 | 8.696 | 6.554 | 3.09x | 1.33x | 1 |
| 1 | 4 | 5.216 | 6.490 | 3.11x | 0.80x | 1 |
| 1 | 6 | 8.528 | 5.890 | 3.54x | 1.45x | 1 |
| 2 | 1 | 5.106 | 7.513 | 2.77x | 0.68x | 500,001 |
| 2 | 2 | 9.499 | 5.697 | 3.66x | 1.67x | 2 |
| 2 | 4 | 8.194 | 6.149 | 3.38x | 1.33x | 2 |
| 2 | 6 | 9.475 | 5.799 | 3.54x | 1.63x | 2 |
| 4 | 1 | 6.066 | 6.371 | 3.24x | 0.95x | 750,001 |
| 4 | 2 | 7.159 | 7.643 | 2.68x | 0.94x | 500,002 |
| 4 | 4 | 9.898 | 5.297 | 4.06x | 1.87x | 4 |
| 4 | 6 | 9.898 | 5.793 | 3.57x | 1.71x | 4 |
| 6 | 1 | 5.136 | 5.612 | 3.68x | 0.92x | 812,501 |
| 6 | 2 | 5.853 | 6.696 | 3.15x | 0.87x | 625,002 |
| 6 | 4 | 9.620 | 5.589 | 3.80x | 1.72x | 312,504 |
| 6 | 6 | 9.571 | 5.462 | 3.82x | 1.75x | 6 |
| 16 | 1 | 4.750 | 8.324 | 2.56x | 0.57x | 937,497 |
| 16 | 2 | 7.933 | 8.367 | 2.48x | 0.95x | 874,995 |
| 16 | 4 | 9.448 | 8.268 | 2.48x | 1.14x | 749,994 |
| 16 | 6 | 8.425 | 5.569 | 3.79x | 1.51x | 624,997 |

At capacity 4 the all-hit four-target median improved from 9.898 ms to 5.297
ms (1.87x over the old PIC) and measured 4.06x versus QEMU Y. This is promising
bounded evidence that combining BLR dispatch with the target trace removes
material repeated host-boundary overhead. It does not pass a general indirect
gate by itself: the one-target capacity-4 row regressed against the control
(6.490 vs 5.216 ms), and the 16-target capacity-4 row measured only 2.48x vs Y
with 75% fallback calls. The capacity-4 six-target row also has 31.25% fallback
calls, so its QEMU ratio is not compiled-target throughput. The alternate
capacity-6 16-target row has 62.5% fallback calls and is not a clean all-hit
comparison either.

The raw five samples, min/max, population variance, all capacities, checksums,
accounting, compile/source/binary hashes, order, and UTC/monotonic timestamps
are preserved in `build/phase-f-followup/pic/report.json`. Several rows have
large within-row spread; five short samples do not establish tail behavior or
statistical confidence. Keep the existing G2 general-PIC decision unchanged.

## Provenance and reproduction

- Base HEAD: `d28139a038beb6af4ef1da5168daa2f85506596e`; working tree was dirty
  from the existing Phase F work.
- Host: x86_64 Linux `7.0.0-56-generic`, Intel Core i5-13500 (20 logical CPUs).
- Run window: 2027-01-01 04:15:47.702999 to 04:15:53.855638 UTC.
- Compiler: GCC 13.3.0; host flags `-O2 -Wall -Wextra -Werror`; AArch64 guest
  adds `-static`.
- QEMU Y SHA-256:
  `fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080`.
- Binary SHA-256: native `73b3af95746db01ba920bab27d9171dc4232a08b96ae7470bc5892a50c9026bd`;
  guest `39bff498c704f4f325785859c388dd353bff19ad5239777be7b76429b7297e09`;
  control `752b4248c84ded91cbe2c709ccd3101b9754345555b2d9a16a393aa52120f113`;
  fused `26f7327f1c4350b547a3e3713cbd289d331c6d005ef984100fb1dffc4546f91d`.
- Fused source SHA-256:
  `0b64dda6bbbf184bb24e377c81b7cae0d6ba3ff9f6ebb0044f1ce38588495b0b`.
  The JSON records the hashes for every other input as well.

```sh
python3 tests/host/linux_x86/test_indirect_pic_fused.py
python3 tests/host/linux_x86/bench_indirect_pic_fused.py \
  --iters 1000000 --repeats 5 \
  --json-out build/phase-f-followup/pic/report.json
```

This remains isolated research code. It does not change the shared lifter or
runtime and is not an F2 integration or boot-performance result.
