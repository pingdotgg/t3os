"""Tests for t3os in an LXC container (stick/lxc.sh). They need no container.
Run: python3 -m unittest discover tests"""

import importlib.machinery
import importlib.util
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
STICK = REPO / "stick"
ROOT = STICK / "root"
LXC = STICK / "lxc.sh"
FIRSTBOOT = ROOT / "usr/local/sbin/t3os-firstboot"


def bash(script, *args, **kwargs):
    return subprocess.run(["bash", "-c", script, "test", *map(str, args)], text=True, capture_output=True, **kwargs)


def host_files():
    return re.search(r'^host_files="\n(.*?)\n"$', LXC.read_text(), re.M | re.S).group(1).splitlines()


class CopyTests(unittest.TestCase):
    def test_files_of_the_host_stay_out_and_all_others_arrive(self):
        left_out = host_files()
        for name in left_out:
            self.assertTrue((ROOT / name).is_file(), f"{name} is not in root/ any more")
        self.assertEqual([p for p in ROOT.rglob("*") if p.is_symlink()], [])  # copy_files takes files only
        with tempfile.TemporaryDirectory() as tmp:
            result = bash('. "$1"; copy_files "$2" "$3"', LXC, ROOT, tmp)
            self.assertEqual(result.returncode, 0, result.stderr)
            limits = "etc/security/limits.d/90-t3os.conf"
            want = {str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and p.name != ".DS_Store"}
            got = {str(p.relative_to(tmp)) for p in Path(tmp).rglob("*") if p.is_file()}
            self.assertEqual(got, want - set(left_out) | {limits, "etc/t3os/container.md"})
            # A hard limit that the container may not raise would stop each login.
            self.assertNotIn("hard", Path(tmp, limits).read_text())
            note = Path(tmp, "etc/t3os/container.md").read_text()
            self.assertIn("LXC container", note)
            self.assertEqual(Path(tmp, "etc/t3os/AGENTS.md").read_text(), (ROOT / "etc/t3os/AGENTS.md").read_text() + note)
            self.assertEqual(Path(tmp, "usr/local/bin/t3os").stat().st_mode & 0o777, 0o755)
            self.assertEqual(Path(tmp, "etc/t3os/firewall.nft").stat().st_mode & 0o777, 0o644)

    def test_codex_gets_the_note_too(self):
        text = (STICK / "desktop.sh").read_text()
        steps = [text.index(step) for step in ("| (cd / && sudo xargs", "cat /etc/t3os/container.md", "r 'sudo /usr/local/sbin/t3os-desktop-setup")]
        self.assertEqual(steps, sorted(steps))

    def test_no_unit_that_stays_needs_a_program_that_is_left_out(self):
        left_out = set(host_files())
        for unit in (ROOT / "etc/systemd").rglob("*.*"):
            if unit.is_file() and str(unit.relative_to(ROOT)) not in left_out:
                for program in re.findall(r"^Exec\w+=-?/(\S+)", unit.read_text(), re.M):
                    self.assertNotIn(program, left_out, unit)


class SystemTests(unittest.TestCase):
    STUBS = r"""
. "$1"
id() { echo "$uid"; }
systemd-detect-virt() { echo "$virt"; }
uname() { echo x86_64; }
awk() { echo "$mapped"; }
main_reached() { echo changed; }
check_system && main_reached
"""

    def test_it_stops_before_a_change_outside_an_unprivileged_container(self):
        for uid, virt, mapped, error in (("1000", "lxc", "100000", "as root"), ("0", "none", "0", "not an LXC container"),
                                         ("0", "docker", "0", "not an LXC container")):
            with self.subTest(virt=virt, uid=uid):
                result = bash(self.STUBS, LXC, env={"uid": uid, "virt": virt, "mapped": mapped, "PATH": "/usr/bin:/bin"})
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("changed", result.stdout)
                self.assertIn(error, result.stderr)

    def test_a_privileged_container_is_refused(self):
        text = LXC.read_text()
        line = re.search(r"^  \[\[ \$\(awk .*?make an unprivileged one\"$", text, re.M | re.S).group(0)
        for first, second in (("0", "1"), ("100000", "0")):
            with self.subTest(mapped=first), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "uid_map").write_text(f"         0     {first}      65536\n")
                result = bash('fail() { exit 1; }\n' + line.replace("/proc/self/uid_map", "uid_map"), cwd=tmp)
                self.assertEqual(str(result.returncode), second, result.stderr)


class FirstBootTests(unittest.TestCase):
    """What first boot runs, with every program replaced by its name."""

    def packages(self, container):
        text = FIRSTBOOT.read_text()
        function = "packages() {" + text.split("\npackages() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
        result = bash("""set -euo pipefail
apt=(apt) unwanted_packages=(snapd) base_packages=(git) kernel_package=linux-image
apt() { echo "apt $*"; }
update-grub() { echo update-grub; }
add_github_source() { :; }
ln() { :; }
container=$1
""" + function + "packages", container)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_a_container_gets_no_kernel_and_no_grub(self):
        self.assertIn("update-grub\n", self.packages(0))
        self.assertIn("apt install linux-image\n", self.packages(0))
        self.assertNotIn("update-grub", self.packages(1))
        self.assertNotIn("linux-image", self.packages(1))
        self.assertIn("apt install git\n", self.packages(1))

    def test_a_container_keeps_its_disk_and_kernel_settings(self):
        text = FIRSTBOOT.read_text()
        part = text.split("\n# write them within 2 seconds.\n", 1)[1].split('\nstep name "', 1)[0]
        stubs = "set -euo pipefail\nsysctl() { echo sysctl; }\nrepair_packages() { :; }\nstep() { echo step $1; }\ncontainer=$1\n"
        self.assertEqual(bash(stubs + part, 0).stdout, "sysctl\nstep storage\n")
        result = bash(stubs + part, 1)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_a_container_leaves_the_clock_alone(self):
        text = FIRSTBOOT.read_text()
        function = "check_clock() {" + text.split("\ncheck_clock() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
        script = "set -Eeuo pipefail\ntimeout() { echo checked; }\ncontainer=$1\n" + function + "check_clock\necho next"
        self.assertEqual(bash(script, 0).stdout, "checked\nnext\n")
        self.assertEqual(bash(script, 1).stdout, "next\n")

    def test_settings_from_a_stick_mean_no_container(self):
        line = re.search(r"^container=.*$", FIRSTBOOT.read_text(), re.M).group(0)
        self.assertEqual(bash(f"set -u; {line}; echo $container").stdout, "0\n")
        self.assertIn('echo "T3OS_CONTAINER=1"', LXC.read_text())


class ReportTests(unittest.TestCase):
    def test_a_report_says_that_the_box_is_a_container(self):
        loader = importlib.machinery.SourceFileLoader("t3os_lxc", str(ROOT / "usr/local/bin/t3os"))
        t3os = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(t3os)
        for container, name in (("", "Acme Box"), ("1", "LXC container on Acme Box")):
            found = {"/etc/t3os/settings": container, "/sys/class/dmi/id/sys_vendor": "Acme", "/sys/class/dmi/id/product_name": "Box"}
            with mock.patch.object(t3os, "first_line", side_effect=lambda path, pattern="": found[path]):
                self.assertEqual(t3os.hardware(), name)


class DoctorTests(unittest.TestCase):
    def test_a_container_is_not_blamed_for_its_host(self):
        loader = importlib.machinery.SourceFileLoader("t3os_doctor_lxc", str(REPO / "bin/t3os-doctor"))
        doctor = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(doctor)
        known = {f"{group}.{name}" for group, name, _ in doctor.CHECKS}
        self.assertLessEqual(doctor.HOST_OWNED, known)
        checks = [("limits", "swap", lambda box: (doctor.WARN, "no swap")), ("limits", "disk", lambda box: (doctor.WARN, "full"))]
        box = mock.Mock(system="Linux")
        box.user.pw_name = "tester"
        for settings, swap in (("T3OS_USER=tester\n", doctor.WARN), ("T3OS_USER=tester\nT3OS_CONTAINER=1\n", doctor.SKIP)):
            with self.subTest(settings=settings), mock.patch.object(doctor, "Box", return_value=box), \
                    mock.patch.object(doctor, "CHECKS", checks), mock.patch.object(doctor, "read", return_value=settings):
                result = doctor.probe()["checks"]
                self.assertEqual((result["limits.swap"]["status"], result["limits.disk"]["status"]), (swap, doctor.WARN))


if __name__ == "__main__":
    unittest.main()
