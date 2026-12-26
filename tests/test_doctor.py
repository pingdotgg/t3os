"""Tests for the pure parsers in bin/t3os-doctor. Run: python3 -m unittest discover tests"""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_path = Path(__file__).resolve().parent.parent / "bin/t3os-doctor"
_loader = importlib.machinery.SourceFileLoader("t3os_doctor", str(_path))
_spec = importlib.util.spec_from_loader("t3os_doctor", _loader)
doctor = importlib.util.module_from_spec(_spec)
_loader.exec_module(doctor)


class OrphanTests(unittest.TestCase):
    def test_a_service_of_its_own_is_not_an_orphan(self):
        units = {"11": "app.slice/run-u5.service", "12": "app.slice/t3code.service", "13": "session-4.scope"}
        rows = ["10 1 9-00:00:00 /usr/lib/systemd/systemd --user", *(f"{pid} 10 2-00:00:00 node vite" for pid in units)]

        def orphans(*pids):
            cgroups = {f"/proc/{pid}/cgroup": f"0::/user.slice/{units[pid]}\n" for pid in pids}
            text = "\n".join([rows[0], *(row for row in rows[1:] if row.split()[0] in pids)])
            with mock.patch.object(doctor, "run", return_value=(0, text, "")), \
                    mock.patch.object(doctor, "read", side_effect=lambda path: cgroups[path]):
                return doctor.jobs_orphans(None)
        self.assertEqual(orphans("11")[0], doctor.OK)
        self.assertEqual(orphans("11", "12", "13"), (doctor.WARN, "2 orphan dev servers, oldest 2 days"))


class ShellTests(unittest.TestCase):
    def test_node_on_the_path_can_fail_to_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = object.__new__(doctor.Box)
            box.home, box.path, box.env = Path(tmp), tmp, {"PATH": tmp}
            node = box.home / "node"
            node.write_text("#!/bin/sh\necho 'no runtime selected'\nexit 1\n")
            node.chmod(0o755)
            self.assertEqual(doctor.shell_node(box), (doctor.FAIL, "node --version failed"))

            node.write_text("#!/bin/sh\necho v22.0.0\n")
            self.assertEqual(doctor.shell_node(box), (doctor.OK, "v22.0.0"))


class DesktopMcpTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.box = object.__new__(doctor.Box)
        self.box.home, self.box.env = Path(tmp.name), {"HOME": tmp.name}
        self.script = "/usr/local/lib/t3os/desktop_mcp.py"
        self.command = ["/usr/bin/python3", self.script]
        server = {"command": self.command[0], "args": [self.script]}
        (self.box.home / ".claude.json").write_text(json.dumps({"mcpServers": {"desktop": server}}))
        self.config = self.box.home / ".codex/config.toml"
        self.config.parent.mkdir()
        self.settings = (f'[mcp_servers.desktop]\ncommand="/usr/bin/python3"\nargs=["{self.script}"]\n'
                         'default_tools_approval_mode="approve"\n')
        probe = mock.patch.object(doctor, "mcp_tools", return_value=(["screenshot", "screen_info"], ""))
        self.probe = probe.start()
        self.addCleanup(probe.stop)

    @unittest.skipIf(sys.version_info < (3, 11), "needs tomllib")
    def test_codex_settings_are_checked_even_when_claude_works(self):
        for settings, status, detail in (
            (self.settings, doctor.OK, "Claude Code and Codex"),
            ("", doctor.FAIL, "not set up in Codex"),
            ("\ufeff" + self.settings, doctor.OK, "Claude Code and Codex"),
            ("[broken", doctor.FAIL, "could not read Codex settings"),
            (self.settings + 'disabled_tools=["screenshot"]', doctor.FAIL, "missing screenshot"),
            (self.settings + 'enabled_tools=["click"]', doctor.FAIL, "missing screen_info"),
            (self.settings + 'enabled_tools=[]', doctor.FAIL, "missing screen_info"),
            (self.settings + "enabled=false\n", doctor.FAIL, "disabled in Codex"),
            (self.settings.replace(self.script, "/missing.py"), doctor.FAIL, "Codex does not point"),
            (self.settings.replace("/usr/bin/python3", "/other"), doctor.FAIL, "Codex does not point"),
            (self.settings.replace("default_tools", "# default_tools"), doctor.FAIL, "Codex asks"),
        ):
            with self.subTest(settings=settings):
                self.config.write_text(settings)
                self.probe.reset_mock()
                result, message = doctor.screen_desktop_mcp(self.box)
                self.assertEqual(result, status)
                self.assertIn(detail, message)
                self.probe.assert_called_once_with(self.command, self.box.env)

    @unittest.skipIf(sys.version_info < (3, 11), "needs tomllib")
    def test_a_different_codex_server_must_have_the_desktop_tools(self):
        self.config.write_text(self.settings.replace("/usr/bin/python3", "/opt/t3os/desktop-mcp/bin/python"))
        self.probe.side_effect = [(["screenshot", "screen_info"], ""), (["screenshot"], "")]
        self.assertEqual(doctor.screen_desktop_mcp(self.box), (doctor.FAIL, "Codex desktop server: missing screen_info"))

    def test_older_python_asks_codex_to_read_the_settings(self):
        self.config.write_text('model_instructions_file="instructions.md"\n' + self.settings)
        instructions = self.config.parent / "instructions.md"
        instructions.write_text("Test instructions")
        cmd = ["codex", "mcp", "get", "desktop", "-c", "model_instructions_file=" + json.dumps(str(instructions))]
        text = "desktop\n  enabled_tools: screen_info, screenshot\n  default_tools_approval_mode: approve\n"
        transport = {"command": self.command[0], "args": [self.script]}
        with mock.patch.dict(sys.modules, tomllib=None), mock.patch.object(doctor, "run") as run:
            for tools, status in ((["screen_info", "screenshot"], doctor.OK),
                                  (["screen_info, screenshot"], doctor.FAIL), ([], doctor.FAIL)):
                with self.subTest(tools=tools):
                    server = dict(enabled=True, transport=transport, enabled_tools=tools, disabled_tools=None)
                    run.side_effect = [(0, text, ""), (0, json.dumps(server), "")]
                    self.assertEqual(doctor.screen_desktop_mcp(self.box)[0], status)
                    env = run.call_args.kwargs["env"]
                    self.assertEqual(run.call_args_list, [mock.call(cmd, env=env), mock.call(cmd + ["--json"], env=env)])
                    self.assertFalse(Path(env["CODEX_HOME"]).exists())
                    run.reset_mock()
            run.side_effect = [(0, text, ""), (0, "invalid", "")]
            self.assertIn("could not read Codex settings", doctor.screen_desktop_mcp(self.box)[1])
            run.side_effect = [(1, "", "Error: failed to load bootstrap configuration")]
            self.assertIn("could not read Codex settings", doctor.screen_desktop_mcp(self.box)[1])
            run.side_effect = [(0, "desktop (disabled)\n", "")]
            self.assertIn("disabled in Codex", doctor.screen_desktop_mcp(self.box)[1])


class ParserTests(unittest.TestCase):
    def test_parse_etime(self):
        self.assertEqual(doctor.parse_etime("05:09"), 309)
        self.assertEqual(doctor.parse_etime("02:05:09"), 7509)
        self.assertEqual(doctor.parse_etime("21-02:05:09"), 21 * 86400 + 7509)

    def test_pmset_values_reads_the_leading_number(self):
        text = " sleep                1 (sleep prevented by Amphetamine, powerd)\n SleepDisabled\t\t1\n womp 0\n"
        self.assertEqual(doctor.pmset_values(text), {"sleep": 1, "SleepDisabled": 1, "womp": 0})

    def test_toml_top_ignores_keys_inside_sections(self):
        text = 'model = "x"\nsandbox_mode = "danger-full-access"\n[profiles.safe]\napproval_policy = "never"\n'
        self.assertEqual(doctor.toml_top(text, "sandbox_mode"), "danger-full-access")
        self.assertIsNone(doctor.toml_top(text, "approval_policy"))

    def test_snapper_subvolumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "root").write_text('SUBVOLUME="/"\nFSTYPE="btrfs"\n')
            Path(tmp, "home").write_text('SUBVOLUME="/home"\n')
            self.assertEqual(doctor.snapper_subvolumes(Path(tmp)), ["/home", "/"])

    def test_parse_vdo_pools_skips_pools_without_a_value(self):
        out = "  workpool  41.27\n  other\n"
        self.assertEqual(doctor.parse_vdo_pools(out), {"workpool": 41.27})

    def test_open_ports_reads_lists_and_skips_an_empty_set(self):
        tcp = "\tset public_tcp {\n\t\ttype inet_service\n\t\telements = { 22, 80,\n\t\t\t     3000-3010 }\n\t}\n"
        udp = "\tset public_udp {\n\t\ttype inet_service\n\t}\n"
        private = "\tset private4 {\n\t\telements = { 198.51.100.0/24 }\n\t}\n"
        self.assertEqual(doctor.open_ports(tcp + udp + private), "TCP 22, 80, 3000-3010")

    def test_parse_dimm_bytes_skips_empty_slots_and_module_limits(self):
        text = "\tSize: 64 GB\n\tSize: No Module Installed\n\tSize: 512 MB\n\tVolatile Size: 64 GB\n"
        self.assertEqual(doctor.parse_dimm_bytes(text), 64 * 2**30 + 512 * 2**20)

    def test_swap_target_is_what_storage_sh_makes(self):
        gb = 2**30
        for group, ram, size in ((61, 8, 7), (126, 8, 15), (500, 16, 32), (500, 64, 62), (1800, 64, 64)):
            self.assertEqual(doctor.swap_target(ram * gb, group * gb + 5) // gb, size)
        self.assertEqual(doctor.swap_target(64 * gb, None), 64 * gb)

    def test_connect_reports_the_last_transition(self):
        up = "T3 Connect is reachable from other devices. Tunnel connected\n"
        down = "✕ T3 Connect is NOT reachable from other devices\n  cause: dns_failed\n"
        status, detail = doctor.connect_log_status(up + down)
        self.assertEqual(status, doctor.WARN)
        self.assertIn("DNS", detail)
        self.assertEqual(doctor.connect_log_status(down + up)[0], doctor.OK)

    def test_version_points_to_the_newest_release(self):
        def status(*lines, newest="version=0.0.10\nstage=alpha\ncommit=" + "b" * 40):
            return doctor.version_status("\n".join(map(json.dumps, lines)), newest)

        old = {"version": "0.0.9", "commit": "a" * 40, "modified": False}
        new = {"version": "0.0.10", "commit": "b" * 40, "modified": False}
        self.assertEqual(status(new)[0], doctor.OK)
        self.assertEqual(status(old)[0], doctor.WARN)
        self.assertEqual(status({"version": None, "commit": None})[0], doctor.WARN)
        self.assertEqual(status()[0], doctor.WARN)
        self.assertEqual(status(old, newest="")[0], doctor.SKIP)
        result, detail = status(old, new)
        self.assertEqual(result, doctor.OK)
        self.assertIn("installed as 0.0.9 (aaaaaaa)", detail)
        self.assertIn("not a released build", status({**new, "modified": True})[1])

    def test_shared_results_have_no_private_names(self):
        host = {"name": "octocat@attic-pc", "hostname": "attic-pc", "user": "octocat", "os": "Linux 7.3.0-15-generic",
                "checks": {name: {"status": "FAIL", "detail": detail} for name, detail in {
                    "boot.tailscale": "attic-pc.your-tailnet.ts.net",
                    "boot.kernel": "7.3.0-15-generic",
                    "sandbox.kvm": "no access: sudo usermod -aG kvm octocat, then reboot",
                    "limits.disk": "not mounted: /home/octocat/.t3/userdata, /home/octocat/.t3/runtime",
                    "screen.browser": "error in '/home/octocat/.cache/x' from 192.0.2.20 or 2001:db8:0:1::3",
                }.items()}}
        shared = doctor.mask(host, 1)
        for private in ("octocat", "attic", "your-tailnet", "192.0.2", "2001"):
            self.assertNotIn(private, str(shared))
        self.assertEqual(shared["checks"]["boot.kernel"]["detail"], "7.3.0-15-generic")
        error = doctor.mask({"name": "octocat@attic-pc", "error": "octocat@attic-pc: Permission denied (publickey).",
                             "checks": {}}, 2)["error"]
        self.assertEqual(error, "USER@box2: Permission denied (publickey).")

    def test_no_part_of_a_dotted_host_name_is_left(self):
        # The order of a set changes with the hash seed, so one run can pass by luck.
        code = """if True:
            import importlib.machinery, importlib.util, sys
            loader = importlib.machinery.SourceFileLoader("doctor", sys.argv[1])
            doctor = importlib.util.module_from_spec(importlib.util.spec_from_loader("doctor", loader))
            loader.exec_module(doctor)
            text = "attic-pc.smithfamily.example attic-pc Attic-PC.local: on attic-pc. Next, attic-pc-2 and Attic Net 5G"
            for names in ({"attic-pc.smithfamily.example", "attic-pc"}, {"attic-pc"}):
                print(doctor.masker("box", names, "octocat", ["Attic Net", "Attic Net 5G"])(text))
        """
        for seed in range(8):
            out = subprocess.run([sys.executable, "-B", "-c", code, str(_path)], env={**os.environ, "PYTHONHASHSEED": str(seed)},
                                 capture_output=True, text=True, check=True).stdout
            self.assertEqual(out.splitlines(), ["box box box: on box. Next, attic-pc-2 and [redacted]"] * 2, seed)

    def test_t3_home_follows_the_service(self):
        home = Path("/home/octocat")
        self.assertEqual(doctor.t3_home(["PATH=/bin", "T3CODE_HOME=/srv/t3"], home), Path("/srv/t3"))
        self.assertEqual(doctor.t3_home(["PATH=/bin", "T3CODE_HOME="], home), home / ".t3")

    def test_another_t3_folder_keeps_its_name_private(self):
        box = object.__new__(doctor.Box)
        box.home = Path("/home/octocat")
        for t3, shown in (("/srv/acme", "$T3CODE_HOME"), ("/home/octocat/acme", "$T3CODE_HOME"), ("/home/octocat/.t3", "~/.t3")):
            box.t3 = Path(t3)
            self.assertEqual(box.label(box.t3 / "worktrees"), f"{shown}/worktrees")

    def test_worst_ignores_skips(self):
        self.assertEqual(doctor.worst([doctor.SKIP, doctor.OK, doctor.WARN]), doctor.WARN)
        self.assertEqual(doctor.worst([doctor.SKIP]), doctor.SKIP)
        self.assertEqual(doctor.worst([]), doctor.SKIP)

    def test_every_check_belongs_to_a_known_group(self):
        groups = {group for group, _, _ in doctor.CHECKS}
        self.assertEqual(groups, set(doctor.GROUPS))


if __name__ == "__main__":
    unittest.main()
