"""GitHub REST API helpers for the KSign source generator.

The module deliberately keeps the GitHub surface small: only the latest stable
release endpoint and release-asset downloads are used.  No API call is made for
individual historical releases.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import requests

DEFAULT_API_URL = "https://api.github.com"
DEFAULT_TIMEOUT = (20, 120)
USER_AGENT = "KSign-IPA-Source/1.0 (+https://github.com/)"


class GitHubError(RuntimeError):
    """Base class for expected GitHub failures."""


class InvalidRepository(GitHubError):
    """The configured repository string is not a valid GitHub repository."""


class RepositoryUnavailable(GitHubError):
    """The repository does not exist or is not accessible."""


class NoStableRelease(GitHubError):
    """The repository has no non-draft, non-prerelease release."""


class NoIPAAsset(GitHubError):
    """The latest release does not contain a .ipa asset."""


class AssetDownloadError(GitHubError):
    """An asset could not be downloaded completely."""


_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_GITHUB_HOSTS = {"github.com", "www.github.com"}


@dataclass(frozen=True)
class RepositoryRef:
    """A validated GitHub repository reference."""

    owner: str
    name: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def html_url(self) -> str:
        return f"https://github.com/{self.slug}"

    def __str__(self) -> str:  # pragma: no cover - convenience
        return self.slug


def parse_repository(value: str) -> RepositoryRef:
    """Parse ``owner/repo``, a GitHub HTTPS URL, or a GitHub SSH URL.

    Only the repository itself is accepted.  A trailing slash and a trailing
    ``.git`` are ignored.  Query strings and fragments are discarded so a URL
    copied from a browser works as expected.
    """

    if not isinstance(value, str):
        raise InvalidRepository("repository must be a string")
    raw = value.strip()
    if not raw:
        raise InvalidRepository("repository is empty")
    if any(ch.isspace() for ch in raw):
        raise InvalidRepository(f"repository contains whitespace: {value!r}")

    # scp-like SSH syntax: git@github.com:owner/repo.git
    scp = re.fullmatch(r"(?:[^@/]+@)?github\.com:(.+)", raw, re.IGNORECASE)
    if scp:
        path = scp.group(1)
    elif "://" in raw:
        parsed = urllib.parse.urlsplit(raw)
        if parsed.scheme.lower() not in {"http", "https", "ssh", "git"}:
            raise InvalidRepository(f"unsupported URL scheme: {parsed.scheme}")
        if (parsed.hostname or "").lower() not in _GITHUB_HOSTS:
            raise InvalidRepository("only github.com repository URLs are supported")
        path = parsed.path
    else:
        path = raw

    path = urllib.parse.unquote(path).strip("/")
    if path.lower().endswith(".git"):
        path = path[:-4]
    parts = [part for part in path.split("/") if part]
    if len(parts) != 2:
        raise InvalidRepository(
            f"expected owner/repo or https://github.com/owner/repo, got {value!r}"
        )
    owner, repo = parts
    if not _OWNER_RE.fullmatch(owner):
        raise InvalidRepository(f"invalid GitHub owner: {owner!r}")
    if not _REPO_RE.fullmatch(repo) or repo in {".", ".."}:
        raise InvalidRepository(f"invalid GitHub repository name: {repo!r}")
    return RepositoryRef(owner=owner, name=repo)


@dataclass(frozen=True)
class ReleaseAsset:
    id: int
    name: str
    size: int
    browser_download_url: str
    content_type: str = "application/octet-stream"

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "ReleaseAsset":
        try:
            return cls(
                id=int(data["id"]),
                name=str(data["name"]),
                size=int(data.get("size") or 0),
                browser_download_url=str(data["browser_download_url"]),
                content_type=str(data.get("content_type") or "application/octet-stream"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise GitHubError(f"invalid release asset in API response: {exc}") from exc


@dataclass(frozen=True)
class Release:
    id: int
    tag_name: str
    name: str
    body: str
    published_at: str
    created_at: str
    html_url: str
    author_login: str
    draft: bool
    prerelease: bool
    assets: tuple[ReleaseAsset, ...] = field(default_factory=tuple)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "Release":
        if not isinstance(data, dict):
            raise GitHubError("GitHub release response is not an object")
        try:
            assets = tuple(ReleaseAsset.from_api(item) for item in data.get("assets") or [])
            author = data.get("author") or {}
            return cls(
                id=int(data["id"]),
                tag_name=str(data.get("tag_name") or ""),
                name=str(data.get("name") or data.get("tag_name") or ""),
                body=str(data.get("body") or ""),
                published_at=str(data.get("published_at") or data.get("created_at") or ""),
                created_at=str(data.get("created_at") or ""),
                html_url=str(data.get("html_url") or ""),
                author_login=str(author.get("login") or "") if isinstance(author, dict) else "",
                draft=bool(data.get("draft")),
                prerelease=bool(data.get("prerelease")),
                assets=assets,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise GitHubError(f"invalid release in API response: {exc}") from exc

    @property
    def is_stable(self) -> bool:
        return not self.draft and not self.prerelease


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    size: int
    sha256: str


def select_first_ipa(assets: Iterable[ReleaseAsset]) -> ReleaseAsset:
    """Return the first ``.ipa`` asset in the API-provided order.

    The generator intentionally never falls back to a second IPA, matching the
    project requirement that the first asset wins.
    """

    for asset in assets:
        if asset.name.lower().endswith(".ipa"):
            return asset
    raise NoIPAAsset("latest release contains no .ipa asset")


class GitHubClient:
    """A small, retrying GitHub REST client."""

    def __init__(
        self,
        token: str | None = None,
        *,
        api_url: str = DEFAULT_API_URL,
        session: requests.Session | None = None,
        timeout: tuple[float, float] = DEFAULT_TIMEOUT,
        max_attempts: int = 3,
        sleep=time.sleep,
    ) -> None:
        self.token = token if token is not None else os.environ.get("GITHUB_TOKEN", "")
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout
        self.max_attempts = max(1, max_attempts)
        self._sleep = sleep
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
            }
        )
        if self.token:
            self.session.headers["Authorization"] = f"Bearer {self.token}"

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        last_error: Exception | None = None
        for attempt in range(self.max_attempts):
            try:
                response = self.session.request(
                    method, url, timeout=self.timeout, **kwargs
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt + 1 < self.max_attempts:
                    self._sleep(2**attempt)
                    continue
                raise GitHubError(f"GitHub request failed: {exc}") from exc

            if response.status_code in {429, 500, 502, 503, 504}:
                if attempt + 1 < self.max_attempts:
                    retry_after = response.headers.get("Retry-After", "")
                    try:
                        delay = max(float(retry_after), 1.0)
                    except ValueError:
                        delay = float(2**attempt)
                    response.close()
                    self._sleep(delay)
                    continue

            remaining = response.headers.get("X-RateLimit-Remaining")
            if response.status_code == 403 and remaining == "0":
                reset = response.headers.get("X-RateLimit-Reset", "unknown")
                response.close()
                raise GitHubError(
                    "GitHub API rate limit exceeded "
                    f"(reset epoch: {reset}). Set GITHUB_TOKEN to raise the limit."
                )
            return response

        raise GitHubError(f"GitHub request failed after retries: {last_error}")

    def get_latest_release(self, repo: RepositoryRef | str) -> Release:
        ref = parse_repository(repo) if isinstance(repo, str) else repo
        url = f"{self.api_url}/repos/{ref.owner}/{ref.name}/releases/latest"
        response = self._request("GET", url)
        if response.status_code == 404:
            raise RepositoryUnavailable(
                f"{ref.slug}: repository not found, inaccessible, or has no stable release"
            )
        if response.status_code != 200:
            detail = response.text[:300].replace("\n", " ")
            raise GitHubError(
                f"{ref.slug}: GitHub API returned HTTP {response.status_code}: {detail}"
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubError(f"{ref.slug}: GitHub API returned invalid JSON") from exc
        release = Release.from_api(data)
        if not release.is_stable:
            # /releases/latest should never return these, but never trust a
            # remote response implicitly.
            raise NoStableRelease(
                f"{ref.slug}: latest release is a draft or prerelease "
                f"({release.tag_name!r})"
            )
        return release

    def download_asset(
        self,
        asset: ReleaseAsset,
        destination: str | Path,
        *,
        expected_size: int | None = None,
        max_size: int = 2 * 1024 * 1024 * 1024,
    ) -> DownloadResult:
        """Stream one release asset to disk, computing size and SHA-256."""

        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        digest = hashlib.sha256()
        written = 0
        try:
            with self.session.get(
                asset.browser_download_url,
                stream=True,
                timeout=(30, 300),
                headers={"User-Agent": USER_AGENT},
            ) as response:
                if response.status_code != 200:
                    raise AssetDownloadError(
                        f"{asset.name}: download returned HTTP {response.status_code}"
                    )
                with open(part, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=1024 * 256):
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > max_size:
                            raise AssetDownloadError(
                                f"{asset.name}: download exceeds {max_size} bytes"
                            )
                        digest.update(chunk)
                        handle.write(chunk)
            if expected_size is not None and written != expected_size:
                raise AssetDownloadError(
                    f"{asset.name}: expected {expected_size} bytes, got {written}"
                )
            if written <= 0:
                raise AssetDownloadError(f"{asset.name}: empty download")
            os.replace(part, dest)
        except Exception:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return DownloadResult(path=dest, size=written, sha256=digest.hexdigest())
