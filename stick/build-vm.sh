#!/usr/bin/env bash
# Build a CD image for a local VM without replacing the USB installer.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)

exec "$here/build.sh" vm
