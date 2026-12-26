"""Tests for t3os in an LXC container (stick/lxc.sh). They need no container.
Run: python3 -m unittest discover tests"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

STICK = Path(__file__).resolve().parents[1] / "stick"
LXC = (STICK / "lxc.sh").read_text()
FIRSTBOOT = (STICK / "root/usr/local/sbin/t3os-firstboot").read_text()


def bash(script, *args, **kwargs):
    return subprocess.run(["bash", "-c", script, "test", *map(str, args)], text=True, capture_output=True, **kwargs)


class LxcTests(unittest.TestCase):
    def test_it_stops_before_a_change_outside_an_unprivileged_container(self):
        checks = LXC.split("\n[[ $(. /etc/os-release", 1)[0].replace("/proc/self/uid_map", "uid_map")
        stubs = 'id() { echo "$1" >/dev/null; echo $uid; }\nsystemd-detect-virt() { echo $virt; }\n'
        for virt, uid, mapped, error in (("none", 0, 0, "in an LXC container"), ("docker", 0, 100000, "in an LXC container"),
                                         ("lxc", 1000, 100000, "as root"), ("lxc", 0, 0, "unprivileged"), ("lxc", 0, 100000, "")):
            with self.subTest(virt=virt, uid=uid, mapped=mapped), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "uid_map").write_text(f"         0     {mapped}      65536\n")
                result = bash(f"virt={virt} uid={uid}\n{stubs}{checks}\necho passed", cwd=tmp)
                self.assertEqual(result.stdout, "" if error else "passed\n", result.stderr)
                self.assertIn(error, result.stderr)

    def test_the_hard_limit_that_stops_logins_is_gone(self):
        limits = (STICK / "root/etc/security/limits.d/90-t3os.conf").read_text()
        script = re.search(r"^sed -i '([^']+)' /etc/security/limits.d/90-t3os.conf$", LXC, re.M).group(1)
        result = subprocess.run(["sed", script], input=limits, text=True, capture_output=True)
        self.assertIn("soft", result.stdout)
        self.assertNotRegex(result.stdout, r"(?m)^[^#]*hard")

    def test_first_boot_leaves_the_disk_and_the_kernel_to_the_host(self):
        packages = "packages() {" + FIRSTBOOT.split("\npackages() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
        steps = FIRSTBOOT.split("\n# write them within 2 seconds.\n", 1)[1].split('\nstep name "', 1)[0]
        flag = re.search(r"^container=.*$", FIRSTBOOT, re.M).group(0)
        script = """set -euo pipefail
apt=(apt) unwanted_packages=(snapd) base_packages=(git) kernel_package=linux-image
apt() { echo "apt $*"; }
update-grub() { echo update-grub; }
sysctl() { echo sysctl; }
step() { echo "step $1"; }
add_github_source() { :; }
repair_packages() { :; }
ln() { :; }
""" + flag + "\n" + packages + steps + "\npackages"
        host = {"update-grub", "sysctl", "step storage", "apt install linux-image"}
        for setting, left_out in (("", set()), ("T3OS_CONTAINER=1\n", host)):
            result = bash(setting + script)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(host - set(result.stdout.splitlines()), left_out)
            self.assertIn("apt install git\n", result.stdout)


if __name__ == "__main__":
    unittest.main()
