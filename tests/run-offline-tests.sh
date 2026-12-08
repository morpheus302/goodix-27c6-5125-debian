#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Run upstream's offline test suites, on the patched source tree that the
# package is built from, with the Debian toolchain. Synthetic data only:
# no reader, no USB, no installation.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
[ -f "$root/upstream/production/build-public.py" ] || git -C "$root" submodule update --init upstream

work=$(mktemp -d "${TMPDIR:-/tmp}/goodix-offline-tests.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
src="$work/src"
/usr/bin/python3 -I -B "$root/packaging/build_deb.py" --prepare-source "$src"

failed=0
for suite in pairing_crypto enrollment_diversity config90_bb010002 self_state \
             live_preflight pairing_provision pairing_activation enrollment_a0 post_tls; do
    printf '%-24s ' "$suite"
    if log=$(cd "$src/libfprint-driver" && sh "tests/run_goodix_${suite}_test.sh" 2>&1); then
        echo PASS
    else
        echo FAIL; printf '%s\n' "$log" | tail -n 20; failed=1
    fi
done
# Device-level suite: the real GoodixDeviceContext and FpImageDevice state
# machine on a GLib main loop (timers included), with a synthetic USB seam.
printf '%-24s ' fpimage_device
mkdir -p "$work/fpimage-device"
if log=$(cd "$src" && sh libfprint-driver/tests/run_goodix_fpimage_device_test_inner.sh "$src" "$work/fpimage-device" 2>&1); then
    printf '%s\n' "$log" | grep -E '^(Normal|Sanitizer) test run' | tr '\n' ' '; echo
else
    echo FAIL; printf '%s\n' "$log" | grep -v '^# ' | tail -n 30; failed=1
fi
printf '%-24s ' chicago_native+adapter
if log=$(cd "$src" && PATH=/usr/bin:/bin python3 production/test_chicago_native.py 2>&1); then
    printf '%s\n' "$log" | grep '^CHICAGO_' | tr '\n' ' '; echo
else
    echo FAIL; printf '%s\n' "$log" | tail -n 30; failed=1
fi
[ "$failed" -eq 0 ] && echo GOODIX_OFFLINE_TESTS=PASS || { echo GOODIX_OFFLINE_TESTS=FAIL; exit 1; }
