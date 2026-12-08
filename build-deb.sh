#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Build the goodix-27c6-5125 Debian package into ./dist (no root, no USB).
set -eu
cd "$(dirname "$0")"
if [ ! -f upstream/production/build-public.py ]; then
    git submodule update --init upstream
fi
exec /usr/bin/python3 -I -B packaging/build_deb.py "$@"
