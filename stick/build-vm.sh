#!/usr/bin/env bash
# Build a CD image for a local VM without replacing the USB installer.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)

export SSH_KEYS_FILE=${SSH_KEYS_FILE:-$HOME/.ssh/id_ed25519.pub}
if ! ssh-keygen -lf "$SSH_KEYS_FILE" >/dev/null; then
  echo "build-vm: set SSH_KEYS_FILE to an SSH public key file" >&2
  exit 1
fi

export T3OS_HOME=${T3OS_HOME:-$here/.cache/t3os}
export T3OS_INSTALL_PING=${T3OS_INSTALL_PING:-0}
export OUT_ISO=${OUT_ISO:-$here/.cache/vm.iso}
exec "$here/build.sh"
