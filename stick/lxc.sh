#!/usr/bin/env bash
# Installs t3os in a new, unprivileged Ubuntu 26.04 LXC container. Run it there as root. It does
# what late.sh does on a PC, and first boot does the rest. See docs/lxc.md.
set -euo pipefail
fail() { echo "lxc: $*" >&2; exit 1; }
# This changes the system that it runs on, so it stops on everything else, also on a PC.
[[ $(systemd-detect-virt --container) == lxc && $(id -u) == 0 ]] || fail "run this as root in an LXC container"
# Root in a privileged container is root on its host, and agents get sudo here.
[[ $(awk 'NR == 1 { print $2 }' /proc/self/uid_map) != 0 ]] || fail "use an unprivileged container"
[[ $(. /etc/os-release && echo "$ID $VERSION_ID") == "ubuntu 26.04" ]] || fail "use Ubuntu 26.04"
[[ -c /dev/net/tun ]] || fail "Tailscale needs /dev/net/tun, see docs/lxc.md"
[[ ! -e /var/lib/t3os ]] || fail "t3os is here already. To update it, see UPDATING.md"
user=agent
! id "$user" >/dev/null 2>&1 || fail "the user $user exists already. Use a new container"
keys=/root/.ssh/authorized_keys # Proxmox puts the keys of the container here
[[ -s $keys ]] || fail "no SSH keys in $keys, so no one could log in"
repo=$(cd "$(dirname "$0")/.." && pwd)
field() { sed -n "s/^$1=//p" "$repo/VERSION"; }
ping=1
[[ ${T3OS_INSTALL_PING:-1} == 1 && ${DO_NOT_TRACK:-0} =~ ^(0|false)$ ]] || ping=0

# First boot needs these, and a container template can be without them.
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get -y install openssh-server sudo curl nftables dbus-user-session unattended-upgrades zstd

umask 022
chmod -R u=rwX,go=rX "$repo/stick/root"
cp -R "$repo/stick/root/." /
# A container may not raise the hard limit, and then nobody can log in.
sed -i '/ hard /d' /etc/security/limits.d/90-t3os.conf
install -D -m 644 "$repo/stick/install-linux-user.sh" /usr/local/share/t3os/install-linux-user.sh
install -m 755 "$repo/bin/t3os-doctor" /usr/local/bin/t3os-doctor

useradd --create-home --shell /bin/bash "$user"
install -m 440 /dev/stdin /etc/sudoers.d/90-t3os <<<"$user ALL=(ALL) NOPASSWD:ALL"
install -d -m 700 -o "$user" -g "$user" "/home/$user/.ssh"
install -m 600 -o "$user" -g "$user" "$keys" "/home/$user/.ssh/authorized_keys"

printf '%s\n' "T3OS_USER=$user" "T3OS_HOSTNAME=$(uname -n)" T3OS_HOSTNAME_PREFIX=t3os T3CODE_CHANNEL=stable \
  "T3OS_INSTALL_PING=$ping" T3OS_LOCK_PASSWORD=1 T3OS_CONTAINER=1 >/etc/t3os/settings
build=$(date -u +%Y%m%d-%H%M%S)
echo "$build" >/etc/t3os/build-id
mkdir /var/lib/t3os
printf '{"time":"%s","kind":"install","version":"%s","stage":"%s","commit":"%s","modified":false,"build":"%s","by":"lxc"}\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(field version)" "$(field stage)" "$(field commit)" "$build" >/var/lib/t3os/history.jsonl

# Proxmox's template starts nftables.service, and its `flush ruleset` deletes the t3os firewall.
systemctl disable nftables.service
systemctl enable t3os-firstboot.service t3os-firewall.service
systemctl mask tmp.mount sleep.target suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target
echo "lxc: done. Restart the container, and first boot does the rest"
