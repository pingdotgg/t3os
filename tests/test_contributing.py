"""The workflows that act on other people's PRs, run in Node with a made-up GitHub.
Run: python3 -m unittest discover tests"""

import base64
import json
import re
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path

GITHUB = Path(__file__).resolve().parents[1] / ".github"
LIMITS, SIZE, STALE = (GITHUB / "workflows" / name for name in ("pr-limits.yml", "pr-size.yml", "stale-needs-more-info.yml"))

# Runs a script as actions/github-script does, and prints what it changed on GitHub. A call that is
# not here is an error.
NODE = r"""
const { script, payload, world } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const changes = [];
const change = (name, pick) => async (args) => { changes.push([name, pick(args)]); return {}; };
const read = (name) => async () => {
  if (world[name] === null) throw new Error(`${name} failed`);
  return { data: world[name] };
};
const github = {
  paginate: async (call, args) => (await call(args)).data,
  rest: {
    repos: { getCollaboratorPermissionLevel: read("access"), getContent: read("vouched") },
    pulls: { list: read("open"), listFiles: read("files"), update: change("update", (a) => [a.pull_number, a.state]) },
    issues: {
      listLabelsOnIssue: read("labels"),
      createComment: change("comment", (a) => [a.issue_number, a.body]),
      addLabels: change("label", (a) => [a.issue_number, ...a.labels]),
      removeLabel: change("unlabel", (a) => [a.issue_number, a.name]),
    },
  },
};
const context = { repo: { owner: "pingdotgg", repo: "t3os" }, payload };
const core = { info() {}, notice() {} };
const run = new (async () => {}).constructor("github", "context", "core", script);
run(github, context, core).then(() => null, (error) => error.message)
  .then((error) => console.log(JSON.stringify({ changes, error })));
"""


def script(path):
    return textwrap.dedent(path.read_text().split("script: |\n", 1)[1])


@unittest.skipUnless(shutil.which("node"), "needs Node")
class ScriptTests(unittest.TestCase):
    def run_script(self, path, payload, world, enforce="true"):
        result = subprocess.run(["node", "-e", NODE], input=json.dumps({"script": script(path), "payload": payload, "world": world}),
                                env={"PATH": str(Path(shutil.which("node")).parent), "ENFORCE": enforce}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        answer = json.loads(result.stdout)
        return answer["changes"], answer["error"]

    def opened(self, older, author="octocat", number=50, enforce="true", kind="User", **world):
        """One PR is opened. `older` has the numbers of the author's PRs that are open."""
        vouched = base64.b64encode(b"# comment\ngithub:Hubot\n").decode()
        pulls = [{"number": n, "user": {"login": author}} for n in older] + [
            {"number": number, "user": {"login": author}}, {"number": 1, "user": {"login": "tester"}}, {"number": 2, "user": None}]
        payload = {"action": "opened", "pull_request": {"number": number, "user": {"login": author, "type": kind}}}
        return self.run_script(LIMITS, payload, {"access": {"permission": "read"}, "vouched": {"content": vouched}, "open": pulls, **world}, enforce)

    def test_only_a_fourth_open_pr_is_closed(self):
        self.assertEqual(self.opened([]), ([], None))
        self.assertEqual(self.opened([10, 11]), ([], None))
        changes, error = self.opened([10, 11, 12])
        self.assertIsNone(error)
        self.assertEqual([name for name, _ in changes], ["comment", "update"], "one comment, and it comes first")
        self.assertEqual((changes[0][1][0], changes[1][1]), (50, [50, "closed"]), "only the new one")
        self.assertIn("you already have 3 open PRs", changes[0][1][1])
        self.assertIn('<a id="open-pr-limit"></a>', (GITHUB.parent / "CONTRIBUTING.md").read_text())

    def test_prs_that_are_opened_together_do_not_close_each_other(self):
        self.assertEqual(self.opened([10, 11, 51, 52]), ([], None))

    def test_who_has_no_limit(self):
        many = [10, 11, 12, 13]
        self.assertEqual(self.opened(many, access={"permission": "write"}), ([], None))
        self.assertEqual(self.opened(many, access={"permission": "admin"}), ([], None))
        self.assertEqual(self.opened(many, author="hubot"), ([], None))
        self.assertEqual(self.opened(many, author="dependabot[bot]", kind="Bot"), ([], None))
        self.assertEqual(len(self.opened(many, author="hub")[0]), 2)

    def test_nothing_is_closed_before_the_variable_is_set_or_when_a_read_fails(self):
        for value in ("", "false"):
            self.assertEqual(self.opened([10, 11, 12], enforce=value), ([], None))
        for name in ("access", "vouched", "open"):
            self.assertEqual(self.opened([10, 11, 12], **{name: None}), ([], f"{name} failed"))

    def test_size(self):
        def label(*files, labels=()):
            world = {"files": [{"filename": name, "changes": lines} for name, lines in files], "labels": [{"name": name} for name in labels]}
            changes, error = self.run_script(SIZE, {"pull_request": {"number": 50}}, world)
            self.assertIsNone(error)
            return changes
        for lines, size in ((0, "XS"), (9, "XS"), (10, "S"), (30, "M"), (100, "L"), (500, "XL"), (1000, "XXL"), (11668, "XXL")):
            self.assertEqual(label(("stick/build.sh", lines)), [["label", [50, f"size:{size}"]]])
        self.assertEqual(label(("stick/build.sh", 5), ("tests/test_setup.py", 400)), [["label", [50, "size:XS"]]])
        self.assertEqual(label(("tests/test_setup.py", 400)), [["label", [50, "size:L"]]], "only tests")
        self.assertEqual(label(("README.md", 5), labels=["bug", "size:XS"]), [])
        self.assertEqual(label(("README.md", 50), labels=["bug", "size:XS"]), [["unlabel", [50, "size:XS"]], ["label", [50, "size:M"]]])


class RuleTests(unittest.TestCase):
    def test_no_workflow_with_a_write_token_touches_the_code_or_text_of_a_pr(self):
        for path in (GITHUB / "workflows").glob("*.yml"):
            text = "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("#"))
            if "pull_request_target" in text or "issue_comment" in text or "workflow_run:" in text:
                with self.subTest(path.name):
                    self.assertIn("\npermissions: {}\n", text)
                    self.assertEqual(re.findall(r"^\s*(?:- )?(run|shell):", text, flags=re.M), [])
                    self.assertEqual({use.split("@")[0] for use in re.findall(r"uses: (\S+)", text)}, {"actions/github-script"})
                    self.assertLessEqual(set(re.findall(r"\$\{\{\s*(.*?)\s*\}\}", text)),
                                         {"vars.PR_LIMITS_ENFORCE", "github.event.pull_request.number"})

    def test_the_limit_and_the_stale_job_cannot_reach_an_open_pr(self):
        """PRs that were open before the limit stay open. `opened` comes once in the life of a PR."""
        on = re.search(r"^on:\n(.*?)^\S", LIMITS.read_text(), flags=re.M | re.S).group(1)
        self.assertEqual(on.split(), ["pull_request_target:", "types:", "[opened]"])
        stale = STALE.read_text()
        self.assertIn("days-before-pr-stale: -1", stale)
        self.assertIn("days-before-pr-close: -1", stale)
        self.assertNotIn("pull-requests:", stale)

    def test_vouched_list(self):
        names = [line for line in (GITHUB / "VOUCHED.td").read_text().splitlines() if line and not line.startswith("#")]
        for name in names:
            self.assertRegex(name, r"^github:[A-Za-z0-9-]{1,39}$")
        self.assertEqual(names, sorted(set(names), key=str.lower))

    def test_the_bug_form_has_the_fields_that_every_installed_pc_fills_in(self):
        """`t3os feedback` prints a link to the form, with these names in it."""
        ids = set(re.findall(r"^    id: (\S+)$", (GITHUB / "ISSUE_TEMPLATE/bug_report.yml").read_text(), flags=re.M))
        self.assertLessEqual({"what", "version", "hardware"}, ids)


if __name__ == "__main__":
    unittest.main()
