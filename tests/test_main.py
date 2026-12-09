from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import logging
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from scripts.github_api import DownloadResult, GitHubError
from scripts.ipa_parser import parse_ipa
from scripts.source_generator import (
    AppConfig,
    build_app_entry,
    build_full_source,
    build_source_metadata,
)
from tests.helpers import make_asset, make_ipa, make_release, temp_dir


class FakeGitHubClient:
    def __init__(self, fixtures, failing=()):
        self.fixtures = fixtures
        self.failing = set(failing)
        self.token = "fake"
        self.session = object()

    def get_latest_release(self, ref):
        slug = f"{ref.owner}/{ref.name}"
        if slug in self.failing:
            raise GitHubError(f"{slug}: simulated API failure")
        return self.fixtures[slug][1]

    def download_asset(self, asset, destination, *, expected_size=None, max_size=None):
        source = next(
            path for slug, (path, release) in self.fixtures.items() if release.assets[0].id == asset.id
        )
        content = source.read_bytes()
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return DownloadResult(
            path=destination,
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )


class MainIntegrationTests(TestCase):
    def setUp(self):
        self._logging_disable = logging.root.manager.disable
        logging.disable(logging.CRITICAL)
        self._stdout = io.StringIO()
        self._stdout_context = contextlib.redirect_stdout(self._stdout)
        self._stdout_context.__enter__()

    def tearDown(self):
        self._stdout_context.__exit__(None, None, None)
        logging.disable(self._logging_disable)

    def _args(self, directory: Path, config_path: Path):
        return argparse.Namespace(
            config=str(config_path),
            output=str(directory / "repo.json"),
            public_output=str(directory / "public" / "repo.json"),
            icons_dir=str(directory / "public" / "icons"),
            state=str(directory / "public" / "state.json"),
            base_url="https://raw.example/base",
            token="fake",
            strict=False,
            dry_run=False,
            verbose=False,
            work_dir=str(directory / ".cache"),
        )

    def _fixture(self, directory: Path, slug: str, bundle: str, version: str):
        repo_dir = directory / "fixtures" / slug.replace("/", "__")
        ipa = make_ipa(
            repo_dir / "app.ipa",
            bundle_id=bundle,
            display_name=f"App {bundle}",
            version=version,
        )
        asset = make_asset(
            f"{bundle}.ipa",
            size=ipa.stat().st_size,
            asset_id=abs(hash(slug)) % 1_000_000,
            repo=slug,
            tag=f"v{version}",
        )
        release = make_release(
            repo=slug,
            tag=f"v{version}",
            body=f"Notes for {bundle}",
            assets=(asset,),
        )
        return ipa, release

    def _write_config(self, path: Path, repositories: list[str]):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "apps": [
                        {"repository": repo, "enabled": True, "name": repo}
                        for repo in repositories
                    ]
                }
            ),
            encoding="utf-8",
        )

    def test_success_updates_and_no_change_second_run(self):
        with temp_dir("main") as directory:
            fixtures = {
                "a/one": self._fixture(directory, "a/one", "com.example.one", "1.0.0"),
                "a/two": self._fixture(directory, "a/two", "com.example.two", "2.0.0"),
            }
            config_path = directory / "config" / "apps.json"
            self._write_config(config_path, ["a/one", "a/two"])
            args = self._args(directory, config_path)
            fake = FakeGitHubClient(fixtures)
            with patch("scripts.main.GitHubClient", return_value=fake), patch.dict(
                os.environ, {"SOURCE_NAME": "Test Source"}, clear=False
            ):
                first = __import__("scripts.main", fromlist=["run"]).run(args)
                self.assertEqual(first, 0)
                source = json.loads((directory / "repo.json").read_text(encoding="utf-8"))
                self.assertEqual(len(source["apps"]), 2)
                self.assertEqual(source["apps"][0]["version"], "1.0.0")
                self.assertEqual(source["apps"][1]["version"], "2.0.0")
                self.assertEqual(
                    (directory / "repo.json").read_bytes(),
                    (directory / "public" / "repo.json").read_bytes(),
                )
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    second = __import__("scripts.main", fromlist=["run"]).run(args)
                self.assertEqual(second, 0)
                summary = json.loads(output.getvalue().strip().split("SUMMARY ", 1)[1])
                self.assertFalse(summary["changed"])

    def test_failure_preserves_old_app(self):
        with temp_dir("main-preserve") as directory:
            old_ipa, old_release = self._fixture(
                directory, "a/old", "com.example.old", "0.9.0"
            )
            parsed = parse_ipa(old_ipa)
            metadata = build_source_metadata(
                "https://raw.example/base", "https://github.com/a/old"
            )
            old_app = build_app_entry(
                config=AppConfig(repository="a/old", name="Old App"),
                parsed=parsed,
                release=old_release,
                asset=old_release.assets[0],
                icon_url="https://raw.example/base/public/icons/com.example.old.png",
                sha256_hex="d" * 64,
                size=100,
            )
            old_source = build_full_source(metadata, [old_app])
            (directory / "repo.json").write_text(
                json.dumps(old_source, ensure_ascii=False), encoding="utf-8"
            )
            config_path = directory / "config" / "apps.json"
            self._write_config(config_path, ["a/old"])
            args = self._args(directory, config_path)
            with patch(
                "scripts.main.GitHubClient",
                return_value=FakeGitHubClient({}, failing={"a/old"}),
            ):
                result = __import__("scripts.main", fromlist=["run"]).run(args)
            self.assertEqual(result, 0)
            source = json.loads((directory / "repo.json").read_text(encoding="utf-8"))
            self.assertEqual(len(source["apps"]), 1)
            self.assertEqual(source["apps"][0]["version"], "0.9.0")
            self.assertEqual(source["apps"][0]["repository"], "a/old")

    def test_one_failure_does_not_remove_others(self):
        with temp_dir("main-mixed") as directory:
            fixtures = {
                "a/good": self._fixture(directory, "a/good", "com.example.good", "1.1.0"),
                "a/bad": self._fixture(directory, "a/bad", "com.example.bad", "2.2.0"),
            }
            config_path = directory / "config" / "apps.json"
            self._write_config(config_path, ["a/good", "a/bad"])
            args = self._args(directory, config_path)
            with patch(
                "scripts.main.GitHubClient",
                return_value=FakeGitHubClient(fixtures, failing={"a/bad"}),
            ):
                result = __import__("scripts.main", fromlist=["run"]).run(args)
            self.assertEqual(result, 0)
            source = json.loads((directory / "repo.json").read_text(encoding="utf-8"))
            self.assertEqual([app["bundleIdentifier"] for app in source["apps"]], ["com.example.good"])

    def test_duplicate_bundle_ids_are_rejected_not_overwritten(self):
        with temp_dir("main-dup") as directory:
            fixtures = {
                "a/one": self._fixture(directory, "a/one", "com.example.same", "1.0.0"),
                "a/two": self._fixture(directory, "a/two", "com.example.same", "2.0.0"),
            }
            config_path = directory / "config" / "apps.json"
            self._write_config(config_path, ["a/one", "a/two"])
            args = self._args(directory, config_path)
            with patch(
                "scripts.main.GitHubClient", return_value=FakeGitHubClient(fixtures)
            ):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    result = __import__("scripts.main", fromlist=["run"]).run(args)
            self.assertEqual(result, 0)
            source = json.loads((directory / "repo.json").read_text(encoding="utf-8"))
            self.assertEqual(len(source["apps"]), 1)
            self.assertEqual(source["apps"][0]["repository"], "a/one")
            summary = json.loads(output.getvalue().strip().split("SUMMARY ", 1)[1])
            self.assertEqual(summary["failed"], 1)
            self.assertIn("duplicate bundleIdentifier", summary["failures"][0]["error"])

    def test_disabled_app_is_removed(self):
        with temp_dir("main-disabled") as directory:
            fixtures = {
                "a/one": self._fixture(directory, "a/one", "com.example.one", "1.0.0"),
                "a/two": self._fixture(directory, "a/two", "com.example.two", "2.0.0"),
            }
            config_path = directory / "config" / "apps.json"
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(
                json.dumps(
                    {
                        "apps": [
                            {"repository": "a/one", "enabled": True},
                            {"repository": "a/two", "enabled": False},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            args = self._args(directory, config_path)
            with patch(
                "scripts.main.GitHubClient", return_value=FakeGitHubClient(fixtures)
            ):
                result = __import__("scripts.main", fromlist=["run"]).run(args)
            self.assertEqual(result, 0)
            source = json.loads((directory / "repo.json").read_text(encoding="utf-8"))
            self.assertEqual(len(source["apps"]), 1)
            self.assertEqual(source["apps"][0]["repository"], "a/one")

    def test_all_disabled_refuses_to_write(self):
        with temp_dir("main-empty") as directory:
            config_path = directory / "config" / "apps.json"
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(
                json.dumps({"apps": [{"repository": "a/one", "enabled": False}]}),
                encoding="utf-8",
            )
            args = self._args(directory, config_path)
            with patch("scripts.main.GitHubClient", return_value=FakeGitHubClient({})):
                result = __import__("scripts.main", fromlist=["run"]).run(args)
            self.assertEqual(result, 2)
            self.assertFalse((directory / "repo.json").exists())
