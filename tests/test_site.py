"""The letter and the setup prompt are in the README and on t3os.dev. They must stay the same."""
import html
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text()
PAGE = (ROOT / "site/public/index.html").read_text()


def words(text):
    text = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", text).replace("\\-", "-")  # Markdown
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


class SiteTests(unittest.TestCase):
    def test_letter_is_the_one_in_the_readme(self):
        self.assertEqual(
            words(re.search(r"<main>(.*?)</main>", PAGE, re.S).group(1)),
            words(README.split("\n## ", 1)[1].split('\n# "The Slop Line"', 1)[0]),
        )

    def test_prompts_are_the_one_in_the_readme(self):
        prompt = re.search(r"```text\n(.*?)\n```", README, re.S).group(1)
        shown = re.search(r'<pre id="prompt">(.*?)</pre>', PAGE, re.S).group(1)
        self.assertEqual(html.unescape(shown), prompt)
        # Without a repo in the link, T3 Code opens a draft with no project.
        link = html.unescape(re.search(r'<a class="open" href="([^"]+)"', PAGE).group(1))
        self.assertEqual(link.split("?")[0], "https://app.t3.codes/new")
        self.assertEqual(parse_qs(urlsplit(link).query), {"prompt": [prompt]})

    def test_a_failed_download_leaves_no_folder(self):
        command = re.search(r"^curl .*t3os\.tar\.gz.*$", README, re.M).group()
        self.assertIn(f"\n{command}\n", (ROOT / "docs/setup-by-hand.md").read_text())
        # The next line of the prompt says to use ~/t3os if it exists.
        for curl, works in (("tar czf ~/t3os.tar.gz -C ~/new t3os", True), ("return 22", False),
                            ("echo cut >~/t3os.tar.gz; return 18", False)):
            with self.subTest(curl=curl), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "new/t3os/setup").mkdir(parents=True)
                result = subprocess.run(["bash", "-c", f"curl() {{ {curl}; }}\n{command}"], capture_output=True,
                                        env={"HOME": tmp, "PATH": "/usr/bin:/bin"})
                self.assertEqual(result.returncode == 0, works, result.stderr)
                self.assertEqual(Path(tmp, "t3os").exists(), works)
                self.assertEqual(Path(tmp, "t3os/setup").exists(), works)

    def test_files_on_the_page_exist(self):
        for path in re.findall(r'(?:href="|url\(|t3os\.dev)(/[\w./-]+\.\w+)', PAGE):
            self.assertTrue((ROOT / "site/public" / path[1:]).is_file(), path)


if __name__ == "__main__":
    unittest.main()
