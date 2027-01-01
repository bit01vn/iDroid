/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "indirect_pic_workload.h"

#include <stddef.h>

typedef uint64_t (*TargetFn)(uint64_t);

#define TARGET(N) \
    __attribute__((noinline)) static uint64_t target_##N(uint64_t v) { return v + (N); }
TARGET(1) TARGET(2) TARGET(3) TARGET(4)
TARGET(5) TARGET(6) TARGET(7) TARGET(8)
TARGET(9) TARGET(10) TARGET(11) TARGET(12)
TARGET(13) TARGET(14) TARGET(15) TARGET(16)

static TargetFn volatile kTargets[16] = {
    target_1, target_2, target_3, target_4,
    target_5, target_6, target_7, target_8,
    target_9, target_10, target_11, target_12,
    target_13, target_14, target_15, target_16,
};

uint32_t indirect_pic_target_for(uint64_t iteration, uint32_t target_count) {
    return (uint32_t)((iteration * 7ULL + (iteration >> 3) + 1ULL) % target_count);
}

uint64_t indirect_pic_run_native(uint32_t target_count, uint64_t iterations) {
    uint64_t value = 0x123456789abcdef0ULL;
    for (uint64_t i = 0; i < iterations; ++i) {
        uint32_t id = indirect_pic_target_for(i, target_count);
        TargetFn fn = kTargets[id];
        value = fn(value);
    }
    return value;
}
