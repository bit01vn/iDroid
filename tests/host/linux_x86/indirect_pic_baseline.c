/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "indirect_pic_workload.h"

#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    char *end = NULL;
    unsigned long targets = strtoul(argv[1], &end, 10);
    if (!end || *end || targets < 1 || targets > 16) return 2;
    errno = 0;
    uint64_t iterations = strtoull(argv[2], &end, 10);
    if (errno || !end || *end || iterations == 0) return 2;
    double start = now_s();
    uint64_t result = indirect_pic_run_native((uint32_t)targets, iterations);
    double elapsed = now_s() - start;
    printf("{\"targets\":%lu,\"iterations\":%" PRIu64
           ",\"checksum\":\"%016" PRIx64 "\",\"wall_s\":%.9f}\n",
           targets, iterations, result, elapsed);
    return 0;
}
