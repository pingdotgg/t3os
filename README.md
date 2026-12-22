# t3os

t3os turns a spare PC into a computer for your coding agents.

You make a USB stick and start the PC from it. The PC installs Ubuntu 26.04 Server
with Claude Code, Codex and [T3 Code](https://t3.codes). After that it needs no
monitor and no keyboard. You give it work from T3 Code or over SSH, and you can
watch the screen of each agent.

It is normal Ubuntu with the settings and tools that agents need. It is not a new
Linux distribution. [Why agents need that](docs/why.md)

> **Alpha Release 0.0.1.** We have run our own agents on t3os since September
> 2026, on four mini PCs so far. It is early, and things will break. Read
> [Status and limits](#status-and-limits) first.

## Is it for you?

**Yes,** if you use Claude Code or Codex, and you have a PC that you can erase.
**No,** if the PC has files you need, or if you want a desktop to sit at. A rented server
(VPS) is not supported yet.

What it does to the PC:

- **It erases the disk.** t3os cannot bring back your old system or files.
- **It gives agents full control.** They can install programs and change every
  setting. `sudo` needs no password.
- **It stays awake,** and it restarts by itself after a crash.
- **It lets you in over SSH, with your key only.** A firewall refuses other new
  connections from the internet. Your own network can open what an agent starts. The
  disk is not encrypted. Read [Security](docs/security.md).

## What you need

- A spare PC with a 64-bit Intel or AMD processor, 8 GB of RAM and 128 GB of disk.
  256 GB or more is better.
- A USB drive of 8 GB or more. It gets erased too.
- A Mac or Linux computer with about 8 GB free, to make the stick. Windows may work
  through WSL2, but nobody has tried it on a real PC.
- An Ethernet cable for the first start, if you can. Wi-Fi also works.
- A Claude or ChatGPT account, or an API key
- Optional: [Tailscale](https://tailscale.com), to reach the PC from anywhere

No spare PC yet? [Try it in a virtual machine](docs/setup-by-hand.md#try-it-in-a-virtual-machine).

## Start

Open a coding agent on your own computer: T3 Code, Claude Code or Codex. Paste this:

```text
Set up t3os for me. Run this command, then follow ~/t3os/setup/PLAYBOOK.md:
mkdir ~/t3os && curl -fsSL https://github.com/pingdotgg/t3os/releases/latest/download/t3os.tar.gz | tar xz -C ~
If ~/t3os already exists, use that folder.
```

The agent looks at how your computer is set up and shows you one short plan. Say "go", and
it makes the stick, tells you what to press on the PC, and connects everything. Plan 30 to
60 minutes. Most of that is waiting.

The agent needs permission to run commands on your computer. The plan names
each drive that it erases and each account that it uses. You can read
[the playbook](setup/PLAYBOOK.md) first.

No agent? [Set it up by hand](docs/setup-by-hand.md).

## Every day

- **With T3 Code:** choose the PC when you start a thread.
- **Without T3 Code:** run `ssh t3os`, then `claude` or `codex`.
- **To watch an agent:** open its screen with a VNC viewer.

[Daily use](docs/daily-use.md) has the details, and help for when something breaks.

## Update

| What | How |
|---|---|
| Claude Code, Codex | By themselves, each hour |
| Ubuntu security fixes, Chrome, GitHub CLI, Tailscale | By themselves, each day. A new kernel starts at the next restart. |
| T3 Code | The **Update** button in T3 Code, or `ssh -t t3os t3 update` |
| Other Ubuntu fixes | `ssh -t t3os 'sudo apt update && sudo apt full-upgrade'` |
| t3os itself | An agent does it. Tell one on the PC: `Update t3os. Run "t3os update" and follow it.` |

Never use the USB stick to update. It erases the PC.

## Undo

The stick erases nothing until you choose ERASE, unless the disk is empty. After the
install there is no way back to the old system. To remove t3os, install another
system over it. [Remove t3os](docs/daily-use.md#remove-t3os) lists the keys and
accounts to clean up.

## Status and limits

Checked on 2026-12-20.

**Tested:** four mini PCs (AMD Ryzen, Intel Core Ultra) run t3os, with versions from
before this release. The full install of this release passes in virtual machines, the
smallest with 8 GB of RAM and a 64 GB disk.

**Not tested:** laptops, older PCs, Intel Macs.

**Does not work:** ARM processors.

- **t3os updates only with your yes.** An agent tells you about a new release and
  [updates the PC](docs/daily-use.md#updates) if you agree. The disk layout stays.
- **No rollback.** An update saves the files that it changes. If an agent breaks the
  system, you repair it or install again.
- **No backup.** Push your work to Git. Everything else is on one disk.
- **No VPS.** The installer needs a network that gives out addresses (DHCP). Many rented
  servers do not have one, and then the first start waits forever.
- **The firewall trusts your own network.** People in the same office or house can open a
  server that an agent starts. [Open a port or turn it off](docs/security.md#the-firewall)
- **No disk encryption.** Whoever takes the PC can read the logins on it.
- **One disk.** The installer picks the largest internal SSD. It never picks a USB drive.
  Disconnect all other disks. ERASE does not start while there is more than one. Before
  you connect an old one again, read
  [this catch](#the-pc-does-not-start-with-a-disk-from-an-older-ubuntu).
- **Wi-Fi needs a normal password.** Networks with a login page do not work.
- **First boot downloads the newest version of each tool.** If one download fails,
  the PC says so on its screen.

Some Wi-Fi and graphics cards have problems. Read [Known catches](#known-catches)
before you choose a PC.

## Help

Open an [issue](https://github.com/pingdotgg/t3os/issues). Say which PC you have and
what its screen shows. In `~/t3os` on your own computer, run
`bin/t3os-doctor --share t3os` and add what it prints. It hides names and addresses.
Report security problems [in private](SECURITY.md).

An agent on the PC can also write the report: ask it to "report this to t3os". It
shows you the text, and sends it to us [in private](docs/security.md#what-t3os-sends)
when you say yes. We cannot answer those.

## Known catches

Problems that we know about, with checks and commands. **You can point your agent
here.** The commands run on the PC, for example after `ssh t3os`. We tested them in a
virtual machine on 2026-12-20. Where no real hardware was tested, the text says so.

### MediaTek MT7925 (RZ717) Wi-Fi crashes the PC

- **You see:** the PC restarts by itself. Its screen and SSH then show
  `ERROR: kernel ... has a problem on this machine`.
- **Check the card:** `lspci -nn | grep -iE '14c3:(7925|0717)'` prints a line.
- **Check the crash:** `sudo grep -rl mt7925_mac_sta_poll /var/lib/systemd/pstore` prints
  a file name.
- **Do:** connect Ethernet and turn Wi-Fi off. Ethernet alone is not enough, because the
  crash also comes while Wi-Fi is only a backup.

  ```sh
  sudo mv /etc/t3os/wifi.yaml /etc/t3os/wifi.yaml.off
  sudo rm /etc/netplan/61-t3os-wifi.yaml
  sudo netplan apply
  ```

  Turn it on again with
  `sudo mv /etc/t3os/wifi.yaml.off /etc/t3os/wifi.yaml && sudo /usr/local/sbin/t3os-wifi`.

  If these files do not exist, t3os did not set up Wi-Fi. Something else on the PC did, so
  turn it off there.
- **If you need Wi-Fi:** [use Linux 7.0](#use-linux-70-instead-of-73). The bug came with
  Linux 7.1. Nobody has tested 7.0 on this card yet.
- **Open:** the
  [fix](https://git.kernel.org/pub/scm/linux/kernel/git/next/linux-next.git/commit/?id=c7d0d7e84aacfff260a0a92c9b2c0b792316ab6d)
  is not in any release. An update does not help yet.

### NVIDIA graphics cards have no driver

- **You see:** programs cannot use the card. After you install the driver,
  `modinfo nvidia` still says `Module nvidia not found`.
- **Check:** `lspci -nn | grep -i nvidia` prints a line, and `uname -r` starts with 7.3.
- **Do:** run `sudo apt-get install -y nvidia-driver-620-open`, and then
  [use Linux 7.0](#use-linux-70-instead-of-73). The driver builds only for that kernel.
- **Open:** the driver needs the headers of Linux 7.3. They need `libssl4`, which Ubuntu
  26.04 does not have. Nobody has tested this with a real card, or with Secure Boot on.
  Ubuntu can then ask you to confirm a key on the PC's own screen.

### Some Broadcom Wi-Fi cards have no driver

- **You see:** no Wi-Fi, for example on an old Intel MacBook. The PC's screen can show
  `No working driver for ... Broadcom`.
- **Check:** `lspci -nnk | grep -iA3 'network controller.*broadcom'` shows the card and no
  line with `Kernel driver in use`.
- **Do:** use Ethernet. Or run `sudo apt-get install -y broadcom-sta-dkms`, and then
  [use Linux 7.0](#use-linux-70-instead-of-73).
- **Open:** the same reason as NVIDIA. Nobody has tested this with a real card.

### A browser does not start inside `bwrap`

- **You see:** `No usable sandbox!` from Playwright's Chromium, or
  `The SUID sandbox helper binary was found, but is not configured correctly` from Chrome.
  This happens inside a sandbox that an agent made with `bwrap`.
- **Check:** `bwrap --dev-bind / / --unshare-user unshare -Ur true` says
  `Operation not permitted`.
- **Do:** start the browser outside of `bwrap`, for example with the `desktop` tools or in
  Full access mode. Or turn off the rule of Ubuntu that blocks it:

  ```sh
  sudo ln -s /etc/apparmor.d/bwrap-userns-restrict /etc/apparmor.d/disable/
  sudo apparmor_parser -R /etc/apparmor.d/bwrap-userns-restrict
  ```

  To turn it on again, delete that link in `disable/` and run
  `sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict`.
- **Open:** t3os does not turn it off by itself.

### The PC stays off after a power cut

- **You see:** the power is back, and the PC is not.
- **Check:** Linux cannot read this setting. Look in the firmware setup.
- **Do:** connect a screen and a keyboard, and run
  `sudo systemctl reboot --firmware-setup`. The PC restarts into its firmware setup. Turn
  on "restore on AC power loss" or a similar name.

### The PC does not start with a disk from an older Ubuntu

- **You see:** you connected a disk with an older Ubuntu Server or t3os on it, and now the
  PC does not start.
- **Check:** its screen says `VG name ubuntu-vg is used by VGs`, and the last line counts
  up and says `no limit`.
- **Do:** turn the PC off and disconnect that disk. The PC starts again, and nothing is
  lost. To use the old disk, change the name on it first. Start the PC, and connect the
  disk with a USB adapter while the PC runs. Find its part with `LVM2_member`, here
  `sda3`. Do not take the one with `/` below it. That is the disk of the PC.

  ```sh
  lsblk -o NAME,SIZE,MODEL,FSTYPE,MOUNTPOINTS
  sudo vgrename $(sudo pvs --noheadings -o vg_uuid /dev/sda3) old-disk
  sudo vgchange -ay old-disk
  sudo lvs old-disk
  sudo mount /dev/old-disk/home /mnt
  ```

  `lvs` lists what you can mount. Many disks have only `ubuntu-lv`. After this, the disk
  can stay connected, also inside the PC.
- **Open:** both systems use the name `ubuntu-vg`. A later release can give t3os its own.

### `t3os.local` stops working

- **You see:** the PC does not answer as `t3os.local` after a restart. Its address and
  Tailscale still work.
- **Check:** `systemctl status avahi-daemon | grep running` shows the name with a number,
  such as `[t3os-2.local]`.
- **Do:** `sudo systemctl restart avahi-daemon`, or use `t3os-2.local` until the next
  restart.
- **Open:** Avahi takes its own packet for another PC with the same name. It is rare. A
  later release can prevent it.

### T3 Code says that the tunnel address did not resolve

- **You see:** the PC looks offline in T3 Code, but SSH works.
- **Check:** `t3 connect status` says `missing from public DNS`.
- **Do:** `t3 service restart`. The PC is back after about 30 seconds.
- **Open:** T3 Code does not repair this by itself yet.

### The PC leaves your tailnet after 180 days

- **You see:** the PC is gone from Tailscale. SSH on your own network still works.
- **Check:** `tailscale status --json | jq -r .Self.KeyExpiry` prints a date. `null` means
  that it never expires.
- **Do, before that date:** open the PC in the
  [admin console](https://login.tailscale.com/admin/machines) and choose **Disable key
  expiry**.
- **Do, after it:** run
  `ssh -t -o HostName=t3os.local t3os 'sudo tailscale up --operator=$USER'` on your
  computer, in the same network, and open the link. Then disable the expiry.

### `apt-get update` fails and names `stonking`

- **You see:** some time after July 15, 2027, `sudo apt-get update` fails. Then agents
  cannot install packages.
- **Check:** the error names `stonking`. That is Ubuntu 26.10, where Linux 7.3 comes from.
  Ubuntu removes its archive after its end.
- **Do:** delete that source. By then Ubuntu 26.04 has its own newer kernel, and apt picks
  the newest version by itself.

  ```sh
  sudo rm /etc/apt/sources.list.d/t3os-kernel.sources /etc/apt/preferences.d/t3os-kernel
  sudo apt-get update
  ```

### The doctor prints warnings on a healthy PC

These `WARN` lines are normal. There is nothing to do. Look at each line with `FAIL`.

| Line | Meaning |
|---|---|
| `sandbox.harness` | Claude Code and Codex ask for permission when you start them over SSH. In T3 Code you choose this for each thread. |
| `tools.agent`, `tools.media`, `tools.build`, `shell.node` | Extra tools that are not there, such as Docker or CMake. An agent can install them. |

### Use Linux 7.0 instead of 7.3

t3os starts Linux 7.3, because new PCs need it. Ubuntu's own Linux 7.0 is installed too.

**Try it.** This counts for one start. `uname -r` then begins with 7.0. The next restart
goes back to 7.3.

```sh
v=$(ls /boot/vmlinuz-7.0.* | sort -V | tail -n 1 | sed 's|.*/vmlinuz-||')
sudo grub-reboot "Advanced options for Ubuntu>Ubuntu, with Linux $v" && sudo reboot
```

**Stay on it.** Run this while Linux 7.0 is running. Ubuntu keeps updating 7.0.

```sh
sudo apt-get purge -y linux-image-generic-hwe-26.04-edge 'linux-image-7.3*' 'linux-modules-7.3*' 'linux-main-modules-*-7.3*'
sudo reboot
```

**Go back to the newest kernel.**

```sh
sudo apt-get update && sudo apt-get install -y linux-image-generic-hwe-26.04-edge && sudo reboot
```

## License

[MIT](LICENSE). t3os is a set of scripts. Your computer builds the installer from
Ubuntu, and your PC downloads Claude Code, Codex, Chrome and the other tools from
their makers. Their terms apply to you. Ubuntu is a trademark of Canonical. t3os is
not made or endorsed by Canonical, Anthropic, OpenAI, Google or Tailscale.
