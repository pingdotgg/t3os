"""Tests for the look and the small scripts of the agent screens.
Run: python3 -m unittest discover tests"""

import importlib.machinery
import importlib.util
import io
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

STICK = Path(__file__).resolve().parents[1] / "stick"
ROOT = STICK / "root"
SIZE = "1440x900"


def load_space():
    path = str(ROOT / "usr/local/bin/t3os-space")
    loader = importlib.machinery.SourceFileLoader("t3os_space", path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("t3os_space", loader))
    sys.dont_write_bytecode, before = True, sys.dont_write_bytecode
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    return module


class DesktopTests(unittest.TestCase):
    def test_every_file_has_the_same_screen_size(self):
        for name in ("root/etc/systemd/user/t3os-display.service", "root/usr/local/bin/t3os-space",
                     "root/usr/local/lib/t3os/panel", "root/usr/local/lib/t3os/desktop_mcp.py", "desktop.sh"):
            with self.subTest(name=name):
                text = (STICK / name).read_text()
                self.assertIn(SIZE, text)
                # desktop.sh names the size from before 0.0.1 once, to find the old picture.
                self.assertEqual(set(re.findall(r"\b\d{4}x\d{3,4}\b", text)) - {SIZE},
                                 {"1280x800"} if name == "desktop.sh" else set())
        header = (ROOT / "usr/local/share/t3os/desktop.png").read_bytes()[16:24]
        self.assertEqual("%dx%d" % struct.unpack(">II", header), SIZE)

    def test_the_bar_and_the_windows_mark_the_active_one_with_the_same_colors(self):
        bar = (ROOT / "etc/xdg/t3os/tint2rc").read_text()
        theme = (ROOT / "usr/local/share/themes/t3os/openbox-3/themerc").read_text()
        for key in ("window.active.title.separator.color", "window.active.title.bg.color"):
            color = re.search(rf"^{re.escape(key)}: (#\w{{6}})$", theme, re.M).group(1)
            self.assertIn(f"= {color} 100", bar)

    def test_each_font_has_its_license(self):
        fonts = ROOT / "usr/local/share/fonts/t3os"
        for font in fonts.glob("*.ttf"):
            text = (fonts / f"OFL-{font.stem.split('-')[0]}.txt").read_text()
            self.assertIn("SIL OPEN FONT LICENSE", text)

    @unittest.skipIf(sys.version_info < (3, 10), "t3os-space runs only on the box, which has Python 3.14")
    def test_the_menu_lists_the_screens_and_works_without_the_daemon(self):
        space = load_space()
        for live, first in (({"1": "Claude · a&b"}, "1  Claude · a&b"), (OSError(), "None right now")):
            with self.subTest(first=first), io.StringIO() as out, redirect_stdout(out), \
                    mock.patch.object(sys, "argv", ["t3os-space", "menu"]), \
                    mock.patch.object(space, "live", side_effect=[live]):
                space.main()
                labels = [i.get("label") for i in ET.fromstring(out.getvalue()).iter("item")]
                self.assertEqual(labels, [first, "Browser", "Terminal"])

    def test_chrome_fills_the_screen_unless_the_caller_sets_a_size(self):
        script = (ROOT / "usr/local/bin/google-chrome").read_text().replace("exec /usr/bin/google-chrome-stable", "echo")
        def run(*args, display=":101"):
            env = {"PATH": "/usr/bin:/bin", **({"DISPLAY": display} if display else {})}
            return subprocess.run(["sh", "-c", script, "google-chrome", *args], env=env, check=True,
                                  capture_output=True, text=True).stdout.strip()
        self.assertEqual(run("http://a/"), "--start-maximized http://a/")
        for args in (["--window-size=860,770", "x"], ["--headless=new", "x"], ["--kiosk"], ["--start-fullscreen"]):
            self.assertEqual(run(*args), " ".join(args))
        self.assertEqual(run("x", display=None), "x")

    def test_setup_does_not_take_our_chrome_wrapper_for_chrome(self):
        setup = (ROOT / "usr/local/sbin/t3os-desktop-setup").read_text()
        self.assertNotRegex(setup, r"command -v google-chrome\b(?!-stable)")

    def test_the_login_screen_has_plain_lines_for_programs(self):
        script = (ROOT / "usr/local/lib/t3os/console").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            script = script.replace("/etc/issue", f"{tmp}/issue") \
                .replace("/usr/local/lib/t3os/release", "echo 'Alpha Release 0.0.1 (abcdef0)'")
            subprocess.run(["bash", "-c", script, "console", "ready: ssh a@b", "installing x"], check=True)
            issue = Path(tmp, "issue").read_text()
            bars = {}
            for status in ("installing x", "waiting for internet (Wi-Fi or Ethernet)", r"codex failed, retrying in 20 s: a\nb",
                           "waiting for internet: no network card found.", "dev tools incomplete (see x): ssh a@b"):
                subprocess.run(["bash", "-c", script, "console", status, "one", "two"], check=True)
                shown = Path(tmp, "issue").read_text()
                bars[status] = re.search(r"\x1b\[\d+;(\d+)m  (\S.*?) +\x1b", shown).groups()
                self.assertIn("  t3os: " + status.replace("\\", "\\\\") + "\n", shown)  # agetty reads \n
        self.assertEqual(re.findall(r"^t3os .*$", issue, re.M), ["t3os Alpha Release 0.0.1 (abcdef0)"])
        self.assertEqual(re.findall(r"^  t3os: .*$", issue, re.M), ["  t3os: ready: ssh a@b"])
        self.assertIn("Ubuntu 26.04 \\n (\\l)\n", issue)
        self.assertIn("■ installing x", issue)
        self.assertRegex(issue, r"\x1b\[30;42m  READY ")  # green
        self.assertEqual(list(bars.values()), [
            ("45", "SETTING UP: STEP 3 OF 10"), ("43", "NO INTERNET YET"), ("43", "A STEP FAILED. IT TRIES AGAIN BY ITSELF"),
            ("43", "NO NETWORK CARD FOUND"), ("43", "READY, BUT SOMETHING IS MISSING")])
        firstboot = (ROOT / "usr/local/sbin/t3os-firstboot").read_text()
        self.assertEqual(len(re.findall(r"^ *(?:try_)?step \w+ \"", firstboot, re.M)), 10)  # `steps` in the script
        # The console font of the box has these two and no half blocks.
        self.assertEqual({c for c in issue if ord(c) > 126}, {"█", "■"})


@unittest.skipIf(sys.version_info < (3, 10), "t3os-space runs only on the box, which has Python 3.14")
class SpaceDaemonTests(unittest.TestCase):
    """The bookkeeping of the daemon, with no systemd, X server or process scan."""

    def setUp(self):
        self.space = space = load_space()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.by_key = self.home / "by-key"
        mocks = mock.patch.multiple(space, DIR=tmp.name, SOCK=f"{tmp.name}/ctl.sock", BY_KEY=str(self.by_key),
                                    HOME=tmp.name, sweep=mock.DEFAULT, in_space=mock.DEFAULT, subprocess=mock.DEFAULT,
                                    time=mock.DEFAULT, keep_awake=mock.DEFAULT)
        self.mocks = mocks.start()
        self.mocks["time"].monotonic.return_value = 0.0
        self.addCleanup(mocks.stop)

    def test_a_folder_in_tmp_from_another_account_is_refused(self):
        self.space.own_dir()
        with mock.patch("os.getuid", return_value=os.getuid() + 1), self.assertRaises(SystemExit):
            self.space.own_dir()
        # Another account can also link the name to a folder of this user.
        (self.home / "link").symlink_to(self.home)
        with mock.patch.object(self.space, "DIR", str(self.home / "link")), self.assertRaises(SystemExit):
            self.space.own_dir()

    def test_a_screen_that_fails_to_start_frees_its_number(self):
        spaces = self.space.Spaces()
        self.mocks["in_space"].side_effect = [None, OSError("systemd is busy")] * (self.space.MAX + 1)
        for _ in range(self.space.MAX + 1):
            with self.assertRaisesRegex(OSError, "busy"):
                spaces.create("Claude", "session")
        self.assertEqual(spaces.live, {})

    def test_closing_an_old_screen_keeps_the_new_one_of_the_same_session(self):
        spaces = self.space.Spaces()
        old, new = spaces.create("Claude", "session"), spaces.create("Claude", "session")
        spaces.destroy(old)
        self.assertEqual((self.by_key / "session").read_text(), f":{100 + new}\n")
        spaces.destroy(new)
        self.assertEqual(list(self.by_key.iterdir()), [])

    def test_the_daemon_starts_after_a_power_cut_and_forgets_only_its_old_screens(self):
        self.by_key.mkdir()
        (self.by_key / "cut").touch()  # the power went before the text was on the disk
        (self.by_key / "session").write_text(":103\n")
        chrome = self.home / ".cache/t3os/spaces/3/chrome"
        chrome.mkdir(parents=True)
        with mock.patch.object(self.space, "Server") as server, mock.patch.object(self.space.os, "chmod"):
            self.space.daemon()
        server.return_value.__enter__.return_value.serve_forever.assert_called_once()
        # Not :101 to :140, because tests that run under xvfb-run use those too.
        self.mocks["sweep"].assert_called_once_with(3, "session")
        self.assertEqual(list(self.by_key.iterdir()), [])
        self.assertFalse(chrome.exists())

    def test_a_screen_works_when_tailscale_is_missing_or_stuck(self):
        def run(cmd, **kwargs):
            if cmd[0] == "tailscale":
                if missing:
                    raise FileNotFoundError("tailscale")
                raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

        self.mocks["subprocess"].TimeoutExpired = subprocess.TimeoutExpired
        self.mocks["subprocess"].run.side_effect = run
        spaces = self.space.Spaces()
        for missing in (True, False):
            with self.subTest(missing=missing):
                n = spaces.create("Claude", "session")
                self.assertEqual((self.by_key / "session").read_text().strip(), self.space.display(n))
                spaces.destroy(n)
                self.assertEqual(spaces.live, {})

    def test_daemon_turns_off_orphaned_tailscale_serve_ports(self):
        payload = {"TCP": {
            "5913": {"TCPForward": "localhost:5913"},
            "5914": {"TCPForward": "127.0.0.1:5914"},
            "5915": {"TCPForward": "[::1]:5915"},
            "5916": {"TCPForward": "192.0.2.2:5916"},
            "5999": {"TCPForward": "localhost:5999"},
            "5432": {"TCPForward": "127.0.0.1:5432"},
        }}
        order = []
        def run(argv, **kw):
            if argv[:3] == ["tailscale", "serve", "status"]:
                return mock.Mock(returncode=0, stdout=json.dumps(payload))
            if argv[:2] == ["tailscale", "serve"]:
                order.append(argv)
            return mock.Mock(returncode=0, stdout="")

        self.mocks["subprocess"].run.side_effect = run
        with mock.patch.object(self.space, "Server") as server, mock.patch.object(self.space.os, "chmod"):
            server.return_value.__enter__.return_value.serve_forever.side_effect = lambda: order.append("serve")
            self.space.daemon()
        server.return_value.__enter__.return_value.serve_forever.assert_called_once()
        self.assertEqual(order, [
            ["tailscale", "serve", "--tcp=5913", "off"],
            ["tailscale", "serve", "--tcp=5914", "off"],
            ["tailscale", "serve", "--tcp=5915", "off"],
            "serve",
        ])

    def test_daemon_starts_even_if_tailscale_serve_times_out(self):
        self.mocks["subprocess"].TimeoutExpired = subprocess.TimeoutExpired
        # Status timeout does not block startup.
        self.mocks["subprocess"].run.side_effect = lambda argv, **kw: (
            (_ for _ in ()).throw(subprocess.TimeoutExpired(argv, 5))
            if argv[:3] == ["tailscale", "serve", "status"]
            else mock.Mock(returncode=0, stdout="")
        )
        with mock.patch.object(self.space, "Server") as server, mock.patch.object(self.space.os, "chmod"):
            self.space.daemon()
        server.return_value.__enter__.return_value.serve_forever.assert_called_once()

        # A timed-out per-port disable continues to the next port while budget remains,
        # and still starts the server.
        payload = {"TCP": {
            "5913": {"TCPForward": "localhost:5913"},
            "5914": {"TCPForward": "localhost:5914"},
        }}
        self.mocks["subprocess"].run.reset_mock()
        self.mocks["subprocess"].run.side_effect = lambda argv, **kw: (
            mock.Mock(returncode=0, stdout=json.dumps(payload))
            if argv[:3] == ["tailscale", "serve", "status"]
            else (_ for _ in ()).throw(subprocess.TimeoutExpired(argv, 5))
            if argv == ["tailscale", "serve", "--tcp=5913", "off"]
            else mock.Mock(returncode=0, stdout="")
        )
        with mock.patch.object(self.space, "Server") as server, mock.patch.object(self.space.os, "chmod"):
            self.space.daemon()
        server.return_value.__enter__.return_value.serve_forever.assert_called_once()
        calls = [c.args[0] for c in self.mocks["subprocess"].run.call_args_list]
        self.assertIn(["tailscale", "serve", "--tcp=5913", "off"], calls)
        self.assertIn(["tailscale", "serve", "--tcp=5914", "off"], calls)

        # Missing tailscale binary (OSError) stops further disable calls immediately.
        self.mocks["subprocess"].run.reset_mock()
        self.mocks["subprocess"].run.side_effect = lambda argv, **kw: (
            mock.Mock(returncode=0, stdout=json.dumps(payload))
            if argv[:3] == ["tailscale", "serve", "status"]
            else (_ for _ in ()).throw(FileNotFoundError("tailscale"))
            if argv[:2] == ["tailscale", "serve"]
            else mock.Mock(returncode=0, stdout="")
        )
        with mock.patch.object(self.space, "Server") as server, mock.patch.object(self.space.os, "chmod"):
            self.space.daemon()
        server.return_value.__enter__.return_value.serve_forever.assert_called_once()
        calls = [c.args[0] for c in self.mocks["subprocess"].run.call_args_list]
        self.assertIn(["tailscale", "serve", "--tcp=5913", "off"], calls)
        self.assertNotIn(["tailscale", "serve", "--tcp=5914", "off"], calls)

        # Shared cleanup deadline caps per-call timeout and total time spent on slow disable calls.
        deadline_payload = {"TCP": {
            "5913": {"TCPForward": "localhost:5913"},
            "5914": {"TCPForward": "localhost:5914"},
            "5915": {"TCPForward": "localhost:5915"},
        }}
        now = 0.0
        timeouts = []
        def run_deadline(argv, **kw):
            nonlocal now
            if argv[:3] == ["tailscale", "serve", "status"]:
                return mock.Mock(returncode=0, stdout=json.dumps(deadline_payload))
            if argv[:2] == ["tailscale", "serve"]:
                timeouts.append((argv, kw.get("timeout")))
                now += 6.0
            return mock.Mock(returncode=0, stdout="")

        self.mocks["time"].monotonic.side_effect = lambda: now
        self.mocks["subprocess"].run.reset_mock()
        self.mocks["subprocess"].run.side_effect = run_deadline
        with mock.patch.object(self.space, "Server") as server, mock.patch.object(self.space.os, "chmod"):
            self.space.daemon()
        server.return_value.__enter__.return_value.serve_forever.assert_called_once()
        self.assertEqual(timeouts, [
            (["tailscale", "serve", "--tcp=5913", "off"], 5),
            (["tailscale", "serve", "--tcp=5914", "off"], 4.0),
        ])


@unittest.skipUnless(sys.platform == "linux" and sys.version_info >= (3, 10), "t3os-space runs only on the box")
class SilentViewerTests(unittest.TestCase):
    """The viewer that keeps a screen at full speed, against a small VNC server."""

    CHALLENGE = b"0123456789abcdef"
    ANSWER = bytes.fromhex("5645abeb5f1e6475e8feb11beb66ea19")  # for the password "password", from openssl

    def setUp(self):
        self.space = load_space()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(tmp.name, ".config/t3os")
        config.mkdir(parents=True)
        self.password = config / "vncpasswd"
        self.password.write_bytes(bytes.fromhex("dbd83cfd727a1458"))  # vncpasswd -f <<<password
        self.server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.server.close)
        self.server.settimeout(10)
        for patch in (mock.patch.object(self.space, "HOME", tmp.name), mock.patch.object(self.space.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def start(self, **options):
        port = self.server.getsockname()[1]
        viewer = threading.Thread(target=self.space.keep_awake, args=(port,), kwargs=options, daemon=True)
        viewer.start()
        return viewer

    def log_in(self, result):
        conn = self.server.accept()[0]
        self.addCleanup(conn.close)
        conn.settimeout(10)
        conn.sendall(b"RFB 003.008\n")
        self.assertEqual(conn.recv(12), b"RFB 003.008\n")
        conn.sendall(b"\x01\x02")
        self.assertEqual(conn.recv(1), b"\x02")
        conn.sendall(self.CHALLENGE)
        self.assertEqual(conn.recv(16), self.ANSWER)
        conn.sendall(result.to_bytes(4, "big"))
        return conn

    def test_it_logs_in_shares_the_screen_and_never_asks_for_a_picture(self):
        viewer = self.start()
        conn = self.log_in(0)
        self.assertEqual(conn.recv(1), b"\x01")
        conn.sendall(bytes(24) + b"\x02")  # the size and name of the screen, then a bell
        conn.settimeout(0.3)
        with self.assertRaises(TimeoutError):
            conn.recv(1)
        conn.close()
        viewer.join(10)
        self.assertFalse(viewer.is_alive())

    def test_it_does_not_try_a_wrong_password_again(self):
        # Xvnc would block this address after a few tries, and real viewers with it.
        with redirect_stderr(io.StringIO()) as err:
            viewer = self.start(forever=True)
            self.log_in(1)
            viewer.join(10)
        self.assertFalse(viewer.is_alive())
        self.assertIn("wrong VNC password", err.getvalue())

    def test_it_waits_for_the_password_and_comes_back_when_the_main_screen_restarts(self):
        hidden = self.password.read_bytes()
        self.password.write_bytes(b"")  # as the setup leaves it for a moment
        viewer = self.start(forever=True)
        viewer.join(0.2)
        self.assertTrue(viewer.is_alive())
        self.password.write_bytes(hidden)
        for _ in range(2):
            self.log_in(0).close()


if __name__ == "__main__":
    unittest.main()
