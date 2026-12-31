/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * Milestone F1 Real-Decoder PoC: Automatic AArch64 -> x86_64 Cross-Block Trace Lifter.
 * Decodes raw AArch64 32-bit machine instructions, inlines across BL/RET boundaries,
 * and emits x86_64 machine code operating on GuestState (rdi = GuestState*).
 */
#define _GNU_SOURCE
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>

typedef struct {
    uint64_t x[32]; /* x0..x30, x31 = sp */
    uint64_t pc;
    uint64_t zf;    /* simplified Z flag for CMP + B.NE / CBZ */
} GuestState;

typedef struct {
    uint8_t *buf;
    size_t len;
    size_t cap;
} X64Buf;

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void u8(X64Buf *e, uint8_t b) { if (e->len < e->cap) e->buf[e->len++] = b; }
static void u32(X64Buf *e, uint32_t v) { for (int i = 0; i < 4; ++i) u8(e, (uint8_t)(v >> (i * 8))); }
static void u64(X64Buf *e, uint64_t v) { for (int i = 0; i < 8; ++i) u8(e, (uint8_t)(v >> (i * 8))); }

static void rex(X64Buf *e, int w, int r, int x, int b) {
    uint8_t v = 0x40 | (w ? 8 : 0) | ((r >> 3) ? 4 : 0) | ((x >> 3) ? 2 : 0) | ((b >> 3) ? 1 : 0);
    if (v != 0x40 || w) u8(e, v);
}

/* [rdi + disp32] load/store helpers (rdi=7) */
static void load_guest_x(X64Buf *e, int xreg, int gidx) {
    rex(e, 1, xreg, 0, 7);
    u8(e, 0x8b);
    u8(e, (uint8_t)(0x87 | ((xreg & 7) << 3))); /* [rdi + disp32] */
    u32(e, (uint32_t)(gidx * 8));
}
static void store_guest_x(X64Buf *e, int gidx, int xreg) {
    rex(e, 1, xreg, 0, 7);
    u8(e, 0x89);
    u8(e, (uint8_t)(0x87 | ((xreg & 7) << 3)));
    u32(e, (uint32_t)(gidx * 8));
}
static void mov_r64_imm64(X64Buf *e, int r, uint64_t imm) {
    rex(e, 1, 0, 0, r); u8(e, (uint8_t)(0xb8 + (r & 7))); u64(e, imm);
}
static void mov_r64_r64(X64Buf *e, int d, int s) {
    rex(e, 1, s, 0, d); u8(e, 0x89); u8(e, (uint8_t)(0xc0 | ((s & 7) << 3) | (d & 7)));
}
static void add_r64_r64(X64Buf *e, int d, int s) {
    rex(e, 1, s, 0, d); u8(e, 0x01); u8(e, (uint8_t)(0xc0 | ((s & 7) << 3) | (d & 7)));
}
static void add_r64_imm32(X64Buf *e, int d, int32_t imm) {
    rex(e, 1, 0, 0, d); u8(e, 0x81); u8(e, (uint8_t)(0xc0 | (d & 7))); u32(e, (uint32_t)imm);
}
static void sub_r64_imm32(X64Buf *e, int d, int32_t imm) {
    rex(e, 1, 0, 0, d); u8(e, 0x81); u8(e, (uint8_t)(0xe8 | (d & 7))); u32(e, (uint32_t)imm);
}
static void xor_r64_r64(X64Buf *e, int d, int s) {
    rex(e, 1, s, 0, d); u8(e, 0x31); u8(e, (uint8_t)(0xc0 | ((s & 7) << 3) | (d & 7)));
}
static void imul_r64_r64(X64Buf *e, int d, int s) {
    rex(e, 1, d, 0, s); u8(e, 0x0f); u8(e, 0xaf); u8(e, (uint8_t)(0xc0 | ((d & 7) << 3) | (s & 7)));
}
static void shl_r64_imm8(X64Buf *e, int d, uint8_t cnt) {
    if (!cnt) return;
    rex(e, 1, 0, 0, d); u8(e, 0xc1); u8(e, (uint8_t)(0xe0 | (d & 7))); u8(e, cnt);
}
static void shr_r64_imm8(X64Buf *e, int d, uint8_t cnt) {
    if (!cnt) return;
    rex(e, 1, 0, 0, d); u8(e, 0xc1); u8(e, (uint8_t)(0xe8 | (d & 7))); u8(e, cnt);
}
static void cmp_r64_r64(X64Buf *e, int a, int b) {
    rex(e, 1, b, 0, a); u8(e, 0x39); u8(e, (uint8_t)(0xc0 | ((b & 7) << 3) | (a & 7)));
}
static void test_r64_r64(X64Buf *e, int a, int b) {
    rex(e, 1, b, 0, a); u8(e, 0x85); u8(e, (uint8_t)(0xc0 | ((b & 7) << 3) | (a & 7)));
}
static void sete_al(X64Buf *e) { u8(e, 0x0f); u8(e, 0x94); u8(e, 0xc0); u8(e, 0x48); u8(e, 0x0f); u8(e, 0xb6); u8(e, 0xc0); }
static void store_zf(X64Buf *e, int r) {
    rex(e, 1, r, 0, 7); u8(e, 0x89); u8(e, (uint8_t)(0x87 | ((r & 7) << 3)));
    u32(e, (uint32_t)offsetof(GuestState, zf));
}
static void load_zf(X64Buf *e, int r) {
    rex(e, 1, r, 0, 7); u8(e, 0x8b); u8(e, (uint8_t)(0x87 | ((r & 7) << 3)));
    u32(e, (uint32_t)offsetof(GuestState, zf));
}
/* [rax] = mem access for guest stack */
static void store_mem_r64(X64Buf *e, int base, int32_t disp, int val) {
    rex(e, 1, val, 0, base); u8(e, 0x89); u8(e, (uint8_t)(0x80 | ((val & 7) << 3) | (base & 7))); u32(e, (uint32_t)disp);
}
static void load_mem_r64(X64Buf *e, int val, int base, int32_t disp) {
    rex(e, 1, val, 0, base); u8(e, 0x8b); u8(e, (uint8_t)(0x80 | ((val & 7) << 3) | (base & 7))); u32(e, (uint32_t)disp);
}

typedef struct {
    uint64_t guest_pc;
    size_t x64_off;
} LabelMap;

typedef struct {
    size_t patch_off;
    uint64_t target_pc;
} BranchFixup;

static int lift_trace(
    const uint32_t *insns, uint64_t base_pc, size_t n_insns,
    uint64_t entry_pc, X64Buf *e, int max_steps
) {
    LabelMap labels[256];
    int n_labels = 0;
    BranchFixup fixups[256];
    int n_fixups = 0;

    uint64_t ret_stack[16];
    int sp_depth = 0;
    uint64_t pc = entry_pc;

    /* Scratch x86_64 regs: rax=0, rcx=1, rdx=2, rsi=6, r8=8, r9=9 */
    for (int step = 0; step < max_steps; ++step) {
        if (pc < base_pc || pc >= base_pc + n_insns * 4) return -1;
        uint32_t insn = insns[(pc - base_pc) / 4];

        /* Record label if not already recorded */
        int seen = 0;
        for (int i = 0; i < n_labels; ++i) {
            if (labels[i].guest_pc == pc) { seen = 1; break; }
        }
        if (!seen && n_labels < 256) {
            labels[n_labels++] = (LabelMap){pc, e->len};
        }

        /* NOP */
        if (insn == 0xd503201fU) { pc += 4; continue; }

        /* RET (d65f03c0) */
        if (insn == 0xd65f03c0U) {
            if (sp_depth > 0) {
                pc = ret_stack[--sp_depth];
                continue;
            }
            u8(e, 0xc3); /* x64 ret */
            break;
        }

        /* BL imm26 (0x94000000..0x97ffffff) */
        if ((insn >> 26) == 0x25) {
            int32_t imm26 = (int32_t)(insn & 0x03ffffffU);
            if (imm26 & (1 << 25)) imm26 |= ~0x03ffffff;
            if (sp_depth >= 16) return -2;
            ret_stack[sp_depth++] = pc + 4;
            pc = (uint64_t)((int64_t)pc + ((int64_t)imm26 << 2));
            continue;
        }

        /* B imm26 (0x14000000..0x17ffffff) */
        if ((insn >> 26) == 0x05) {
            int32_t imm26 = (int32_t)(insn & 0x03ffffffU);
            if (imm26 & (1 << 25)) imm26 |= ~0x03ffffff;
            uint64_t target = (uint64_t)((int64_t)pc + ((int64_t)imm26 << 2));
            pc = target;
            continue;
        }

        /* MOVZ / MOVK (64-bit: sf=1) */
        if ((insn & 0xff800000U) == 0xd2800000U || (insn & 0xff800000U) == 0xf2800000U) {
            int is_movk = ((insn >> 29) & 3) == 3;
            int hw = (int)((insn >> 21) & 3);
            uint64_t imm16 = (insn >> 5) & 0xffffU;
            int rd = (int)(insn & 31);
            if (!is_movk) {
                mov_r64_imm64(e, 0, imm16 << (hw * 16));
            } else {
                load_guest_x(e, 0, rd);
                uint64_t mask = ~(0xffffULL << (hw * 16));
                mov_r64_imm64(e, 1, mask);
                rex(e, 1, 1, 0, 0); u8(e, 0x21); u8(e, 0xc8); /* and rax, rcx */
                mov_r64_imm64(e, 1, imm16 << (hw * 16));
                rex(e, 1, 1, 0, 0); u8(e, 0x09); u8(e, 0xc8); /* or rax, rcx */
            }
            store_guest_x(e, rd, 0);
            pc += 4; continue;
        }

        /* ADD Xd, Xn, #imm12 (0x91...) */
        if ((insn & 0xff800000U) == 0x91000000U) {
            int rd = (int)(insn & 31);
            int rn = (int)((insn >> 5) & 31);
            uint32_t imm12 = (insn >> 10) & 0xfffU;
            if ((insn >> 22) & 1) imm12 <<= 12;
            load_guest_x(e, 0, rn);
            if (imm12) add_r64_imm32(e, 0, (int32_t)imm12);
            store_guest_x(e, rd, 0);
            pc += 4; continue;
        }

        /* ORR / MOV Xd, Xm (0xaa0003e0 mask for MOV reg) */
        if ((insn & 0xffe0ffe0U) == 0xaa0003e0U) {
            int rd = (int)(insn & 31);
            int rm = (int)((insn >> 16) & 31);
            load_guest_x(e, 0, rm);
            store_guest_x(e, rd, 0);
            pc += 4; continue;
        }

        /* ADD Xd, Xn, Xm {, shift #imm6} (0x8b...) */
        if ((insn & 0xff200000U) == 0x8b000000U) {
            int rd = (int)(insn & 31), rn = (int)((insn >> 5) & 31), rm = (int)((insn >> 16) & 31);
            int shift = (int)((insn >> 22) & 3), imm6 = (int)((insn >> 10) & 63);
            load_guest_x(e, 0, rn);
            load_guest_x(e, 1, rm);
            if (shift == 0) shl_r64_imm8(e, 1, (uint8_t)imm6);
            else if (shift == 1) shr_r64_imm8(e, 1, (uint8_t)imm6);
            add_r64_r64(e, 0, 1);
            store_guest_x(e, rd, 0);
            pc += 4; continue;
        }

        /* EOR Xd, Xn, Xm {, shift #imm6} (0xca...) */
        if ((insn & 0xff200000U) == 0xca000000U) {
            int rd = (int)(insn & 31), rn = (int)((insn >> 5) & 31), rm = (int)((insn >> 16) & 31);
            int shift = (int)((insn >> 22) & 3), imm6 = (int)((insn >> 10) & 63);
            load_guest_x(e, 0, rn);
            load_guest_x(e, 1, rm);
            if (shift == 0) shl_r64_imm8(e, 1, (uint8_t)imm6);
            else if (shift == 1) shr_r64_imm8(e, 1, (uint8_t)imm6);
            xor_r64_r64(e, 0, 1);
            store_guest_x(e, rd, 0);
            pc += 4; continue;
        }

        /* MADD Xd, Xn, Xm, Xa (0x9b000000) */
        if ((insn & 0xffe08000U) == 0x9b000000U) {
            int rd = (int)(insn & 31), rn = (int)((insn >> 5) & 31);
            int rm = (int)((insn >> 16) & 31), ra = (int)((insn >> 10) & 31);
            load_guest_x(e, 0, rn);
            load_guest_x(e, 1, rm);
            imul_r64_r64(e, 0, 1);
            if (ra != 31) {
                load_guest_x(e, 2, ra);
                add_r64_r64(e, 0, 2);
            }
            store_guest_x(e, rd, 0);
            pc += 4; continue;
        }

        /* SUBS Xzr, Xn, Xm (CMP Xn, Xm: 0xeb00001f) */
        if ((insn & 0xffe0fc1fU) == 0xeb00001fU) {
            int rn = (int)((insn >> 5) & 31), rm = (int)((insn >> 16) & 31);
            load_guest_x(e, 0, rn);
            load_guest_x(e, 1, rm);
            cmp_r64_r64(e, 0, 1);
            sete_al(e);
            store_zf(e, 0);
            pc += 4; continue;
        }

        /* STP pre-index [sp, #imm7]! (0xa9800000..0xa9bf...) */
        if ((insn & 0xffc00000U) == 0xa9800000U) {
            int rt1 = (int)(insn & 31), rt2 = (int)((insn >> 10) & 31), rn = (int)((insn >> 5) & 31);
            int32_t imm7 = (int32_t)((insn >> 15) & 0x7fU);
            if (imm7 & 0x40) imm7 |= ~0x7f;
            int32_t off = imm7 * 8;
            load_guest_x(e, 2, rn);
            if (off < 0) sub_r64_imm32(e, 2, -off); else add_r64_imm32(e, 2, off);
            store_guest_x(e, rn, 2);
            load_guest_x(e, 0, rt1); store_mem_r64(e, 2, 0, 0);
            load_guest_x(e, 0, rt2); store_mem_r64(e, 2, 8, 0);
            pc += 4; continue;
        }

        /* LDP post-index [sp], #imm7 (0xa8c00000..0xa8ff...) */
        if ((insn & 0xffc00000U) == 0xa8c00000U) {
            int rt1 = (int)(insn & 31), rt2 = (int)((insn >> 10) & 31), rn = (int)((insn >> 5) & 31);
            int32_t imm7 = (int32_t)((insn >> 15) & 0x7fU);
            if (imm7 & 0x40) imm7 |= ~0x7f;
            int32_t off = imm7 * 8;
            load_guest_x(e, 2, rn);
            load_mem_r64(e, 0, 2, 0); store_guest_x(e, rt1, 0);
            load_mem_r64(e, 0, 2, 8); store_guest_x(e, rt2, 0);
            add_r64_imm32(e, 2, off);
            store_guest_x(e, rn, 2);
            pc += 4; continue;
        }

        /* CBZ Xt, imm19 (0xb4...) */
        if ((insn >> 24) == 0xb4U) {
            int rt = (int)(insn & 31);
            int32_t imm19 = (int32_t)((insn >> 5) & 0x7ffffU);
            if (imm19 & (1 << 18)) imm19 |= ~0x7ffff;
            uint64_t target = (uint64_t)((int64_t)pc + ((int64_t)imm19 << 2));
            load_guest_x(e, 0, rt);
            test_r64_r64(e, 0, 0);
            u8(e, 0x0f); u8(e, 0x84);
            if (n_fixups < 256) fixups[n_fixups++] = (BranchFixup){e->len, target};
            u32(e, 0);
            pc += 4; continue;
        }

        /* B.NE imm19 (0x54....01) */
        if ((insn & 0xff00001fU) == 0x54000001U) {
            int32_t imm19 = (int32_t)((insn >> 5) & 0x7ffffU);
            if (imm19 & (1 << 18)) imm19 |= ~0x7ffff;
            uint64_t target = (uint64_t)((int64_t)pc + ((int64_t)imm19 << 2));
            load_zf(e, 0);
            test_r64_r64(e, 0, 0);
            u8(e, 0x0f); u8(e, 0x84); /* jz (zf==0 -> not equal) */
            if (n_fixups < 256) fixups[n_fixups++] = (BranchFixup){e->len, target};
            u32(e, 0);
            pc += 4; continue;
        }

        fprintf(stderr, "Unsupported AArch64 insn 0x%08x at 0x%llx\n", insn, (unsigned long long)pc);
        return -3;
    }

    /* Resolve intra-trace branches; any forward target not yet lifted gets lifted at tail */
    for (int i = 0; i < n_fixups; ++i) {
        size_t found = (size_t)-1;
        for (int j = 0; j < n_labels; ++j) {
            if (labels[j].guest_pc == fixups[i].target_pc) { found = labels[j].x64_off; break; }
        }
        if (found == (size_t)-1) {
            /* Lift cold exit block (e.g. cbz target) */
            found = e->len;
            uint64_t epc = fixups[i].target_pc;
            while (epc >= base_pc && epc < base_pc + n_insns * 4) {
                uint32_t insn = insns[(epc - base_pc) / 4];
                if (insn == 0xd65f03c0U) { u8(e, 0xc3); break; }
                if ((insn & 0xffe00000U) == 0xd2800000U) {
                    int rd = (int)(insn & 31);
                    uint64_t imm16 = (insn >> 5) & 0xffffU;
                    mov_r64_imm64(e, 0, imm16);
                    store_guest_x(e, rd, 0);
                    epc += 4; continue;
                }
                u8(e, 0xc3); break;
            }
        }
        int32_t rel = (int32_t)found - (int32_t)(fixups[i].patch_off + 4);
        memcpy(e->buf + fixups[i].patch_off, &rel, 4);
    }
    return 0;
}

/* Raw AArch64 machine code from aarch64-linux-gnu-gcc -O2 for bench_int_direct & leaf_fn/mid_fn/bench_calls */
static const uint32_t kA64Code[] = {
    /* 0x400af0: bench_int_direct */
    0xb4000340, 0xd28fe5a7, 0xd29029e6, 0xf2a992a7, 0xf2beece6, 0xf2de85a7, 0xf2cf6fc6, 0xd2800003,
    0xd28000e4, 0xd2800062, 0xd2800021, 0xf2eb0a27, 0xf2e280a6, 0xd503201f, 0x9b071821, 0xca020021,
    0xca414485, 0x8b050042, 0x8b021465, 0x91000463, 0xca050084, 0xeb03001f, 0x54ffff01, 0xca020020,
    0xca040000, 0xd65f03c0, 0xd28000a0, 0xd65f03c0,
    /* 0x400b60: padding to match offsets (132 bytes = 33 nops, or place leaf_fn at 0x400c24) */
};

int main(void) {
    /* Allocate guest code buffer at base 0x400af0..0x400cbc */
    uint32_t code_img[128];
    for (int i = 0; i < 128; ++i) code_img[i] = 0xd503201fU;
    memcpy(code_img, kA64Code, sizeof(kA64Code));
    /* Place leaf_fn at 0x400c24 -> index (0x400c24-0x400af0)/4 = 77 */
    const uint32_t leaf[] = {0xd289cda1, 0xd2860722, 0xf2a838c1, 0x9b010801, 0xca402c20, 0xd65f03c0};
    memcpy(&code_img[(0x400c24 - 0x400af0) / 4], leaf, sizeof(leaf));
    /* Place mid_fn at 0x400c40 -> index 84 */
    const uint32_t mid[] = {
        0xa9bf7bfd, 0xaa0003e3, 0x91000400, 0x910003fd, 0x97fffff5, 0xaa0003e1,
        0x91000860, 0xaa0103e3, 0x97fffff1, 0xca000060, 0xa8c17bfd, 0xd65f03c0
    };
    memcpy(&code_img[(0x400c40 - 0x400af0) / 4], mid, sizeof(mid));
    /* Place bench_calls at 0x400c70 -> index 96 */
    const uint32_t calls[] = {
        0xb40001a0, 0xa9bf7bfd, 0xaa0003e5, 0xd2800004, 0xd2800540, 0x910003fd,
        0xca040000, 0x91000484, 0x97ffffec, 0xeb0400bf, 0x54ffff81, 0xa8c17bfd,
        0xd65f03c0, 0xd2800540, 0xd65f03c0
    };
    memcpy(&code_img[(0x400c70 - 0x400af0) / 4], calls, sizeof(calls));

    uint8_t *jit = mmap(NULL, 8192, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (jit == MAP_FAILED) return 1;
    X64Buf e = {.buf = jit, .len = 0, .cap = 8192};

    double c0 = now_s();
    size_t off_int = e.len;
    if (lift_trace(code_img, 0x400af0, 128, 0x400af0, &e, 128) != 0) return 2;
    size_t off_calls = e.len;
    if (lift_trace(code_img, 0x400af0, 128, 0x400c70, &e, 128) != 0) return 3;
    if (mprotect(jit, 8192, PROT_READ | PROT_EXEC) != 0) return 4;
    double compile_us = (now_s() - c0) * 1e6;

    uint8_t gstack[4096];
    GuestState gs;
    typedef void (*trace_fn)(GuestState *);

    memset(&gs, 0, sizeof(gs));
    gs.x[0] = 50000000ULL;
    gs.x[31] = (uint64_t)(uintptr_t)(gstack + sizeof(gstack) - 64);
    double t0 = now_s();
    ((trace_fn)(jit + off_int))(&gs);
    double dt_int = now_s() - t0;
    uint64_t r_int = gs.x[0];

    memset(&gs, 0, sizeof(gs));
    gs.x[0] = 20000000ULL;
    gs.x[31] = (uint64_t)(uintptr_t)(gstack + sizeof(gstack) - 64);
    t0 = now_s();
    ((trace_fn)(jit + off_calls))(&gs);
    double dt_calls = now_s() - t0;
    uint64_t r_calls = gs.x[0];

    printf("A64_LIFTER compile_us=%.2f code_bytes=%zu\n", compile_us, e.len);
    printf("int_direct wall=%.6fs sink=%llu (expected=2888083599831454280)\n", dt_int, (unsigned long long)r_int);
    printf("calls      wall=%.6fs sink=%llu (expected=3251623861)\n", dt_calls, (unsigned long long)r_calls);
    if (r_int != 2888083599831454280ULL || r_calls != 3251623861ULL) return 5;
    printf("A64_LIFTER_OK\n");
    return 0;
}
