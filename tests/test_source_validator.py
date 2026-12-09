from __future__ import annotations

import copy
from unittest import TestCase

from scripts.source_validator import validate_source


def valid_source():
    return {
        "name": "Test Source",
        "identifier": "com.example.source",
        "subtitle": "Subtitle",
        "description": "Description",
        "iconURL": "https://example.com/icon.png",
        "website": "https://example.com",
        "tintColor": "3C94FC",
        "apps": [
            {
                "name": "App",
                "bundleIdentifier": "com.example.app",
                "developerName": "Example",
                "iconURL": "https://example.com/app.png",
                "subtitle": "An app",
                "localizedDescription": "Long description",
                "category": "utilities",
                "tintColor": "3C94FC",
                "versions": [
                    {
                        "version": "1.2.3",
                        "buildVersion": "42",
                        "date": "2026-01-02T03:04:05Z",
                        "downloadURL": "https://example.com/app.ipa",
                        "size": 12345,
                        "minOSVersion": "16.0",
                        "localizedDescription": "Release notes",
                    }
                ],
                "version": "1.2.3",
                "versionDate": "2026-01-02T03:04:05Z",
                "size": 12345,
                "downloadURL": "https://example.com/app.ipa",
            }
        ],
    }


class SourceValidatorTests(TestCase):
    def test_valid_source(self):
        self.assertEqual(validate_source(valid_source(), ksign=True), [])

    def test_empty_apps_is_rejected_for_ksign(self):
        source = valid_source()
        source["apps"] = []
        self.assertTrue(validate_source(source, ksign=True))
        self.assertEqual(validate_source(source, require_apps=False), [])

    def test_duplicate_bundle_ids_are_reported(self):
        source = valid_source()
        source["apps"].append(copy.deepcopy(source["apps"][0]))
        errors = validate_source(source, ksign=True)
        self.assertTrue(any("duplicate bundleIdentifier" in error for error in errors))

    def test_more_than_one_version_is_rejected(self):
        source = valid_source()
        version = source["apps"][0]["versions"][0]
        source["apps"][0]["versions"].append(copy.deepcopy(version))
        errors = validate_source(source, ksign=True)
        self.assertTrue(any("exactly one" in error for error in errors))

    def test_invalid_date_url_size_and_bundle(self):
        source = valid_source()
        source["apps"][0]["versions"][0]["date"] = "not-a-date"
        source["apps"][0]["versions"][0]["downloadURL"] = "http://example.com/app.ipa"
        source["apps"][0]["versions"][0]["size"] = 0
        source["apps"][0]["bundleIdentifier"] = ""
        errors = validate_source(source, ksign=True)
        self.assertTrue(any("date" in error for error in errors))
        self.assertTrue(any("downloadURL" in error for error in errors))
        self.assertTrue(any("size" in error for error in errors))
        self.assertTrue(any("bundleIdentifier" in error for error in errors))

    def test_top_level_fields_must_match_version(self):
        source = valid_source()
        source["apps"][0]["version"] = "9.9.9"
        source["apps"][0]["size"] = 1
        errors = validate_source(source, ksign=True)
        self.assertTrue(any("version must match" in error for error in errors))
        self.assertTrue(any("size must match" in error for error in errors))

    def test_unknown_fields_are_allowed(self):
        source = valid_source()
        source["apps"][0]["repository"] = "owner/repo"
        source["extra"] = {"anything": True}
        self.assertEqual(validate_source(source, ksign=True), [])
