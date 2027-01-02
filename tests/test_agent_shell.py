"""Exercise both agent startup paths with a fake space and an X socket."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1] / "stick/root"
HOOK = "/usr/local/lib/t3os/agent-shell.sh"


class AgentShellTests(unittest.TestCase):
    def test_shell_follows_screen_without_replacing_user_environment(self):
        settings = json.loads((ROOT / "etc/claude-code/managed-settings.json").read_text())
        self.assertNotIn("CLAUDE_ENV_FILE", settings["env"])
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as x:
            base = Path(tmp)
            hook = base / "agent-shell.sh"
            hook.write_text((ROOT / HOOK[1:]).read_text().replace("/tmp/", tmp + "/"))
            mapping = base / "t3os-spaces/by-key/session"
            mapping.parent.mkdir(parents=True)
            sock = base / ".X11-unix/X101"
            sock.parent.mkdir()
            x.bind(str(sock))

            # Claude runs SessionStart with a per-hook file. Test the file alone,
            # without BASH_ENV, alongside a user's own env file.
            session = base / "session-env/session/sessionstart-hook-0.sh"
            session.parent.mkdir(parents=True)
            command = settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]
            subprocess.run(["sh", "-c", command.replace(HOOK, str(hook))],
                           env={"CLAUDE_ENV_FILE": str(session)}, check=True)
            user_env = base / "env.sh"
            user_env.write_text("export PNPM_HOME=mine\n")

            def display(**env):
                # Codex gives its shells /dev/null. Bash skips BASH_ENV on a socket.
                return subprocess.check_output(
                    ["bash", "-eu", "-c", """
                    if [[ -n ${CLAUDE_CODE_SESSION_ID:-} ]]; then
                        . "$CLAUDE_ENV_FILE"
                        . "$SESSION"
                        test "$PNPM_HOME" = mine
                    fi
                    echo "${DISPLAY-unset}"
                    """], text=True, stdin=subprocess.DEVNULL, env={"DISPLAY": ":99", **env}).strip()

            claude = dict(CLAUDE_CODE_SESSION_ID="session", CLAUDE_ENV_FILE=str(user_env), SESSION=str(session))
            codex = dict(CODEX_THREAD_ID="session", BASH_ENV=str(hook))
            for env in (claude, codex):
                self.assertEqual(display(**env), "unset")
                mapping.write_text(":101\n")
                self.assertEqual(display(**env), ":101")
                self.assertEqual(display(DISPLAY=":380", **env), ":380")
                mapping.write_text(":102\n")  # no X socket
                self.assertEqual(display(**env), "unset")
                mapping.unlink()
            self.assertEqual(display(BASH_ENV=str(hook)), ":99")

            # One agent starts the other. Each one gets its own screen, or none before it has one.
            (mapping.parent / "outer").write_text(":101\n")
            sock.with_name("X102").touch()
            for inner in (dict(T3OS_AGENT="codex", CODEX_THREAD_ID="inner", CLAUDE_CODE_SESSION_ID="outer"),
                          dict(T3OS_AGENT="claude", CLAUDE_CODE_SESSION_ID="inner", CODEX_THREAD_ID="outer"),
                          dict(T3OS_AGENT="claude", CLAUDE_CODE_SESSION_ID="inner")):  # Claude in Claude
                env = dict(claude, BASH_ENV=str(hook), T3OS_SCREEN="outer :101", **inner) | inner
                with self.subTest(inner=inner), socket.socket(socket.AF_UNIX) as own:
                    self.assertEqual(display(**env | {"DISPLAY": ":101"}), "unset")
                    self.assertEqual(display(**env | {"DISPLAY": ":380"}), ":380")  # such as xvfb-run
                    sock.with_name("X102").unlink()
                    own.bind(str(sock.with_name("X102")))
                    (mapping.parent / "inner").write_text(":102\n")
                    self.assertEqual(display(**env | {"DISPLAY": ":101"}), ":102")
                    (mapping.parent / "inner").unlink()

            # Every account can write to /tmp. Another one can link the name to a folder
            # of this user, but cannot make a folder that this user owns.
            mapping.write_text(":101\n")
            self.assertEqual(display(**codex), ":101")
            (base / "t3os-spaces").rename(base / "real")
            (base / "t3os-spaces").symlink_to(base / "real")
            self.assertEqual(display(**codex), "unset")

    def test_env_u_display_stays_unset_in_child_bash_scripts(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as x1, socket.socket(socket.AF_UNIX) as x2:
            base = Path(tmp)
            hook = base / "agent-shell.sh"
            hook.write_text((ROOT / HOOK[1:]).read_text().replace("/tmp/", tmp + "/"))
            by_key = base / "t3os-spaces/by-key"
            by_key.mkdir(parents=True)
            (by_key / "session").write_text(":101\n")
            (by_key / "inner").write_text(":102\n")
            (base / ".X11-unix").mkdir()
            x1.bind(str(base / ".X11-unix/X101"))
            x2.bind(str(base / ".X11-unix/X102"))

            for agent_env in (
                {"T3OS_AGENT": "codex", "CODEX_THREAD_ID": "session"},
                {"T3OS_AGENT": "claude", "CLAUDE_CODE_SESSION_ID": "session"},
            ):
                # A child stays headless even with a private mapping. A nested agent gets its screen.
                for extra, parent, nested in (({}, ":101", ":102"), ({"T3OS_DISPLAY": ":99"}, ":99", ":99")):
                    with self.subTest(agent=agent_env["T3OS_AGENT"], display=parent):
                        env = {"PATH": "/usr/bin:/bin", "BASH_ENV": str(hook), **agent_env, **extra}
                        out = subprocess.check_output(
                            ["bash", "-c", """
                            echo "$DISPLAY"
                            env -u DISPLAY bash -c 'echo "${DISPLAY-unset}"'
                            DISPLAY=:380 bash -c 'echo "$DISPLAY"'  # such as xvfb-run
                            env -u DISPLAY T3OS_AGENT=codex CODEX_THREAD_ID=inner bash -c 'echo "${DISPLAY-unset}"'
                            """], text=True, stdin=subprocess.DEVNULL, env=env)
                        self.assertEqual(out.split(), [parent, "unset", ":380", nested])


BIN = "/usr/local/lib/t3os/agent-bin"


class ScopedPkillTests(unittest.TestCase):
    def load_pkill(self):
        loader = importlib.machinery.SourceFileLoader("t3os_pkill", str(ROOT / BIN[1:] / "pkill"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("t3os_pkill", loader))
        with mock.patch.object(sys, "dont_write_bytecode", True):
            loader.exec_module(module)
        return module

    def test_only_agent_shells_find_it(self):
        def path(**env):
            return subprocess.check_output(
                ["bash", "-eu", "-c", '. "$HOOK"; . "$HOOK"; echo "$PATH"'], text=True,
                env={"HOOK": str(ROOT / HOOK[1:]), "PATH": "/usr/bin:/bin", **env}).strip()
        self.assertEqual(path(CODEX_THREAD_ID="one"), BIN + ":/usr/bin:/bin")
        self.assertTrue(path(CODEX_THREAD_ID="one", PATH="/usr/bin:/bin:" + BIN).startswith(BIN + ":"))
        self.assertEqual(path(), "/usr/bin:/bin")

    def test_codex_subagent_and_tmux_server_scoping(self):
        pkill = self.load_pkill()
        self.assertEqual(pkill.session({"T3OS_AGENT": "codex", "CODEX_SESSION_ID": "sess1", "CODEX_THREAD_ID": "sub1"}),
                         ("CODEX_SESSION_ID", "sess1"))
        self.assertEqual(pkill.session({"T3OS_AGENT": "codex", "CODEX_THREAD_ID": "one"}),
                         ("CODEX_THREAD_ID", "one"))
        self.assertEqual(pkill.session({"T3OS_AGENT": "claude", "CLAUDE_CODE_SESSION_ID": "c1", "CODEX_SESSION_ID": "sess1"}),
                         ("CLAUDE_CODE_SESSION_ID", "c1"))
        with tempfile.TemporaryDirectory() as tmp:
            proc, spaces = Path(tmp, "proc"), Path(tmp, "spaces")
            (spaces / "by-key").mkdir(parents=True)
            (spaces / "by-key/main").write_text(":107\n")
            entries = {
                1001: ("tmux: server\n", "CODEX_SESSION_ID=sess1\0CODEX_THREAD_ID=main\0", ""),
                1002: ("python3\n", "CODEX_SESSION_ID=sess1\0CODEX_THREAD_ID=sub1\0", ""),
                1003: ("python3\n", "CODEX_SESSION_ID=sess2\0CODEX_THREAD_ID=other\0", ""),
                1004: ("chrome\n", "", "0::/t3os.slice/t3os-space-7.slice/x.service\n"),
                # A job in a tmux server that started before tmux.conf cleared CODEX_SESSION_ID.
                1005: ("python3\n", "CODEX_SESSION_ID=sess1\0", ""),
            }
            for pid, (comm, environ, cgroup) in entries.items():
                p = proc / str(pid)
                p.mkdir(parents=True)
                (p / "comm").write_text(comm)
                (p / "environ").write_text(environ)
                (p / "cgroup").write_text(cgroup)
            killed, opened, closed = [], [], []
            found = subprocess.CompletedProcess([], 0, "\n".join(map(str, entries)) + "\n", "")
            err = io.StringIO()
            with mock.patch.multiple(pkill, PROC=str(proc), SPACES=str(spaces)), \
                    mock.patch.dict(os.environ, {"T3OS_AGENT": "codex", "CODEX_SESSION_ID": "sess1", "CODEX_THREAD_ID": "main"}, clear=True), \
                    mock.patch.object(pkill.subprocess, "run", return_value=found), \
                    mock.patch.object(pkill.os, "pidfd_open", side_effect=lambda pid: (opened.append(pid), pid)[1], create=True), \
                    mock.patch.object(pkill.signal, "pidfd_send_signal", side_effect=lambda fd, sig: killed.append((fd, sig)), create=True), \
                    mock.patch.object(pkill.os, "close", side_effect=closed.append), \
                    contextlib.redirect_stderr(err):
                code = pkill.main(["-f", "job"])
            self.assertEqual(code, 0)
            self.assertEqual(killed, [(1002, signal.SIGTERM), (1004, signal.SIGTERM)])
            self.assertEqual(sorted(opened), sorted(closed))
            self.assertIn("left 3 matching processes outside this agent session running", err.getvalue())


@unittest.skipUnless(sys.platform == "linux" and os.path.exists("/usr/bin/pkill"), "needs Linux and procps")
class ScopedPkillProcessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.spaces = Path(tmp.name, "spaces")
        (self.spaces / "by-key").mkdir(parents=True)
        self.wrapper = Path(tmp.name, "pkill")
        self.wrapper.write_text((ROOT / BIN[1:] / "pkill").read_text().replace("/tmp/t3os-spaces", str(self.spaces)))
        self.name = f"probe{os.getpid()}"

    def start(self, **env):
        child = subprocess.Popen([self.name, "60"], executable=shutil.which("sleep"), env=env)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        while self.name.encode() not in Path(f"/proc/{child.pid}/cmdline").read_bytes():
            time.sleep(0.01)
        return child

    def pkill(self, *args, **env):
        return subprocess.run([sys.executable, "-IS", str(self.wrapper), *args], env=env, capture_output=True, text=True)

    def test_stops_only_processes_of_the_same_session(self):
        for var in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
            with self.subTest(var=var):
                other, mine, nobody = self.start(**{var: "two"}), self.start(**{var: "one"}), self.start()
                done = self.pkill("-KILL", "-f", f"^{self.name}", **{var: "one"})
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(mine.wait(5), -signal.SIGKILL)
                self.assertIn("left 2 matching processes", done.stderr)
                self.assertIn(f"/usr/bin/pkill -KILL -f '^{self.name}'", done.stderr)
                done = self.pkill("-f", f"^{self.name}", **{var: "one"})
                self.assertEqual(done.returncode, 1)
                self.assertEqual([other.poll(), nobody.poll()], [None, None])
                for child in (other, nobody):
                    child.kill()
                    child.wait()

    def test_newest_means_the_newest_of_this_session(self):
        me = {"CODEX_THREAD_ID": "one"}
        old, new, other = self.start(**me), self.start(**me), self.start(CODEX_THREAD_ID="two")
        self.assertEqual(self.pkill("-9", "-nf", f"^{self.name}", **me).returncode, 0)
        self.assertEqual(new.wait(5), -signal.SIGKILL)
        self.assertEqual([old.poll(), other.poll()], [None, None])
        self.assertEqual(self.pkill("--signal=HUP", "-P", str(os.getpid()), "-f", f"^{self.name}", **me).returncode, 0)
        self.assertEqual(old.wait(5), -signal.SIGHUP)

    def test_newest_without_a_pattern_stays_in_the_session(self):
        me = {"CODEX_THREAD_ID": f"alone{os.getpid()}"}
        mine, other = self.start(**me), self.start(CODEX_THREAD_ID="two")
        # Stand-ins, so that a broken wrapper cannot stop a process of whoever runs the tests.
        fake = self.spaces.parent / "pgrep"
        fake.write_text(f"#!/bin/sh\necho {mine.pid}\necho {other.pid}\n")
        fake.chmod(0o755)
        self.wrapper.write_text(self.wrapper.read_text().replace('"/usr/bin/pkill"', '"/bin/false"')
                                .replace('"/usr/bin/pgrep"', repr(str(fake))))
        self.assertEqual(self.pkill("-n", **me).returncode, 0)
        self.assertEqual(mine.wait(5), -signal.SIGTERM)
        self.assertIsNone(other.poll())

    def test_many_matches_with_few_open_files(self):
        me = {"CODEX_THREAD_ID": "one"}
        children = [self.start(**me) for _ in range(12)]
        done = subprocess.run(["sh", "-c", 'ulimit -n 10; exec "$@"', "sh", sys.executable, "-IS", str(self.wrapper),
                               "-c", "-f", f"^{self.name}"], env=me, capture_output=True, text=True)
        self.assertEqual(done.stdout, "12\n", done.stderr)
        self.assertEqual({child.wait(5) for child in children}, {-signal.SIGTERM})

    def test_stops_apps_on_the_screen_of_the_session(self):
        # Chrome hides its environment, so the cgroup of the screen counts too.
        fake = self.spaces.parent / "proc"
        app = self.start()
        (fake / str(app.pid)).mkdir(parents=True)
        (fake / str(app.pid) / "cgroup").write_text("0::/t3os.slice/t3os-space.slice/t3os-space-7.slice/x.service\n")
        self.wrapper.write_text(self.wrapper.read_text().replace('"/proc"', repr(str(fake))))
        self.assertEqual(self.pkill("-f", f"^{self.name}", CODEX_THREAD_ID="one").returncode, 1)
        (self.spaces / "by-key/one").write_text(":107\n")
        self.assertEqual(self.pkill("-f", f"^{self.name}", CODEX_THREAD_ID="one").returncode, 0)
        self.assertEqual(app.wait(5), -signal.SIGTERM)

    def test_every_spelling_stays_in_the_session(self):
        me, pattern = {"CODEX_THREAD_ID": "one"}, f"^{self.name} 60$"
        other = self.start(CODEX_THREAD_ID="two")
        for args in (("-f", "-KILL", pattern), (pattern, "-fx", "-9"), ("--full", "--signal", "kill", pattern),
                     ("--ful", "-hup", "--", pattern), ("-fe", pattern), ("-cf", pattern), ("-RTMIN+2", "-f", pattern)):
            with self.subTest(args=args):
                mine = self.start(**me)
                done = self.pkill(*args, **me)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertLess(mine.wait(5), 0)
                if "-fe" in args:
                    self.assertIn(f"killed (pid {mine.pid})", done.stdout)
                if "-cf" in args:
                    self.assertEqual(done.stdout, "1\n")
        mine = self.start(**me)
        for args in (("--signal", "0", "-TERM"), ("-TERM", "--signal=0")):
            self.assertEqual(self.pkill(*args, "-f", pattern, **me).returncode, 0)
        for args in (("-9", "-TERM"), ("-9", "-io")):  # /usr/bin/pkill reads -io as two options
            self.assertEqual(self.pkill(*args, "-f", pattern, **me).returncode, 2)
        self.assertIsNone(mine.poll())
        done = self.pkill("-q", "1", "-f", pattern, **me)
        self.assertEqual(done.returncode, 2)
        self.assertIn("/usr/bin/pkill -q 1", done.stderr)
        self.assertIsNone(other.poll())

    def test_codex_subagent_and_tmux_server_processes(self):
        sub = self.start(CODEX_SESSION_ID="sess1", CODEX_THREAD_ID="sub")
        other = self.start(CODEX_SESSION_ID="sess2", CODEX_THREAD_ID="other")
        old_pane = self.start(CODEX_SESSION_ID="sess1")  # in a tmux server from before the new tmux.conf
        done = self.pkill("-f", f"^{self.name}", T3OS_AGENT="codex", CODEX_SESSION_ID="sess1", CODEX_THREAD_ID="main")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sub.wait(5), -signal.SIGTERM)
        self.assertIn("left 2 matching processes", done.stderr)
        for child in (other, old_pane):
            self.assertIsNone(child.poll())
            child.kill()
            child.wait()

        fake = self.spaces.parent / "proc"
        server = self.start(CODEX_SESSION_ID="sess1", CODEX_THREAD_ID="main")
        (fake / str(server.pid)).mkdir(parents=True)
        (fake / str(server.pid) / "comm").write_text("tmux: server\n")
        (fake / str(server.pid) / "environ").write_text("CODEX_SESSION_ID=sess1\0CODEX_THREAD_ID=main\0")
        self.wrapper.write_text(self.wrapper.read_text().replace('"/proc"', repr(str(fake))))
        done = self.pkill("-f", f"^{self.name}", T3OS_AGENT="codex", CODEX_SESSION_ID="sess1", CODEX_THREAD_ID="main")
        self.assertEqual(done.returncode, 1)
        self.assertIn("left 1 matching process outside this agent session running", done.stderr)
        self.assertIsNone(server.poll())

    def test_other_forms_and_errors_are_those_of_pkill(self):
        me = {"CODEX_THREAD_ID": "one"}
        mine = self.start(**me)
        for args in ((), ("-f",), ("-f", "("), ("--version",), ("-n", "-o", "-f", f"^{self.name}"),
                     ("--full=no", f"^{self.name}")):
            with self.subTest(args=args):
                real = subprocess.run(["pkill", *args], executable="/usr/bin/pkill", capture_output=True, text=True)
                done = self.pkill(*args, **me)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (real.returncode, real.stdout, real.stderr))
        self.assertIsNone(mine.poll())
        child = mine
        self.assertEqual(self.pkill("-f", f"^{self.name}").returncode, 0, "no session")
        self.assertEqual(child.wait(5), -signal.SIGTERM)
