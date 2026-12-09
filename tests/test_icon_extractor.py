from __future__ import annotations

import hashlib
import io
from unittest import TestCase
from unittest.mock import Mock

from PIL import Image

from scripts.icon_extractor import (
    default_app_icon_png,
    fetch_repository_icon,
    normalize_icon,
    source_icon_png,
)
from tests.helpers import make_cgbi_png, png_bytes


class IconTests(TestCase):
    def test_normalize_produces_square_png(self):
        image = Image.new("RGB", (300, 500), (10, 20, 30))
        output = io.BytesIO()
        image.save(output, format="PNG")
        result = normalize_icon(output.getvalue())
        self.assertIsNotNone(result)
        decoded = Image.open(io.BytesIO(result))
        self.assertEqual(decoded.size, (1024, 1024))
        self.assertEqual(decoded.mode, "RGBA")

    def test_cgbi_decoder(self):
        result = normalize_icon(make_cgbi_png())
        self.assertIsNotNone(result)
        image = Image.open(io.BytesIO(result)).convert("RGBA")
        self.assertEqual(image.size, (1024, 1024))
        # The 2x2 CgBI image is scaled up; the top-left source pixel is red.
        self.assertGreater(image.getpixel((100, 100))[0], 200)

    def test_invalid_image_returns_none(self):
        self.assertIsNone(normalize_icon(b"not an image"))

    def test_source_and_default_icons_are_stable_and_square(self):
        first = source_icon_png()
        second = source_icon_png()
        self.assertEqual(first, second)
        self.assertEqual(first[:8], b"\x89PNG\r\n\x1a\n")
        image = Image.open(io.BytesIO(first))
        self.assertEqual(image.size, (1024, 1024))
        default = default_app_icon_png()
        self.assertNotEqual(first, default)
        self.assertEqual(
            hashlib.sha256(default).hexdigest(),
            hashlib.sha256(default_app_icon_png()).hexdigest(),
        )

    def test_repository_icon_fetch(self):
        session = Mock()
        response = Mock()
        response.status_code = 200
        response.content = png_bytes(256)
        session.get.return_value = response
        icon = fetch_repository_icon("example", session=session)
        self.assertIsNotNone(icon)
        self.assertEqual(icon.source, "github-repository")

    def test_repository_icon_failure(self):
        session = Mock()
        response = Mock()
        response.status_code = 404
        session.get.return_value = response
        self.assertIsNone(fetch_repository_icon("example", session=session))
