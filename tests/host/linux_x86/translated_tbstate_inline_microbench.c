// SPDX-License-Identifier: GPL-3.0-or-later
// Bounded loop for comparing QEMU's AArch64 user-mode TB state lookup path.
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdio.h>
#include <time.h>

typedef uint64_t (*target_fn)(uint64_t);

#define TARGET(n) \
    static __attribute__((noinline)) uint64_t target_##n(uint64_t x) \
    { return x + n + 1; }

TARGET(0)
TARGET(1)
TARGET(2)
TARGET(3)
TARGET(4)
TARGET(5)
TARGET(6)
TARGET(7)

static target_fn volatile targets[8] = {
    target_0, target_1, target_2, target_3,
    target_4, target_5, target_6, target_7,
};

static uint64_t monotonic_ns(void)
{
    struct timespec now;

    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) {
        return 0;
    }
    return (uint64_t)now.tv_sec * 1000000000ULL + now.tv_nsec;
}

int main(void)
{
    const uint64_t iterations = 10000000;
    uint64_t checksum = 0;
    uint64_t start = monotonic_ns();

    for (uint64_t i = 0; i < iterations; ++i) {
        checksum += targets[i & 7](i);
    }

    uint64_t elapsed_ns = monotonic_ns() - start;
    uint64_t expected = iterations * (iterations - 1) / 2 +
                        (iterations / 8) * 36;
    if (checksum != expected) {
        return 1;
    }

    printf("iterations=%llu elapsed_ns=%llu checksum=%llu\n",
           (unsigned long long)iterations,
           (unsigned long long)elapsed_ns,
           (unsigned long long)checksum);
    return 0;
}
