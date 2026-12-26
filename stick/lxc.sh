#!/usr/bin/env bash
# Installs t3os into a new, unprivileged Ubuntu 26.04 LXC container, for example on Proxmox VE.
# It does what late.sh does on a PC. First boot then does the rest. See docs/lxc.md.
#
#   stick/lxc.sh        as root, inside the container
#
# The disk, the kernel, the clock and the network of a container belong to its host, so the
# files for those stay out (host_files), and first boot skips those steps (T3OS_CONTAINER).
#
# The settings are environment variables:
#   SSH_KEYS_FILE       who may SSH in (default: /root/.ssh/authorized_keys, where Proxmox
#                       puts the keys that it got for the container)
#   T3OS_USER           login name (default: agent)
#   T3CODE_CHANNEL      stable (default), nightly, or preview
#   T3OS_INSTALL_PING   0: no "install completed" ping (docs/security.md). DO_NOT_TRACK=1 too
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/.." && pwd)
fail() { echo "lxc: $*" >&2; exit 1; }

# Files of root/ that set up hardware, or what the host decides for all of its containers.
# 90-t3os.conf in limits.d has a hard limit that a container may not raise, and then no one
# can log in. copy_files writes one without it.
host_files="
etc/apt/apt.conf.d/52t3os-kernel
etc/apt/preferences.d/t3os-kernel
etc/apt/sources.list.d/t3os-kernel.sources
etc/chrony/sources.d/t3os-cloudflare.sources
etc/cloud/cloud.cfg.d/99-t3os.cfg
etc/modprobe.d/90-t3os-mt7925.conf
etc/networkd-dispatcher/routable.d/50-t3os-wifi-powersave
etc/security/limits.d/90-t3os.conf
etc/sysctl.d/90-t3os.conf
etc/systemd/logind.conf.d/90-t3os.conf
etc/systemd/sleep.conf.d/90-t3os.conf
etc/systemd/system.conf.d/90-t3os.conf
etc/systemd/system/chrony-wait.service.d/90-t3os.conf
etc/systemd/system/cpu-performance.service
etc/systemd/system/hw-watchdog-load.service
etc/systemd/system/net-watchdog.service
etc/systemd/system/net-watchdog.timer
etc/systemd/system/t3os-kernel-check.service
etc/systemd/system/t3os-wifi.service
etc/tmpfiles.d/90-t3os-battery.conf
usr/local/sbin/net-watchdog
usr/local/sbin/t3os-kernel-check
usr/local/sbin/t3os-wifi
"

# This script changes the system that it runs on, so it stops on everything else, also on a PC.
check_system() {
  [[ $(id -u) == 0 ]] || fail "run this as root in the container"
  [[ $(systemd-detect-virt --container 2>/dev/null) == lxc ]] ||
    fail "this is not an LXC container. Nothing was changed. For a PC or a VM, see README.md"
  [[ $(uname -m) == x86_64 ]] || fail "t3os needs an x86_64 processor"
  [[ $(. /etc/os-release && echo "$ID $VERSION_ID") == "ubuntu 26.04" ]] || fail "use a container with Ubuntu 26.04"
  # A privileged container has the user IDs of its host, so its root is root there too.
  # Agents get sudo here.
  [[ $(awk 'NR == 1 { print $2 }' /proc/self/uid_map) != 0 ]] ||
    fail "this container is privileged. Agents get root in it, so make an unprivileged one"
  [[ -c /dev/net/tun ]] || fail "Tailscale needs /dev/net/tun. On Proxmox: pct set <id> --dev0 /dev/net/tun, and restart"
  [[ ! -e /var/lib/t3os/history.jsonl ]] || fail "t3os is here already. To update it, see UPDATING.md"
}

# copy_files <root/> <destination>
copy_files() {
  local from=$1 to=$2 file mode
  while IFS= read -r file; do
    file=${file#"$from/"}
    ! grep -qxF "$file" <<<"$host_files" || continue
    mode=644
    [[ ! -x $from/$file ]] || mode=755
    mkdir -p "$(dirname "$to/$file")"
    install -m "$mode" "$from/$file" "$to/$file"
  done < <(find "$from" -type f ! -name .DS_Store)
  mkdir -p "$to/etc/security/limits.d"
  echo '*    soft nofile 65536' >"$to/etc/security/limits.d/90-t3os.conf"
  # In its own file too, because desktop.sh replaces AGENTS.md.
  tee "$to/etc/t3os/container.md" >>"$to/etc/t3os/AGENTS.md" <<'EOF'
- This box is an LXC container. Its kernel, `sysctl` settings, disk, clock and network belong to the host. If one of them is in the way, tell your user what to change on the host. Other containers use its memory and CPU too, and `free -h` does not show that. In an update of t3os, install new files, but not those for the kernel, disk, clock, sleep or network hardware. Leave out files that the old release has and this box does not.
EOF
}

main() {
  # `pct exec` can bring the PATH of the host.
  export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
  check_system
  local user=${T3OS_USER:-agent} keys_file=${SSH_KEYS_FILE:-/root/.ssh/authorized_keys}
  local channel=${T3CODE_CHANNEL:-stable} ping=1 keys version stage commit guide file packages
  # The same rules as in build.sh. The settings file is read by a shell.
  [[ $user =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || fail "T3OS_USER '$user' is not a valid Linux user name: use a-z, 0-9, _ and -"
  ! id "$user" &>/dev/null || (($(id -u "$user") >= 1000)) || fail "'$user' is a system user; set T3OS_USER to another name"
  [[ $channel =~ ^(stable|nightly|preview)$ ]] || fail "T3CODE_CHANNEL must be stable, nightly, or preview"
  [[ ${T3OS_INSTALL_PING:-1} == 1 ]] || ping=0
  [[ ${DO_NOT_TRACK:-0} =~ ^(0|false)$ ]] || ping=0
  keys=$(grep -E '^(ssh-|ecdsa-|sk-)' "$keys_file" 2>/dev/null || true)
  [[ -n $keys ]] || fail "no SSH public keys in $keys_file, so no one could log in. Set SSH_KEYS_FILE"
  field_of() { sed -n "s/^$1=//p" "$repo/VERSION"; }
  version=$(field_of version) stage=$(field_of stage) commit=$(field_of commit)
  [[ $commit =~ ^[0-9a-f]{40}$ ]] || fail "$repo does not know its commit. Use a tarball from GitHub, not a clone"

  # A container template is smaller than Ubuntu Server. First boot and the user services
  # need these before it installs its own packages.
  packages=(openssh-server sudo curl ca-certificates nftables python3 dbus-user-session libpam-systemd
    unattended-upgrades iproute2 zstd)
  export DEBIAN_FRONTEND=noninteractive
  apt-get -o DPkg::Lock::Timeout=600 update
  apt-get -y -o DPkg::Lock::Timeout=600 install "${packages[@]}"

  umask 022
  copy_files "$here/root" ""
  install -D -m 644 "$here/install-linux-user.sh" /usr/local/share/t3os/install-linux-user.sh
  install -m 755 "$repo/bin/t3os-doctor" /usr/local/bin/t3os-doctor
  guide=/usr/local/share/t3os/guide # as in build.sh
  while read -r _ file _; do
    install -D -m 644 "$repo/${file%%#*}" "$guide/${file%%#*}"
  done < <(echo "- docs/guide.txt" && grep -v '^#' "$repo/docs/guide.txt")
  install -m 644 "$repo/VERSION" "$guide/VERSION"

  id "$user" &>/dev/null || useradd --create-home --shell /bin/bash "$user"
  echo "$user ALL=(ALL) NOPASSWD:ALL" >/etc/sudoers.d/90-t3os
  chmod 440 /etc/sudoers.d/90-t3os
  install -d -m 700 -o "$user" -g "$user" "/home/$user/.ssh"
  printf '%s\n' "$keys" >"/home/$user/.ssh/authorized_keys"
  chown "$user:$user" "/home/$user/.ssh/authorized_keys"
  chmod 600 "/home/$user/.ssh/authorized_keys"
  # t3os-desktop-setup adds the user to these. Ubuntu Server has them, a template may not.
  for file in render video kvm; do groupadd --force --system "$file"; done
  ssh-keygen -A # the only host key that 00-t3os.conf offers is the ed25519 one

  {
    echo "T3OS_USER=$user"
    echo "T3OS_HOSTNAME=$(uname -n)"
    echo "T3OS_HOSTNAME_PREFIX=t3os"
    echo "T3CODE_CHANNEL=$channel"
    echo "T3OS_INSTALL_PING=$ping"
    echo "T3OS_LOCK_PASSWORD=1"
    echo "T3OS_CONTAINER=1"
  } >/etc/t3os/settings
  date -u +%Y%m%d-%H%M%S >/etc/t3os/build-id
  mkdir -p /var/lib/t3os
  printf '{"time":"%s","kind":"install","version":"%s","stage":"%s","commit":"%s","modified":false,"build":"%s","by":"lxc"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$version" "$stage" "$commit" "$(cat /etc/t3os/build-id)" >/var/lib/t3os/history.jsonl

  systemctl daemon-reload
  # Proxmox's template starts this at boot. Its `flush ruleset` deletes the t3os firewall.
  systemctl disable nftables.service
  systemctl enable t3os-firstboot.service t3os-firewall.service
  systemctl mask tmp.mount
  /usr/local/lib/t3os/console "first boot pending"

  # Both depend on the host. t3os works without them, but not as well, so say it now.
  runuser -u "$user" -- unshare -Ur true 2>/dev/null ||
    echo "lxc: WARNING: no user namespaces, so the sandbox of browsers does not start. See docs/lxc.md" >&2
  nft -c -f /etc/t3os/firewall.nft 2>/dev/null ||
    echo "lxc: WARNING: the firewall rules do not load here. Use the firewall of the host. See docs/lxc.md" >&2
  echo "lxc: done. Restart the container, and first boot does the rest: ssh $user@$(uname -n)"
}

# The tests load the functions only.
[[ ${BASH_SOURCE[0]} != "$0" ]] || main "$@"
