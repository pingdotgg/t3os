"""Run setup scripts with simulated disks, network and services."""
import re
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

STICK = Path(__file__).resolve().parents[1] / "stick"


class FlashTests(unittest.TestCase):
    def flash(self, scenario, expected="USB 16G", built=False):
        # No system binaries in PATH. The fake block device is an ordinary file.
        script = (STICK / "flash.sh").read_text().replace("-b /dev/$disk", "-f $disk")
        mocks = r"""
dirname() { echo .; }
date() { :; }
mkdir() { :; }
uname() { echo Linux; }
stat() { echo 10; }
tee() { read -r line; echo "$line" >"$1"; }
lsblk() {
    case "$2" in
      TRAN,TYPE*)
        if [[ $scenario == changed && -z $mounted ]]; then echo "usb disk xyz"
        else echo "usb disk abc"; fi ;;
      MODEL,SIZE) echo "USB          16G" ;;
      NAME,SIZE,LABEL*) echo "test 16G PHOTOS" ;;
      NAME,TYPE,MOUNTPOINTS)
        echo "/dev/test disk"
        if [[ $scenario == probe ]]; then return 1; fi
        if [[ $scenario == root ]]; then echo "/dev/test1 part /"; return; fi
        if [[ $scenario == holder ]]; then echo "/dev/dm-0 crypt"; return; fi
        echo "/dev/test1 part ${mounted:-}"
        ;;
      *) return 1 ;;
    esac
}
sudo() {
    echo "$1"
    if [[ $1 == umount ]]; then
        [[ $scenario != busy ]] || return 1
        if [[ $scenario != remounted ]]; then mounted=; fi
    fi
}
mounted=/media/usb
PATH=/nonexistent
"""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".cache").mkdir()
            Path(tmp, "test").touch()
            Path(tmp, ".cache/t3os-0.0.1-alpha-67b8cca.iso" if built else "image").write_bytes(b"iso")
            args = [expected] if expected else []
            result = subprocess.run(["bash", "-c", mocks + script, "flash", "test", *args],
                                    cwd=tmp, env={"scenario": scenario, "ISO": "" if built else "image"},
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            status = Path(tmp, ".cache/flash.status").read_text()
            self.assertTrue(status.startswith("wrote and verified" if result.returncode == 0 else "failed:"))
            return result

    def test_write_only_after_verified_unmount(self):
        result = self.flash("ok")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("umount\npython3", result.stdout)
        for case in ("busy", "remounted", "probe", "root", "holder", "changed"):
            with self.subTest(case=case):
                result = self.flash(case)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("python3", result.stdout)

    def test_finds_the_iso_that_build_made(self):
        result = self.flash("ok", built=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_write_without_a_yes_to_this_disk(self):
        for expected in ("", "Backup Plus 8T"):
            with self.subTest(expected=expected):
                result = self.flash("ok", expected)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("test 16G PHOTOS", result.stdout)
                self.assertNotIn("umount", result.stdout)
                self.assertNotIn("python3", result.stdout)


class NetworkTests(unittest.TestCase):
    def test_filtered_ping_and_prolonged_outage(self):
        script = (STICK / "root/usr/local/sbin/net-watchdog").read_text()
        script = script.replace("/run/net-watchdog.count", "count")
        mocks = r"""
ip() { echo 'default via 192.0.2.1'; }
ping() { return 1; }
curl() { test "$https" = up; }
tailscale() { echo "{\"BackendState\": \"${state:-Running}\"}"; }
logger() { :; }
systemctl() { echo "$*"; }
netplan() { echo "$*"; }
"""
        with tempfile.TemporaryDirectory() as tmp:
            def check(https, state="Running"):
                return subprocess.check_output(["sh", "-c", mocks + script], cwd=tmp,
                                               env={"https": https, "state": state}, text=True)
            Path(tmp, "count").write_text("1")
            self.assertEqual(check("up"), "")
            self.assertEqual(Path(tmp, "count").read_text().strip(), "0")
            for state in ("NeedsLogin", "NeedsMachineAuth", "Stopped"):  # `tailscale down` is Stopped
                self.assertEqual(check("up", state), "", state)
            self.assertEqual(check("up", "NoState"), "restart tailscaled\n")
            actions = "".join(check("down") for _ in range(10))
            self.assertEqual(actions.count("apply"), 4)
            self.assertNotIn("reboot", actions)


class KernelCheckTests(unittest.TestCase):
    def test_finds_a_crash_of_the_running_kernel_with_any_flags(self):
        for flags, found in (("Not tainted 7.3.0-15-generic", True),
                             ("Tainted: G        W           7.3.0-15-generic", True),
                             ("Tainted: P           OE      7.3.0-15-generic", True),
                             ("Tainted: G        W           7.3.0-9-generic", False)):
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as tmp:
                log = Path(tmp, "var/lib/systemd/pstore/1766200000/000/dmesg.txt")
                log.parent.mkdir(parents=True)
                log.write_text(f"<1>BUG: kernel NULL pointer dereference\n<4>CPU: 3 PID: 9 Comm: sh {flags} #15-Ubuntu\n")
                subprocess.run(["bash", STICK / "root/usr/local/sbin/t3os-kernel-check", tmp, "7.3.0-15-generic"],
                               capture_output=True)
                self.assertEqual(Path(tmp, "run/t3os-kernel-error").exists(), found)


class ConfigTests(unittest.TestCase):
    def test_settings_are_literal_and_environment_wins(self):
        # Stop before fetching or preparing the ISO.
        script, stop, _ = (STICK / "build.sh").read_text().partition("\nfetch_iso\n")
        self.assertTrue(stop)
        script += '\nprintf "%s\\n" "$WIFI_SSID" "$user" "$T3OS_NAME"'
        name = """Joe's "PC" #1"""
        with tempfile.TemporaryDirectory() as tmp:
            # With `bash -c`, the script takes the current folder for stick/.
            for name in ("bin", "docs", "README.md", "UPDATING.md"):
                Path(tmp, name).symlink_to(STICK.parent / name)
            Path(tmp, "VERSION").write_text(f"version=0.0.1\nstage=alpha\ncommit={'a' * 40}\n")
            stick = Path(tmp, "stick")
            stick.mkdir()
            Path(stick, "build.env").write_text(
                'WIFI_SSID="Café $5 $(touch executed)"\nT3OS_USER=other\n'
                f'T3OS_NAME={shlex.quote(name)} # comment')
            result = subprocess.check_output(
                ["bash", "-c", script], cwd=stick, text=True,
                env={"HOME": tmp, "T3OS_CONFIG": "build.env", "T3OS_USER": "example",
                     "T3OS_TIMEZONE": "UTC"})
            self.assertEqual(result.splitlines(), ["Café $5 $(touch executed)", "example", name])
            self.assertFalse(Path(stick, "executed").exists())


    def test_no_wifi_name_is_longer_than_32_bytes(self):
        code = (STICK / "build.sh").read_text().split("wifi.yaml\" <<'PY'\n")[1].split("\nPY\n")[0]

        def names(ssid):
            result = subprocess.run(["bash", "-c", 'python3 -c "$0" "$1" 3<<<password', code, ssid],
                                    text=True, capture_output=True)
            return re.findall(r'^        "(.*)":$', result.stdout, re.M)

        self.assertEqual(names("Sam's Wi-Fi"), ["Sam's Wi-Fi", "Sam’s Wi-Fi"])
        self.assertEqual(names("Grandma and Grandpa's House 2.4G"), ["Grandma and Grandpa's House 2.4G"])
        self.assertEqual(names("x" * 33), [])


class SecretTests(unittest.TestCase):
    def test_a_mistyped_account_email_is_not_saved(self):
        # Whoever owns the address can control the PC.
        good = "sam@example.com"
        for typed, saved in ((f"{good}\n{good}\n", good), (f"{good}\nsma@example.com\n", None),
                             ("sam\nsam\n", None), ("\n\n", None)):
            with self.subTest(typed=typed), tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run(["bash", str(STICK / "secret.sh"), "t3-email"], input=typed, text=True,
                                        capture_output=True, env={"PATH": "/usr/bin:/bin", "HOME": tmp})
                file = Path(tmp, ".config/t3os/secrets/t3-email")
                self.assertEqual(file.read_text() if file.exists() else None, saved)
                self.assertEqual(result.returncode == 0, saved is not None)
                self.assertNotIn("example.com", result.stdout + result.stderr)


class DesktopTests(unittest.TestCase):
    def test_failed_screen_probe_never_permits_restart(self):
        # Stop at the first file transfer. Only run the remote idle check.
        mocks = r"""
ssh() {
    case "${!#}" in
        hostname) echo box ;;
        *t3os-space\ list*) bash -c "${!#}" ;;
        *) echo "started update"; return 1 ;;
    esac
}
systemctl() { if [[ $screens == fresh ]]; then echo inactive; else echo active; fi; }
t3os-space() {
    case "$screens" in
        live) echo "1 :101" ;;
        unknown) return 1 ;;
    esac
}
export -f systemctl t3os-space
tar() { :; }
"""
        script = mocks + (STICK / "desktop.sh").read_text()
        for screens in ("fresh", "idle", "live", "unknown"):
            with self.subTest(screens=screens):
                result = subprocess.run(["bash", "-c", script, "desktop", "box"],
                                        env={"screens": screens}, text=True, capture_output=True)
                self.assertEqual("started update" in result.stdout, screens in ("fresh", "idle"), result.stderr)
