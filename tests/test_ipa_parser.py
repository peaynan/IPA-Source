from __future__ import annotations

import zipfile
from pathlib import Path
from unittest import TestCase

from scripts.ipa_parser import (
    InvalidAppInfo,
    InvalidIPA,
    MissingInfoPlist,
    parse_ipa,
)
from tests.helpers import make_cgbi_png, make_ipa, temp_dir


class IPAParserTests(TestCase):
    def test_parses_required_fields_and_icon(self):
        with temp_dir("ipa") as directory:
            path = make_ipa(directory / "test.ipa")
            parsed = parse_ipa(path)
            self.assertEqual(parsed.bundle_identifier, "com.example.test")
            self.assertEqual(parsed.display_name, "Test App")
            self.assertEqual(parsed.bundle_name, "TestApp")
            self.assertEqual(parsed.short_version, "1.2.3")
            self.assertEqual(parsed.build_version, "42")
            self.assertEqual(parsed.minimum_os_version, "16.0")
            self.assertIsNotNone(parsed.icon)
            self.assertEqual(parsed.icon.source, "ipa")
            self.assertEqual(parsed.icon.png[:8], b"\x89PNG\r\n\x1a\n")

    def test_display_name_falls_back_to_bundle_name(self):
        with temp_dir("ipa-name") as directory:
            path = make_ipa(
                directory / "test.ipa",
                info_overrides={"CFBundleDisplayName": None},
            )
            parsed = parse_ipa(path)
            self.assertEqual(parsed.display_name, "TestApp")

    def test_minimum_os_defaults_when_absent(self):
        with temp_dir("ipa-minos") as directory:
            path = make_ipa(
                directory / "test.ipa", info_overrides={"MinimumOSVersion": None}
            )
            parsed = parse_ipa(path)
            self.assertEqual(parsed.minimum_os_version, "0.0")

    def test_missing_info_plist(self):
        with temp_dir("ipa-noinfo") as directory:
            path = make_ipa(directory / "test.ipa", include_info=False)
            with self.assertRaises(MissingInfoPlist):
                parse_ipa(path)

    def test_not_a_zip(self):
        with temp_dir("ipa-badzip") as directory:
            path = directory / "test.ipa"
            path.write_bytes(b"not a zip")
            with self.assertRaises(InvalidIPA):
                parse_ipa(path)

    def test_corrupt_zip_fails_integrity_check(self):
        with temp_dir("ipa-corrupt") as directory:
            path = make_ipa(directory / "test.ipa", corrupt=True)
            with self.assertRaises(InvalidIPA):
                parse_ipa(path)

    def test_invalid_bundle_identifier(self):
        for bundle in ["no-dot", "com..bad", "com.example_bad", ".com.example"]:
            with self.subTest(bundle=bundle):
                with temp_dir("ipa-bundle") as directory:
                    path = make_ipa(
                        directory / "test.ipa",
                        info_overrides={"CFBundleIdentifier": bundle},
                    )
                    with self.assertRaises(InvalidAppInfo):
                        parse_ipa(path)

    def test_invalid_version(self):
        for version in ["", "v1.2.3", "1.2 beta", "1..2"]:
            with self.subTest(version=version):
                with temp_dir("ipa-version") as directory:
                    path = make_ipa(
                        directory / "test.ipa",
                        info_overrides={"CFBundleShortVersionString": version},
                    )
                    with self.assertRaises(InvalidAppInfo):
                        parse_ipa(path)

    def test_missing_build_and_names(self):
        with temp_dir("ipa-fields") as directory:
            path = make_ipa(
                directory / "test.ipa", info_overrides={"CFBundleVersion": None}
            )
            with self.assertRaises(InvalidAppInfo):
                parse_ipa(path)
        with temp_dir("ipa-fields2") as directory:
            path = make_ipa(
                directory / "test.ipa",
                info_overrides={
                    "CFBundleDisplayName": None,
                    "CFBundleName": None,
                },
            )
            with self.assertRaises(InvalidAppInfo):
                parse_ipa(path)

    def test_invalid_minimum_os(self):
        with temp_dir("ipa-minosbad") as directory:
            path = make_ipa(
                directory / "test.ipa",
                info_overrides={"MinimumOSVersion": "sixteen"},
            )
            with self.assertRaises(InvalidAppInfo):
                parse_ipa(path)

    def test_apple_cgbi_icon_is_decoded(self):
        cgbi = make_cgbi_png()
        with temp_dir("ipa-cgbi") as directory:
            path = make_ipa(
                directory / "test.ipa", include_icon=True, icon_bytes=cgbi
            )
            parsed = parse_ipa(path)
            self.assertIsNotNone(parsed.icon)
            self.assertEqual(parsed.icon.source, "ipa")
            from PIL import Image
            import io

            image = Image.open(io.BytesIO(parsed.icon.png))
            self.assertEqual(image.size, (1024, 1024))

    def test_icon_missing_returns_none(self):
        with temp_dir("ipa-noicon") as directory:
            path = make_ipa(directory / "test.ipa", include_icon=False)
            parsed = parse_ipa(path)
            self.assertIsNone(parsed.icon)

    def test_rejects_path_traversal(self):
        with temp_dir("ipa-traversal") as directory:
            path = directory / "test.ipa"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("Payload/Test.app/Info.plist", b"x")
                archive.writestr("Payload/../../evil", b"x")
            with self.assertRaises(InvalidIPA):
                parse_ipa(path)
