import runpy
import tempfile
import unittest
from pathlib import Path


check = runpy.run_path(str(Path(__file__).with_name("check-links.py")))["check"]


class HandbookLinks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.docs = Path(tmp.name).resolve() / "manual"
        self.docs.mkdir()
        self.index = self.docs / "README.md"
        self.index.write_text("[Guide](guide.md#测试-go--api-1)\n", encoding="utf-8")
        (self.docs / "guide.md").write_text(
            "## 测试 `Go` / API\n## 测试 `Go` / API\n"
            "`[code](no.md)`\n~~~go\n[fenced](no.md)\n~~~\n",
            encoding="utf-8",
        )

    def test_navigation(self):
        check(self.docs, None)
        self.index.write_text("[Guide](guide.md#absent)")
        with self.assertRaisesRegex(SystemExit, "README.md:1: guide.md#absent"):
            check(self.docs, None)
        self.index.write_text("")
        with self.assertRaisesRegex(SystemExit, "Missing README.md entry for guide.md"):
            check(self.docs, None)

    def test_escape(self):
        (self.docs.parent / "outside.md").touch()
        self.index.write_text("[Guide](guide.md) [escape](%2e%2e/outside.md)")
        with self.assertRaisesRegex(SystemExit, "outside repository"):
            check(self.docs, None)

    def test_cross_links(self):
        hf = self.docs.parent / "hf"
        hf.mkdir()
        for page in ("README.md", "CHANGELOG.md", "AGENTS.md"):
            (hf / page).touch()
        skill = hf / "skills/hf-demo/SKILL.md"
        skill.parent.mkdir(parents=True)
        link = "[Guide](https://github.com/hyperf/hf-docs/blob/main/guide.md)"
        skill.write_text(link)
        self.index.write_text("[Guide](guide.md) [HF](https://github.com/hyperf/hf/blob/main/example.go)")
        check(self.docs, None)
        with self.assertRaisesRegex(SystemExit, "example.go"):
            check(self.docs, hf)
        (hf / "example.go").touch()
        check(self.docs, hf)
        skill.write_text(link.replace("guide.md", "guide.md#missing"))
        with self.assertRaisesRegex(SystemExit, "SKILL.md:1: .*unknown heading"):
            check(self.docs, hf)
        skill.write_text(link)
        reference = skill.parent / "references/hf-http.md"
        reference.parent.mkdir()
        reference.write_text(link.replace("guide.md", "guide.md#missing"))
        with self.assertRaisesRegex(SystemExit, "hf-http.md:1: .*unknown heading"):
            check(self.docs, hf)


if __name__ == "__main__":
    unittest.main()
