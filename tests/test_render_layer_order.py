from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from models.document import Balloon, ComicDocument, Page, Panel, PhotoState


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

    def test_title_stays_in_front_of_photo_across_render_tiles(self) -> None:
        from export.image_export import RenderOptions, render_page
        from ui.controller import EditorController

        with tempfile.TemporaryDirectory() as temp_dir:
            photo_path = Path(temp_dir) / "photo.png"
            photo = QImage(100, 100, QImage.Format_RGB32)
            photo.fill(QColor("#0000ff"))
            self.assertTrue(photo.save(str(photo_path)))

            doc = ComicDocument()
            page = doc.pages[0]
            panel = Panel(
                x=30,
                y=30,
                w=60,
                h=50,
                photo=PhotoState(path=str(photo_path), src_w=100, src_h=100),
            )
            page.panels.append(panel)
            controller = EditorController(doc)
            controller.scene.set_page(doc, page)

            title = page.title
            title.x = 30
            title.y = 30
            title.w = 60
            title.h = 50
            title.text = ""
            title.banner = True
            title.banner_color = "#ff0000"
            title.banner_border_pt = 0
            options = RenderOptions(dpi=72, include_bleed=False, crop_marks=False, tile_mm=120)
            center = round(45 * 72 / 25.4), round(42 * 72 / 25.4)

            controller.send_to_back(title)
            rendered = render_page(page, options).image
            self.assertEqual(rendered.pixelColor(*center).getRgb()[:3], (0, 0, 255))

            controller.bring_to_front(title)
            rendered = render_page(page, options).image
            self.assertEqual(rendered.pixelColor(*center).getRgb()[:3], (255, 0, 0))

    def test_title_stacking_with_empty_panel_matches_photo_panel(self) -> None:
        from export.image_export import RenderOptions, render_page
        from ui.controller import EditorController

        doc = ComicDocument()
        page = doc.pages[0]
        panel = Panel(x=30, y=30, w=60, h=50)
        page.panels.append(panel)
        controller = EditorController(doc)
        controller.scene.set_page(doc, page)

        title = page.title
        title.x = 30
        title.y = 30
        title.w = 60
        title.h = 50
        title.text = ""
        title.banner = True
        title.banner_color = "#ff0000"
        title.banner_border_pt = 0
        options = RenderOptions(dpi=72, include_bleed=False, crop_marks=False, tile_mm=120)
        pixel_scale = options.dpi / 25.4
        sample = round(33 * pixel_scale), round(33 * pixel_scale)
        page_width, page_height = page.settings.size()
        canvas_width, canvas_height = round(page_width * pixel_scale), round(page_height * pixel_scale)
        controller.scene.show_grid = False
        controller.scene.show_bleed = False
        controller.scene.show_safe = False
        controller.scene.show_margins = False
        controller.scene.show_guides = False

        def assert_canvas_matches_export() -> None:
            canvas = QImage(canvas_width, canvas_height, QImage.Format_RGB32)
            canvas.fill(QColor("#ffffff"))
            painter = QPainter(canvas)
            controller.scene.render(
                painter,
                QRectF(0, 0, canvas_width, canvas_height),
                QRectF(0, 0, page_width, page_height),
            )
            painter.end()
            exported = render_page(page, options).image
            self.assertEqual(canvas.pixelColor(*sample).getRgb()[:3], exported.pixelColor(*sample).getRgb()[:3])

        controller.send_to_back(title)
        assert_canvas_matches_export()
        controller.bring_to_front(title)
        assert_canvas_matches_export()

        with tempfile.TemporaryDirectory() as temp_dir:
            photo_path = Path(temp_dir) / "photo.png"
            photo = QImage(100, 100, QImage.Format_RGB32)
            photo.fill(QColor("#0000ff"))
            self.assertTrue(photo.save(str(photo_path)))
            panel.photo = PhotoState(path=str(photo_path), src_w=100, src_h=100)
            controller.scene.update_panel_photo(panel, QPixmap.fromImage(photo))

            controller.send_to_back(title)
            assert_canvas_matches_export()
            controller.bring_to_front(title)
            assert_canvas_matches_export()


if __name__ == "__main__":
    unittest.main()
