from __future__ import annotations

import json
from pathlib import Path
from unittest import TestCase

from scripts.source_validator import validate_source

ROOT = Path(__file__).resolve().parent.parent


class CommittedSourceTests(TestCase):
    def test_root_and_public_source_are_identical_and_valid(self):
        root_path = ROOT / "repo.json"
        public_path = ROOT / "public" / "repo.json"
        self.assertTrue(root_path.is_file())
        self.assertTrue(public_path.is_file())
        self.assertEqual(root_path.read_bytes(), public_path.read_bytes())
        source = json.loads(root_path.read_text(encoding="utf-8"))
        self.assertEqual(validate_source(source, ksign=True), [])
        self.assertGreaterEqual(len(source["apps"]), 1)

    def test_every_app_has_exactly_one_version(self):
        source = json.loads((ROOT / "repo.json").read_text(encoding="utf-8"))
        bundles = [app["bundleIdentifier"] for app in source["apps"]]
        self.assertEqual(len(bundles), len(set(bundles)))
        for app in source["apps"]:
            self.assertEqual(len(app["versions"]), 1)
            version = app["versions"][0]
            self.assertEqual(app["version"], version["version"])
            self.assertEqual(app["downloadURL"], version["downloadURL"])
            self.assertEqual(app["size"], version["size"])
            self.assertTrue(app["downloadURL"].lower().endswith(".ipa"))
            self.assertTrue(app.get("versionDescription"))
            self.assertEqual(
                app["versionDescription"], version["localizedDescription"]
            )

    def test_icons_referenced_by_source_exist_locally(self):
        source = json.loads((ROOT / "repo.json").read_text(encoding="utf-8"))
        for app in source["apps"]:
            icon_url = app["iconURL"]
            filename = icon_url.rsplit("/", 1)[-1]
            self.assertTrue((ROOT / "public" / "icons" / filename).is_file(), icon_url)
        self.assertTrue((ROOT / "public" / "icons" / "source.png").is_file())
