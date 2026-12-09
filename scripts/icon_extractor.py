"""Extract an app icon from an IPA and provide deterministic fallback icons."""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from dataclasses import dataclass
from typing import Any, Iterable

import requests
from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError

MAX_ICON_BYTES = 20 * 1024 * 1024
MAX_ICON_PIXELS = 40_000_000
TARGET_SIZE = 1024

# Names that are commonly used for an app's primary icon inside the bundle.
_ICON_HINTS = ("appicon", "icon", "logo")


@dataclass(frozen=True)
class IconResult:
    png: bytes
    source: str
    width: int = TARGET_SIZE
    height: int = TARGET_SIZE
    origin_name: str = ""


@dataclass(frozen=True)
class _Candidate:
    data: bytes
    priority: int
    entry_name: str


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [item for item in value if isinstance(item, str)]
    return []


def _primary_icon_values(info: dict[str, Any]) -> list[str]:
    values: list[str] = []
    values.extend(_as_list(info.get("CFBundleIconFile")))
    values.extend(_as_list(info.get("CFBundleIconFiles")))

    for key in ("CFBundleIcons", "CFBundleIcons~ipad"):
        icons = info.get(key)
        if not isinstance(icons, dict):
            continue
        primary = icons.get("CFBundlePrimaryIcon")
        if not isinstance(primary, dict):
            continue
        values.extend(_as_list(primary.get("CFBundleIconFiles")))
        name = primary.get("CFBundleIconName")
        if isinstance(name, str):
            values.append(name)
    return values


def _expand_icon_names(names: Iterable[str]) -> list[str]:
    expanded: list[str] = []
    seen: set[str] = set()
    for raw in names:
        name = raw.strip().strip("/")
        if not name:
            continue
        base_names = [name]
        if not name.lower().endswith(".png"):
            base_names.extend(
                [
                    f"{name}.png",
                    f"{name}@2x.png",
                    f"{name}@3x.png",
                    f"{name}~ipad.png",
                    f"{name}@2x~ipad.png",
                    f"{name}@3x~ipad.png",
                ]
            )
        for candidate in base_names:
            key = candidate.lower()
            if key not in seen:
                seen.add(key)
                expanded.append(candidate)
    return expanded


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_cgbi_png(data: bytes) -> Image.Image | None:
    """Decode Apple's CgBI-optimized PNG found in many IPA bundles.

    These files use a raw deflate stream, BGRA byte order, and premultiplied
    alpha, so stock Pillow refuses them (``broken data stream``).  This is a
    minimal, bounded implementation of the conversion needed for app icons.
    """

    if b"CgBI" not in data[:64]:
        return None
    position = 8
    ihdr: tuple[int, int, int, int, int, int, int] | None = None
    idat = bytearray()
    try:
        while position + 12 <= len(data):
            length = struct.unpack(">I", data[position : position + 4])[0]
            chunk_type = data[position + 4 : position + 8]
            if length > MAX_ICON_BYTES:
                return None
            chunk = data[position + 8 : position + 8 + length]
            if len(chunk) != length:
                return None
            position += 12 + length
            if chunk_type == b"IHDR":
                ihdr = struct.unpack(">IIBBBBB", chunk)
            elif chunk_type == b"IDAT":
                idat.extend(chunk)
                if len(idat) > MAX_ICON_BYTES:
                    return None
            elif chunk_type == b"IEND":
                break
    except (struct.error, ValueError):
        return None
    if ihdr is None or not idat:
        return None
    width, height, depth, color_type, compression, filter_method, interlace = ihdr
    if (
        width <= 0
        or height <= 0
        or width * height > MAX_ICON_PIXELS
        or depth != 8
        or color_type != 6
        or compression != 0
        or filter_method != 0
        or interlace != 0
    ):
        return None

    try:
        raw = zlib.decompress(bytes(idat), -15)
    except zlib.error:
        try:
            raw = zlib.decompress(bytes(idat))
        except zlib.error:
            return None
    stride = width * 4
    expected = height * (stride + 1)
    if len(raw) != expected:
        return None

    rgba = bytearray(height * stride)
    previous = bytearray(stride)
    offset = 0
    for y in range(height):
        filter_type = raw[offset]
        offset += 1
        row = bytearray(raw[offset : offset + stride])
        offset += stride
        if filter_type == 0:
            pass
        elif filter_type == 1:
            for index in range(stride):
                left = row[index - 4] if index >= 4 else 0
                row[index] = (row[index] + left) & 0xFF
        elif filter_type == 2:
            for index in range(stride):
                row[index] = (row[index] + previous[index]) & 0xFF
        elif filter_type == 3:
            for index in range(stride):
                left = row[index - 4] if index >= 4 else 0
                row[index] = (row[index] + ((left + previous[index]) >> 1)) & 0xFF
        elif filter_type == 4:
            for index in range(stride):
                left = row[index - 4] if index >= 4 else 0
                upper_left = previous[index - 4] if index >= 4 else 0
                row[index] = (
                    row[index] + _paeth(left, previous[index], upper_left)
                ) & 0xFF
        else:
            return None
        rgba[y * stride : (y + 1) * stride] = row
        previous = row

    # CgBI stores BGRA with premultiplied alpha; convert to straight RGBA.
    for index in range(0, len(rgba), 4):
        blue, green, red, alpha = rgba[index : index + 4]
        if alpha not in {0, 255}:
            red = min(255, (red * 255) // alpha)
            green = min(255, (green * 255) // alpha)
            blue = min(255, (blue * 255) // alpha)
        elif alpha == 0:
            red = green = blue = 0
        rgba[index : index + 4] = bytes((red, green, blue, alpha))
    return Image.frombytes("RGBA", (width, height), bytes(rgba))


def _open_image(data: bytes) -> Image.Image | None:
    if len(data) == 0 or len(data) > MAX_ICON_BYTES:
        return None
    image: Image.Image | None = None
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, ValueError):
        image = _decode_cgbi_png(data)
    if image is None:
        return None
    if image.width <= 0 or image.height <= 0:
        return None
    if image.width * image.height > MAX_ICON_PIXELS:
        return None
    return image


def normalize_icon(data: bytes, *, size: int = TARGET_SIZE) -> bytes | None:
    """Convert any supported image into a square, transparent 1024px PNG."""

    image = _open_image(data)
    if image is None:
        return None
    if image.mode not in {"RGBA", "LA"}:
        image = image.convert("RGBA")
    else:
        image = image.convert("RGBA")
    image = ImageOps.exif_transpose(image)
    contained = ImageOps.contain(image, (size, size), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(
        contained,
        ((size - contained.width) // 2, (size - contained.height) // 2),
    )
    output = io.BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    return output.getvalue()


def extract_icon(
    archive: zipfile.ZipFile,
    app_directory: str,
    info: dict[str, Any],
) -> IconResult | None:
    """Extract the best primary icon available inside an IPA.

    The IPA is untrusted input: icon entries are size-limited, decoded by
    Pillow, and re-encoded before they are written to the repository.
    """

    prefix = app_directory.rstrip("/") + "/"
    by_lower = {name.lower(): name for name in archive.namelist()}

    explicit_names = _expand_icon_names(_primary_icon_values(info))
    candidates: list[_Candidate] = []
    seen_entries: set[str] = set()

    for name in explicit_names:
        entry = by_lower.get((prefix + name).lower())
        if not entry or entry in seen_entries:
            continue
        try:
            entry_info = archive.getinfo(entry)
        except KeyError:
            continue
        if entry_info.file_size <= 0 or entry_info.file_size > MAX_ICON_BYTES:
            continue
        seen_entries.add(entry)
        candidates.append(
            _Candidate(
                data=archive.read(entry),
                priority=3,
                entry_name=entry,
            )
        )

    # Some builds leave additional loose PNGs (including iPad variants) at
    # the .app root even when Info.plist only names the 60pt icon.
    for entry in archive.namelist():
        if not entry.startswith(prefix):
            continue
        relative = entry[len(prefix) :]
        if "/" in relative or not relative.lower().endswith(".png"):
            continue
        if entry in seen_entries:
            continue
        lowered = relative.lower()
        if not any(hint in lowered for hint in _ICON_HINTS):
            continue
        try:
            entry_info = archive.getinfo(entry)
        except KeyError:
            continue
        if entry_info.file_size <= 0 or entry_info.file_size > MAX_ICON_BYTES:
            continue
        candidates.append(
            _Candidate(
                data=archive.read(entry),
                priority=1,
                entry_name=entry,
            )
        )

    best: tuple[tuple[int, int, int], _Candidate] | None = None
    for candidate in candidates:
        image = _open_image(candidate.data)
        if image is None:
            continue
        score = (image.width * image.height, candidate.priority, len(candidate.data))
        if best is None or score > best[0]:
            best = (score, candidate)

    if best is None:
        return None
    png = normalize_icon(best[1].data)
    if png is None:
        return None
    return IconResult(
        png=png,
        source="ipa",
        origin_name=best[1].entry_name,
    )


def fetch_repository_icon(
    owner: str,
    *,
    session: requests.Session | None = None,
    timeout: tuple[float, float] = (20, 60),
) -> IconResult | None:
    """Fetch the GitHub owner's square avatar as a repository-level fallback."""

    url = f"https://github.com/{owner}.png?size=512"
    client = session or requests
    try:
        response = client.get(url, timeout=timeout, headers={"User-Agent": "KSign-IPA-Source/1.0"})
        if response.status_code != 200:
            return None
        png = normalize_icon(response.content)
    except requests.RequestException:
        return None
    if png is None:
        return None
    return IconResult(png=png, source="github-repository", origin_name=url)


def _vertical_gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    image = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(image)
    for y in range(size):
        ratio = y / max(1, size - 1)
        color = tuple(
            int(top[index] + (bottom[index] - top[index]) * ratio) for index in range(3)
        )
        draw.line([(0, y), (size, y)], fill=color + (255,))
    return image


def _draw_download_glyph(image: Image.Image, color: tuple[int, int, int, int]) -> None:
    draw = ImageDraw.Draw(image)
    size = image.width
    width = max(10, size // 18)
    cx = size // 2
    top = int(size * 0.22)
    bottom = int(size * 0.63)
    draw.rounded_rectangle(
        (cx - width, top, cx + width, bottom),
        radius=width // 2,
        fill=color,
    )
    draw.polygon(
        [
            (cx - int(size * 0.16), bottom - int(size * 0.02)),
            (cx + int(size * 0.16), bottom - int(size * 0.02)),
            (cx, bottom + int(size * 0.17)),
        ],
        fill=color,
    )
    draw.rounded_rectangle(
        (
            int(size * 0.24),
            int(size * 0.73),
            int(size * 0.76),
            int(size * 0.77),
        ),
        radius=width // 3,
        fill=color,
    )


def source_icon_png(size: int = TARGET_SIZE) -> bytes:
    """A deterministic, original source icon (no external assets required)."""

    image = _vertical_gradient(size, (36, 99, 235), (14, 165, 233))
    draw = ImageDraw.Draw(image)
    margin = int(size * 0.12)
    draw.rounded_rectangle(
        (margin, margin, size - margin, size - margin),
        radius=int(size * 0.18),
        outline=(255, 255, 255, 235),
        width=max(8, size // 48),
    )
    _draw_download_glyph(image, (255, 255, 255, 245))
    output = io.BytesIO()
    image.convert("RGB").save(output, format="PNG", optimize=True)
    return output.getvalue()


def default_app_icon_png(size: int = TARGET_SIZE) -> bytes:
    """A neutral fallback icon used when neither IPA nor GitHub has an icon."""

    image = _vertical_gradient(size, (71, 85, 105), (30, 41, 59))
    draw = ImageDraw.Draw(image)
    margin = int(size * 0.17)
    draw.rounded_rectangle(
        (margin, margin, size - margin, size - margin),
        radius=int(size * 0.16),
        fill=(148, 163, 184, 255),
    )
    _draw_download_glyph(image, (30, 41, 59, 255))
    output = io.BytesIO()
    image.convert("RGB").save(output, format="PNG", optimize=True)
    return output.getvalue()
