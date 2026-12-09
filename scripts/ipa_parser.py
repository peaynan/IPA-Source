"""Validate an IPA and read the application metadata from its Info.plist."""

from __future__ import annotations

import plistlib
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.parsers.expat import ExpatError

from .icon_extractor import IconResult, extract_icon

MAX_INFO_PLIST_BYTES = 10 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 200_000
MAX_UNCOMPRESSED_BYTES = 4 * 1024 * 1024 * 1024

_INFO_RE = re.compile(r"^Payload/[^/]+\.app/Info\.plist$", re.IGNORECASE)
_BUNDLE_ID_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$"
)
_VERSION_RE = re.compile(
    r"^[0-9]+(?:\.[0-9A-Za-z]+)*(?:[-+][0-9A-Za-z][0-9A-Za-z.-]*)?$"
)
_BUILD_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,63}$")
_MIN_OS_RE = re.compile(r"^[0-9]+(?:\.[0-9]+){0,2}$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class IPAParseError(RuntimeError):
    """Base class for expected IPA parsing failures."""


class InvalidIPA(IPAParseError):
    """The file is not a valid, complete IPA archive."""


class MissingInfoPlist(IPAParseError):
    """The archive has no usable Payload/*.app/Info.plist."""


class InvalidAppInfo(IPAParseError):
    """The Info.plist is missing or contains invalid application metadata."""


@dataclass(frozen=True)
class ParsedIPA:
    bundle_identifier: str
    display_name: str
    bundle_name: str
    short_version: str
    build_version: str
    minimum_os_version: str
    app_directory: str
    info_plist: dict[str, Any]
    icon: IconResult | None = None


def _clean_text(value: str, *, field: str, max_length: int = 200) -> str:
    text = _CONTROL_RE.sub("", value).strip()
    text = re.sub(r"\s+", " ", text)
    if not text:
        raise InvalidAppInfo(f"{field} is empty")
    if len(text) > max_length:
        text = text[:max_length].rstrip()
    return text


def _string_value(info: dict[str, Any], key: str) -> str | None:
    value = info.get(key)
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _validate_bundle_id(value: str) -> str:
    if len(value) > 155 or not _BUNDLE_ID_RE.fullmatch(value):
        raise InvalidAppInfo(f"invalid CFBundleIdentifier: {value!r}")
    return value


def _validate_version(value: str) -> str:
    if len(value) > 64 or not _VERSION_RE.fullmatch(value):
        raise InvalidAppInfo(f"invalid CFBundleShortVersionString: {value!r}")
    return value


def _validate_build(value: str) -> str:
    if not _BUILD_RE.fullmatch(value):
        raise InvalidAppInfo(f"invalid CFBundleVersion: {value!r}")
    return value


def _validate_min_os(value: str | None) -> str:
    if value is None:
        return "0.0"
    cleaned = value.strip()
    if not _MIN_OS_RE.fullmatch(cleaned):
        raise InvalidAppInfo(f"invalid MinimumOSVersion: {value!r}")
    return cleaned


def _read_info(archive: zipfile.ZipFile, entry: str) -> dict[str, Any]:
    try:
        info_entry = archive.getinfo(entry)
    except KeyError as exc:  # pragma: no cover - caller checks existence
        raise MissingInfoPlist(entry) from exc
    if info_entry.file_size <= 0:
        raise MissingInfoPlist(f"{entry} is empty")
    if info_entry.file_size > MAX_INFO_PLIST_BYTES:
        raise MissingInfoPlist(f"{entry} is unreasonably large")
    try:
        data = archive.read(entry)
        parsed = plistlib.loads(data)
    except (OSError, ValueError, ExpatError, plistlib.InvalidFileException) as exc:
        raise InvalidAppInfo(f"cannot parse {entry}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise InvalidAppInfo(f"{entry} is not a dictionary")
    return parsed


def _choose_app(
    archive: zipfile.ZipFile, entries: list[str]
) -> tuple[str, dict[str, Any]]:
    parsed_candidates: list[tuple[str, dict[str, Any]]] = []
    for entry in entries:
        info = _read_info(archive, entry)
        parsed_candidates.append((entry, info))
    if len(parsed_candidates) == 1:
        return parsed_candidates[0]
    for entry, info in parsed_candidates:
        if str(info.get("CFBundlePackageType") or "").upper() == "APPL":
            return entry, info
    raise MissingInfoPlist(
        "multiple Payload/*.app/Info.plist entries and none is an APPL bundle"
    )


def parse_ipa(path: str | Path) -> ParsedIPA:
    """Parse and validate an IPA.

    Validation covers ZIP integrity, path traversal, entry limits, the standard
    ``Payload/<name>.app/Info.plist`` structure, required bundle metadata, and
    icon extraction.  It intentionally does not verify Apple code signatures:
    the source only distributes unsigned IPAs.
    """

    ipa_path = Path(path)
    if not ipa_path.is_file():
        raise InvalidIPA(f"IPA not found: {ipa_path}")
    try:
        if not zipfile.is_zipfile(ipa_path):
            raise InvalidIPA("file is not a ZIP archive")
        with zipfile.ZipFile(ipa_path) as archive:
            names = archive.namelist()
            if len(names) > MAX_ARCHIVE_ENTRIES:
                raise InvalidIPA("archive contains too many entries")
            total_size = 0
            for entry in archive.infolist():
                total_size += entry.file_size
                if total_size > MAX_UNCOMPRESSED_BYTES:
                    raise InvalidIPA("archive uncompressed size is too large")
                if entry.flag_bits & 0x1:
                    raise InvalidIPA(f"encrypted ZIP entry is not allowed: {entry.filename}")
                normalized = entry.filename.replace("\\", "/")
                if normalized.startswith("/") or any(
                    part == ".." for part in normalized.split("/")
                ):
                    raise InvalidIPA(
                        f"unsafe ZIP entry path: {entry.filename!r}"
                    )
            bad_entry = archive.testzip()
            if bad_entry is not None:
                raise InvalidIPA(f"ZIP CRC check failed at {bad_entry!r}")

            entries = [name for name in names if _INFO_RE.fullmatch(name)]
            if not entries:
                raise MissingInfoPlist(
                    "no Payload/<application>.app/Info.plist entry found"
                )
            entry, info = _choose_app(archive, entries)
            app_directory = entry.rsplit("/", 1)[0]

            bundle_id = _string_value(info, "CFBundleIdentifier")
            if not bundle_id:
                raise InvalidAppInfo("CFBundleIdentifier is missing")
            bundle_id = _validate_bundle_id(bundle_id)

            short_version = _string_value(info, "CFBundleShortVersionString")
            if not short_version:
                raise InvalidAppInfo("CFBundleShortVersionString is missing")
            short_version = _validate_version(short_version)

            build_version = _string_value(info, "CFBundleVersion")
            if not build_version:
                raise InvalidAppInfo("CFBundleVersion is missing")
            build_version = _validate_build(build_version)

            display_value = _string_value(info, "CFBundleDisplayName")
            bundle_name_value = _string_value(info, "CFBundleName")
            if not display_value and not bundle_name_value:
                raise InvalidAppInfo(
                    "both CFBundleDisplayName and CFBundleName are missing"
                )
            display_name = _clean_text(
                display_value or bundle_name_value or bundle_id.rsplit(".", 1)[-1],
                field="CFBundleDisplayName",
            )
            bundle_name = _clean_text(
                bundle_name_value or display_name,
                field="CFBundleName",
            )
            minimum_os = _validate_min_os(_string_value(info, "MinimumOSVersion"))

            icon = extract_icon(archive, app_directory, info)
    except zipfile.BadZipFile as exc:
        raise InvalidIPA(f"cannot open IPA archive: {exc}") from exc

    return ParsedIPA(
        bundle_identifier=bundle_id,
        display_name=display_name,
        bundle_name=bundle_name,
        short_version=short_version,
        build_version=build_version,
        minimum_os_version=minimum_os,
        app_directory=app_directory,
        info_plist=info,
        icon=icon,
    )
