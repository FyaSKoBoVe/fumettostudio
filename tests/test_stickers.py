"""Test della galleria Stickers, inserimento e rendering."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox

from core.stickers import list_sticker_categories, load_sticker_image, sticker_paths
from export.image_export import RenderOptions, render_page
from models.document import ComicDocument, Page, Sticker
from ui.controller import EditorController
from ui.properties import PropertiesPanel
from ui.stickers_panel import StickersPanel
from ui.widgets import SliderRow


class TestStickers(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_gallery_has_all_transparent_stickers(self) -> None:
        categories = list_sticker_categories()
        # Verify expected categories exist
        expected_categories = {"ModernComics", "BronzeAge", "SilverAge", "SteamPunk"}
        for cat in expected_categories:
            self.assertIn(cat, categories)
        # Verify each category has stickers and they have transparency
        for sheet_name in expected_categories:
            paths = sticker_paths(sheet_name)
            self.assertGreater(len(paths), 0, f"Category {sheet_name} should have stickers")
            for image_path in (paths[0], paths[-1]):
                image = load_sticker_image(image_path)
                self.assertFalse(image.isNull())
                self.assertGreater(image.width(), 0)
                self.assertGreater(image.height(), 0)
                self.assertTrue(
                    any(
                        image.pixelColor(x, y).alpha() < 255
                        for y in range(image.height())
                        for x in range(image.width())
                    )
                )

    def test_sticker_round_trip_and_page_copy(self) -> None:
        sticker = Sticker(
            image_path=sticker_paths("ModernComics")[0],
            color_mode="bw",
            contrast=35,
            brightness=-12,
            x=12,
            y=18,
            w=24,
            h=20,
        )
        page = Page(stickers=[sticker])

        restored = Page.from_dict(page.to_dict())
        self.assertEqual(restored.stickers[0].to_dict(), sticker.to_dict())
        self.assertEqual(
            Sticker.from_dict({"image_path": sticker.image_path}).color_mode,
            "color",
        )

        duplicate = restored.copy().stickers[0]
        self.assertNotEqual(duplicate.id, sticker.id)
        self.assertEqual(duplicate.image_path, sticker.image_path)
        self.assertEqual(duplicate.color_mode, "bw")
        self.assertEqual(duplicate.contrast, 35)
        self.assertEqual(duplicate.brightness, -12)

    def test_black_and_white_sticker_preserves_alpha(self) -> None:
        image_path = sticker_paths("ModernComics")[0]
        original = load_sticker_image(image_path)
        monochrome = load_sticker_image(image_path, "bw")
        self.assertFalse(monochrome.isNull())
        for y in range(monochrome.height()):
            for x in range(monochrome.width()):
                color = monochrome.pixelColor(x, y)
                self.assertEqual(color.red(), color.green())
                self.assertEqual(color.green(), color.blue())
                self.assertEqual(color.alpha(), original.pixelColor(x, y).alpha())

    def test_sticker_contrast_and_brightness_adjust_pixels(self) -> None:
        image_path = sticker_paths("ModernComics")[0]

        def opaque_rgb(image: QImage) -> np.ndarray:
            rgba = image.convertToFormat(QImage.Format_RGBA8888)
            pixels = np.frombuffer(rgba.constBits(), dtype=np.uint8)
            pixels = pixels.reshape((rgba.height(), rgba.bytesPerLine()))[:, : rgba.width() * 4]
            pixels = pixels.reshape((rgba.height(), rgba.width(), 4))
            return pixels[..., :3][pixels[..., 3] > 0].astype(np.float32)

        original = opaque_rgb(load_sticker_image(image_path))
        brighter = opaque_rgb(load_sticker_image(image_path, brightness=30))
        higher_contrast = opaque_rgb(load_sticker_image(image_path, contrast=60))
        self.assertGreater(float(brighter.mean()), float(original.mean()))
        self.assertGreater(float(higher_contrast.std()), float(original.std()))

    def test_properties_can_change_sticker_color_mode_with_undo(self) -> None:
        controller = EditorController(ComicDocument())
        properties = PropertiesPanel(controller)
        sticker = Sticker(image_path=sticker_paths("ModernComics")[0])
        controller.add_element(sticker, select=True)
        combo = next(
            (
                widget
                for widget in properties.findChildren(QComboBox)
                if widget.findData("bw") >= 0
            ),
            None,
        )

        self.assertIsNotNone(combo)
        self.assertEqual(combo.currentData(), "color")
        combo.setCurrentIndex(combo.findData("bw"))
        self.assertEqual(sticker.color_mode, "bw")
        controller.undo.undo()
        self.assertEqual(sticker.color_mode, "color")
        controller.undo.redo()
        self.assertEqual(sticker.color_mode, "bw")
        properties.close()

    def test_properties_can_adjust_sticker_contrast_and_brightness_with_undo(self) -> None:
        controller = EditorController(ComicDocument())
        properties = PropertiesPanel(controller)
        sticker = Sticker(image_path=sticker_paths("ModernComics")[0])
        controller.add_element(sticker, select=True)

        contrast = next(row for row in properties.findChildren(SliderRow) if row.label.text() == "Contrasto")
        brightness = next(row for row in properties.findChildren(SliderRow) if row.label.text() == "Luminosità")
        contrast.spin.setValue(35)
        brightness.spin.setValue(-20)
        contrast.slider.sliderReleased.emit()
        brightness.slider.sliderReleased.emit()
        self.assertEqual(sticker.contrast, 35)
        self.assertEqual(sticker.brightness, -20)
        controller.undo.undo()
        self.assertEqual(sticker.brightness, 0)
        controller.undo.undo()
        self.assertEqual(sticker.contrast, 0)
        controller.undo.redo()
        controller.undo.redo()
        self.assertEqual(sticker.contrast, 35)
        self.assertEqual(sticker.brightness, -20)
        properties.close()

    def test_double_click_inserts_selectable_undoable_sticker(self) -> None:
        controller = EditorController(ComicDocument())
        panel = StickersPanel(controller)
        panel.resize(360, 480)
        panel.show()
        self.app.processEvents()
        panel.sheet_combo.setCurrentIndex(panel.sheet_combo.findData("SilverAge"))
        self.assertGreater(panel.sticker_list.count(), 0)
        panel.sheet_combo.setCurrentIndex(panel.sheet_combo.findData("ModernComics"))
        self.app.processEvents()

        first = panel.sticker_list.item(0)
        rect = panel.sticker_list.visualItemRect(first)
        self.assertTrue(rect.isValid())
        QTest.mouseClick(
            panel.sticker_list.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            rect.center(),
        )
        QTest.mouseDClick(
            panel.sticker_list.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            rect.center(),
        )
        self.app.processEvents()

        self.assertEqual(len(controller.page.stickers), 1)
        sticker = controller.page.stickers[0]
        self.assertEqual(sticker.image_path, first.data(Qt.UserRole))
        self.assertIsNotNone(controller.scene.item_for(sticker))
        self.assertIs(controller.selection, sticker)

        controller.undo.undo()
        self.assertEqual(controller.page.stickers, [])
        controller.undo.redo()
        self.assertEqual(len(controller.page.stickers), 1)
        panel.close()

    def test_sticker_is_included_in_page_render(self) -> None:
        page = Page(
            stickers=[
                Sticker(
                    image_path=sticker_paths("ModernComics")[0],
                    color_mode="bw",
                    brightness=20,
                    x=20,
                    y=20,
                    w=42,
                    h=32,
                )
            ]
        )
        rendered = render_page(
            page,
            RenderOptions(dpi=72, include_bleed=False, crop_marks=False),
        ).image
        scale = 72 / 25.4
        left, top = round(20 * scale), round(20 * scale)
        right, bottom = round(62 * scale), round(52 * scale)
        colored = any(
            (color := rendered.pixelColor(x, y)).red() < 245
            or color.green() < 245
            or color.blue() < 245
            for y in range(top, bottom)
            for x in range(left, right)
        )
        self.assertTrue(colored)
        self.assertTrue(
            all(
                (color := rendered.pixelColor(x, y)).red()
                == color.green()
                == color.blue()
                for y in range(top, bottom)
                for x in range(left, right)
            )
        )


if __name__ == "__main__":
    unittest.main()
