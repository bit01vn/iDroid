/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef IDROID_INDIRECT_PIC_WORKLOAD_H
#define IDROID_INDIRECT_PIC_WORKLOAD_H

#include <stdint.h>

uint32_t indirect_pic_target_for(uint64_t iteration, uint32_t target_count);
uint64_t indirect_pic_run_native(uint32_t target_count, uint64_t iterations);

#endif
