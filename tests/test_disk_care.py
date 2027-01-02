"""Tests for scratch folders on /home, their cleanup, and the notice about a full disk."""
import collections
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BOX = ROOT / "stick/root"
DAY = 86400
Usage = collections.namedtuple("Usage", "total used free")


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    with mock.patch.object(sys, "dont_write_bytecode", True):
        loader.exec_module(module)
    return module


scratch = load("t3os_scratch", BOX / "usr/local/bin/t3os-scratch")
t3os = load("t3os_for_disk_care", BOX / "usr/local/bin/t3os")


def usage(percent, total=100e9):
    free = total * (100 - percent) / 100
    return Usage(total, total - free, free)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))

    def patch(self, target, **values):
        patch = mock.patch.multiple(target, **values)
        patch.start()
        self.addCleanup(patch.stop)


class ScratchTests(Base):
    def setUp(self):
        super().setUp()
        self.root, self.systmp, self.proc = self.tmp / "s", self.tmp / "tmp", self.tmp / "proc"
        for path in (self.root, self.systmp, self.proc / "self", self.proc / "net"):
            path.mkdir(parents=True)
        self.patch(scratch, ROOT=str(self.root), TMP=str(self.systmp), PROC=str(self.proc))
        env = mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "aaaa-bbbb-12345678"}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def run_command(self, *args, stdin=""):
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), contextlib.redirect_stdout(out):
            scratch.main(list(args))
        return out.getvalue().strip()

    def make(self, name):
        path = self.root / name
        (path / "deep").mkdir(parents=True)
        (path / "deep/file").write_text("x")
        return path

    def process(self, pid, **files):
        (self.proc / str(pid) / "fd").mkdir(parents=True)
        for name, value in files.items():
            target = self.proc / str(pid) / name.replace("fd", "fd/3")
            if name in ("cwd", "fd"):
                target.symlink_to(value)
            else:
                target.write_bytes(value.encode())

    def clean(self, days):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            found = scratch.old_entries(str(self.root), time.time() + days * DAY)
            found += scratch.old_entries(str(self.root / "shared"), time.time() + days * DAY)
            scratch.clean(found, scratch.in_use([str(self.root), str(self.root / "shared")]))
        return sorted(p.name for p in self.root.iterdir())

    def test_each_session_and_owner_gets_a_folder(self):
        self.assertEqual(self.run_command("start", stdin='{"session_id": "cccc-dddd-87654321"}'), "")
        self.assertTrue((self.root / "87654321").is_dir())
        self.assertEqual(self.run_command(), str(self.root / "12345678"))
        self.assertEqual(self.run_command("30", "build"), str(self.root / "build"))
        self.run_command("2", "build")
        self.assertEqual(os.listdir(self.root / "build"), [".keep-2d"])
        for bad in (["0"], ["91"], ["../x"], ["shared"], ["a", "b"]):
            with self.assertRaises(SystemExit):
                self.run_command(*bad)

    def test_the_hook_never_breaks_a_session(self):
        for stdin in ("", "[]", '{"session_id": 5}', '{"session_id": "../.."}'):
            self.assertEqual(self.run_command("start", stdin=stdin), "")
        self.assertEqual(os.listdir(self.root), [])
        self.root.rmdir()
        self.assertEqual(self.run_command("start", stdin='{"session_id": "abc"}'), "")
        for file in ("etc/claude-code/managed-settings.json", "etc/codex/hooks.json"):
            hooks = json.loads((BOX / file).read_text())["hooks"]["SessionStart"][0]["hooks"]
            self.assertIn("/usr/local/bin/t3os-scratch start", " ".join(h["command"] for h in hooks))

    def test_folders_expire_after_their_own_time(self):
        self.make("plain")
        self.make("brief")
        self.make("long")
        self.run_command("2", "brief")
        self.run_command("30", "long")
        self.make("shared/one")
        (self.root / "loose").write_text("x")
        self.assertEqual(self.clean(1), ["brief", "long", "loose", "plain", "shared"])
        self.assertEqual(self.clean(3), ["long", "loose", "plain", "shared"])
        self.assertEqual(self.clean(8), ["long", "shared"])
        self.assertEqual(os.listdir(self.root / "shared"), [])
        self.assertEqual(self.clean(31), ["shared"])

    def test_one_new_file_deep_inside_keeps_the_folder(self):
        path = self.make("plain")
        now, lstat = time.time() + 8 * DAY, os.lstat

        def newer(p, *a, **k):
            st = lstat(p, *a, **k)
            return mock.Mock(st_dev=st.st_dev, st_mode=st.st_mode, st_mtime=now, st_ctime=0) if str(p).endswith("/file") else st
        with mock.patch.object(os, "lstat", newer):
            self.assertFalse(scratch.expired(str(path), 7, now))
        self.assertTrue(scratch.expired(str(path), 7, now))

    def test_a_folder_in_use_stays(self):
        names = ["cwd", "open", "env", "arg", "sock", "12345678", "free"]
        for name in names:
            self.make(name)
        self.process(900001, cwd=self.root / "cwd/deep")
        self.process(900002, fd=self.root / "open/deep/file")
        self.process(900003, environ=f"A=1\0TMPDIR={self.root}/env\0")
        self.process(900004, cmdline=f"sh\0-c\0cat '{self.root}/arg' | wc\0")
        self.process(900005, environ="CODEX_SESSION_ID=x-12345678\0")
        (self.proc / "net/unix").write_text(f"0: 2 0 10000 1 1 5 {self.root}/sock/s\n")
        self.assertEqual(self.clean(8), sorted(set(names) - {"free"}))

    def test_links_are_not_followed(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "precious").write_text("x")
        outside.chmod(0o500)
        self.addCleanup(outside.chmod, 0o700)
        path = self.make("plain")
        (path / "link").symlink_to(outside)
        (path / "deep").chmod(0o500)  # like Go's module cache
        (self.root / "top").symlink_to(outside)
        self.assertEqual(self.clean(8), [])
        self.assertTrue((outside / "precious").exists())
        self.assertEqual(outside.stat().st_mode & 0o777, 0o500)
        with self.patch_root(self.tmp / "alias", outside):
            self.assertEqual(scratch.old_entries(scratch.ROOT, time.time() + 99 * DAY), [])

    @contextlib.contextmanager
    def patch_root(self, alias, target):
        alias.symlink_to(target)
        with mock.patch.object(scratch, "ROOT", str(alias)):
            yield

    def test_a_mount_inside_keeps_the_folder(self):
        path = self.make("plain")
        (self.proc / "self/mountinfo").write_text(f"40 30 8:1 / {path}/deep rw - ext4 /dev/x rw\n")
        self.assertEqual(self.clean(8), ["plain"])

    def test_a_container_bind_mount_keeps_the_folder(self):
        for name in ("bound", "hostbound", "escaped", "free"):
            self.make(name)
        (self.proc / "self/ns").mkdir(parents=True)
        (self.proc / "self/ns/mnt").symlink_to("mnt:[1]")
        (self.proc / "self/mountinfo").write_text(
            f"30 1 8:2 / {self.root.parent} rw - xfs /dev/x rw\n"
            f"40 30 8:2 /s/hostbound/deep /srv/data rw - xfs /dev/x rw\n"
        )
        self.process(900001)
        (self.proc / "900001/ns").mkdir(parents=True)
        (self.proc / "900001/ns/mnt").symlink_to("mnt:[2]")
        (self.proc / "900001/mountinfo").write_text(
            "55 40 8:2 /s/bound/deep /mnt/data rw - xfs /dev/x rw\n"
            r"56 40 8:2 /s/escaped/sub\040dir /mnt/other rw - xfs /dev/x rw" + "\n"
        )
        self.assertEqual(self.clean(8), ["bound", "escaped", "hostbound"])

    def test_a_folder_with_another_accounts_subdir_stays_whole(self):
        owned = self.make("owned")
        (owned / "r").mkdir()
        (owned / "r/x").write_text("root")
        stuck = self.make(".t3os-gone-stuck")
        (stuck / "r").mkdir()
        (stuck / "r/x").write_text("root")
        self.make("free")
        lstat = os.lstat

        def foreign(p, *a, **k):
            st = lstat(p, *a, **k)
            if str(p).endswith("/r"):
                return mock.Mock(st_dev=st.st_dev, st_mode=st.st_mode, st_uid=os.geteuid() + 1,
                                 st_mtime=st.st_mtime, st_ctime=st.st_ctime,
                                 st_ino=st.st_ino, st_ctime_ns=st.st_ctime_ns)
            return st

        with mock.patch.object(os, "lstat", foreign):
            self.assertEqual(self.clean(8), [".t3os-gone-stuck", "owned"])
        self.assertTrue((owned / "deep/file").exists())
        self.assertTrue((stuck / "r/x").exists())

    def test_a_folder_taken_again_during_cleanup_stays(self):
        path = self.make("plain")
        found = scratch.old_entries(str(self.root), time.time() + 8 * DAY)
        os.rename(path, self.tmp / "moved")
        self.make("plain")
        scratch.clean(found, set())
        self.assertTrue(path.exists())

    def test_only_old_pytest_runs_leave_tmp(self):
        base = self.systmp / "pytest-of-me"
        for name in ("pytest-1", "pytest-2", "other"):
            (base / name).mkdir(parents=True)
        (base / "pytest-current").symlink_to(base / "pytest-1")
        (base / "pytest-1/.lock").write_text("900009")
        (base / "pytest-2/.lock").write_text("900008")
        self.process(900008)
        self.assertEqual(scratch.old_entries(str(base), time.time() + 2 * DAY, pytest=True), [])
        found = scratch.old_entries(str(base), time.time() + 4 * DAY, pytest=True)
        self.assertEqual([Path(p).name for p, _ in found], ["pytest-1"])

    @unittest.skipIf(os.geteuid() == 0, "as root, clean would set up the real system")
    def test_clean_makes_the_shared_folder(self):
        self.addCleanup(os.chdir, os.getcwd())
        self.run_command("clean")
        self.assertEqual(os.listdir(self.root), ["shared"])
        self.root.joinpath("shared").rmdir()
        self.root.rmdir()
        outside = self.tmp / "outside"
        (outside / "shared/x").mkdir(parents=True)
        self.root.symlink_to(outside)
        with mock.patch.object(time, "time", return_value=time.time() + 99 * DAY):
            self.run_command("clean")
        self.assertTrue((outside / "shared/x").exists())

    def test_only_a_separate_and_larger_home_gets_it(self):
        user = pwd.getpwuid(os.getuid())
        self.root.rmdir()
        real = os.stat

        def check(device, home_size, flags=0):
            def fake(path, *a, **k):
                if path in ("/", str(self.tmp)):
                    return mock.Mock(st_dev=1 if path == "/" else device)
                return real(path, *a, **k)
            with mock.patch.object(os, "stat", fake), \
                    mock.patch.object(os, "statvfs", return_value=mock.Mock(f_flag=flags)), \
                    mock.patch.object(shutil, "disk_usage", lambda p: usage(10, 100 if p == "/" else home_size)):
                scratch.setup(user)
            return self.root.exists()
        self.assertFalse(check(1, 500))
        self.assertFalse(check(2, 50))
        self.assertFalse(check(2, 500, scratch.ST_NOEXEC))
        self.assertTrue(check(2, 500))


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class ShellTests(Base):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "s"
        (self.root / "shared").mkdir(parents=True)
        self.hook = self.tmp / "hook.sh"
        self.hook.write_text((BOX / "usr/local/lib/t3os/agent-shell.sh").read_text().replace("/home/.tmp", str(self.root)))

    def shell(self, script='echo "${TMPDIR-unset}"', **env):
        env = {"PATH": "/usr/bin:/bin", "BASH_ENV": str(self.hook), **env}
        return subprocess.check_output(["bash", "-eu", "-c", script], text=True, stdin=subprocess.DEVNULL, env=env).split()

    def test_tmpdir(self):
        key = "01a2d385-5bb1-7583-a4b4-ce78dba077ad"
        claude = {"T3OS_AGENT": "claude", "CLAUDE_CODE_SESSION_ID": key}
        self.assertEqual(self.shell(), ["unset"])
        self.assertEqual(self.shell(**claude), [f"{self.root}/shared"])
        (self.root / scratch.short(key)).mkdir()
        (self.root / "abc").mkdir()
        self.assertEqual(self.shell(**claude), [f"{self.root}/dba077ad"])
        self.assertEqual(self.shell(CLAUDE_CODE_SESSION_ID="abc"), [f"{self.root}/abc"])
        self.assertEqual(self.shell(T3OS_AGENT="codex", CODEX_THREAD_ID="sub", CODEX_SESSION_ID=key),
                         [f"{self.root}/dba077ad"])
        self.assertEqual(self.shell(TMPDIR="/mine", **claude), ["/mine"])
        self.assertEqual(self.shell("""env -u TMPDIR bash -c 'echo "${TMPDIR-unset}"'""", **claude), ["unset"])
        self.assertEqual(self.shell(TMPDIR=f"{self.root}/gone", T3OS_TMP=key, **claude), [f"{self.root}/dba077ad"])

    @unittest.skipIf(os.geteuid() == 0, "root can write everywhere")
    def test_no_tmpdir_where_it_cannot_be_written(self):
        (self.root / "shared").chmod(0o500)
        self.assertEqual(self.shell(CODEX_THREAD_ID="abc"), ["unset"])
        shutil.rmtree(self.root)
        self.assertEqual(self.shell(CODEX_THREAD_ID="abc"), ["unset"])

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_tmux_does_not_pass_on_the_folder_of_one_session(self):
        for chosen, kept in (("/home/.tmp/12345678", "none"), ("/var/tmp", "/var/tmp")):
            with tempfile.TemporaryDirectory() as tmp:
                env = {"PATH": os.environ["PATH"], "HOME": tmp, "TMUX_TMPDIR": tmp, "SHELL": "/bin/sh",
                       "TMPDIR": chosen, "T3OS_TMP": "abc"}
                tmux = ["tmux", "-f", str(BOX / "etc/tmux.conf")]
                try:
                    subprocess.run([*tmux, "new-session", "-d", f'echo "${{TMPDIR:-none}} ${{T3OS_TMP:-none}}" >{tmp}/out; '
                                    "tmux wait-for -S done; sleep 60"], env=env, check=True, timeout=10)
                    subprocess.run([*tmux, "wait-for", "done"], env=env, check=True, timeout=10)
                    self.assertEqual(Path(tmp, "out").read_text(), f"{kept} none\n")
                finally:
                    subprocess.run([*tmux, "kill-server"], env=env, capture_output=True)


class NoticeTests(Base):
    def setUp(self):
        super().setUp()
        self.full = {"/": 50, "/home": 50, "/t3": 50}
        devices = {"/": 1, "/home": 2, "/t3": 3, "/same": 2}
        self.patch(t3os, CACHE=self.tmp / "cache", HISTORY=self.tmp / "none", newest_release=lambda: None,
                   VOLUMES=[(p, p, f"look-{p}") for p in ("/", "/home", "/same", "/t3")])
        self.devices = devices

    def notice(self):
        real, out = os.stat, io.StringIO()

        def fake(path, *a, **k):
            return mock.Mock(st_dev=self.devices[path]) if path in self.devices else real(path, *a, **k)
        with mock.patch.object(os, "stat", fake), \
                mock.patch.object(shutil, "disk_usage", lambda p: usage(self.full[p])), \
                mock.patch.object(sys, "argv", ["t3os", "update", "--notice"]), contextlib.redirect_stdout(out):
            self.assertEqual(t3os.main(), 0)
        return out.getvalue()

    def test_notice_from_80_percent(self):
        self.full["/"] = 79
        self.assertEqual(self.notice(), "")
        self.full["/"] = 80
        out = self.notice()
        self.assertIn("/ is 80% full, 20 GB free (look at look-/)", out)
        self.assertIn("t3os update told", out)
        self.full.update({"/home": 90, "/t3": 95})
        out = self.notice()
        self.assertIn("/home is 90% full, 10 GB free", out)
        self.assertIn("/t3 is 95% full, 5 GB free", out)
        self.assertEqual(len(out.splitlines()), 1)
        t3os.notice_state(told=time.time())
        self.assertEqual(self.notice(), "")

    def test_notice_when_the_cache_cannot_be_written(self):
        self.full["/home"] = 100
        with mock.patch.object(t3os, "CACHE", Path("/dev/null/x")):
            self.assertIn("/home is 100% full, 0 GB free", self.notice())

    def test_notice_during_an_update(self):
        self.full["/home"] = 100
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60))
        with mock.patch.object(t3os, "open_start", lambda entries: {"time": started}):
            self.assertIn("/home is 100% full", self.notice())
            t3os.notice_state(told=time.time())
            self.assertEqual(self.notice(), "")

    def test_notice_when_the_disk_fills_during_the_request(self):
        self.full["/home"] = 99
        real = t3os.notice_state

        def save(**change):
            if change.get("newest"):
                raise OSError("No space left on device")
            return real(**change)
        with mock.patch.object(t3os, "notice_state", save), mock.patch.object(t3os, "newest_release", lambda: ("1", "", "")):
            self.assertIn("/home is 99% full", self.notice())

    def test_a_broken_volume_is_skipped(self):
        self.full["/t3"] = 85
        with mock.patch.object(t3os, "VOLUMES", [(str(self.tmp / "missing"), "m", "m"), ("/t3", "t3", "x")]):
            self.assertIn("t3 is 85% full", self.notice())

    def test_update_actions_do_not_silence_disk_notices(self):
        history = self.tmp / "history.jsonl"
        old = t3os.Release("0.0.1", "alpha", "a" * 40)
        new = t3os.Release("0.0.2", "alpha", "b" * 40)
        start = {"time": "2026-12-22T03:10:00Z", "kind": "update-started", "version": old.version, "stage": old.stage,
                 "commit": old.commit, "modified": False, "target": new._asdict(), "attempt": 2}
        history.write_text(json.dumps({"time": "2026-12-22T03:00:00Z", "kind": "install", "version": old.version,
                                       "stage": old.stage, "commit": old.commit, "modified": False}) + "\n" +
                           json.dumps(start) + "\n")

        def fake_append(entry):
            with history.open("a") as f:
                f.write(json.dumps(entry) + "\n")

        with mock.patch.object(t3os, "HISTORY", history), mock.patch.object(t3os, "append", fake_append), \
                mock.patch.object(t3os, "newest_release", lambda: new), \
                mock.patch.object(sys, "argv", ["t3os", "update", "stopped", "paused", "--attempt", "2"]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(t3os.main(), 0)
            self.full["/home"] = 90
            out = self.notice()
            self.assertIn("/home is 90% full", out)
            self.assertNotIn("0.0.2 is out", out)
            with mock.patch.object(sys, "argv", ["t3os", "update", "told"]), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(t3os.main(), 0)
            self.assertEqual(self.notice(), "")
            with mock.patch.object(t3os.time, "time", return_value=time.time() + DAY + 1):
                out = self.notice()
            self.assertIn("/home is 90% full", out)
            self.assertIn("0.0.2 is out", out)


if __name__ == "__main__":
    unittest.main()
