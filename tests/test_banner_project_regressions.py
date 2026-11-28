"""Regressions for banner image controls, color dialogs, and project reloads."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QColorDialog, QFileDialog, QPushButton

from export.image_export import RenderOptions, render_page
from export.project_io import load_project, save_project
from models.document import ComicDocument, Panel, PhotoState
from ui.controller import EditorController
from ui.properties import PropertiesPanel
from ui.widgets import ColorButton


class TestBannerProjectRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_selecting_banner_image_refreshes_properties_and_uses_widget_dialog(self) -> None:
        controller = EditorController(ComicDocument())
        title = controller.page.title
        title.banner = True
        properties = PropertiesPanel(controller)
        properties.show_element(title)

        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = Path(temp_dir) / "banner.png"
            image = QImage(30, 20, QImage.Format_RGB32)
            image.fill(QColor("red"))
            self.assertTrue(image.save(str(image_path)))

            options_seen = []

            def choose_image(*args, **kwargs):
                options_seen.append(kwargs["options"])
                return str(image_path), "PNG"

            with patch("ui.properties.QFileDialog.getOpenFileName", side_effect=choose_image):
                properties._choose_title_banner_image(title)
            self.app.processEvents()

            self.assertEqual(title.banner_image_path, str(image_path))
            self.assertTrue(options_seen[0] & QFileDialog.DontUseNativeDialog)
            self.assertTrue(
                any(
                    button.text() == "Ripristina immagine banner"
                    for button in properties.findChildren(QPushButton)
                )
            )
        properties.close()

    def test_color_picker_uses_non_native_dialog_and_closes_cleanly(self) -> None:
        button = ColorButton("#123456")
        selected = []
        closed = []
        button.color_selected.connect(selected.append)
        button.dialog_closed.connect(lambda: closed.append(True))
        options_seen = []

        def choose_color(*args):
            options_seen.append(args[3])
            return QColor("#abcdef")

        with patch("ui.widgets.QColorDialog.getColor", side_effect=choose_color):
            button.click()

        self.assertEqual(button.color(), "#abcdef")
        self.assertEqual(selected, ["#abcdef"])
        self.assertEqual(closed, [True])
        self.assertTrue(options_seen[0] & QColorDialog.DontUseNativeDialog)

    def test_reopened_project_keeps_panel_and_banner_photos_renderable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            panel_path = root / "panel.png"
            banner_path = root / "banner.png"
            for path, color in ((panel_path, QColor("red")), (banner_path, QColor("blue"))):
                image = QImage(40, 40, QImage.Format_RGB32)
                image.fill(color)
                self.assertTrue(image.save(str(path)))

            document = ComicDocument()
            page = document.pages[0]
            page.panels.append(
                Panel(x=20, y=40, w=60, h=60, photo=PhotoState(path=str(panel_path)))
            )
            page.title.banner = True
            page.title.banner_image_path = str(banner_path)
            page.title.text = ""
            page.title.shadow = False
            page.title.banner_border_pt = 0

            project_path = root / "roundtrip.fum"
            save_project(document, str(project_path))
            panel_path.unlink()
            banner_path.unlink()
            restored = load_project(str(project_path))
            restored_page = restored.pages[0]

            self.assertTrue(Path(restored_page.panels[0].photo.path).is_file())
            self.assertTrue(Path(restored_page.title.banner_image_path).is_file())
            rendered = render_page(
                restored_page,
                RenderOptions(dpi=72, include_bleed=False, crop_marks=False),
            ).image
            scale = 72 / 25.4
            panel_center = (round(50 * scale), round(70 * scale))
            banner_center = (round(105 * scale), round(27 * scale))
            self.assertEqual(rendered.pixelColor(*panel_center).getRgb()[:3], (255, 0, 0))
            self.assertEqual(rendered.pixelColor(*banner_center).getRgb()[:3], (0, 0, 255))


if __name__ == "__main__":
    unittest.main()
