from __future__ import annotations

import json
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from scripts.github_api import parse_repository
from scripts.ipa_parser import parse_ipa
from scripts.source_generator import (
    DEFAULT_RELEASE_NOTES,
    AppConfig,
    SourceGenerationError,
    build_app_entry,
    build_full_source,
    build_source_metadata,
    build_state_entry,
    clean_release_notes,
    icon_filename,
    icon_url_for,
    load_apps_config,
    load_existing_source,
    publish,
)
from tests.helpers import make_ipa, make_release, temp_dir


class ConfigTests(TestCase):
    def test_accepts_url_and_owner_repo(self):
        with temp_dir("config") as directory:
            path = directory / "apps.json"
            path.write_text(
                json.dumps(
                    {
                        "apps": [
                            {"repository": "https://github.com/a/one", "enabled": True},
                            {"repository": "b/two", "name": "Two", "enabled": False},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            configs = load_apps_config(path)
            self.assertEqual(configs[0].repository, "a/one")
            self.assertEqual(configs[1].repository, "b/two")
            self.assertFalse(configs[1].enabled)

    def test_duplicate_repository_is_rejected(self):
        with temp_dir("config-dup") as directory:
            path = directory / "apps.json"
            path.write_text(
                json.dumps(
                    {
                        "apps": [
                            {"repository": "a/one"},
                            {"repository": "https://github.com/a/one"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(SourceGenerationError):
                load_apps_config(path)

    def test_bad_category_is_rejected(self):
        with temp_dir("config-cat") as directory:
            path = directory / "apps.json"
            path.write_text(
                json.dumps({"apps": [{"repository": "a/one", "category": "nope"}]}),
                encoding="utf-8",
            )
            with self.assertRaises(SourceGenerationError):
                load_apps_config(path)


class AppBuildTests(TestCase):
    def setUp(self):
        self.directory_context = temp_dir("source")
        self.directory = self.directory_context.__enter__()
        self.ipa_path = make_ipa(self.directory / "test.ipa", version="1.2.3")
        self.parsed = parse_ipa(self.ipa_path)
        self.config = AppConfig(
            repository="example/test",
            name="My App",
            category="utilities",
            tint_color="123456",
        )
        self.asset = make_release().assets[0]

    def tearDown(self):
        self.directory_context.__exit__(None, None, None)

    def test_version_comes_from_info_plist_not_tag(self):
        release = make_release(tag="v9.9.9", body="Notes", assets=(self.asset,))
        app = build_app_entry(
            config=self.config,
            parsed=self.parsed,
            release=release,
            asset=self.asset,
            icon_url="https://example.com/icon.png",
            sha256_hex="a" * 64,
            size=100,
        )
        self.assertEqual(app["version"], "1.2.3")
        self.assertEqual(app["versions"][0]["version"], "1.2.3")
        self.assertEqual(app["versions"][0]["buildVersion"], "42")
        self.assertEqual(app["repository"], "example/test")

    def test_developer_is_repository_owner_not_bot(self):
        release = make_release(author="github-actions[bot]")
        app = build_app_entry(
            config=self.config,
            parsed=self.parsed,
            release=release,
            asset=self.asset,
            icon_url="https://example.com/icon.png",
            sha256_hex="a" * 64,
            size=100,
        )
        self.assertEqual(app["developerName"], "example")

    def test_empty_release_notes_have_default(self):
        release = make_release(body="")
        app = build_app_entry(
            config=self.config,
            parsed=self.parsed,
            release=release,
            asset=self.asset,
            icon_url="https://example.com/icon.png",
            sha256_hex="a" * 64,
            size=100,
        )
        self.assertEqual(app["localizedDescription"], DEFAULT_RELEASE_NOTES)
        self.assertEqual(app["versionDescription"], DEFAULT_RELEASE_NOTES)
        self.assertEqual(
            app["versions"][0]["localizedDescription"], DEFAULT_RELEASE_NOTES
        )

    def test_long_release_notes_are_not_truncated(self):
        body = "## Long changelog\n\n" + ("- item\n" * 2000) + "\nFINAL-MARKER"
        release = make_release(body=body)
        app = build_app_entry(
            config=self.config,
            parsed=self.parsed,
            release=release,
            asset=self.asset,
            icon_url="https://example.com/icon.png",
            sha256_hex="a" * 64,
            size=100,
        )
        self.assertGreater(len(app["localizedDescription"]), 9000)
        self.assertTrue(app["localizedDescription"].endswith("FINAL-MARKER"))
        self.assertEqual(app["versionDescription"], app["localizedDescription"])
        self.assertEqual(
            app["versions"][0]["localizedDescription"],
            app["localizedDescription"],
        )

    def test_markdown_format_is_preserved(self):
        body = (
            "## Heading\n\n"
            "- first\n"
            "- second\n\n"
            "[link](https://example.com)\n\n"
            "```\ncode()\n```"
        )
        self.assertEqual(clean_release_notes(body), body)

    def test_clean_notes_strips_html_wrappers(self):
        notes = clean_release_notes(
            "<p>Hello <b>world</b></p><script>bad()</script><br>line",
        )
        self.assertIn("Hello world", notes)
        self.assertIn("line", notes)
        self.assertNotIn("<b>", notes)
        self.assertNotIn("bad()", notes)

    def test_icon_url_and_filename(self):
        self.assertEqual(icon_filename("com.example.app"), "com.example.app.png")
        self.assertEqual(
            icon_url_for("https://raw.example/base", "com.example.app"),
            "https://raw.example/base/public/icons/com.example.app.png",
        )

    def test_state_includes_ids_and_sha(self):
        release = make_release(assets=(self.asset,))
        state = build_state_entry(
            parsed=self.parsed,
            release=release,
            asset=self.asset,
            sha256_hex="b" * 64,
            size=101,
            icon_source="ipa",
        )
        self.assertEqual(state["releaseId"], release.id)
        self.assertEqual(state["assetId"], self.asset.id)
        self.assertEqual(state["sha256"], "b" * 64)
        self.assertEqual(state["size"], 101)


class PublishTests(TestCase):
    def test_publish_writes_both_paths_and_is_idempotent(self):
        with patch.dict(
            os.environ,
            {"SOURCE_BASE_URL": "https://raw.example/base", "SOURCE_REPO_URL": "https://github.com/a/b"},
            clear=False,
        ):
            metadata = build_source_metadata(
                "https://raw.example/base", "https://github.com/a/b"
            )
        with temp_dir("publish") as directory:
            ipa = make_ipa(directory / "app.ipa")
            parsed = parse_ipa(ipa)
            release = make_release()
            asset = release.assets[0]
            config = AppConfig(repository="example/test", name="App")
            app = build_app_entry(
                config=config,
                parsed=parsed,
                release=release,
                asset=asset,
                icon_url="https://example.com/icon.png",
                sha256_hex="c" * 64,
                size=10,
            )
            source = build_full_source(metadata, [app])
            state = {
                "schemaVersion": 1,
                "apps": {
                    "example/test": build_state_entry(
                        parsed=parsed,
                        release=release,
                        asset=asset,
                        sha256_hex="c" * 64,
                        size=10,
                        icon_source="ipa",
                    )
                },
            }
            icons = {icon_filename(parsed.bundle_identifier): parsed.icon.png}
            kwargs = dict(
                icons=icons,
                root_output=directory / "repo.json",
                public_output=directory / "public" / "repo.json",
                icons_dir=directory / "public" / "icons",
                state_path=directory / "public" / "state.json",
            )
            first = publish(source, state, **kwargs)
            self.assertTrue(first)
            self.assertTrue((directory / "repo.json").is_file())
            self.assertTrue((directory / "public" / "repo.json").is_file())
            self.assertTrue((directory / "public" / "icons" / "source.png").is_file())
            self.assertEqual(
                (directory / "repo.json").read_bytes(),
                (directory / "public" / "repo.json").read_bytes(),
            )
            second = publish(source, state, **kwargs)
            self.assertEqual(second, [])

    def test_invalid_source_is_not_written(self):
        with temp_dir("publish-invalid") as directory:
            with self.assertRaises(SourceGenerationError):
                publish(
                    {"name": "x", "identifier": "y", "apps": []},
                    {"schemaVersion": 1, "apps": {}},
                    icons={},
                    root_output=directory / "repo.json",
                    public_output=directory / "public" / "repo.json",
                    icons_dir=directory / "icons",
                    state_path=directory / "state.json",
                )
            self.assertFalse((directory / "repo.json").exists())

    def test_corrupt_existing_source_is_not_overwritten(self):
        with temp_dir("existing") as directory:
            path = directory / "repo.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(SourceGenerationError):
                load_existing_source(path)
            self.assertEqual(path.read_text(encoding="utf-8"), "{not json")


class RepositoryRefTests(TestCase):
    def test_slug(self):
        self.assertEqual(parse_repository("a/b").slug, "a/b")
