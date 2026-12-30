#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build a separate experimental binary from the pinned pristine QEMU tree.
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
base=698104725efad4b29079d857dfdebbd804e34c99
prepare_only=0
if [ "${1:-}" = --prepare-only ]; then
  prepare_only=1
  shift
fi
if [ "$#" -gt 1 ]; then
  echo "usage: $0 [--prepare-only] [QEMU_GIT_REPOSITORY]" >&2
  exit 2
fi
repository=${1:-"$root/build/host-kernel-tools/qemu"}

if ! git -C "$repository" cat-file -e "$base^{commit}" 2>/dev/null; then
  echo "QEMU repository is missing pinned commit $base: $repository" >&2
  exit 2
fi
if ! git -C "$repository" cat-file -e "$base:configure" 2>/dev/null; then
  echo "Pinned QEMU commit $base has no configure script: $repository" >&2
  exit 2
fi

patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-experimental.patch"
multi_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-multi.patch"
async_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-async.patch"
map_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-map-invalidation.patch"
cpu_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-cpu-identity.patch"
generation_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-file-generation.patch"
child_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-child-reconnect.patch"
fd_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-fd-lifecycle.patch"
profile_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-profile.patch"
private_fallback_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-private-fallback.patch"
private_indirect_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-private-indirect.patch"
capacity_profile_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-capacity-profile.patch"
background_cap_patch_file="$root/tools/linux_x86/patches/qemu-10.2-tcg-background-cap.patch"
ownership_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-fd-ownership.patch"
fork_leases_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-fork-leases.patch"
anon_reject_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-anon-reject.patch"
map_epochs_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-map-epochs.patch"
sealed_content_id_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-sealed-content-id.patch"
private_chaining_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-private-chaining.patch"
process_diagnostics_patch_file="$root/tools/linux_x86/patches/qemu-10.2-tcg-process-diagnostics.patch"
private_pc_goto_tb_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-private-pc-goto-tb.patch"
ownership_protocol="$root/kernel/substrate_fd_protocol.h"
store_source="$root/tools/linux_x86/shared_tb/store.c"
store_header="$root/tools/linux_x86/shared_tb/store.h"
workspace_root="${IDROID_QEMU_BUILD_ROOT:-$root/build/host-kernel-tools}"
mkdir -p "$workspace_root"
workspace=$(mktemp -d "$workspace_root/qemu-shared-run.XXXXXX")
mkdir "$workspace/source"

# Archive the exact commit object. Never copy the possibly dirty checkout.
git -C "$repository" archive --format=tar "$base" > "$workspace/qemu-base.tar"
tar -xf "$workspace/qemu-base.tar" -C "$workspace/source"

# Optional pre-existing local subprojects, pinned by the archived wrap files.
# Export tracked objects only; apply this QEMU revision's own Meson overlays.
if [ -n "${IDROID_QEMU_SUBPROJECT_CACHE:-}" ]; then
  for name in keycodemapdb berkeley-softfloat-3 berkeley-testfloat-3; do
    cached="$IDROID_QEMU_SUBPROJECT_CACHE/$name"
    revision=$(sed -n 's/^revision = //p' "$workspace/source/subprojects/$name.wrap")
    [ -n "$revision" ] && [ "$(git -C "$cached" rev-parse HEAD)" = "$revision" ] &&
      git -C "$cached" diff --quiet && git -C "$cached" diff --cached --quiet || {
        echo "unavailable, dirty, or mismatched pinned subproject: $name" >&2; exit 1;
      }
    mkdir "$workspace/source/subprojects/$name"
    git -C "$cached" archive --format=tar "$revision" > "$workspace/$name.tar"
    tar -xf "$workspace/$name.tar" -C "$workspace/source/subprojects/$name"
    overlay="$workspace/source/subprojects/packagefiles/$name"
    if [ -d "$overlay" ]; then cp -a "$overlay/." "$workspace/source/subprojects/$name/"; fi
  done
fi

patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$multi_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$multi_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$async_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$async_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$map_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$map_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$cpu_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$cpu_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$generation_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$generation_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$child_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$child_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$fd_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$fd_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$profile_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$profile_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$private_fallback_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$private_fallback_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$private_indirect_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$private_indirect_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$capacity_profile_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$capacity_profile_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$background_cap_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$background_cap_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$ownership_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$ownership_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$fork_leases_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$fork_leases_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$anon_reject_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$anon_reject_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$map_epochs_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$map_epochs_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$sealed_content_id_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$sealed_content_id_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$private_chaining_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$private_chaining_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$process_diagnostics_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$process_diagnostics_patch_file"
patch --dry-run --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$private_pc_goto_tb_patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$private_pc_goto_tb_patch_file"
cp "$ownership_protocol" "$workspace/source/include/exec/idroid-fd-protocol.h"
cp "$root/tools/linux_x86/shared_tb/async_writer.c" "$workspace/source/accel/tcg/idroid-async-writer.c"
cp "$root/tools/linux_x86/shared_tb/async_writer.h" "$workspace/source/accel/tcg/async_writer.h"
cp "$store_source" "$workspace/source/accel/tcg/idroid-shared-store.c"
cp "$store_header" "$workspace/source/accel/tcg/store.h"

base_tree=$(git -C "$repository" rev-parse "$base^{tree}")
patch_sha=$(sha256sum "$patch_file" | cut -d ' ' -f 1)
multi_patch_sha=$(sha256sum "$multi_patch_file" | cut -d ' ' -f 1)
async_patch_sha=$(sha256sum "$async_patch_file" | cut -d ' ' -f 1)
map_patch_sha=$(sha256sum "$map_patch_file" | cut -d ' ' -f 1)
cpu_patch_sha=$(sha256sum "$cpu_patch_file" | cut -d ' ' -f 1)
generation_patch_sha=$(sha256sum "$generation_patch_file" | cut -d ' ' -f 1)
child_patch_sha=$(sha256sum "$child_patch_file" | cut -d ' ' -f 1)
fd_patch_sha=$(sha256sum "$fd_patch_file" | cut -d ' ' -f 1)
profile_patch_sha=$(sha256sum "$profile_patch_file" | cut -d ' ' -f 1)
private_fallback_patch_sha=$(sha256sum "$private_fallback_patch_file" | cut -d ' ' -f 1)
private_indirect_patch_sha=$(sha256sum "$private_indirect_patch_file" | cut -d ' ' -f 1)
capacity_profile_patch_sha=$(sha256sum "$capacity_profile_patch_file" | cut -d ' ' -f 1)
background_cap_patch_sha=$(sha256sum "$background_cap_patch_file" | cut -d ' ' -f 1)
ownership_patch_sha=$(sha256sum "$ownership_patch_file" | cut -d ' ' -f 1)
fork_leases_patch_sha=$(sha256sum "$fork_leases_patch_file" | cut -d ' ' -f 1)
anon_reject_patch_sha=$(sha256sum "$anon_reject_patch_file" | cut -d ' ' -f 1)
map_epochs_patch_sha=$(sha256sum "$map_epochs_patch_file" | cut -d ' ' -f 1)
sealed_content_id_patch_sha=$(sha256sum "$sealed_content_id_patch_file" | cut -d ' ' -f 1)
private_chaining_patch_sha=$(sha256sum "$private_chaining_patch_file" | cut -d ' ' -f 1)
process_diagnostics_patch_sha=$(sha256sum "$process_diagnostics_patch_file" | cut -d ' ' -f 1)
private_pc_goto_tb_patch_sha=$(sha256sum "$private_pc_goto_tb_patch_file" | cut -d ' ' -f 1)
ownership_protocol_sha=$(sha256sum "$ownership_protocol" | cut -d ' ' -f 1)
async_source_sha=$(sha256sum "$root/tools/linux_x86/shared_tb/async_writer.c" | cut -d ' ' -f 1)
async_header_sha=$(sha256sum "$root/tools/linux_x86/shared_tb/async_writer.h" | cut -d ' ' -f 1)
store_sha=$(sha256sum "$store_source" | cut -d ' ' -f 1)
header_sha=$(sha256sum "$store_header" | cut -d ' ' -f 1)
cat > "$workspace/manifest.txt" <<EOF
base_commit=$base
base_tree=$base_tree
patch_1=qemu-10.2-shared-tb-experimental.patch
patch_1_sha256=$patch_sha
patch_2=qemu-10.2-shared-tb-multi.patch
patch_2_sha256=$multi_patch_sha
patch_3=qemu-10.2-shared-tb-async.patch
patch_3_sha256=$async_patch_sha
patch_4=qemu-10.2-shared-tb-map-invalidation.patch
patch_4_sha256=$map_patch_sha
patch_5=qemu-10.2-shared-tb-cpu-identity.patch
patch_5_sha256=$cpu_patch_sha
patch_6=qemu-10.2-shared-tb-file-generation.patch
patch_6_sha256=$generation_patch_sha
patch_7=qemu-10.2-shared-tb-child-reconnect.patch
patch_7_sha256=$child_patch_sha
patch_8=qemu-10.2-shared-tb-fd-lifecycle.patch
patch_8_sha256=$fd_patch_sha
patch_9=qemu-10.2-shared-tb-profile.patch
patch_9_sha256=$profile_patch_sha
patch_10=qemu-10.2-shared-tb-private-fallback.patch
patch_10_sha256=$private_fallback_patch_sha
patch_11=qemu-10.2-shared-tb-private-indirect.patch
patch_11_sha256=$private_indirect_patch_sha
patch_12=qemu-10.2-shared-tb-capacity-profile.patch
patch_12_sha256=$capacity_profile_patch_sha
patch_13=qemu-10.2-tcg-background-cap.patch
patch_13_sha256=$background_cap_patch_sha
patch_14=qemu-10.2-shared-tb-fd-ownership.patch
patch_14_sha256=$ownership_patch_sha
patch_15=qemu-10.2-shared-tb-fork-leases.patch
patch_15_sha256=$fork_leases_patch_sha
patch_16=qemu-10.2-shared-tb-anon-reject.patch
patch_16_sha256=$anon_reject_patch_sha
patch_17=qemu-10.2-shared-tb-map-epochs.patch
patch_17_sha256=$map_epochs_patch_sha
patch_18=qemu-10.2-shared-tb-sealed-content-id.patch
patch_18_sha256=$sealed_content_id_patch_sha
patch_19=qemu-10.2-shared-tb-private-chaining.patch
patch_19_sha256=$private_chaining_patch_sha
patch_20=qemu-10.2-tcg-process-diagnostics.patch
patch_20_sha256=$process_diagnostics_patch_sha
patch_21=qemu-10.2-shared-tb-private-pc-goto-tb.patch
patch_21_sha256=$private_pc_goto_tb_patch_sha
ownership_protocol_sha256=$ownership_protocol_sha
async_source_sha256=$async_source_sha
async_header_sha256=$async_header_sha
store_source_sha256=$store_sha
store_header_sha256=$header_sha
source_origin=git archive of pinned commit; dirty working tree ignored
subproject_cache=${IDROID_QEMU_SUBPROJECT_CACHE:-none}; each revision validated against archived wrap
EOF

if [ "$prepare_only" -eq 1 ]; then
  printf 'Prepared source: %s/source\nManifest: %s/manifest.txt\n' "$workspace" "$workspace"
  exit 0
fi

mkdir "$workspace/build"
cd "$workspace/build"
../source/configure --target-list=aarch64-linux-user --disable-system --disable-docs \
  --disable-tools --disable-guest-agent --disable-werror --disable-rust \
  --disable-slirp --disable-capstone --disable-plugins --disable-download --extra-cflags=-O2
ninja -j "${IDROID_QEMU_BUILD_JOBS:-2}" qemu-aarch64
printf 'Experimental binary: %s/build/qemu-aarch64\nManifest: %s/manifest.txt\n' "$workspace" "$workspace"
