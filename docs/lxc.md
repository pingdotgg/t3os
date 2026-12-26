# t3os in an LXC container

This puts t3os into an unprivileged Ubuntu 26.04 container, for example on Proxmox VE. **It is an
experiment.** The normal way is a spare PC or [a virtual machine](setup-by-hand.md#try-it-in-a-virtual-machine).

A container shares the kernel of its host. So it starts faster and uses less memory than a virtual
machine, but the wall between the agents and the host is thinner. Agents get `sudo` in the
container. Never use a privileged one. Read [Security](security.md) first.

**With one container for each person,** each has their own files, users, packages and ports. But they
share one computer:

- Use this only with people who trust each other. The firewall lets private networks in, so the
  containers can reach each other's dev servers.
- One container can use up the memory or the disk pool of the host, and that stops the others too.
- A crash of the host's kernel stops all of them.

## Install

1. Make a new container with nesting on. On the Proxmox host, with your own ID, storage, bridge
   and public SSH key:

   ```sh
   pveam update && pveam available --section system | grep ubuntu-26.04
   pveam download local <the name that it printed>
   pct create 121 local:vztmpl/<the name that it printed> --hostname t3os-lxc --ostype ubuntu \
     --unprivileged 1 --features nesting=1 --memory <MB> --swap 8192 \
     --rootfs local-lvm:150 --net0 name=eth0,bridge=vmbr0,ip=dhcp --dev0 /dev/net/tun \
     --ssh-public-keys <file with your public key>
   pct start 121
   ```

   Without `--cores`, the container can use every CPU thread that is free, and busy containers share
   them. `--memory` is a ceiling and not a reservation, so all the ceilings together can be more than
   the host has. Proxmox needs a number (its default is 512 MB). Keep it some GB below the memory of
   the host, so one container alone cannot use up everything.

2. Get the t3os files of a release that has `stick/lxc.sh`, unpack them in the container, and run
   the script:

   ```sh
   wget https://github.com/pingdotgg/t3os/releases/latest/download/t3os.tar.gz
   pct push 121 t3os.tar.gz /root/t3os.tar.gz
   pct exec 121 -- bash -c 'mkdir -p /root/t3os && tar xzf /root/t3os.tar.gz --strip-components=1 -C /root/t3os && /root/t3os/stick/lxc.sh'
   pct reboot 121
   ```

3. First boot now installs the tools and restarts the container one time. Follow it with
   `pct exec 121 -- journalctl -fu t3os-firstboot`.
4. Go on with [step 5](setup-by-hand.md#5-connect) of the guide. The container has its own SSH host
   key, so use its address, and leave out `find.sh`, `wait.sh` and the `UserKnownHostsFile` line.
   The user is `agent`. For Tailscale, run `sudo tailscale up --operator=$USER` in the container.

The settings are at the top of [`stick/lxc.sh`](../stick/lxc.sh).

## What is different

| Part | In the container |
|---|---|
| Disk, swap, snapshots, backups | The host's. There is one volume, so a full `/home` can stop T3 Code |
| Kernel, crash restart, clock, CPU speed, network repair | The host's |
| Agent screens, tools, agents, `sudo`, SSH | The same |
| Updates of t3os | The same steps, without the files of the host. Not tested yet |

## What the host may have to change

These count for the whole host, so t3os never sets them.

- **Browsers say `No usable sandbox!`.** Check with `unshare -Ur true` in the container, as the
  login user. If it fails, nesting is off, or the host blocks user namespaces. On the host,
  `sysctl kernel.apparmor_restrict_unprivileged_userns` must be `0` or unknown.
- **File watchers run out.** `t3os doctor` warns in `limits.watchers`. On the host, raise
  `fs.inotify.max_user_watches` and `fs.inotify.max_user_instances`.

## Docker

It works in the container with nesting on, and needs nothing else from the host. t3os does not
install it. In the container, run this, and then restart it:

```sh
sudo apt-get install -y docker.io docker-compose-v2 docker-buildx
sudo usermod -aG docker "$USER"
```
