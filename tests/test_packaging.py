#!/usr/bin/env python3
"""Pruebas del empaquetado para tiendas de Forja."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forja import VERSION, packaging  # noqa: E402


class ForjaPackagingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="forja-pkg-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_store_assets_are_valid(self):
        result = packaging.verify_store_assets()
        failed = [f"{c['name']}: {c['detail']}" for c in result["checks"] if not c["ok"]]
        self.assertTrue(result["ok"], failed)

    def test_build_and_verify_linux_windows(self):
        dist = self.tmp / "dist"
        manifest = packaging.build_dist(dist, with_appimage=False)
        self.assertEqual(manifest["version"], VERSION)
        names = [a["file"] for a in manifest["artifacts"]]
        self.assertIn(f"forja-{VERSION}-linux-x86_64.tar.gz", names)
        self.assertIn(f"forja-{VERSION}-windows-portable.zip", names)
        self.assertTrue((dist / packaging.MANIFEST_NAME).is_file())
        self.assertTrue((dist / packaging.CHECKSUMS_NAME).is_file())

        result = packaging.verify_dist(dist)
        failed = [f"{c['name']}: {c['detail']}" for c in result["checks"] if not c["ok"]]
        self.assertTrue(result["ok"], failed)
        self.assertEqual(len(result["artifacts"]), 2)

        zip_path = dist / f"forja-{VERSION}-windows-portable.zip"
        with zipfile.ZipFile(zip_path) as zf:
            content = zf.read(f"forja-{VERSION}/Forja.cmd").decode("utf-8")
            self.assertIn("forja.launch", content)
            self.assertIn("%*", content)
            self.assertNotIn(".db", "\n".join(zf.namelist()))

    def test_verify_detects_tampering(self):
        dist = self.tmp / "dist"
        packaging.build_dist(dist, with_appimage=False)
        tarball = dist / f"forja-{VERSION}-linux-x86_64.tar.gz"
        tarball.write_bytes(tarball.read_bytes() + b"x")
        result = packaging.verify_dist(dist, smoke=False)
        self.assertFalse(result["ok"])
        self.assertTrue(any(not c["ok"] and c["name"].startswith("artifact:") for c in result["checks"]))

    def test_appdir_structure(self):
        appdir = packaging.build_appdir(self.tmp / "AppDir")
        app_run = appdir / "AppRun"
        self.assertTrue(app_run.is_file())
        self.assertTrue(app_run.stat().st_mode & 0o111)
        self.assertIn("forja.launch", app_run.read_text(encoding="utf-8"))
        desktop = (appdir / "org.edith.Forja.desktop").read_text(encoding="utf-8")
        self.assertIn("Exec=forja", desktop)
        self.assertNotIn("Exec=forja start", desktop)
        self.assertTrue((appdir / ".DirIcon").is_file())
        self.assertTrue((appdir / "usr/share/metainfo/org.edith.Forja.metainfo.xml").is_file())
        self.assertTrue((appdir / "usr/share/forja/forja/static/manifest.json").is_file())

    def test_manifest_metadata(self):
        manifest = json.loads((ROOT / "forja/static/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual(manifest["theme_color"], "#ea580c")


if __name__ == "__main__":
    unittest.main()
