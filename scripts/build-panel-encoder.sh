#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/panel-native
OUTPUT=build/panel-native/libidroid-panel-encoder.so
TEMPORARY="$OUTPUT.tmp.$$"
trap 'rm -f "$TEMPORARY"' EXIT
"${CXX_HOST:-c++}" -std=c++20 -O3 -Wall -Wextra -Werror -fPIC -shared \
  tools/panel/native_encoder.cpp -ljpeg -o "$TEMPORARY"
# Keep an already-running viewer's mapped library intact during rebuilds.
mv -f "$TEMPORARY" "$OUTPUT"
