"""Tests for the look and the small scripts of the agent screens.
Run: python3 -m unittest discover tests"""

import importlib.machinery
import importlib.util
import io
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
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
        self.addCleanup(mocks.stop)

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


@unittest.skipUnless(sys.platform == "linux" and sys.version_info >= (3, 10), "t3os-space runs only on the box")
class SweepTests(unittest.TestCase):
    def _sweep_fixture(self, space, n: int, procs: list, key: str = "") -> None:
        """Run space.sweep(n, key) while refusing to signal any process outside our test's sessions."""
        allowed = {proc.pid for proc in procs}
        real_signal = space.signal_if_same

        def guarded_signal(pid: int, started: str, sig: int) -> None:
            try:
                sid = os.getsid(pid)
            except OSError:
                return
            if sid not in allowed:
                raise AssertionError(f"sweep tried to signal non-fixture pid {pid} (sid {sid})")
            real_signal(pid, started, sig)

        with mock.patch.object(space, "signal_if_same", side_effect=guarded_signal), redirect_stderr(io.StringIO()):
            space.sweep(n, key)

    def test_sweep_stops_apps_and_not_nested_agents(self):
        space = load_space()
        # Use a PID-scoped display far above real spaces (:101..:140) so parallel or live runs never collide.
        n = 10000 + (os.getpid() % 50000)
        disp = space.display(n)
        def state(pid: int) -> str:
            path = Path(f"/proc/{pid}/stat")
            try:
                return path.read_text(errors="replace").rsplit(")", 1)[1].split()[0]
            except OSError:
                return "X"

        def wait_pid(path: Path) -> int:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not (path.exists() and path.read_text().strip()):
                time.sleep(0.01)
            return int(path.read_text().strip())

        agent = (
            "import os, subprocess, sys, time; "
            "open('/proc/self/comm', 'w').write(sys.argv[1]); "
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
            "print(child.pid, flush=True); time.sleep(60)"
        )
        # Wrapper script that launches both a directly piped app and a reparented (orphaned)
        # piped app, plus a nested agent with stdin+stdout piped. Neither app may be spared.
        runner = (
            "import subprocess, sys, time; "
            "srv = subprocess.Popen([sys.executable, '-c', 'import time; print(1, flush=True); time.sleep(60)'], "
            "stdout=subprocess.PIPE); srv.stdout.readline(); "
            "open(sys.argv[1], 'w').write(str(srv.pid)); "
            "orp = subprocess.Popen(f'\"{sys.executable}\" -c \"import os, time; open(\\\\\"{sys.argv[2]}\\\\\", \\\\\"w\\\\\").write(str(os.getpid())); time.sleep(60)\" &', "
            "shell=True, stdout=subprocess.PIPE); orp.wait(); "
            "ag = subprocess.Popen([sys.executable, '-c', sys.argv[3], 'codex'], "
            "stdin=subprocess.PIPE, stdout=subprocess.PIPE); "
            "print(ag.stdout.readline().decode().strip(), flush=True); time.sleep(60)"
        )
        utf8_app = (
            "import time; open('/proc/self/comm', 'wb').write(b'aaaaaaaaaaaaaa\\xe2\\x80\\xa6'); "
            "print('ready', flush=True); time.sleep(60)"
        )
        env = {"DISPLAY": disp, "PATH": "/usr/bin:/bin"}
        procs, alive_pids, dead_pids = [], [], []
        r_err, w_err = os.pipe()
        try:
            # Bare nested claude + its child, timeout-wrapped codex + its child, shared-stderr app, and
            # a wrapper script with a piped app + nested codex.
            claude = subprocess.Popen([sys.executable, "-c", agent, "claude"], stdout=subprocess.PIPE,
                                      stderr=w_err, env=env, start_new_session=True)
            procs.append(claude)
            alive_pids.extend([claude.pid, int(claude.stdout.readline())])

            wrapped = subprocess.Popen(["timeout", "60", sys.executable, "-c", agent, "codex"],
                                       stdout=subprocess.PIPE, stderr=w_err, env=env, start_new_session=True)
            procs.append(wrapped)
            alive_pids.extend([wrapped.pid, int(wrapped.stdout.readline())])

            with tempfile.TemporaryDirectory() as tmp:
                # Downstream (`codex | tee`) + sibling writer (`bg & codex | tee`): tee survives, bg stops.
                piped = subprocess.Popen(
                    ["sh", "-c",
                     f'{{ "{sys.executable}" -c "import os, time; open(\'{tmp}/bg.pid\', \'w\').write(str(os.getpid())); time.sleep(60)" & '
                     f'"{sys.executable}" -c "$1" codex; :; }} | '
                     f'sh -c \'echo $$ >"{tmp}/tee.pid"; exec tee "{tmp}/log"\'', "sh", agent],
                    stdout=subprocess.PIPE, stderr=w_err, env=env, start_new_session=True,
                )
                procs.append(piped)
                alive_pids.extend([piped.pid, int(piped.stdout.readline()), wait_pid(Path(tmp, "tee.pid"))])
                dead_pids.append(wait_pid(Path(tmp, "bg.pid")))

                # Env-cleared middle pipeline stage (`codex | env -i cat | tee`): tee must still survive.
                env_pipe = subprocess.Popen(
                    ["sh", "-c",
                     f'"{sys.executable}" -c "$1" codex | env -i /bin/cat | '
                     f'sh -c \'echo $$ >"{tmp}/etee.pid"; exec tee "{tmp}/elog"\'', "sh", agent],
                    stdout=subprocess.PIPE, stderr=w_err, env=env, start_new_session=True,
                )
                procs.append(env_pipe)
                alive_pids.extend([env_pipe.pid, int(env_pipe.stdout.readline()), wait_pid(Path(tmp, "etee.pid"))])

                # Display wrapper -> env-cleared intermediate -> codex: wrapper must still survive.
                cleared_wrap = subprocess.Popen(
                    ["sh", "-c",
                     f'env -i /bin/sh -c \'"{sys.executable}" -c "$1" codex; :\' sh "$1"; sleep 60', "sh", agent],
                    stdout=subprocess.PIPE, stderr=w_err, env=env, start_new_session=True,
                )
                procs.append(cleared_wrap)
                alive_pids.extend([cleared_wrap.pid, int(cleared_wrap.stdout.readline())])

                # Upstream (`feeder | codex`): feeder survives.
                upstream = subprocess.Popen(
                    ["sh", "-c",
                     f'sh -c \'echo $$ >"{tmp}/up.pid"; exec sleep 60\' | "{sys.executable}" -c "$1" codex',
                     "sh", agent],
                    stdout=subprocess.PIPE, stderr=w_err, env=env, start_new_session=True,
                )
                procs.append(upstream)
                alive_pids.extend([upstream.pid, int(upstream.stdout.readline()), wait_pid(Path(tmp, "up.pid"))])

                # Wrapper script holding pipes to a direct app and a reparented orphan app while running
                # codex (stdin+stdout piped), redirected via bash process substitution `> >(tee)`:
                # both apps stop while wrapper, codex, codex's child, and `tee` survive.
                script = subprocess.Popen(
                    ["bash", "-c",
                     f'"{sys.executable}" -c "$1" "{tmp}/srv.pid" "{tmp}/orp.pid" "$2" '
                     f'> >(echo $BASHPID >"{tmp}/rtee.pid"; exec tee "{tmp}/rlog")', "bash", runner, agent],
                    stdout=subprocess.PIPE, stderr=w_err, env=env, start_new_session=True,
                )
                procs.append(script)
                alive_pids.extend([script.pid, wait_pid(Path(tmp, "rtee.pid"))])
                # Wait until codex prints its child PID through the process substitution tee log.
                alive_pids.append(wait_pid(Path(tmp, "rlog")))
                dead_pids.extend([wait_pid(Path(tmp, "srv.pid")), wait_pid(Path(tmp, "orp.pid"))])

                # Executable shebang script redirecting codex's output (moving its pipe to fd 10-19 while
                # comm is the script name, not sh/dash) piped to tee: tee must still survive.
                run_sh = Path(tmp, "run.sh")
                run_sh.write_text(f'#!/bin/sh\n"{sys.executable}" -c "$1" codex >"{tmp}/c.out" 2>&1\necho done\n')
                run_sh.chmod(0o755)
                redir = subprocess.Popen(
                    ["sh", "-c",
                     f'"{run_sh}" "$1" 2>&1 | sh -c \'echo $$ >"{tmp}/dtee.pid"; exec tee "{tmp}/dlog"\'', "sh", agent],
                    stdout=subprocess.PIPE, stderr=w_err, env=env, start_new_session=True,
                )
                procs.append(redir)
                alive_pids.extend([redir.pid, wait_pid(Path(tmp, "dtee.pid")), wait_pid(Path(tmp, "c.out"))])

                # Bash wrapper running a coprocess (fds 60+) alongside codex: coprocess must stop.
                coproc = subprocess.Popen(
                    ["bash", "-c",
                     f'coproc "{sys.executable}" -c "import os, time; open(\'{tmp}/cop.pid\', \'w\').write(str(os.getpid())); time.sleep(60)"; '
                     f'"{sys.executable}" -c "$1" codex; echo done', "bash", agent],
                    stdout=subprocess.PIPE, stderr=w_err, env=env, start_new_session=True,
                )
                procs.append(coproc)
                alive_pids.extend([coproc.pid, int(coproc.stdout.readline())])
                dead_pids.append(wait_pid(Path(tmp, "cop.pid")))

                # Both an unrelated process and a swept app with truncated multibyte comm (15-byte limit).
                utf8_other = subprocess.Popen(
                    [sys.executable, "-c", utf8_app],
                    stdout=subprocess.PIPE, env={"PATH": "/usr/bin:/bin"}, start_new_session=True,
                )
                procs.append(utf8_other)
                utf8_other.stdout.readline()
                alive_pids.append(utf8_other.pid)

                app = subprocess.Popen([sys.executable, "-c", utf8_app], stdout=subprocess.PIPE,
                                       stderr=w_err, env=env, start_new_session=True)
                procs.append(app)
                app.stdout.readline()

                self._sweep_fixture(space, n, procs)

                self.assertIsNotNone(app.wait(5))
                for pid in dead_pids:
                    self.assertIn(state(pid), ("Z", "X"), f"pid {pid} should be stopped")
                for pid in alive_pids:
                    self.assertNotIn(state(pid), ("Z", "X"), f"pid {pid} should still be alive")
        finally:
            os.close(r_err)
            os.close(w_err)
            for proc in procs:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                proc.wait()
                if proc.stdout:
                    proc.stdout.close()

    def test_keyed_sweep_spares_outer_agent_and_nested_agent_pipelines(self):
        space = load_space()
        n = 10000 + (os.getpid() % 50000)
        disp = space.display(n)
        def state(pid: int) -> str:
            path = Path(f"/proc/{pid}/stat")
            try:
                return path.read_text(errors="replace").rsplit(")", 1)[1].split()[0]
            except OSError:
                return "X"

        def wait_pid(path: Path) -> int:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not (path.exists() and path.read_text().strip()):
                time.sleep(0.01)
            return int(path.read_text().strip())

        key = f"sweep-key-{os.getpid()}"
        with tempfile.TemporaryDirectory() as tmp:
            # Tiny helper programs so the shell lines below stay readable.
            Path(tmp, "hold.py").write_text(
                "import os, sys, time\n"
                "if len(sys.argv) > 2:\n"
                "    open('/proc/self/comm', 'w').write(sys.argv[2])\n"
                "open(sys.argv[1], 'w').write(str(os.getpid()))\n"
                "print(1, flush=True)\n"
                "time.sleep(60)\n"
            )
            Path(tmp, "outer.py").write_text(
                "import os, subprocess, sys, time\n"
                "open('/proc/self/comm', 'w').write('claude')\n"
                "tmp, py, disp = sys.argv[1], sys.executable, sys.argv[2]\n"
                "hold = f'{tmp}/hold.py'\n"
                # 1) Keyed loop shell (no DISPLAY, stays alive after app dies) running an app with DISPLAY -> both stop.
                "p1 = subprocess.Popen(['sh', '-c', f'echo $$ >\"{tmp}/loop.pid\"; DISPLAY={disp} \"{py}\" \"{hold}\" \"{tmp}/app.pid\"; sleep 60'], "
                "stdin=subprocess.PIPE)\n"
                # 2) Keyed wrapper (no DISPLAY) running a background DISPLAY app (stopped, must not pull wrap down)
                #    plus `codex` (DISPLAY) piped into a keyed `read` subshell (no DISPLAY, stays alive) whose
                #    child has DISPLAY and stdin redirected (child stops, subshell survives).
                "p2 = subprocess.Popen(['sh', '-c', "
                "f'echo $$ >\"{tmp}/wrap.pid\"; "
                "DISPLAY={disp} \"{py}\" \"{hold}\" \"{tmp}/wapp.pid\" >/dev/null & "
                "DISPLAY={disp} \"{py}\" \"{hold}\" \"{tmp}/codex.pid\" codex | "
                "sh -c \\'echo $$ >\"{tmp}/sub.pid\"; read -r _; DISPLAY={disp} \"{py}\" \"{hold}\" \"{tmp}/subchild.pid\" </dev/null; sleep 60\\' ; sleep 60'], "
                "stdout=subprocess.PIPE)\n"
                "print(os.getpid(), flush=True)\n"
                "time.sleep(60)\n"
            )
            outer = subprocess.Popen(
                [sys.executable, f"{tmp}/outer.py", tmp, disp],
                stdout=subprocess.PIPE,
                env={"PATH": "/usr/bin:/bin", "CLAUDE_CODE_SESSION_ID": key},
                start_new_session=True,
            )
            try:
                outer_pid = int(outer.stdout.readline())
                loop_pid = wait_pid(Path(tmp, "loop.pid"))
                app_pid = wait_pid(Path(tmp, "app.pid"))
                wrap_pid = wait_pid(Path(tmp, "wrap.pid"))
                wapp_pid = wait_pid(Path(tmp, "wapp.pid"))
                codex_pid = wait_pid(Path(tmp, "codex.pid"))
                sub_pid = wait_pid(Path(tmp, "sub.pid"))
                subchild_pid = wait_pid(Path(tmp, "subchild.pid"))

                self._sweep_fixture(space, n, [outer], key)

                for pid in (loop_pid, app_pid, wapp_pid, subchild_pid):
                    self.assertIn(state(pid), ("Z", "X"), f"pid {pid} should be stopped")
                for pid in (outer_pid, wrap_pid, codex_pid, sub_pid):
                    self.assertNotIn(state(pid), ("Z", "X"), f"pid {pid} should still be alive")
            finally:
                try:
                    os.killpg(outer.pid, signal.SIGKILL)
                except OSError:
                    pass
                outer.wait()
                outer.stdout.close()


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
