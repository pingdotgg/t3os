#!/bin/sh
# Picks the disk for t3os and writes it into /autoinstall.yaml, which the installer
# reads again after this script. Until then that file names a disk that does not
# exist, so a failure here cannot erase anything.
# Only the explicit ERASE menu entry may overwrite a disk with data.
# Do not mount existing filesystems or activate their volume groups.
set -eu

stop() { # <what is wrong> [<what to do>]...
  echo "t3os: $1 Nothing was erased." >&2
  shift
  [ $# -eq 0 ] || printf '%s\n' "$@" | sed 's/^/t3os: /' >&2
  exit 1
}
describe() { echo "/dev/$1 ($(lsblk -dno SIZE,MODEL "/dev/$1" | awk '{ $1 = $1; print }'))"; }

udevadm settle -t 30 || true
# The drive that the installer runs from. /cdrom can be a partition of it, or a device on
# top of it: with Ventoy it is /dev/mapper/ventoy, which lsblk does not find. So ask sysfs.
media=$(readlink -f "/sys/dev/block/$(findmnt -no MAJ:MIN /cdrom | tr -d ' ' | sort -u)") || media=unknown
while set -- "$media"/slaves/* && [ -e "$1" ]; do media=$(readlink -f "$1"); done
[ ! -e "$media/partition" ] || media=$(dirname "$media")
media=$(basename "$media")
# Without this drive, the list below could offer the drive that the installer runs from.
[ -e "/sys/block/$media" ] || stop "Cannot tell which drive the installer runs from."

# Internal disks: not the installer, no USB drives and no SD cards. Under 100 MB,
# it is a floppy drive, an empty card reader or a boot area of eMMC. The best one
# comes first: the largest SSD of 60 GB or more, because a smaller one can be a
# cache, and then the largest disk.
disks=$(lsblk -dbnro NAME,TYPE,SIZE,ROTA,TRAN | while read -r disk type size rota tran; do
  [ "$type" = disk ] && [ "$disk" != "$media" ] && [ "$tran" != usb ] && [ "$size" -ge 100000000 ] || continue
  [ "$(cat "/sys/block/$disk/device/type" 2>/dev/null)" != SD ] || continue
  [ "$rota" = 0 ] && [ "$size" -ge 60000000000 ] && rank=1 || rank=2
  echo "$rank $size $disk"
done | sort -k1,1n -k2,2nr)
[ -n "$disks" ] || stop "No internal disk found." \
  "If the PC has one, set its storage mode to AHCI in the firmware setup, not RAID or RST."
size=$(echo "$disks" | head -n 1 | cut -d' ' -f2)
target=$(echo "$disks" | head -n 1 | cut -d' ' -f3)
[ "$size" -ge 30000000000 ] || stop "$(describe "$target") is too small. t3os needs a disk of 30 GB or more."
# ERASE cannot ask which disk to take, so it works only when there is one.
names=$(echo "$disks" | cut -d' ' -f3)
erase="To erase it and install, restart, press a key at the menu, and pick ERASE."
[ "$names" = "$target" ] || erase="ERASE works only with one internal disk. The disks are:
$(for disk in $names; do describe "$disk"; done)
Disconnect the disks that you want to keep, or turn them off in the firmware setup.
Then restart, press a key at the menu, and pick ERASE."

if ! grep -Eq '(^| )t3os\.erase( |$)' /proc/cmdline; then
  # A whole-disk filesystem can have no partitions. Check both the device
  # tree and the signatures. A failed probe must stop the unattended install.
  for disk in $names; do
    children=$(lsblk -nro NAME "/dev/$disk")
    signatures=$(wipefs --no-act --noheadings --output TYPE "/dev/$disk")
    [ "$children" = "$disk" ] && [ -z "$signatures" ] || stop "$(describe "$disk") is not empty." \
      "If the install just finished, remove the USB drive or CD and restart the PC." "$erase"
  done
elif [ "$names" != "$target" ]; then
  stop "This PC has more than one internal disk." "$erase"
fi

echo "t3os: installing on $(describe "$target"). Other disks stay as they are."
config=$(sed "s|@DISK@|/dev/$target|" /autoinstall.yaml)
printf '%s\n' "$config" >/autoinstall.yaml
