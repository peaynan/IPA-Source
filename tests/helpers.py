"""Shared fixtures for the test suite (no network, no real IPA downloads)."""

from __future__ import annotations

import io
import plistlib
import struct
import uuid
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path

from PIL import Image

from scripts.github_api import Release, ReleaseAsset


@contextmanager
def temp_dir(name: str = "test"):
    """Create a normal-permission directory under tests/.tmp.

    ``tempfile.TemporaryDirectory`` applies a restricted Windows DACL that the
    current DSH sandbox cannot write into, so tests use a plain mkdir instead.
    """

    base = Path(__file__).resolve().parent / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    directory = base / f"{name}-{uuid.uuid4().hex}"
    directory.mkdir()
    try:
        yield directory
    finally:
        import shutil

        shutil.rmtree(directory, ignore_errors=True)


def png_bytes(size: int = 120, color=(220, 60, 60, 255)) -> bytes:
    image = Image.new("RGBA", (size, size), color)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def make_ipa(
    path: Path,
    *,
    bundle_id: str = "com.example.test",
    display_name: str = "Test App",
    bundle_name: str = "TestApp",
    version: str = "1.2.3",
    build: str = "42",
    min_os: str = "16.0",
    app_directory: str = "Payload/Test.app",
    info_overrides: dict | None = None,
    include_info: bool = True,
    include_icon: bool = True,
    icon_bytes: bytes | None = None,
    corrupt: bool = False,
) -> Path:
    info = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleDisplayName": display_name,
        "CFBundleName": bundle_name,
        "CFBundleShortVersionString": version,
        "CFBundleVersion": build,
        "MinimumOSVersion": min_os,
        "CFBundlePackageType": "APPL",
        "CFBundleIcons": {
            "CFBundlePrimaryIcon": {
                "CFBundleIconFiles": ["AppIcon60x60"],
                "CFBundleIconName": "AppIcon",
            }
        },
    }
    if info_overrides:
        info.update(info_overrides)
        for key, value in list(info.items()):
            if value is None:
                del info[key]

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        if include_info:
            archive.writestr(
                f"{app_directory}/Info.plist",
                plistlib.dumps(info, fmt=plistlib.FMT_BINARY),
            )
        archive.writestr(f"{app_directory}/TestApp", b"\x00" * 128)
        if include_icon:
            archive.writestr(
                f"{app_directory}/AppIcon60x60@2x.png",
                icon_bytes if icon_bytes is not None else png_bytes(),
            )
    if corrupt:
        data = bytearray(path.read_bytes())
        data[40] ^= 0xFF
        data[41] ^= 0xFF
        path.write_bytes(data)
    return path


def make_cgbi_png(
    width: int = 2,
    height: int = 2,
    pixels: list[tuple[int, int, int, int]] | None = None,
) -> bytes:
    """Create a tiny Apple CgBI PNG for decoder tests."""

    if pixels is None:
        pixels = [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255, 255, 255, 128)]
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type none
        for x in range(width):
            red, green, blue, alpha = pixels[y * width + x]
            # BGRA and premultiplied alpha
            raw.extend(
                [
                    (blue * alpha) // 255,
                    (green * alpha) // 255,
                    (red * alpha) // 255,
                    alpha,
                ]
            )

    compressor = zlib.compressobj(level=9, wbits=-15)
    compressed = compressor.compress(bytes(raw)) + compressor.flush()

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"CgBI", b"\x50\x00\x20\x06")
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", compressed)
        + chunk(b"IEND", b"")
    )


def make_asset(
    name: str = "TestApp.ipa",
    *,
    size: int = 1024,
    asset_id: int = 100,
    repo: str = "example/test",
    tag: str = "v1.2.3",
) -> ReleaseAsset:
    return ReleaseAsset(
        id=asset_id,
        name=name,
        size=size,
        browser_download_url=f"https://github.com/{repo}/releases/download/{tag}/{name}",
    )


def make_release(
    *,
    tag: str = "v1.2.3",
    body: str = "Release notes",
    assets: tuple[ReleaseAsset, ...] | None = None,
    draft: bool = False,
    prerelease: bool = False,
    published_at: str = "2026-01-02T03:04:05Z",
    repo: str = "example/test",
    release_id: int = 7,
    author: str = "example",
) -> Release:
    if assets is None:
        assets = (make_asset(repo=repo, tag=tag),)
    return Release(
        id=release_id,
        tag_name=tag,
        name=tag,
        body=body,
        published_at=published_at,
        created_at=published_at,
        html_url=f"https://github.com/{repo}/releases/tag/{tag}",
        author_login=author,
        draft=draft,
        prerelease=prerelease,
        assets=assets,
    )
