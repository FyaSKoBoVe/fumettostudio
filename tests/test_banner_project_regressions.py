"""Regressions for banner image controls, color dialogs, and project reloads."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QLabel,
    QPushButton,
)

from export.image_export import RenderOptions, render_page
from export.project_io import load_project, save_project
from models.document import Balloon, ComicDocument, Panel, PhotoState, Sticker
from ui.controller import EditorController
from ui.effects_panel import EffectsPanel
from ui.properties import PropertiesPanel
from ui.widgets import ColorButton, FontPreviewCombo


class TestBannerProjectRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_banner_image_dialog_shows_selected_image_preview(self) -> None:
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

            dialog_seen = []

            def accept_image_dialog(dialog):
                dialog_seen.append(dialog)
                dialog.selectFile(str(image_path))
                dialog.currentChanged.emit(str(image_path))
                preview = next(
                    label
                    for label in dialog.findChildren(QLabel)
                    if label.minimumWidth() >= 220 and label.minimumHeight() >= 180
                )
                self.assertIsNotNone(preview.pixmap())
                self.assertFalse(preview.pixmap().isNull())
                return QFileDialog.DialogCode.Accepted

            with patch(
                "ui.properties.QFileDialog.exec",
                new=accept_image_dialog,
            ):
                properties._choose_title_banner_image(title)
            self.app.processEvents()

            self.assertEqual(title.banner_image_path, str(image_path))
            self.assertTrue(
                dialog_seen[0].testOption(QFileDialog.Option.DontUseNativeDialog)
            )
            self.assertTrue(
                any(
                    button.text() == "Ripristina immagine banner"
                    for button in properties.findChildren(QPushButton)
                )
            )
        properties.close()

    def test_banner_color_picker_uses_widget_dialog_and_closes_cleanly(self) -> None:
        button = ColorButton("#123456", use_native_dialog=False)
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
        self.assertTrue(options_seen[0] & QColorDialog.ShowAlphaChannel)
        self.assertTrue(options_seen[0] & QColorDialog.DontUseNativeDialog)

    def test_banner_color_controls_use_widget_dialogs(self) -> None:
        controller = EditorController(ComicDocument())
        title = controller.page.title
        title.banner = True
        properties = PropertiesPanel(controller)
        properties.show_element(title)

        banner_color_labels = {"Colore banner", "Colore bordo banner"}
        banner_colors = [
            button
            for button in properties.findChildren(ColorButton)
            if any(
                label.text() in banner_color_labels
                and label.parentWidget() is button.parentWidget()
                for label in properties.findChildren(QLabel)
            )
        ]
        self.assertEqual(len(banner_colors), 2)
        self.assertTrue(all(not button.use_native_dialog for button in banner_colors))
        properties.close()

    def test_title_color_controls_use_widget_dialogs_and_follow_banner_visibility(self) -> None:
        controller = EditorController(ComicDocument())
        title = controller.page.title
        properties = PropertiesPanel(controller)
        properties.show_element(title)

        labels = {label.text() for label in properties.findChildren(QLabel)}
        self.assertIn("Colore", labels)
        self.assertIn("Colore contorno", labels)
        self.assertNotIn("Colore bordo banner", labels)
        self.assertTrue(all(not button.use_native_dialog for button in properties.findChildren(ColorButton)))

        title.banner = True
        properties.show_element(title)
        banner_border_labels = [
            label
            for label in properties.findChildren(QLabel)
            if label.text() == "Colore bordo banner"
        ]
        self.assertEqual(len(banner_border_labels), 1)
        self.assertTrue(all(not button.use_native_dialog for button in properties.findChildren(ColorButton)))
        properties.close()

    def test_title_color_change_updates_model_and_keeps_undo_redo(self) -> None:
        controller = EditorController(ComicDocument())
        title = controller.page.title
        properties = PropertiesPanel(controller)
        properties.show_element(title)
        button = next(
            button
            for button in properties.findChildren(ColorButton)
            if any(
                label.text() == "Colore"
                and label.parentWidget() is button.parentWidget()
                for label in properties.findChildren(QLabel)
            )
        )
        original_color = title.color
        generation = properties._show_generation
        options_seen = []

        def choose_color(*args):
            options_seen.append(args[3])
            return QColor("#abcdef")

        with patch("ui.widgets.QColorDialog.getColor", side_effect=choose_color):
            button.click()

        self.assertTrue(options_seen[0] & QColorDialog.DontUseNativeDialog)
        self.assertEqual(title.color, "#abcdef")
        self.assertEqual(button.color(), "#abcdef")
        self.assertEqual(properties._show_generation, generation)
        self.assertFalse(properties._building)
        controller.undo.undo()
        self.assertEqual(title.color, original_color)
        controller.undo.redo()
        self.assertEqual(title.color, "#abcdef")
        properties.close()

    def test_title_font_change_does_not_rebuild_properties_panel(self) -> None:
        controller = EditorController(ComicDocument())
        title = controller.page.title
        properties = PropertiesPanel(controller)
        properties.show_element(title)
        combo = next(
            combo
            for combo in properties.findChildren(FontPreviewCombo)
            if combo.currentText() == title.font_family
        )
        old_font = title.font_family
        generation = properties._show_generation

        combo.setCurrentIndex((combo.currentIndex() + 1) % combo.count())

        self.assertNotEqual(title.font_family, old_font)
        self.assertEqual(title.font_family, combo.current_family())
        self.assertEqual(properties._show_generation, generation)
        controller.undo.undo()
        self.assertEqual(title.font_family, old_font)
        controller.undo.redo()
        self.assertEqual(title.font_family, combo.current_family())
        properties.close()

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

    def test_all_image_assets_roundtrip_with_and_without_embedding(self) -> None:
        for embed_images in (False, True):
            with self.subTest(embed_images=embed_images), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                source_dir = root / "sources"
                source_dir.mkdir()
                image_paths = []
                colors = ("red", "green", "blue", "yellow", "magenta")
                for index, color in enumerate(colors):
                    image_path = source_dir / f"image_{index}.png"
                    image = QImage(24, 24, QImage.Format_RGB32)
                    image.fill(QColor(color))
                    self.assertTrue(image.save(str(image_path)))
                    image_paths.append(image_path)

                document = ComicDocument()
                page = document.pages[0]
                page.panels.append(
                    Panel(photo=PhotoState(path=str(image_paths[0])))
                )
                page.balloons.append(Balloon(image_path=str(image_paths[1])))
                page.stickers.append(Sticker(image_path=str(image_paths[2])))
                page.settings.background_image_path = str(image_paths[3])
                page.title.banner_image_path = str(image_paths[4])
                page.balloons[0].image_effect.effect_id = "noir"
                page.settings.background_image_effect.effect_id = "cartoon"
                page.title.banner_image_effect.effect_id = "watercolor"

                project_path = root / "roundtrip.fum"
                save_project(document, str(project_path), embed_images=embed_images)
                for image_path in image_paths:
                    image_path.unlink()

                restored = load_project(str(project_path))
                restored_page = restored.pages[0]
                restored_paths = (
                    restored_page.panels[0].photo.path,
                    restored_page.balloons[0].image_path,
                    restored_page.stickers[0].image_path,
                    restored_page.settings.background_image_path,
                    restored_page.title.banner_image_path,
                )
                self.assertTrue(all(Path(path).is_file() for path in restored_paths))
                self.assertEqual(restored_page.balloons[0].image_effect.effect_id, "noir")
                self.assertEqual(restored_page.settings.background_image_effect.effect_id, "cartoon")
                self.assertEqual(restored_page.title.banner_image_effect.effect_id, "watercolor")
                self.assertEqual(
                    (
                        restored_page.balloons[0].image_rel_path,
                        restored_page.stickers[0].image_rel_path,
                    ),
                    (
                        "assets/001_image_1.png"
                        if embed_images
                        else "roundtrip.assets/001_image_1.png",
                        "assets/002_image_2.png"
                        if embed_images
                        else "roundtrip.assets/002_image_2.png",
                    ),
                )

    def test_external_assets_refresh_when_source_changes_without_size_change(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.bmp"
            project_path = root / "project.fum"

            def write_image(color: QColor) -> bytes:
                image = QImage(24, 24, QImage.Format_RGB32)
                image.fill(color)
                self.assertTrue(image.save(str(source), "BMP"))
                return source.read_bytes()

            original_bytes = write_image(QColor("red"))
            document = ComicDocument()
            document.pages[0].title.banner_image_path = str(source)
            save_project(document, str(project_path))
            second_bytes = write_image(QColor("blue"))
            self.assertEqual(len(original_bytes), len(second_bytes))

            save_project(document, str(project_path))
            source.unlink()
            restored = load_project(str(project_path))
            restored_path = Path(restored.pages[0].title.banner_image_path)
            self.assertEqual(restored_path.read_bytes(), second_bytes)
            self.assertEqual(QImage(str(restored_path)).pixelColor(0, 0), QColor("blue"))

    def test_image_effect_controls_are_not_in_properties(self) -> None:
        controller = EditorController(ComicDocument())
        properties = PropertiesPanel(controller)
        page = controller.page

        page.settings.background_image_path = "background.png"
        properties.show_element(page)
        self.assertIsNone(properties.findChild(QComboBox, "background_image_effectSelection"))

        balloon = Balloon(image_path="balloon.png")
        page.balloons.append(balloon)
        properties.show_element(balloon)
        self.assertIsNone(properties.findChild(QComboBox, "image_effectSelection"))

        page.title.banner = True
        page.title.banner_image_path = "banner.png"
        properties.show_element(page.title)
        self.assertIsNone(properties.findChild(QComboBox, "banner_image_effectSelection"))
        properties.close()

    def test_effects_panel_applies_effects_to_banner_balloon_and_background(self) -> None:
        document = ComicDocument()
        page = document.pages[0]
        balloon = Balloon(image_path="balloon.png")
        page.balloons.append(balloon)
        page.title.banner = True
        page.title.banner_image_path = "banner.png"
        page.settings.background_image_path = "background.png"
        controller = EditorController(document)
        effects = EffectsPanel(controller)

        for element, effect in (
            (balloon, balloon.image_effect),
            (page.title, page.title.banner_image_effect),
            (None, page.settings.background_image_effect),
        ):
            effects.show_element(element)
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            self.assertIsNotNone(effects.findChild(QComboBox, "effectSelection"))
            combo = effects.findChild(QComboBox, "effectSelection")
            combo.setCurrentIndex(combo.findData("noir"))
            self.assertEqual(effect.effect_id, "noir")

        effects.close()

    def test_effects_are_rendered_for_background_balloon_and_banner_at_72_dpi(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            image_paths = {}
            for name, color in (
                ("background", QColor("red")),
                ("balloon", QColor("green")),
                ("banner", QColor("blue")),
            ):
                path = root / f"{name}.png"
                image = QImage(80, 80, QImage.Format_RGB32)
                image.fill(color)
                self.assertTrue(image.save(str(path)))
                image_paths[name] = str(path)

            document = ComicDocument()
            page = document.pages[0]
            page.settings.background_image_path = image_paths["background"]
            balloon = Balloon(
                kind="rect",
                text="",
                x=30,
                y=80,
                w=60,
                h=40,
                image_path=image_paths["balloon"],
                border_pt=0,
            )
            page.balloons.append(balloon)
            title = page.title
            title.banner = True
            title.text = ""
            title.shadow = False
            title.banner_border_pt = 0
            title.banner_image_path = image_paths["banner"]

            options = RenderOptions(dpi=72, include_bleed=False, crop_marks=False)
            baseline = render_page(page, options).image
            for effect in (
                page.settings.background_image_effect,
                balloon.image_effect,
                title.banner_image_effect,
            ):
                effect.effect_id = "noir"
                effect.mono = "bw"
            effected = render_page(page, options).image

            px_per_mm = options.dpi / 25.4
            sample_positions = (
                (10, 200),
                (60, 100),
                (105, 23),
            )
            for x_mm, y_mm in sample_positions:
                point = (round(x_mm * px_per_mm), round(y_mm * px_per_mm))
                self.assertNotEqual(
                    baseline.pixelColor(*point).getRgb()[:3],
                    effected.pixelColor(*point).getRgb()[:3],
                )

    def test_image_effect_update_is_undoable(self) -> None:
        controller = EditorController(ComicDocument())
        title = controller.page.title
        old_effect = title.banner_image_effect.effect_id
        controller.update_image_effect(
            title, "banner_image_effect", effect_id="noir"
        )
        self.assertEqual(title.banner_image_effect.effect_id, "noir")
        controller.undo.undo()
        self.assertEqual(title.banner_image_effect.effect_id, old_effect)
        controller.undo.redo()
        self.assertEqual(title.banner_image_effect.effect_id, "noir")


if __name__ == "__main__":
    unittest.main()
