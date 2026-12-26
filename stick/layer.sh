#!/usr/bin/env bash
# Builds the package layer: the packages of t3os, already installed. With it in the installer,
# first boot downloads much less.
#
#   stick/layer.sh
#   T3OS_LAYER=stick/.cache/t3os-packages.squashfs stick/build.sh
#
# build.sh downloads the layer of a release. You need this script only to change the layer.
#
# Ubuntu's ISO has the server as two layers of files, one on top of the other. This script
# puts an empty layer on top, installs the packages of packages.sh there in a chroot, and
# packs only what changed. So a layer fits only the Ubuntu ISO that it was made with.
#
# Output, in stick/.cache/:
#   t3os-packages.squashfs   the layer. It has no secrets, no host keys and nothing from this
#                            computer. Chrome, Claude Code, Codex and T3 Code are not in it:
#                            first boot gets them from their makers
#   t3os-packages.txt        the packages in it: package, version, source, source version
#
# Needs Linux, sudo, squashfs-tools, the tools of build.sh, and about 15 GB of disk.
# BASE_ISO names an Ubuntu ISO, instead of the one that build.sh downloads.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cache=$here/.cache
work=$cache/layer
layer=$cache/t3os-packages.squashfs
manifest=$cache/t3os-packages.txt
max_size=2147483648 # GitHub takes files of less than 2 GiB in a release
fail() { echo "layer: $*" >&2; exit 1; }

if [[ ${1:-} != --as-root ]]; then
  [[ $(uname -s) == Linux ]] || fail "this needs Linux. build.sh works without it"
  for tool in mksquashfs unshare sudo; do
    command -v "$tool" >/dev/null || fail "install $tool first: sudo apt install squashfs-tools util-linux"
  done
  T3OS_LAYER=none "$here/build.sh" fetch
  iso=$(realpath "${BASE_ISO:-$cache/ubuntu-26.04-live-server-amd64.iso}")
  rm -f "$layer" "$manifest"
  # The second half runs as root in its own namespaces. Its mounts exist only there and
  # end with it, so this `rm` can never delete files through a mount.
  sudo rm -rf --one-file-system "$work"
  trap 'sudo rm -rf --one-file-system "$work"' EXIT
  sudo unshare --mount --propagation private --pid --ipc --uts --fork --kill-child "$0" --as-root "$iso" "$(id -u):$(id -g)"
  echo "layer: $layer is ready: $(stat -c %s "$layer") bytes, $(wc -l <"$manifest") packages"
  exit
fi

iso=$2 owner=$3
trap 'exit 1' INT TERM HUP # the first process of a PID namespace ignores them otherwise
umask 022
mkdir -p "$work"
cd "$work"
mkdir iso lower1 lower2 base upper tmp root check check-tmp
# Not a mount: the kernel of some CI runners cannot read an ISO.
xorriso -osirrox on -indev "$iso" -extract / iso 2>&1 | tail -n 1
mount -o loop,ro iso/casper/ubuntu-server-minimal.squashfs lower1
mount -o loop,ro iso/casper/ubuntu-server-minimal.ubuntu-server.squashfs lower2
mount -t overlay overlay -o ro,lowerdir=lower2:lower1 base

# Mounts what a chroot in ./root needs. Package scripts run in there as root, so they get
# nothing of this computer that they could change. The one of udev sets the owners of devices,
# so /dev has only the few that programs need. /etc/resolv.conf links into /run. Ubuntu's
# server has the ISO as a package source, and apt fails when it is not at /cdrom.
enter() {
  local node
  mount -t proc proc root/proc
  mount --bind root/proc/sys root/proc/sys
  mount -o remount,bind,ro root/proc/sys
  mount -t sysfs -o ro sysfs root/sys
  mount -t tmpfs -o mode=755 tmpfs root/dev
  for node in "null 1 3" "zero 1 5" "full 1 7" "random 1 8" "urandom 1 9" "tty 5 0"; do
    # shellcheck disable=SC2086 # name, major and minor number
    mknod -m 666 root/dev/${node%% *} c ${node#* }
  done
  mkdir root/dev/{pts,shm}
  mount -t devpts -o newinstance,ptmxmode=666,mode=620,gid=5 devpts root/dev/pts
  ln -s pts/ptmx root/dev/ptmx
  ln -s /proc/self/fd root/dev/fd
  ln -s fd/0 root/dev/stdin
  ln -s fd/1 root/dev/stdout
  ln -s fd/2 root/dev/stderr
  mount -t tmpfs tmpfs root/run
  mount -t tmpfs tmpfs root/tmp
  mkdir -p root/run/systemd/resolve root/cdrom
  mkdir -m 1777 root/run/lock # /var/lock links here. dpkg makes a folder of a link to nothing
  cp /etc/resolv.conf root/run/systemd/resolve/stub-resolv.conf
  mount --bind iso root/cdrom
  cp "$here/root/usr/local/lib/t3os/packages.sh" root/run/
  # No service may start in the chroot.
  printf '#!/bin/sh\nexit 101\n' >root/usr/sbin/policy-rc.d
  chmod 755 root/usr/sbin/policy-rc.d
}
# INITRD=No: kernel packages make no initrd. The installer makes one for each PC.
in_root() {
  env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LANG=C.UTF-8 DEBIAN_FRONTEND=noninteractive \
    NEEDRESTART_SUSPEND=1 INITRD=No chroot root "$@"
}

# The installer's own kernel reads the layer, so use no newer overlay features. volatile: do
# not wait for the disk.
mount -t overlay overlay \
  -o lowerdir=lower2:lower1,upperdir=upper,workdir=tmp,redirect_dir=off,metacopy=off,index=off,volatile root
enter
cp "$here"/root/etc/apt/sources.list.d/* root/etc/apt/sources.list.d/
cp "$here"/root/etc/apt/preferences.d/* root/etc/apt/preferences.d/
in_root bash -euo pipefail <<'EOS'
. /run/packages.sh
apt=(apt-get -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)
"${apt[@]}" purge --auto-remove "${unwanted_packages[@]}"
add_github_source
"${apt[@]}" update
# The installer has no network. For a PC with UEFI it takes GRUB from the ISO, because that
# package cannot be installed next to the one for old BIOS PCs, which is here. So keep the
# parts that both use at the version of the ISO. First boot updates them.
grub=(grub-common grub2-common grub-pc grub-pc-bin)
apt-mark hold "${grub[@]}"
"${apt[@]}" full-upgrade
# openssh-server and wpasupplicant are for the installer. It would take them from the ISO, and
# that openssh-server does not fit the newer openssh-client here.
"${apt[@]}" install "${base_packages[@]}" "$kernel_package" "${screen_packages[@]}" "${electron_packages[@]}" \
  "${rust_packages[@]}" "${browser_packages[@]}" openssh-server wpasupplicant
curl -fsSL https://tailscale.com/install.sh | sh
apt-mark unhold "${grub[@]}"
# Also removes the 7.0 kernel of the ISO when there is a newer 7.0.
"${apt[@]}" autoremove --purge
EOS
umount -R root

# Leave out what apt and the package scripts made here. Where Ubuntu's layers have such a file,
# theirs shows again. late.sh copies the files of root/. First boot adds the package sources of
# GitHub and Tailscale with the keys of that day. With an old key here, apt would fail before.
rm -rf --one-file-system upper/{root,var/lib/apt/lists,var/cache/apt} upper/boot/initrd.img-* \
  upper/etc/{machine-id,ssh/ssh_host_*} upper/usr/sbin/policy-rc.d \
  upper/etc/apt/{keyrings,sources.list.d/github-cli.list,sources.list.d/tailscale.list}
for file in "$here"/root/etc/apt/{sources.list.d,preferences.d}/*; do
  rm -f "upper/etc/apt/${file#"$here/root/etc/apt/"}"
done
find upper/var/log -type f -delete
[ ! -d upper/cdrom ] || rmdir upper/cdrom

# An update brings files again that did not change, such as most of the firmware. Take them
# from Ubuntu's layers. Not licenses, which stay next to their package, and not Python, which
# compares the time of a file with its compiled copy.
python3 - upper base <<'PY'
import filecmp, os, stat, sys
upper, base = sys.argv[1:]
saved = 0
def same(a, b):
    try:
        x, y = os.lstat(a), os.lstat(b)
    except OSError:
        return False
    if any(getattr(x, k) != getattr(y, k) for k in ("st_mode", "st_uid", "st_gid", "st_size")) or x.st_nlink > 1:
        return False
    attributes = lambda path: {k: os.getxattr(path, k) for k in os.listxattr(path) if not k.startswith("trusted.overlay.")}
    return stat.S_ISREG(x.st_mode) and attributes(a) == attributes(b) and filecmp.cmp(a, b, shallow=False)
for folder, folders, files in os.walk(upper):
    name = os.path.relpath(folder, upper)
    # This folder replaces the one below it, so files from there do not show.
    if "trusted.overlay.opaque" in os.listxattr(folder) or name == "usr/share/doc":
        folders.clear()
        continue
    for file in files:
        path = os.path.join(folder, file)
        if not file.endswith(".py") and same(path, os.path.join(base, name, file)):
            saved += os.lstat(path).st_size
            os.unlink(path)
print(f"layer: {saved >> 20} MB did not change")
PY

# What the installer sees, with a top layer for the changes of this check.
mount -t overlay overlay -o lowerdir=upper:lower2:lower1,upperdir=check,workdir=check-tmp,volatile root
query='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n'
export LC_ALL=C
comm -13 <(dpkg-query --admindir=base/var/lib/dpkg -W -f "$query" | sort) \
  <(dpkg-query --admindir=root/var/lib/dpkg -W -f "$query" | sort) >packages.txt

# A bad layer must fail here, not on a PC.
diff -r base/etc/apt/sources.list.d root/etc/apt/sources.list.d || fail "there are package sources that are not Ubuntu's"
while IFS= read -r link; do
  [[ -L root/$link || ! -d root/$link ]] || fail "/$link is a folder. In Ubuntu it is a link"
done < <(cd base && find . -type l -printf '%P\n')
secrets=$(grep -rlE -e '^-----BEGIN [A-Z ]*PRIVATE KEY' upper/etc upper/var || true)
[[ -z $secrets ]] || fail "there are private keys: $secrets"
enter
in_root bash -euo pipefail <<'EOS'
fail() { echo "layer: $*" >&2; exit 1; }
. /run/packages.sh
kernels=$(cd /boot && ls vmlinuz-* | sort -V)
echo "layer: kernels:" $kernels
newest=$(tail -n 1 <<<"$kernels")
[[ $(dpkg-query -W -f '${Depends}' "$kernel_package") == *"linux-image-${newest#vmlinuz-}"* ]] ||
  fail "$newest starts by default, and that is not the kernel of $kernel_package"
grep -q '^vmlinuz-7\.0\.' <<<"$kernels" || fail "there is no Linux 7.0 to go back to"
[[ -z $(dpkg --audit) ]] || fail "packages are not fully installed: $(dpkg --audit)"
# The installer has only the ISO.
find /etc/apt/sources.list.d -type f ! -name cdrom.sources -delete
rm -rf /var/lib/apt/lists/*
apt-get -qq update
# It asks for these on every PC. They must be here already, or it takes old ones from the ISO.
plan=$(apt-get -s install linux-generic openssh-server wpasupplicant grub-pc) || fail "the installer could not install its packages"
changes=$(grep -E '^(Inst|Remv)' <<<"$plan" || true)
[[ -z $changes ]] || fail "the installer would change packages of the layer: $changes"
# It asks for these on a PC with UEFI. Only the GRUB for old PCs may go away.
uefi=(efibootmgr grub-efi-amd64 grub-efi-amd64-signed shim-signed)
plan=$(apt-get -s install "${uefi[@]}") || fail "GRUB for UEFI from the ISO does not fit the layer"
changes=$(grep '^Remv' <<<"$plan" | grep -vE '^Remv grub-(pc|gfxpayload-lists) ' || true)
[[ -z $changes ]] || fail "GRUB for UEFI would remove packages: $changes"
apt-get -qq -y install "${uefi[@]}" || fail "the installer could not install GRUB for UEFI from the ISO"
EOS
umount -R root

# The installer reads zstd about 8 times faster than xz, and the file is only 10% larger. Level
# 19 costs time only here.
mksquashfs upper layer.squashfs -comp zstd -Xcompression-level 19 -no-progress \
  -xattrs-exclude '^trusted\.overlay\.(origin|impure)' >/dev/null
size=$(stat -c %s layer.squashfs)
((size < max_size)) || fail "the layer has $size bytes. A GitHub release takes less than $max_size. Remove packages from packages.sh"
chown "$owner" layer.squashfs packages.txt
mv packages.txt "$manifest"
mv layer.squashfs "$layer"
