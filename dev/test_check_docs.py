"""Regression checks for migration, report links and npm delivery."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import check_docs, package_knowledge_tools
else:
    import check_docs
    import package_knowledge_tools


class MarkdownTests(unittest.TestCase):
    def check(self, files):
        return check_docs.check(set(files), files.__getitem__)

    def test_links_in_tables_images_and_encoded_headings(self):
        files = {
            "README.md": (
                "| Task |\n|---|\n| [Guide](docs/#%E5%AE%89%E8%A3%85-cli-1) |\n"
                "![image](a%20b.png) [code][src]\n\n[src]: tool.py#L1-L2\n"
                "\n```md\n[example](absent)\n```\n`[example](absent)`\n"
                "<https://example.org>\n"
            ),
            "docs/README.md": "# 安装 `CLI`\n## 安装 CLI\n",
            "a b.png": "",
            "tool.py": "one\ntwo\n",
        }
        self.assertEqual(self.check(files), (2, 3, []))

    def test_broken_paths_headings_images_and_lines(self):
        files = {
            "README.md": (
                "[case](Docs.md) [chapter](docs.md#gone) ![pic](missing.png) "
                "[line](a.py#L3) [range](a.py#L2-L1) [start](a.py#L0)"
            ),
            "docs.md": "# Available\n",
            "a.py": "one\ntwo\n",
        }
        errors = self.check(files)[2]
        self.assertEqual(len(errors), 6)
        for name in ("Docs.md", "missing.png", "missing heading", "L3", "L2-L1", "L0"):
            self.assertTrue(any(name in err for err in errors), name)

    def test_each_deliverable_must_be_self_contained(self):
        files = {
            "himate/domain/README.md": "[dev](../../README.md)",
            "README.md": "[domain](himate/domain/)",
            "himate/himate-skills/skills/a/SKILL.md": "[b](../b/SKILL.md)",
            "himate/himate-skills/skills/b/SKILL.md": "",
            "himate/himate-skills/workflows/job/README.md": "[a](../../skills/a/SKILL.md)",
            check_docs.MODEL + "README.md": "[cli](../../README.md)",
            check_docs.CLI + "README.md": "[mcp](../knowledge-mcp/README.md)",
            "himate/himate-tools/knowledge-mcp/README.md": "",
        }
        errors = self.check(files)[2]
        self.assertEqual(len(errors), 5)
        self.assertTrue(all("outside standalone package" in err for err in errors))

    def test_only_the_known_template_path_is_exempt(self):
        placeholder = "[card]({{relative_path}})"
        files = {check_docs.TEMPLATE: placeholder + " [x]({{other}})", "README.md": placeholder}
        self.assertEqual(self.check(files)[:2], (2, 2))
        self.assertEqual(len(self.check(files)[2]), 2)


class DeliveryTests(unittest.TestCase):
    def test_list_points_to_existing_acceptance_guides(self):
        raw = subprocess.check_output(
            [sys.executable, "-B", "dev/acceptance.py", "list"], cwd=check_docs.ROOT
        )
        guides = json.loads(raw)["guides"]
        self.assertEqual(len(set(guides)), 3)
        for guide in guides:
            self.assertTrue((check_docs.ROOT / guide).is_file(), guide)

    def test_npm_packs_licenses_and_all_linked_files(self):
        for name in ("knowledge-cli", "knowledge-mcp"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                package = Path(tmp) / "package"
                source = check_docs.ROOT / package_knowledge_tools.TOOLS / name
                package_knowledge_tools.staged_package(source, package)
                self.assertEqual((package / "LICENSE").read_text(encoding="utf-8"),
                                 (check_docs.ROOT / "LICENSE").read_text(encoding="utf-8"))
                self.assertEqual(package_knowledge_tools.read_json(package / "package.json")["license"], "MIT")
                prefix = source.relative_to(check_docs.ROOT)
                files = {(prefix / p.relative_to(package)).as_posix(): p
                         for p in package.rglob("*") if p.is_file()}
                _, _, errors = check_docs.check(
                    files, lambda path: files[path].read_text(encoding="utf-8-sig")
                )
                self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
