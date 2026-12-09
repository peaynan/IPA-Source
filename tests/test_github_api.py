from __future__ import annotations

import hashlib
from pathlib import Path
from unittest import TestCase

from scripts.github_api import (
    AssetDownloadError,
    GitHubClient,
    GitHubError,
    InvalidRepository,
    NoIPAAsset,
    NoStableRelease,
    RepositoryUnavailable,
    parse_repository,
    select_first_ipa,
)
from tests.helpers import make_asset, temp_dir


class FakeSession:
    def __init__(self) -> None:
        self.headers: dict[str, str] = {}
        self.request_calls: list[tuple] = []
        self.get_calls: list[tuple] = []
        self.response = None
        self.stream_response = None

    def request(self, method, url, **kwargs):
        self.request_calls.append((method, url, kwargs))
        return self.response

    def get(self, url, **kwargs):
        self.get_calls.append((url, kwargs))
        return self.stream_response


class JsonResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers = {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload

    def close(self):
        pass


class StreamResponse:
    def __init__(self, chunks: list[bytes], status_code: int = 200) -> None:
        self.status_code = status_code
        self._chunks = chunks
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True
        return False

    def iter_content(self, chunk_size=1):
        yield from self._chunks


class RepositoryParsingTests(TestCase):
    def test_accepts_owner_repo_and_github_urls(self):
        cases = {
            "owner/repo": ("owner", "repo"),
            "https://github.com/owner/repo": ("owner", "repo"),
            "https://github.com/owner/repo/": ("owner", "repo"),
            "https://www.github.com/owner/repo.git": ("owner", "repo"),
            "http://github.com/owner/repo?tab=readme": ("owner", "repo"),
            "git@github.com:owner/repo.git": ("owner", "repo"),
            "ssh://git@github.com/owner/repo.git": ("owner", "repo"),
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                ref = parse_repository(value)
                self.assertEqual((ref.owner, ref.name), expected)

    def test_rejects_non_github_and_bad_paths(self):
        for value in [
            "",
            "owner",
            "owner/repo/extra",
            "https://gitlab.com/owner/repo",
            "https://github.com.evil.com/owner/repo",
            "owner/re po",
            "git@github.com:owner/repo/extra",
        ]:
            with self.subTest(value=value):
                with self.assertRaises(InvalidRepository):
                    parse_repository(value)

    def test_first_ipa_only(self):
        assets = [
            make_asset("notes.txt"),
            make_asset("first.ipa", asset_id=1),
            make_asset("second.IPA", asset_id=2),
        ]
        self.assertEqual(select_first_ipa(assets).id, 1)

    def test_no_ipa(self):
        with self.assertRaises(NoIPAAsset):
            select_first_ipa([make_asset("notes.txt"), make_asset("archive.zip")])


class LatestReleaseTests(TestCase):
    def _client(self, payload: dict, status_code: int = 200) -> tuple[GitHubClient, FakeSession]:
        session = FakeSession()
        session.response = JsonResponse(status_code, payload)
        return GitHubClient(token="secret", session=session), session

    def _payload(self, **overrides):
        data = {
            "id": 1,
            "tag_name": "v1.2.3",
            "name": "v1.2.3",
            "body": "notes",
            "published_at": "2026-01-02T03:04:05Z",
            "created_at": "2026-01-02T03:04:05Z",
            "html_url": "https://github.com/example/test/releases/tag/v1.2.3",
            "author": {"login": "example"},
            "draft": False,
            "prerelease": False,
            "assets": [
                {
                    "id": 10,
                    "name": "app.ipa",
                    "size": 123,
                    "browser_download_url": "https://github.com/example/test/releases/download/v1.2.3/app.ipa",
                }
            ],
        }
        data.update(overrides)
        return data

    def test_calls_latest_endpoint_and_returns_release(self):
        client, session = self._client(self._payload())
        release = client.get_latest_release("example/test")
        self.assertEqual(release.tag_name, "v1.2.3")
        self.assertEqual(release.assets[0].name, "app.ipa")
        self.assertEqual(session.request_calls[0][1], "https://api.github.com/repos/example/test/releases/latest")
        self.assertIn("Bearer secret", session.headers["Authorization"])

    def test_prerelease_is_rejected(self):
        client, _ = self._client(
            self._payload(prerelease=True, tag_name="v2.0.0-beta")
        )
        with self.assertRaises(NoStableRelease):
            client.get_latest_release("example/test")

    def test_draft_is_rejected(self):
        client, _ = self._client(self._payload(draft=True))
        with self.assertRaises(NoStableRelease):
            client.get_latest_release("example/test")

    def test_404_is_reported(self):
        client, _ = self._client({}, status_code=404)
        with self.assertRaises(RepositoryUnavailable):
            client.get_latest_release("example/missing")

    def test_server_error_is_retried(self):
        session = FakeSession()
        session.response = JsonResponse(500, {}, "boom")
        client = GitHubClient(session=session, sleep=lambda _: None, max_attempts=2)
        with self.assertRaises(GitHubError):
            client.get_latest_release("example/test")
        self.assertEqual(len(session.request_calls), 2)


class DownloadTests(TestCase):
    def test_download_writes_file_and_sha256(self):
        content = b"hello ipa" * 100
        session = FakeSession()
        session.stream_response = StreamResponse([content[:100], content[100:]])
        client = GitHubClient(session=session)
        with temp_dir("download") as directory:
            target = directory / "test.ipa"
            result = client.download_asset(
                make_asset(size=len(content)), target, expected_size=len(content)
            )
            self.assertTrue(target.is_file())
            self.assertEqual(result.size, len(content))
            self.assertEqual(result.sha256, hashlib.sha256(content).hexdigest())
            self.assertEqual(target.read_bytes(), content)

    def test_download_size_mismatch_removes_partial_file(self):
        session = FakeSession()
        session.stream_response = StreamResponse([b"short"])
        client = GitHubClient(session=session)
        with temp_dir("download-bad") as directory:
            target = directory / "test.ipa"
            with self.assertRaises(AssetDownloadError):
                client.download_asset(make_asset(size=99), target, expected_size=99)
            self.assertFalse(target.exists())
            self.assertFalse(target.with_name(target.name + ".part").exists())
