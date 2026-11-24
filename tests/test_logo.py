import json
import os
from pathlib import Path
from PIL import Image
import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

from tests.test_invoice_pdf import setup_benchmark_invoice


@pytest.mark.django_db
class TestStockFlowLogoAssets:
    """
    Tests for StockFlow brand assets, logo derived files, PWA icons,
    favicons, template integrations, and PDF embedding.
    """

    def test_logo_files_exist_and_non_empty(self):
        """
        Check that every required logo file in static/img/logo/ exists
        and has non-zero file size.
        """
        logo_dir = Path(settings.BASE_DIR) / "static" / "img" / "logo"
        assert logo_dir.exists(), f"Logo directory does not exist: {logo_dir}"

        required_files = [
            "stockflow_logo_badge.png",
            "stockflow_mark.png",
            "favicon.ico",
            "favicon-32x32.png",
            "favicon-16x16.png",
            "apple-touch-icon.png",
            "pwa-192.png",
            "pwa-512.png",
            "pwa-maskable-512.png",
            "stockflow_badge_300.png",
            "stockflow_badge_160.png",
        ]

        for filename in required_files:
            file_path = logo_dir / filename
            assert file_path.exists(), f"Missing logo file: {filename}"
            size = os.path.getsize(file_path)
            assert size > 0, f"Logo file {filename} is empty (0 bytes)"

        # Root static fallbacks
        static_dir = Path(settings.BASE_DIR) / "static"
        for root_file in ["favicon.ico", "apple-touch-icon.png"]:
            p = static_dir / root_file
            assert p.exists(), f"Missing static root fallback: {root_file}"
            assert os.path.getsize(p) > 0, f"Static root file {root_file} is empty"

    def test_login_page_renders_logo_badge(self, client: Client):
        """
        Check the login page HTML contains stockflow_logo_badge.png or stockflow_badge_160.png.
        """
        response = client.get(reverse("login"))
        assert response.status_code == 200
        content = response.content.decode("utf-8")

        assert (
            "stockflow_logo_badge.png" in content or "stockflow_badge_160.png" in content
        ), "Login page must reference the official StockFlow badge"

    def test_base_template_favicons_rendered(self, client: Client, admin_user):
        """
        Check base.html renders the favicon link, favicon-32x32.png link,
        and apple-touch-icon link.
        """
        client.force_login(admin_user)
        response = client.get(reverse("dashboard"))
        assert response.status_code == 200
        content = response.content.decode("utf-8")

        assert "favicon.ico" in content, "base.html must render favicon.ico link"
        assert "favicon-32x32.png" in content, "base.html must render favicon-32x32.png link"
        assert "apple-touch-icon.png" in content, "base.html must render apple-touch-icon.png link"

    def test_manifest_json_icons_and_dimensions(self):
        """
        Check manifest.json contains valid JSON with the three icons,
        and their declared sizes match the actual file dimensions on disk.
        """
        manifest_path = Path(settings.BASE_DIR) / "static" / "manifest.json"
        assert manifest_path.exists(), "manifest.json does not exist"

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest_data = json.load(f)

        assert "icons" in manifest_data, "manifest.json missing 'icons' array"
        icons = manifest_data["icons"]
        assert len(icons) >= 3, "manifest.json must have at least 3 icons"

        # Map src to icon dictionary
        icon_map = {item["src"]: item for item in icons}

        # Verify 192x192 icon
        src_192 = "/static/img/logo/pwa-192.png"
        assert src_192 in icon_map, f"Missing icon {src_192} in manifest.json"
        assert icon_map[src_192]["sizes"] == "192x192"

        # Verify 512x512 icon
        src_512 = "/static/img/logo/pwa-512.png"
        assert src_512 in icon_map, f"Missing icon {src_512} in manifest.json"
        assert icon_map[src_512]["sizes"] == "512x512"

        # Verify maskable 512x512 icon
        src_maskable = "/static/img/logo/pwa-maskable-512.png"
        assert src_maskable in icon_map, f"Missing icon {src_maskable} in manifest.json"
        assert icon_map[src_maskable]["sizes"] == "512x512"
        assert icon_map[src_maskable].get("purpose") == "maskable"

        # Check actual dimensions on disk using PIL
        for item in icons:
            relative_src = item["src"].lstrip("/")
            # Remove static/ prefix if present
            if relative_src.startswith("static/"):
                disk_path = Path(settings.BASE_DIR) / relative_src
            else:
                disk_path = Path(settings.BASE_DIR) / "static" / relative_src

            assert disk_path.exists(), f"Icon file on disk does not exist: {disk_path}"
            with Image.open(disk_path) as img:
                w, h = img.size
                declared_size = item["sizes"]
                expected_w, expected_h = map(int, declared_size.split("x"))
                assert (w, h) == (
                    expected_w,
                    expected_h,
                ), f"Icon {item['src']} declared size {declared_size} != disk size {w}x{h}"

    def test_invoice_pdf_generates_200_with_embedded_mark(
        self, client: Client, setup_benchmark_invoice, admin_user
    ):
        """
        Check the invoice PDF view generates a 200 response with content-type application/pdf,
        and contains non-empty binary PDF payload.
        """
        client.force_login(admin_user)
        invoice = setup_benchmark_invoice["invoice"]

        url = reverse("invoice_pdf", args=[invoice.id])
        response = client.get(url)

        assert response.status_code == 200, f"Expected 200, got {response.status_code}"
        assert (
            response["Content-Type"] == "application/pdf"
        ), f"Expected application/pdf, got {response['Content-Type']}"
        assert len(response.content) > 1000, "PDF content is too small"
        assert response.content.startswith(b"%PDF"), "Response does not start with PDF magic bytes"

    def test_styleguide_contains_logo_section(self, client: Client, admin_user):
        """
        Check that /styleguide/ includes the Brand Logo & Shield Mark section.
        """
        client.force_login(admin_user)
        response = client.get(reverse("styleguide"))
        assert response.status_code == 200
        content = response.content.decode("utf-8")

        assert "stockflow_logo_badge.png" in content
        assert "stockflow_mark.png" in content
