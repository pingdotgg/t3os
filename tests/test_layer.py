"""The package layer: what build.sh downloads and puts on the ISO, without a real ISO or network."""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

STICK = Path(__file__).resolve().parents[1] / "stick"
ISO, LAYER = b"ubuntu", b"packages"
SOURCES = """sources:
- id: ubuntu-server-minimal
  path: ubuntu-server-minimal.squashfs
- id: ubuntu-server
  path: ubuntu-server-minimal.ubuntu-server.squashfs
  type: fsimage-layered
"""
# $OFFLINE: the download fails. $BROKEN: it gives another file.
CURL = """#!/bin/sh
while [ $# -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done
echo "$1" >>"$HOME/urls"
[ -z "$OFFLINE" ] || exit 22
printf "${BROKEN:-packages}" >"$out"
"""
XORRISO = """#!/bin/sh
echo "$*" >>"$HOME/xorriso"
while [ $# -gt 1 ]; do
  case $1 in -extract) cp "$HOME/sources" "$3" ;; -outdev) echo iso >"$2" ;; esac
  shift
done
"""


class LayerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.stick, self.cache = self.tmp / "stick", self.tmp / "stick/.cache"
        shutil.copytree(STICK, self.stick, ignore=shutil.ignore_patterns(".cache"))
        for name in ("bin", "docs", "README.md", "UPDATING.md"):
            (self.tmp / name).symlink_to(STICK.parent / name)
        (self.tmp / "VERSION").write_text(f"version=1.2.3\nstage=alpha\ncommit={'a' * 40}\n")
        build = self.stick / "build.sh"
        build.write_text(re.sub("(?m)^iso_sha256=.*", f"iso_sha256={hashlib.sha256(ISO).hexdigest()}", build.read_text()))
        self.cache.mkdir()
        (self.cache / "ubuntu-26.04-live-server-amd64.iso").write_bytes(ISO)
        (self.tmp / "sources").write_text(SOURCES)
        (self.tmp / "id.pub").write_text("ssh-ed25519 AAAA test\n")
        (self.tmp / "path").mkdir()
        for name, text in {"curl": CURL, "xorriso": XORRISO}.items():
            (self.tmp / "path" / name).write_text(text)
            (self.tmp / "path" / name).chmod(0o755)
        self.file = self.cache / "t3os-packages.squashfs"

    def release(self):
        (self.stick / "layer.sha256").write_text(f"{hashlib.sha256(LAYER).hexdigest()}  t3os-packages.squashfs\n")

    def build(self, *args, **env):
        return subprocess.run([self.stick / "build.sh", *args], capture_output=True, text=True, env={
            "PATH": f"{self.tmp}/path:{os.environ['PATH']}", "HOME": str(self.tmp), "T3OS_USER": "tester",
            "T3OS_TIMEZONE": "UTC", "SSH_KEYS_FILE": str(self.tmp / "id.pub"), **env})

    def urls(self):
        log = self.tmp / "urls"
        return log.read_text().split() if log.exists() else []

    def test_a_release_downloads_its_own_layer_once(self):
        self.release()
        for _ in range(2):
            result = self.build("fetch")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"{self.file} is ready", result.stdout)
        self.assertEqual(self.file.read_bytes(), LAYER)
        self.assertEqual(self.urls(), ["https://github.com/pingdotgg/t3os/releases/download/v1.2.3/t3os-packages.squashfs"])

    def test_a_wrong_file_stops_the_build(self):
        self.release()
        result = self.build("fetch", BROKEN="other")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("wrong checksum", result.stderr)
        self.assertEqual(list(self.cache.glob("t3os-packages*")), [])

    def test_no_layer_without_a_download(self):
        self.assertEqual(self.build("fetch").returncode, 0)  # a clone
        self.release()
        self.assertEqual(self.build("fetch", T3OS_LAYER="none").returncode, 0)
        self.assertEqual(self.urls(), [])
        result = self.build("fetch", OFFLINE="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("could not download the package layer", result.stderr)
        self.assertNotIn("squashfs is ready", result.stdout)

    def test_the_iso_gets_the_layer_and_no_kernel(self):
        layer = self.tmp / "my layer"
        layer.write_bytes(LAYER)
        config = self.tmp / "build.env"
        config.write_text('T3OS_LAYER="~/my layer"\n')
        for env in ({"T3OS_LAYER": str(layer)}, {"T3OS_CONFIG": str(config)}):
            with self.subTest(env=env):
                (self.tmp / "xorriso").unlink(missing_ok=True)
                result = self.build(**env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse((self.cache / "stage/t3os/debs").exists())  # late.sh looks for this folder
                self.assertIn(f"-map {layer} /casper/ubuntu-server-minimal.ubuntu-server.t3os.squashfs ", (self.tmp / "xorriso").read_text())
                self.assertEqual((self.cache / "stage/install-sources.yaml").read_text(),
                                 SOURCES.replace("ubuntu-server.squashfs", "ubuntu-server.t3os.squashfs"))
        self.assertEqual(self.urls(), [])

    def test_bad_input_stops_the_build(self):
        self.assertIn("there is no file /missing", self.build(T3OS_LAYER="/missing").stderr)
        (self.tmp / "sources").write_text("sources: []\n")
        result = self.build(T3OS_LAYER=str(self.tmp / "id.pub"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not have the layers", result.stderr)

    def test_the_layer_and_first_boot_install_the_same_packages(self):
        lists = re.findall(r"^(\w+)=", (STICK / "root/usr/local/lib/t3os/packages.sh").read_text(), re.M)
        layer = (STICK / "layer.sh").read_text()
        box = "".join((STICK / "root/usr/local/sbin" / name).read_text() for name in ("t3os-firstboot", "t3os-desktop-setup"))
        self.assertGreater(len(lists), 5)
        for name in lists:
            self.assertRegex(layer, rf"\$\{{?{name}\b")
            if name != "browser_packages":  # the browsers ask for these themselves
                self.assertRegex(box, rf"\$\{{?{name}\b")


if __name__ == "__main__":
    unittest.main()
