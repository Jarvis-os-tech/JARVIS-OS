#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 ]]; then
  echo "usage: $0 DESTINATION" >&2
  exit 2
fi
if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
  echo "three-live-cli v2.1.0 installer supports Linux x86_64 only" >&2
  exit 1
fi

destination=$1
mkdir -p "$destination"
tmp=$(mktemp "$destination/.three-live-cli.XXXXXX")
trap 'rm -f "$tmp"' EXIT
curl --fail --location --retry 3 \
  https://github.com/google/three-live/releases/download/v2.1.0/three-live-cli-linux-x86_64 \
  --output "$tmp"
printf '%s  %s\n' \
  d8e6d67412caa98db747852ef1c1fa3c2f08c81ac8aab219fd7b279e3dd2b974 "$tmp" | sha256sum --check --status
chmod 0755 "$tmp"
mv -f "$tmp" "$destination/three-live-cli"
trap - EXIT
