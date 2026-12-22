"""The letter and the setup prompt are in the README and on t3os.dev. They must stay the same."""
import html
import re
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

    def test_files_on_the_page_exist(self):
        for path in re.findall(r'(?:href="|url\(|t3os\.dev)(/[\w./-]+\.\w+)', PAGE):
            self.assertTrue((ROOT / "site/public" / path[1:]).is_file(), path)


if __name__ == "__main__":
    unittest.main()
