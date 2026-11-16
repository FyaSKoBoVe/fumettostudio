from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models.document import Balloon, Page


class TestRenderLayerOrder(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_title_z_order_matches_balloon_in_page_render(self) -> None:
        from export.image_export import RenderOptions, render_page

        page = Page()
        page.title.x = 40
        page.title.y = 40
        page.title.w = 50
        page.title.h = 40
        page.title.text = ""
        page.title.banner = True
        page.title.banner_color = "#ff0000"
        page.title.banner_border_pt = 0
        page.title.z = -12001
        page.balloons.append(
            Balloon(
                kind="rect",
                text="",
                x=40,
                y=40,
                w=50,
                h=40,
                fill="#0000ff",
                border_pt=0,
            )
        )

        rendered = render_page(page, RenderOptions(dpi=72, include_bleed=False, crop_marks=False)).image
        px_per_mm = 72 / 25.4
        center = round(65 * px_per_mm), round(60 * px_per_mm)

        self.assertEqual(rendered.pixelColor(*center).getRgb()[:3], (0, 0, 255))

        page.title.z = 1
        rendered = render_page(page, RenderOptions(dpi=72, include_bleed=False, crop_marks=False)).image
        self.assertEqual(rendered.pixelColor(*center).getRgb()[:3], (255, 0, 0))


if __name__ == "__main__":
    unittest.main()
