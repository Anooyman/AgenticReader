"""Exercise the shipped script as an isolated file, without repository imports."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        script = Path(__file__).resolve().parents[1] / "scripts" / "read_pdf.py"
        self.script = shutil.copyfile(script, self.root / "isolated.py")
        self.pdf = self.root / "报告 v1.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((50, 80), "Return window: 30 days")
            doc.new_page().insert_text((50, 80), "特价商品除外", fontname="china-s")
            image = doc[0].get_pixmap()
            page = doc.new_page()
            page.insert_image(page.rect, pixmap=image)
            doc.set_toc([[1, "Terms", 1], [2, "Exceptions", 2]])
            doc.save(self.pdf)
            doc.save(self.root / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256,
                     owner_pw="test-owner", user_pw="test-user")

    def invoke(self, *args, path=None, error=False):
        proc = subprocess.run([sys.executable, "-I", self.script, path or self.pdf, *args],
                              capture_output=True, cwd=self.root, timeout=20)
        if error:
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn(b"Traceback", proc.stderr)
            return proc.stderr.decode()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        if "--render" in args:
            return proc.stdout
        return [json.loads(line) for line in proc.stdout.splitlines()]

    def test_bookmarks(self):
        info = self.invoke("--info")
        self.assertEqual(info[0]["pages"], 3)
        self.assertEqual(info[-1], dict(level=2, title="Exceptions", page=2))

    def test_page_range_and_no_side_effects(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        _, first, second, counts = self.invoke("--read", "--pages", "1-2")
        self.assertEqual(first["text"], "Return window: 30 days")
        self.assertEqual(second, dict(page=2, text="特价商品除外"))
        self.assertEqual(counts["pages_checked"], 2)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_search(self):
        for query, expected in [("RETURN  Window", 1), ("商品", 2)]:
            _, match, warning, counts = self.invoke("--find", query)
            self.assertEqual(match["page"], expected)
            self.assertEqual(warning["page"], 3)
            self.assertEqual(counts["matching_pages"], 1)
            self.assertEqual(counts["without_text"], 1)
        self.assertEqual(self.invoke("--find", "missing")[-1]["matching_pages"], 0)

    def test_scan(self):
        _, warning, counts = self.invoke("--read", "--pages", "3")
        self.assertIn("warning", warning)
        self.assertEqual(counts["without_text"], 1)
        png = self.invoke("--render", "3")
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertGreater(pymupdf.Pixmap(png).width, 500)

    def test_bad_arguments(self):
        for pages in ["0", "2-1", "1-4", "2-", "-1", "x"]:
            self.invoke("--read", "--pages", pages, error=True)
        self.invoke("--render", "0", error=True)
        self.invoke("--find", "  ", error=True)

    def test_bad_inputs(self):
        self.assertIn("unlocked", self.invoke("--read", path=self.root / "locked.pdf", error=True))
        self.invoke("--info", path=self.root / "missing.pdf", error=True)
        self.invoke("--info", path=self.script, error=True)
        self.pdf.write_bytes(b"broken")
        self.invoke("--info", error=True)


if __name__ == "__main__":
    unittest.main()
