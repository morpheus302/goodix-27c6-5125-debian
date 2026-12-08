#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Complete source of the package in one archive: this repository at HEAD and
# the upstream tree at the commit its submodule pins. The extracted archive
# builds without git: build_deb.py reads the upstream commit from
# UPSTREAM_COMMIT when upstream/ is not a git checkout.
set -eu
out=${1:?usage: packaging/make-source-archive.sh SORTIE.tar.xz}
case $out in /*) ;; *) out=$(pwd)/$out ;; esac
cd "$(dirname "$0")/.."
name=$(basename "$out" .tar.xz)

stop() { echo "GOODIX_SOURCE_ARCHIVE=STOP $*" >&2; exit 1; }
[ -z "$(git status --porcelain)" ] || stop "arbre de travail modifié : commiter d'abord"
[ -z "$(git -C upstream status --porcelain)" ] || stop "upstream/ est modifié"
pinned=$(git rev-parse HEAD:upstream)
[ "$(git -C upstream rev-parse HEAD)" = "$pinned" ] || stop "upstream/ n'est pas au commit épinglé"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git archive --format=tar --prefix="$name/" -o "$work/source.tar" HEAD
git -C upstream archive --format=tar --prefix="$name/upstream/" -o "$work/upstream.tar" HEAD
tar --concatenate -f "$work/source.tar" "$work/upstream.tar"
printf '%s\n' "$pinned" > "$work/UPSTREAM_COMMIT"
tar --append -f "$work/source.tar" -C "$work" --transform "s|^|$name/|" \
    --owner=0 --group=0 --numeric-owner --mode=0644 \
    --mtime="@$(git log -1 --format=%ct)" UPSTREAM_COMMIT
xz -9 -T1 < "$work/source.tar" > "$out"
echo "GOODIX_SOURCE_ARCHIVE=PASS $out"
