"""Build the AltStore/KSign JSON source and publish it atomically."""

from __future__ import annotations

import html
import json
import os
import re
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any, Iterable

from .github_api import Release, ReleaseAsset, RepositoryRef, parse_repository
from .icon_extractor import (
    IconResult,
    default_app_icon_png,
    normalize_icon,
    source_icon_png,
)
from .ipa_parser import ParsedIPA
from .source_validator import (
    VALID_CATEGORIES,
    SourceValidationError,
    assert_valid_source,
)

DEFAULT_REPOSITORY = "peaynan/IPA-Source"
DEFAULT_BRANCH = "main"
DEFAULT_SOURCE_NAME = "KSign 自动软件源"
DEFAULT_SOURCE_IDENTIFIER = "com.peaynan.ksign-ipa-source"
DEFAULT_SOURCE_SUBTITLE = "GitHub 最新正式版 IPA · 自动聚合"
DEFAULT_SOURCE_DESCRIPTION = (
    "自动跟踪 GitHub 仓库的最新正式 Release，下载其中第一个 IPA，读取 IPA 内的"
    "真实版本信息，并生成 KSign / AltStore 兼容软件源。所有内容均由 GitHub Actions "
    "定时刷新，无需服务器和数据库。"
)
DEFAULT_TINT = "3C94FC"
DEFAULT_RELEASE_NOTES = "此版本暂无更新日志。"
_HEX_COLOR = re.compile(r"^[0-9A-Fa-f]{6}$")
_TINTS = (
    "3C94FC",
    "0EA5E9",
    "10B981",
    "F59E0B",
    "EF4444",
    "8B5CF6",
    "EC4899",
    "14B8A6",
    "F97316",
    "6366F1",
)


class SourceGenerationError(RuntimeError):
    """A fatal configuration or source-generation failure."""


@dataclass(frozen=True)
class AppConfig:
    repository: str
    name: str | None = None
    enabled: bool = True
    category: str = "other"
    tint_color: str | None = None
    subtitle: str | None = None
    developer_name: str | None = None

    @property
    def ref(self) -> RepositoryRef:
        return parse_repository(self.repository)


@dataclass
class AppBuild:
    config: AppConfig
    app: dict[str, Any]
    state: dict[str, Any]
    icon_png: bytes
    icon_source: str
    sha256: str


def load_apps_config(path: str | Path) -> list[AppConfig]:
    config_path = Path(path)
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SourceGenerationError(f"config not found: {config_path}") from exc
    except (OSError, ValueError) as exc:
        raise SourceGenerationError(f"cannot read config {config_path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("apps"), list):
        raise SourceGenerationError("config must be an object with an apps array")

    result: list[AppConfig] = []
    seen_repositories: set[str] = set()
    for index, item in enumerate(data["apps"]):
        prefix = f"config.apps[{index}]"
        if not isinstance(item, dict):
            raise SourceGenerationError(f"{prefix} must be an object")
        repository = item.get("repository")
        if not isinstance(repository, str) or not repository.strip():
            raise SourceGenerationError(f"{prefix}.repository is required")
        try:
            ref = parse_repository(repository)
        except Exception as exc:
            raise SourceGenerationError(f"{prefix}.repository: {exc}") from exc
        if ref.slug in seen_repositories:
            raise SourceGenerationError(
                f"{prefix}.repository duplicates {ref.slug}; remove the duplicate entry"
            )
        seen_repositories.add(ref.slug)

        name = item.get("name")
        if name is not None and (not isinstance(name, str) or not name.strip()):
            raise SourceGenerationError(f"{prefix}.name must be a non-empty string")
        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise SourceGenerationError(f"{prefix}.enabled must be true or false")

        category = item.get("category", "other")
        if not isinstance(category, str) or category not in VALID_CATEGORIES:
            raise SourceGenerationError(
                f"{prefix}.category must be one of {sorted(VALID_CATEGORIES)}"
            )
        tint = item.get("tintColor")
        if tint is not None and (
            not isinstance(tint, str) or not _HEX_COLOR.fullmatch(tint)
        ):
            raise SourceGenerationError(
                f"{prefix}.tintColor must be a 6-digit hex color"
            )
        subtitle = item.get("subtitle")
        if subtitle is not None and (
            not isinstance(subtitle, str) or not subtitle.strip()
        ):
            raise SourceGenerationError(f"{prefix}.subtitle must be a non-empty string")
        developer = item.get("developerName")
        if developer is not None and (
            not isinstance(developer, str) or not developer.strip()
        ):
            raise SourceGenerationError(
                f"{prefix}.developerName must be a non-empty string"
            )

        result.append(
            AppConfig(
                repository=ref.slug,
                name=name.strip() if isinstance(name, str) else None,
                enabled=enabled,
                category=category,
                tint_color=tint.upper() if tint else None,
                subtitle=subtitle.strip() if isinstance(subtitle, str) else None,
                developer_name=developer.strip() if isinstance(developer, str) else None,
            )
        )
    return result


def resolve_base_url(explicit: str | None = None) -> str:
    value = (explicit or "").strip()
    if not value:
        value = os.environ.get("SOURCE_BASE_URL", "").strip()
    if not value:
        repo = os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPOSITORY).strip()
        branch = os.environ.get("GITHUB_REF_NAME", DEFAULT_BRANCH).strip() or DEFAULT_BRANCH
        value = f"https://raw.githubusercontent.com/{repo}/{branch}"
    value = value.rstrip("/")
    if not value.startswith("https://"):
        raise SourceGenerationError("SOURCE_BASE_URL must start with https://")
    return value


def resolve_repo_url(base_url: str) -> str:
    explicit = os.environ.get("SOURCE_REPO_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    github_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if github_repo:
        return f"https://github.com/{github_repo}"
    raw_prefix = "https://raw.githubusercontent.com/"
    if base_url.startswith(raw_prefix):
        rest = base_url[len(raw_prefix) :]
        parts = rest.split("/")
        if len(parts) >= 2:
            return f"https://github.com/{parts[0]}/{parts[1]}"
    return f"https://github.com/{DEFAULT_REPOSITORY}"


def build_source_metadata(base_url: str, repo_url: str) -> dict[str, Any]:
    name = os.environ.get("SOURCE_NAME", DEFAULT_SOURCE_NAME).strip() or DEFAULT_SOURCE_NAME
    identifier = (
        os.environ.get("SOURCE_IDENTIFIER", DEFAULT_SOURCE_IDENTIFIER).strip()
        or DEFAULT_SOURCE_IDENTIFIER
    )
    subtitle = (
        os.environ.get("SOURCE_SUBTITLE", DEFAULT_SOURCE_SUBTITLE).strip()
        or DEFAULT_SOURCE_SUBTITLE
    )
    description = (
        os.environ.get("SOURCE_DESCRIPTION", DEFAULT_SOURCE_DESCRIPTION).strip()
        or DEFAULT_SOURCE_DESCRIPTION
    )
    tint = os.environ.get("SOURCE_TINT", DEFAULT_TINT).strip() or DEFAULT_TINT
    if not _HEX_COLOR.fullmatch(tint):
        raise SourceGenerationError("SOURCE_TINT must be a 6-digit hex color")
    return {
        "name": name,
        "identifier": identifier,
        "subtitle": subtitle,
        "description": description,
        "iconURL": f"{base_url}/public/icons/source.png",
        "website": repo_url,
        "tintColor": tint.upper(),
        "apps": [],
    }


def _release_date(release: Release) -> str:
    for raw in (release.published_at, release.created_at):
        text = (raw or "").strip()
        if not text:
            continue
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return (
            parsed.astimezone(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )
    raise SourceGenerationError(
        f"{release.tag_name or release.id}: release has no valid publication date"
    )


def clean_release_notes(body: str) -> str:
    """Return the Release body as KSign changelog text.

    The body is already available on the ``Release`` object fetched for the
    version check, so no extra GitHub API request is made.  Markdown headings,
    lists, links and code blocks are kept; only line endings, invisible control
    characters and HTML wrappers (such as ``<details>``) are normalized.
    Long release notes are not truncated — KSign can display the full text.
    """

    text = (body or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(?is)<(script|style|svg).*?</\1>", "", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(?:p|div|li|h[1-6]|blockquote)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return DEFAULT_RELEASE_NOTES
    return text


def stable_tint(bundle_identifier: str) -> str:
    index = sha256(bundle_identifier.encode("utf-8")).digest()[0] % len(_TINTS)
    return _TINTS[index]


def build_app_entry(
    *,
    config: AppConfig,
    parsed: ParsedIPA,
    release: Release,
    asset: ReleaseAsset,
    icon_url: str,
    sha256_hex: str,
    size: int,
) -> dict[str, Any]:
    if not release.is_stable:
        raise SourceGenerationError(
            f"{config.repository}: refusing to build from a draft/prerelease"
        )
    if not asset.name.lower().endswith(".ipa"):
        raise SourceGenerationError(f"{config.repository}: selected asset is not an IPA")
    if sha256_hex and not re.fullmatch(r"[0-9a-f]{64}", sha256_hex):
        raise SourceGenerationError("invalid SHA-256 digest")

    # ``release.body`` comes from the same /releases/latest response used to
    # select the IPA; this must not trigger a second API request.
    notes = clean_release_notes(release.body)
    name = (config.name or parsed.display_name).strip()
    if not name:
        raise SourceGenerationError(f"{config.repository}: app name is empty")
    # Release authors are often "github-actions[bot]"; the repository owner is
    # the stable, user-meaningful developer name for an app source.
    developer = (config.developer_name or config.ref.owner).strip()
    subtitle = config.subtitle or f"GitHub 最新正式版 · v{parsed.short_version}"
    tint = config.tint_color or stable_tint(parsed.bundle_identifier)
    date = _release_date(release)

    version_object = {
        "version": parsed.short_version,
        "buildVersion": parsed.build_version,
        "date": date,
        "downloadURL": asset.browser_download_url,
        "size": int(size),
        "minOSVersion": parsed.minimum_os_version,
        "localizedDescription": notes,
    }
    app = {
        "name": name,
        "bundleIdentifier": parsed.bundle_identifier,
        "developerName": developer,
        "iconURL": icon_url,
        "subtitle": subtitle,
        "localizedDescription": notes,
        # AltStore/AltSource-compatible changelog field.  KSign and some
        # AltStore clients read this in addition to versions[].localizedDescription.
        "versionDescription": notes,
        "tintColor": tint,
        "category": config.category,
        "versions": [version_object],
        "version": parsed.short_version,
        "versionDate": date,
        "size": int(size),
        "downloadURL": asset.browser_download_url,
        # Unknown fields are ignored by AltStoreKit/KSign and let a later run
        # map an existing entry back to its repository when parsing fails.
        "repository": config.repository,
    }
    return app


def build_state_entry(
    *,
    parsed: ParsedIPA,
    release: Release,
    asset: ReleaseAsset,
    sha256_hex: str,
    size: int,
    icon_source: str,
) -> dict[str, Any]:
    return {
        "bundleIdentifier": parsed.bundle_identifier,
        "releaseId": int(release.id),
        "releaseTag": release.tag_name,
        "assetId": int(asset.id),
        "assetName": asset.name,
        "sha256": sha256_hex,
        "size": int(size),
        "iconSource": icon_source,
    }


def build_full_source(
    metadata: dict[str, Any], apps: Iterable[dict[str, Any]]
) -> dict[str, Any]:
    result = dict(metadata)
    result["apps"] = list(apps)
    assert_valid_source(result, ksign=True, require_apps=True)
    return result


def load_existing_source(path: str | Path) -> dict[str, Any] | None:
    source_path = Path(path)
    if not source_path.exists():
        return None
    try:
        data = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SourceGenerationError(
            f"existing source {source_path} is unreadable; refusing to overwrite it: {exc}"
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("apps"), list):
        raise SourceGenerationError(
            f"existing source {source_path} has an invalid structure; refusing to overwrite it"
        )
    return data


def load_existing_state(path: str | Path) -> dict[str, Any]:
    state_path = Path(path)
    if not state_path.exists():
        return {"schemaVersion": 1, "apps": {}}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SourceGenerationError(f"existing state is unreadable: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("apps"), dict):
        raise SourceGenerationError("existing state has an invalid structure")
    return data


def index_existing_apps(
    source: dict[str, Any] | None,
    state: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Map repository slug -> existing app dict, for failure preservation."""

    mapping: dict[str, dict[str, Any]] = {}
    if not source:
        return mapping
    apps = [app for app in source.get("apps", []) if isinstance(app, dict)]
    by_bundle = {
        app.get("bundleIdentifier"): app
        for app in apps
        if isinstance(app.get("bundleIdentifier"), str)
    }
    for app in apps:
        repo = app.get("repository")
        if isinstance(repo, str) and repo not in mapping:
            mapping[repo] = app
    state_apps = state.get("apps") if isinstance(state.get("apps"), dict) else {}
    for repo, item in state_apps.items():
        if repo in mapping or not isinstance(item, dict):
            continue
        bundle = item.get("bundleIdentifier")
        if isinstance(bundle, str) and bundle in by_bundle:
            mapping[repo] = by_bundle[bundle]
    return mapping


def icon_url_for(base_url: str, bundle_identifier: str) -> str:
    filename = urllib.parse.quote(bundle_identifier, safe="") + ".png"
    return f"{base_url}/public/icons/{filename}"


def icon_filename(bundle_identifier: str) -> str:
    return urllib.parse.quote(bundle_identifier, safe="") + ".png"


def choose_fallback_icon(
    repo_icon: IconResult | None,
    *,
    bundle_identifier: str,
) -> tuple[bytes, str]:
    if repo_icon is not None:
        png = normalize_icon(repo_icon.png)
        if png:
            return png, repo_icon.source
    return default_app_icon_png(), "default"


def ensure_static_icons(icons_dir: str | Path) -> list[Path]:
    directory = Path(icons_dir)
    directory.mkdir(parents=True, exist_ok=True)
    outputs = [
        (directory / "source.png", source_icon_png()),
        (directory / "default.png", default_app_icon_png()),
    ]
    changed: list[Path] = []
    for path, content in outputs:
        if write_if_changed(path, content):
            changed.append(path)
    return changed


def write_if_changed(path: str | Path, content: bytes) -> bool:
    destination = Path(path)
    if destination.exists():
        try:
            if destination.read_bytes() == content:
                return False
        except OSError:
            pass
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_bytes(content)
    os.replace(temporary, destination)
    return True


def json_bytes(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def publish(
    source: dict[str, Any],
    state: dict[str, Any],
    *,
    icons: dict[str, bytes],
    root_output: str | Path,
    public_output: str | Path,
    icons_dir: str | Path,
    state_path: str | Path,
) -> list[str]:
    """Validate everything before writing, then update only changed files."""

    try:
        assert_valid_source(source, ksign=True, require_apps=True)
    except SourceValidationError as exc:
        raise SourceGenerationError(f"generated source failed validation: {exc}") from exc

    changed: list[str] = []
    changed.extend(str(path) for path in ensure_static_icons(icons_dir))
    for filename, content in icons.items():
        path = Path(icons_dir) / filename
        if write_if_changed(path, content):
            changed.append(str(path))

    source_content = json_bytes(source)
    state_content = json_bytes(state)
    if write_if_changed(public_output, source_content):
        changed.append(str(public_output))
    if write_if_changed(root_output, source_content):
        changed.append(str(root_output))
    if write_if_changed(state_path, state_content):
        changed.append(str(state_path))
    return changed


def empty_state() -> dict[str, Any]:
    return {"schemaVersion": 1, "apps": {}}
