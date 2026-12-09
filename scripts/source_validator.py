"""Validation for generated AltStore/KSign source JSON."""

from __future__ import annotations

import json
import re
import urllib.parse
from datetime import datetime
from typing import Any, Iterable

VALID_CATEGORIES = {
    "developer",
    "entertainment",
    "games",
    "jailbreak",
    "music",
    "news",
    "other",
    "photography",
    "productivity",
    "social",
    "utilities",
}
_HEX_COLOR = re.compile(r"^[0-9A-Fa-f]{6}$")
_HTTPS_URL = re.compile(r"^https://[^\s]+$")


class SourceValidationError(ValueError):
    def __init__(self, errors: Iterable[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_url(value: Any, *, https_only: bool = True) -> bool:
    if not _is_nonempty_str(value):
        return False
    parsed = urllib.parse.urlsplit(value)
    if https_only and parsed.scheme != "https":
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    return bool(parsed.netloc)


def _parse_date(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        datetime.fromisoformat(text)
    except ValueError:
        return False
    return True


def _is_size(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def validate_source(
    source: Any,
    *,
    ksign: bool = False,
    require_apps: bool = True,
) -> list[str]:
    """Return a list of human-readable validation errors.

    ``ksign=True`` additionally mirrors the requirements of the decoder used by
    KSign v1.6 (``AltSourceKit.ASRepository``): the source must contain at least
    one app, every version must contain a string ``version``, and optional
    numeric fields must use integer JSON numbers.
    """

    errors: list[str] = []
    if not isinstance(source, dict):
        return ["source root must be a JSON object"]

    for key in ("name", "identifier", "description"):
        if not _is_nonempty_str(source.get(key)):
            errors.append(f"source.{key} must be a non-empty string")
    for key in ("subtitle", "iconURL", "website"):
        if key in source and not _is_nonempty_str(source.get(key)):
            errors.append(f"source.{key} must be a non-empty string when present")
    if "iconURL" in source and not _is_url(source.get("iconURL")):
        errors.append("source.iconURL must be an https URL")
    if "website" in source and not _is_url(source.get("website")):
        errors.append("source.website must be an https URL")
    tint = source.get("tintColor")
    if tint is not None and not (isinstance(tint, str) and _HEX_COLOR.fullmatch(tint)):
        errors.append("source.tintColor must be a 6-digit hex color")

    apps = source.get("apps")
    if not isinstance(apps, list):
        errors.append("source.apps must be an array")
        return errors
    if require_apps and not apps:
        errors.append("source.apps must not be empty (KSign rejects empty sources)")

    seen_bundles: set[str] = set()
    for index, app in enumerate(apps):
        prefix = f"apps[{index}]"
        if not isinstance(app, dict):
            errors.append(f"{prefix} must be an object")
            continue

        for key in ("name", "bundleIdentifier", "developerName"):
            if not _is_nonempty_str(app.get(key)):
                errors.append(f"{prefix}.{key} must be a non-empty string")
        bundle = app.get("bundleIdentifier")
        if _is_nonempty_str(bundle):
            if bundle in seen_bundles:
                errors.append(f"duplicate bundleIdentifier: {bundle}")
            seen_bundles.add(bundle)

        for key in ("iconURL", "downloadURL"):
            if not _is_url(app.get(key)):
                errors.append(f"{prefix}.{key} must be an https URL")
        for key in ("subtitle", "localizedDescription"):
            if not _is_nonempty_str(app.get(key)):
                errors.append(f"{prefix}.{key} must be a non-empty string when present")

        category = app.get("category")
        if category is not None and category not in VALID_CATEGORIES:
            errors.append(f"{prefix}.category is not a known AltStore category: {category!r}")
        app_tint = app.get("tintColor")
        if app_tint is not None and not (
            isinstance(app_tint, str) and _HEX_COLOR.fullmatch(app_tint)
        ):
            errors.append(f"{prefix}.tintColor must be a 6-digit hex color")

        versions = app.get("versions")
        if not isinstance(versions, list):
            errors.append(f"{prefix}.versions must be an array")
            continue
        if require_apps and len(versions) != 1:
            errors.append(f"{prefix}.versions must contain exactly one latest version")
        if ksign and not versions:
            errors.append(f"{prefix}.versions must not be empty for KSign")

        for vindex, version in enumerate(versions):
            vprefix = f"{prefix}.versions[{vindex}]"
            if not isinstance(version, dict):
                errors.append(f"{vprefix} must be an object")
                continue
            if not _is_nonempty_str(version.get("version")):
                errors.append(f"{vprefix}.version must be a non-empty string")
            if "buildVersion" in version and not _is_nonempty_str(
                version.get("buildVersion")
            ):
                errors.append(f"{vprefix}.buildVersion must be a non-empty string")
            if not _parse_date(version.get("date")):
                errors.append(f"{vprefix}.date must be an ISO-8601 date")
            if not _is_url(version.get("downloadURL")):
                errors.append(f"{vprefix}.downloadURL must be an https URL")
            if not _is_size(version.get("size")):
                errors.append(f"{vprefix}.size must be a positive integer")
            if "minOSVersion" in version and not _is_nonempty_str(
                version.get("minOSVersion")
            ):
                errors.append(f"{vprefix}.minOSVersion must be a non-empty string")
            if not _is_nonempty_str(version.get("localizedDescription")):
                errors.append(f"{vprefix}.localizedDescription must be a non-empty string")

        # Top-level compatibility fields used by older AltStore readers.
        if require_apps:
            first = versions[0] if versions and isinstance(versions[0], dict) else None
            if first:
                if app.get("version") != first.get("version"):
                    errors.append(f"{prefix}.version must match versions[0].version")
                if app.get("versionDate") != first.get("date"):
                    errors.append(f"{prefix}.versionDate must match versions[0].date")
                if app.get("size") != first.get("size"):
                    errors.append(f"{prefix}.size must match versions[0].size")
                if app.get("downloadURL") != first.get("downloadURL"):
                    errors.append(
                        f"{prefix}.downloadURL must match versions[0].downloadURL"
                    )

    return errors


def assert_valid_source(
    source: Any,
    *,
    ksign: bool = False,
    require_apps: bool = True,
) -> None:
    errors = validate_source(source, ksign=ksign, require_apps=require_apps)
    if errors:
        raise SourceValidationError(errors)


def load_and_validate(path: str, *, ksign: bool = True) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        source = json.load(handle)
    assert_valid_source(source, ksign=ksign, require_apps=True)
    return source
