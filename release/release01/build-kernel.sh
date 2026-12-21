#!/usr/bin/env bash
# Build clean RELEASE01 XNU kernel and all drivers from independent release workspace.
# Zero dependency on historical earlyXXX experiment directories.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(realpath "$HERE/../../..")"
cd "$ROOT"

source .work/linux-tools/env.sh
test -f "$ROOT/patches/xnu/core/series"

# ArmDTPlatform uses the XNU version date as the calendar floor before timed starts.
export TZ=UTC LC_TIME=C
export JOBS="${JOBS:-8}"
export CROSS_CLANG="$UNIXNU_TOOLCHAIN/llvm/bin/clang"
export XNU_SOURCE_PREFIX="$(cat .work/resolved-work.txt)/tree"
export XNU_TOOLCHAIN_BIN="$UNIXNU_TOOLCHAIN/CommandLineTools/usr/bin $UNIXNU_TOOLCHAIN/XcodeDefault.xctoolchain/usr/bin"
export UNIXNU_KERNELCACHE="$ROOT/.work/UniXNU/out/ipsw/26C5035r/kernelcache.decompressed"

python3 tools/linux/tb520fu/test-kernel-abi.py

mounts=()
for n in xcrun plutil codesign csh tcsh arch; do
    mounts+=(--ro-bind "$D/root/usr/bin/$n" "/usr/bin/$n")
done

run_kernel_stage() {
    bwrap --ro-bind / / --bind "$ROOT" "$ROOT" --overlay-src /usr/bin --tmp-overlay /usr/bin \
        --ro-bind "$HERE/clang-arm64e-block" "$UNIXNU_TOOLCHAIN/CommandLineTools/usr/bin/clang" \
        --dev /dev --proc /proc --tmpfs /tmp \
        "${mounts[@]}" \
        -- nice -n 10 python3 tools/ci_kernel.py "$1"
}

run_kernel_stage native
work="$(cat .work/resolved-work.txt)"
if grep -E 'different arm64e ABI|incompatible arm64e ABI' "$work"/logs/kernel*.log; then
    exit 1
fi
run_kernel_stage prelink
ls -lh "$work/kernel/kernel.macho"
