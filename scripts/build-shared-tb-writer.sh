#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
out=${1:?supply an isolated output path}
cc -std=c11 -O2 -Wall -Wextra -Werror -pthread \
  "$root/tools/linux_x86/shared_tb/writer_daemon.c" \
  "$root/tools/linux_x86/shared_tb/async_writer.c" \
  "$root/tools/linux_x86/shared_tb/store.c" -o "$out"
