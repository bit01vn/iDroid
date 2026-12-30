// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

// Optional read-only L0 ownership query. Keep this C-compatible: the
// experimental translator build consumes this same protocol header.
#define IDROID_FD_QUERY_PRCTL 0x49444644
#define IDROID_FD_QUERY_VERSION 1
#define IDROID_FD_QUERY_PROBE 0
#define IDROID_FD_QUERY_CHECK 1
#define IDROID_FD_QUERY_MINIMUM 2000
