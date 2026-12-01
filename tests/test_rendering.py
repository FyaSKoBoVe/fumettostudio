"""Test end-to-end (headless) di rendering, progetto ed export PDF."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image

from models.document import Balloon, ComicDocument, EffectParams, Page, Panel, PhotoState


def _photo_with_quadrants(path: Path) -> Path:
    """Foto 4:3 con banda rossa in alto e banda blu in basso (per l'orientamento)."""
    a = np.zeros((1200, 1600, 3), np.uint8)
    a[:600] = [220, 40, 40]  # metà alta: rosso
    a[600:] = [40, 80, 220]  # metà bassa: blu
    Image.fromarray(a).save(path, quality=95)
    return path


class TestRendering(unittest.TestCase):
    """Verifica orientamento delle foto, dimensioni e metadati DPI."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()
        cls.photo = _photo_with_quadrants(Path(cls.tmp.name) / "quad.jpg")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def _doc(self) -> ComicDocument:
        doc = ComicDocument()
        doc.pages[0].panels.append(
            Panel(x=20, y=20, w=170, h=120, photo=PhotoState(path=str(self.photo), src_w=1600, src_h=1200))
        )
        return doc

    def test_orientamento_foto_export(self) -> None:
        from export.image_export import RenderOptions, export_page_image

        out = Path(self.tmp.name) / "quad.png"
        page = self._doc().pages[0]
        page.title.enabled = False
        export_page_image(page, str(out), RenderOptions(dpi=72, include_bleed=False, crop_marks=False))
        im = Image.open(out)
        s = 72 / 25.4
        # cover su un riquadro 170×120 mm (più largo della foto 4:3): la foto
        # riempie la larghezza e viene ritagliata in verticale, quindi la metà
        # alta resta in alto e la metà bassa in basso (orientamento corretto).
        top = im.getpixel((int(100 * s), int(30 * s)))
        bottom = im.getpixel((int(100 * s), int(130 * s)))
        self.assertGreater(top[0], 120, f"alto non rosso: {top}")
        self.assertGreater(bottom[2], 120, f"basso non blu: {bottom}")

    def test_immagine_di_sfondo_renderizzata_su_tutta_la_pagina(self) -> None:
        from export.image_export import RenderOptions, render_page
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPainter
        from ui.main_window import MainWindow

        background_path = Path(self.tmp.name) / "background.png"
        Image.new("RGB", (40, 30), (22, 130, 180)).save(background_path)
        page = self._doc().pages[0]
        page.panels.clear()
        page.title.enabled = False
        page.settings.background_image_path = str(background_path)
        tiled = render_page(
            page,
            RenderOptions(dpi=72, include_bleed=False, crop_marks=False, tile_mm=70),
        ).image
        single = render_page(
            page,
            RenderOptions(dpi=72, include_bleed=False, crop_marks=False, tile_mm=10000),
        ).image

        self.assertEqual(tiled.pixelColor(tiled.width() // 2, tiled.height() // 2).getRgb()[:3], (22, 130, 180))
        self.assertEqual(single.pixelColor(single.width() // 2, single.height() // 2).getRgb()[:3], (22, 130, 180))

        window = MainWindow()
        window.controller.page.settings.background_image_path = str(background_path)
        window.controller.scene.set_page(window.controller.doc, window.controller.page)
        window.controller.scene.show_grid = True
        width, height = window.controller.page.settings.size()
        preview = QImage(round(width), round(height), QImage.Format_ARGB32)
        painter = QPainter(preview)
        window.controller.scene.drawBackground(painter, QRectF(0, 0, width, height))
        painter.end()
        self.assertNotEqual(preview.pixelColor(5, 80).getRgb()[:3], (22, 130, 180))

    def test_controller_cambia_sfondo_con_undo_redo(self) -> None:
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        controller.set_page_background_image(str(self.photo))
        self.assertEqual(controller.page.settings.background_image_path, str(self.photo))
        self.assertFalse(controller.scene._background_image.isNull())
        controller.undo.undo()
        self.assertEqual(controller.page.settings.background_image_path, "")
        controller.undo.redo()
        self.assertEqual(controller.page.settings.background_image_path, str(self.photo))
        self.assertFalse(controller.scene._background_image.isNull())

    def test_render_tiled_matches_single_tile_preview(self) -> None:
        from export.image_export import RenderOptions, render_page

        page = self._doc().pages[0]
        page.title.enabled = False
        tiled = render_page(
            page,
            RenderOptions(dpi=96, include_bleed=True, crop_marks=True, tile_mm=120),
        ).image
        single_tile = render_page(
            page,
            RenderOptions(dpi=96, include_bleed=True, crop_marks=True, tile_mm=10000),
        ).image

        tiled_pixels = np.frombuffer(tiled.constBits(), dtype=np.uint8).reshape(
            (tiled.height(), tiled.bytesPerLine())
        )[:, : tiled.width() * 4].reshape((tiled.height(), tiled.width(), 4))
        single_tile_pixels = np.frombuffer(single_tile.constBits(), dtype=np.uint8).reshape(
            (single_tile.height(), single_tile.bytesPerLine())
        )[:, : single_tile.width() * 4].reshape((single_tile.height(), single_tile.width(), 4))
        different_pixels = np.any(tiled_pixels != single_tile_pixels, axis=2).sum()
        self.assertLess(different_pixels, tiled.width() * tiled.height() * 0.01)

    def test_pixel_e_dpi_pagina(self) -> None:
        from export.image_export import RenderOptions, export_page_image, page_pixel_size

        page = self._doc().pages[0]
        opts = RenderOptions(dpi=150, include_bleed=True, crop_marks=True)
        w_px, h_px = page_pixel_size(page, opts)
        # A4 210×297 + bleed 2*2mm + crop marks 2*10mm = 234×321 mm a 150 DPI
        self.assertEqual(w_px, round(234 * 150 / 25.4))
        out = Path(self.tmp.name) / "a4.png"
        export_page_image(page, str(out), opts)
        with Image.open(out) as im:
            self.assertEqual(im.size, (w_px, h_px))
            self.assertAlmostEqual(im.info["dpi"][0], 150, delta=0.5)

    def test_effetti_non_distruttivi(self) -> None:
        from effects.engine import apply_effect, list_effects
        from ui.effects_panel import PRESETS

        arr = np.random.default_rng(42).integers(0, 255, (120, 160, 3), dtype=np.uint8)
        registered = {effect.id for effect in list_effects()}
        self.assertTrue({preset["effect_id"] for preset in PRESETS.values()} <= registered)
        self.assertNotIn("Hand Sketch", PRESETS)
        effect_ids = (
            "cartoon",
            "cartoon_adaptive",
            "flat_comic",
            "pencil",
            "color_pencil",
            "ink",
            "halftone",
            "color_halftone",
            "mezzotint",
            "vintage_print",
            "watercolor",
            "oil",
            "screentone",
            "posterize",
            "noir",
            "hatching",
        )
        for eid in effect_ids:
            out = apply_effect(arr, EffectParams(effect_id=eid, colors=6))
            self.assertEqual(out.shape, arr.shape, f"forma cambiata per {eid}")
            self.assertEqual(out.dtype, np.uint8)
            self.assertFalse(np.array_equal(out, arr), f"effetto non applicato: {eid}")

    def test_padding_didascalia_invariato_quando_vignetta_si_ridimensiona(self) -> None:
        from core.render import caption_text_rect, draw_caption
        from models.document import CaptionStyle
        from unittest.mock import patch
        from PySide6.QtGui import QImage, QPainter

        panel = Panel(x=12, y=18, w=90, h=60, caption=CaptionStyle(text="Test", padding_mm=2.0))
        image = QImage(1, 1, QImage.Format_ARGB32)
        painter = QPainter(image)
        try:
            for width, height in ((90, 60), (45, 35)):
                panel.w, panel.h = width, height
                with patch("core.render.draw_text_block") as draw_text:
                    draw_caption(painter, panel)
                text_rect = draw_text.call_args.args[3]
                expected = caption_text_rect(panel)
                self.assertEqual(text_rect, expected)
                self.assertAlmostEqual(text_rect.x - panel.bounds().x, 2.0)
                self.assertAlmostEqual(panel.bounds().right - text_rect.right, 2.0)
                self.assertAlmostEqual(
                    text_rect.y - (panel.bounds().bottom - panel.caption_height_mm()),
                    min(2.0, (panel.caption_height_mm() - 1.0) / 2.0),
                )
        finally:
            painter.end()

    def test_didascalia_rimane_dentro_il_bordo_inclinato(self) -> None:
        from PySide6.QtGui import QImage, QPainter
        from core.render import draw_caption
        from models.document import CaptionStyle

        panel = Panel(
            x=20,
            y=20,
            w=60,
            h=50,
            skew_bottom_mm=15,
            caption=CaptionStyle(enabled=True, text="Didascalia", height_mm=12, bg_color="#ff0000"),
        )
        image = QImage(120, 100, QImage.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        painter = QPainter(image)
        try:
            draw_caption(painter, panel)
        finally:
            painter.end()

        self.assertEqual(image.pixelColor(22, 65).name(), "#ffffff")
        self.assertEqual(image.pixelColor(50, 65).name(), "#ff0000")

    def test_anteprima_foto_si_adatta_al_contorno_inclinato(self) -> None:
        from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
        from PySide6.QtWidgets import QStyleOptionGraphicsItem
        from core.render import draw_photo_image
        from models.document import PhotoState
        from ui.items import PanelItem

        panel = Panel(
            x=10,
            y=10,
            w=40,
            h=40,
            skew_top_mm=10,
            skew_bottom_mm=-10,
            photo=PhotoState(),
        )
        item = PanelItem(panel)
        pixmap = QPixmap(60, 40)
        pixmap.fill(QColor("#00ff00"))
        item.set_photo_pixmap(pixmap)

        bounds = panel.bounds()
        self.assertEqual((bounds.x, bounds.w), (0, 60))
        image = QImage(80, 60, QImage.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        painter = QPainter(image)
        try:
            item.paint(painter, QStyleOptionGraphicsItem())
        finally:
            painter.end()

        self.assertEqual(image.pixelColor(1, 20).name(), "#ffffff")
        self.assertEqual(image.pixelColor(30, 20).name(), "#00ff00")

        exported = QImage(80, 60, QImage.Format_ARGB32)
        exported.fill(0xFFFFFFFF)
        painter = QPainter(exported)
        source = QImage(20, 20, QImage.Format_RGB32)
        source.fill(QColor("#00ff00"))
        try:
            draw_photo_image(painter, source, panel)
        finally:
            painter.end()

        self.assertEqual(exported.pixelColor(1, 30).name(), "#ffffff")
        self.assertEqual(exported.pixelColor(30, 30).name(), "#00ff00")

    def test_bubble_sans_compare_nella_scelta_font(self) -> None:
        from core.fonts import register_qt_fonts, registry
        from ui.widgets import FontPreviewCombo

        registered = register_qt_fonts()
        combo = FontPreviewCombo(registry())
        self.assertIn("Bubble Sans", registered)
        self.assertGreaterEqual(combo.findText("Bubble Sans"), 0)

    def test_noto_sans_usato_per_font_interfaccia(self) -> None:
        from PySide6.QtGui import QFontInfo
        from PySide6.QtWidgets import QPushButton

        from core.fonts import UI_FONT_FAMILY, apply_ui_font, register_qt_fonts
        from ui.widgets import ColorButton

        previous_font = self.app.font()
        try:
            registered = register_qt_fonts()
            self.assertIn(UI_FONT_FAMILY, registered)
            self.assertTrue(apply_ui_font(self.app))
            for button in (QPushButton(), ColorButton()):
                self.assertTrue(QFontInfo(button.font()).family().startswith(UI_FONT_FAMILY))
        finally:
            self.app.setFont(previous_font)

    def test_importazione_font_ttf_otf_per_uso_nell_app(self) -> None:
        from core.fonts import FontRegistry, install_font_file

        source = ROOT / "assets" / "fonts" / "BubbleSans-Regular.otf"
        with tempfile.TemporaryDirectory() as temp_dir:
            fonts_dir = Path(temp_dir)
            families = install_font_file(source, fonts_dir)

            self.assertTrue(families)
            self.assertTrue((fonts_dir / source.name).is_file())
            reg = FontRegistry(fonts_dir)
            for family in families:
                reg.add_user_font(family, fonts_dir / source.name)
                self.assertEqual(reg.path_for(family), fonts_dir / source.name)

    def test_modalita_adatta_foto_cover_contain_stretch(self) -> None:
        from ui.photo_pipeline import render_photo

        image = np.zeros((20, 40, 3), dtype=np.uint8)
        image[:] = (220, 30, 10)
        panel = Panel(w=40, h=40)
        outputs = {
            fit: render_photo(image, PhotoState(fit=fit), panel, 40, 40, 110)
            for fit in ("cover", "contain", "stretch")
        }

        for output in outputs.values():
            self.assertEqual(output.shape, (40, 40, 3))
        np.testing.assert_array_equal(outputs["cover"][0, 0], (220, 30, 10))
        np.testing.assert_array_equal(outputs["contain"][0, 0], (255, 255, 255))
        np.testing.assert_array_equal(outputs["contain"][20, 20], (220, 30, 10))
        np.testing.assert_array_equal(outputs["stretch"][0, 0], (220, 30, 10))
        self.assertFalse(np.array_equal(outputs["cover"], outputs["contain"]))
        self.assertFalse(np.array_equal(outputs["contain"], outputs["stretch"]))

    def test_offset_foto_converte_i_millimetri_in_pixel_nell_anteprima(self) -> None:
        from ui.photo_pipeline import render_photo

        image = np.zeros((400, 300, 3), dtype=np.uint8)
        image[:] = (220, 30, 10)
        panel = Panel(w=60, h=80, photo=PhotoState(offset_x_mm=10.0))
        rendered = render_photo(image, panel.photo, panel, 240, 320, 110)

        np.testing.assert_array_equal(rendered[160, 20], (255, 255, 255))
        np.testing.assert_array_equal(rendered[160, 60], (220, 30, 10))

    def test_menu_adatta_foto_modifica_proprieta_e_undo(self) -> None:
        from PySide6.QtWidgets import QComboBox

        from ui.controller import EditorController
        from ui.properties import PropertiesPanel

        controller = EditorController()
        panel = Panel(photo=PhotoState(path=str(self.photo), src_w=1600, src_h=1200))
        controller.page.panels.append(panel)
        properties = PropertiesPanel(controller)
        properties.show_element(panel)
        fit_combo = next(combo for combo in properties.findChildren(QComboBox) if combo.findData("cover") >= 0)

        fit_combo.setCurrentIndex(fit_combo.findData("contain"))
        self.assertEqual(panel.photo.fit, "contain")
        controller.undo.undo()
        self.assertEqual(panel.photo.fit, "cover")

    def test_riquadro_foto_compare_in_alto_nelle_proprieta_vignetta(self) -> None:
        from PySide6.QtWidgets import QGroupBox
        from ui.controller import EditorController
        from ui.properties import PropertiesPanel

        controller = EditorController()
        panel = Panel(photo=PhotoState(path=str(self.photo), src_w=1600, src_h=1200))
        controller.page.panels.append(panel)
        properties = PropertiesPanel(controller)
        properties.show_element(panel)
        group_titles = [group.title() for group in properties.findChildren(QGroupBox)]

        self.assertLess(group_titles.index("Foto"), group_titles.index("Geometria (mm)"))
        self.assertLess(group_titles.index("Foto"), group_titles.index("Bordo"))
        self.assertLess(group_titles.index("Foto"), group_titles.index("Didascalia"))

    def test_offset_foto_usa_limiti_coerenti_con_la_geometria(self) -> None:
        from ui.controller import EditorController
        from ui.photo_pipeline import photo_offset_limits
        from ui.properties import PropertiesPanel
        from ui.widgets import SliderRow

        controller = EditorController()
        panel = Panel(photo=PhotoState(path=str(self.photo), src_w=1600, src_h=1200))
        controller.page.panels.append(panel)
        properties = PropertiesPanel(controller)
        properties.show_element(panel)
        offset_rows = {
            row.label.text(): row
            for row in properties.findChildren(SliderRow)
            if row.label.text() in ("Offset X", "Offset Y")
        }

        self.assertEqual(set(offset_rows), {"Offset X", "Offset Y"})
        x_limit, y_limit = photo_offset_limits(panel)
        for label, limit in (("Offset X", x_limit), ("Offset Y", y_limit)):
            with self.subTest(axis=label):
                row = offset_rows[label]
                self.assertAlmostEqual(row.spin.minimum(), -limit, places=1)
                self.assertAlmostEqual(row.spin.maximum(), limit, places=1)
                row.spin.setValue(limit)
                self.assertAlmostEqual(row.value(), limit, places=1)
                row.spin.setValue(-limit)
                self.assertAlmostEqual(row.value(), -limit, places=1)

    def test_limiti_offset_foto_si_aggiornano_con_zoom_adatta_e_dimensioni(self) -> None:
        from PySide6.QtWidgets import QComboBox
        from ui.controller import EditorController
        from ui.photo_pipeline import photo_offset_limits
        from ui.properties import PropertiesPanel
        from ui.widgets import SliderRow

        controller = EditorController()
        panel = Panel(photo=PhotoState(path=str(self.photo), src_w=1600, src_h=1200))
        controller.page.panels.append(panel)
        properties = PropertiesPanel(controller)
        properties.show_element(panel)
        rows = {row.label.text(): row for row in properties.findChildren(SliderRow)}
        offset_x = rows["Offset X"]
        zoom = rows["Zoom"]

        initial_limit = photo_offset_limits(panel)[0]
        zoom.spin.setValue(2.0)
        self.assertGreater(photo_offset_limits(panel)[0], initial_limit)
        self.assertAlmostEqual(offset_x.spin.maximum(), photo_offset_limits(panel)[0], places=1)

        fit_combo = next(combo for combo in properties.findChildren(QComboBox) if combo.findData("cover") >= 0)
        fit_combo.setCurrentIndex(fit_combo.findData("contain"))
        rows = {row.label.text(): row for row in properties.findChildren(SliderRow)}
        offset_x = rows["Offset X"]
        self.assertAlmostEqual(offset_x.spin.maximum(), photo_offset_limits(panel)[0], places=1)

        panel_width = rows["Larghezza"]
        panel_width.spin.setValue(panel.w * 1.5)
        self.assertAlmostEqual(offset_x.spin.maximum(), photo_offset_limits(panel)[0], places=1)

    def test_zoom_foto_accetta_intervallo_da_010x_a_20x(self) -> None:
        from ui.controller import EditorController
        from ui.properties import PropertiesPanel
        from ui.widgets import SliderRow

        controller = EditorController()
        panel = Panel(photo=PhotoState(path=str(self.photo), src_w=1600, src_h=1200))
        controller.page.panels.append(panel)
        properties = PropertiesPanel(controller)
        properties.show_element(panel)
        zoom = next(row for row in properties.findChildren(SliderRow) if row.label.text() == "Zoom")

        self.assertAlmostEqual(zoom.spin.minimum(), 0.1)
        self.assertAlmostEqual(zoom.spin.maximum(), 20.0)
        zoom.spin.setValue(0.1)
        self.assertAlmostEqual(panel.photo.zoom, 0.1)
        zoom.spin.setValue(20.0)
        self.assertAlmostEqual(panel.photo.zoom, 20.0)

    def test_offset_foto_ai_limiti_porta_i_bordi_al_centro_della_vignetta(self) -> None:
        from ui.photo_pipeline import photo_geometry, photo_offset_limits

        panel = Panel(
            photo=PhotoState(
                path=str(self.photo),
                src_w=1600,
                src_h=1200,
                zoom=1.8,
                rotation_deg=27,
                crop=(0.1, 0.2, 0.9, 0.8),
            )
        )
        bounds = panel.bounds()
        x_limit, y_limit = photo_offset_limits(panel)

        for attr, limit, axis, box_size in (
            ("offset_x_mm", x_limit, 0, bounds.w),
            ("offset_y_mm", y_limit, 1, bounds.h),
        ):
            for direction in (-1, 1):
                with self.subTest(axis=attr, direction=direction):
                    setattr(panel.photo, attr, direction * limit)
                    dest = photo_geometry(
                        1280,
                        720,
                        panel.photo,
                        bounds.w,
                        bounds.h,
                    ).dest
                    origin, extent = dest[axis], dest[axis + 2]
                    expected_origin = box_size / 2.0 if direction > 0 else box_size / 2.0 - extent
                    self.assertAlmostEqual(origin, expected_origin, places=6)

    def test_limite_offset_non_sposta_una_foto_gia_fuori_dal_range(self) -> None:
        from ui.controller import EditorController
        from ui.properties import PropertiesPanel
        from ui.widgets import SliderRow

        controller = EditorController()
        panel = Panel(
            photo=PhotoState(
                path=str(self.photo),
                src_w=1600,
                src_h=1200,
                offset_x_mm=300.0,
            )
        )
        controller.page.panels.append(panel)
        properties = PropertiesPanel(controller)
        properties.show_element(panel)
        offset_x = next(
            row for row in properties.findChildren(SliderRow) if row.label.text() == "Offset X"
        )

        self.assertEqual(offset_x.value(), 300.0)
        self.assertEqual(panel.photo.offset_x_mm, 300.0)
        self.assertGreaterEqual(offset_x.spin.maximum(), 300.0)

    def test_offset_ombra_testo_libero_richiede_ombra_attiva(self) -> None:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtWidgets import QCheckBox
        from models.document import TextBox
        from ui.controller import EditorController
        from ui.properties import PropertiesPanel
        from ui.widgets import SliderRow

        controller = EditorController()
        box = TextBox(
            x=20,
            y=20,
            w=100,
            h=40,
            text="OMBRA",
            font_size_pt=18,
            shadow=False,
            shadow_color="#ff0000",
            outline_pt=0,
        )
        controller.add_element(box)
        properties = PropertiesPanel(controller)
        properties.show_element(box)

        offset_row = next(row for row in properties.findChildren(SliderRow) if row.label.text() == "Offset ombra")
        self.assertFalse(offset_row.isEnabled())
        shadow_check = next(check for check in properties.findChildren(QCheckBox) if check.text() == "Ombra")
        shadow_check.setChecked(True)

        offset_row = next(row for row in properties.findChildren(SliderRow) if row.label.text() == "Offset ombra")
        self.assertTrue(offset_row.isEnabled())
        offset_row.spin.setValue(8.0)
        self.assertEqual(box.shadow_offset_mm, 8.0)

        image = QImage(450, 270, QImage.Format_ARGB32)
        image.fill(Qt.white)
        painter = QPainter(image)
        controller.scene.render(painter, QRectF(0, 0, 450, 270), QRectF(0, 0, 150, 90))
        painter.end()
        red_pixels = sum(
            1
            for y in range(image.height())
            for x in range(image.width())
            if image.pixelColor(x, y).red() > 180
            and image.pixelColor(x, y).green() < 100
            and image.pixelColor(x, y).blue() < 100
        )
        self.assertGreater(red_pixels, 0)

    def test_preview_cache_distinta_per_contenuto_immagine(self) -> None:
        from ui.workers import EffectJob

        params = EffectParams(effect_id="none")
        first = np.zeros((24, 32, 3), dtype=np.uint8)
        first[:] = (255, 0, 0)
        second = np.zeros_like(first)
        second[:] = (0, 0, 255)
        results = []

        for key, image in (("preview-red", first), ("preview-blue", second)):
            job = EffectJob(key, image, params)
            job.signals.finished.connect(lambda _key, result: results.append(result))
            job.run()

        self.assertEqual(len(results), 2)
        np.testing.assert_array_equal(results[0], first)
        np.testing.assert_array_equal(results[1], second)

    def test_numero_pallini_tail_cloud_e_dashed(self) -> None:
        from core.render import balloon_path

        for kind in ("cloud", "dashed"):
            with self.subTest(kind=kind):
                balloon = Balloon(kind=kind, tail_dots=3)
                three_dots = balloon_path(balloon)
                balloon.tail_dots = 7
                seven_dots = balloon_path(balloon)
                self.assertNotEqual(three_dots.elementCount(), seven_dots.elementCount())

    def test_preview_key_changes_with_photo_zoom_and_offset(self) -> None:
        from ui.canvas import PhotoPreviewManager

        class Scene:
            def __init__(self) -> None:
                self.page = type("PreviewPage", (), {"panels": []})()
                self.pixmaps = []

            def item_for(self, _panel):
                return None

            def update_panel_photo(self, _panel, pixmap) -> None:
                self.pixmaps.append(pixmap)

        class Runner:
            def __init__(self) -> None:
                self.keys: list[str] = []
                self.images: list[np.ndarray] = []

            def submit(self, key, image, _params) -> None:
                self.keys.append(key)
                self.images.append(image.copy())

        panel = Panel(photo=PhotoState(path=str(self.photo), src_w=1600, src_h=1200))
        scene = Scene()
        scene.page.panels.append(panel)
        runner = Runner()
        preview = PhotoPreviewManager(None, scene, runner)

        preview.request(panel, immediate=True)
        self.assertEqual(len(scene.pixmaps), 1)
        panel.photo.zoom = 1.5
        preview.request(panel, immediate=True)
        self.assertEqual(len(scene.pixmaps), 2)
        panel.photo.offset_x_mm = 8.0
        preview.request(panel, immediate=True)
        self.assertEqual(len(scene.pixmaps), 3)

        self.assertEqual(len(set(runner.keys)), 3)
        self.assertFalse(np.array_equal(runner.images[0], runner.images[1]))
        self.assertFalse(np.array_equal(runner.images[1], runner.images[2]))

    def test_preview_differisce_effetti_durante_slider_e_processa_solo_ultimo_valore(self) -> None:
        from PySide6.QtTest import QTest

        from ui.canvas import PhotoPreviewManager

        class Scene:
            def __init__(self) -> None:
                self.page = type("PreviewPage", (), {"panels": []})()
                self.pixmaps = []

            def item_for(self, _panel):
                return None

            def update_panel_photo(self, _panel, pixmap) -> None:
                self.pixmaps.append(pixmap)

        class Runner:
            def __init__(self) -> None:
                self.keys: list[str] = []
                self.images: list[np.ndarray] = []

            def submit(self, key, image, _params) -> None:
                self.keys.append(key)
                self.images.append(image.copy())

        panel = Panel(photo=PhotoState(path=str(self.photo), src_w=1600, src_h=1200))
        scene = Scene()
        scene.page.panels.append(panel)
        runner = Runner()
        preview = PhotoPreviewManager(None, scene, runner)

        preview.request(panel, immediate=True, defer_effect=True)
        live_size = (scene.pixmaps[-1].width(), scene.pixmaps[-1].height())
        full_size = preview._window_px(panel, 110)
        panel.photo.zoom = 1.5
        preview.request(panel, immediate=True, defer_effect=True)
        panel.photo.offset_x_mm = 8.0
        preview.request(panel, immediate=True, defer_effect=True)

        self.assertEqual(len(scene.pixmaps), 3)
        self.assertLess(scene.pixmaps[-1].width(), full_size[0])
        self.assertLess(scene.pixmaps[-1].height(), full_size[1])
        self.assertEqual(scene.pixmaps[-1].size(), scene.pixmaps[-2].size())
        self.assertEqual(live_size, (scene.pixmaps[0].width(), scene.pixmaps[0].height()))
        self.assertEqual(runner.images, [])
        QTest.qWait(160)

        self.assertEqual(len(runner.images), 1)
        self.assertEqual(runner.keys, [preview._pending[panel.id]])
        self.assertTrue(np.array_equal(runner.images[0], preview._raw[panel.id]))

    def test_controller_photo_property_preview_immediata_e_undo(self) -> None:
        from ui.controller import EditorController

        class Preview:
            def __init__(self) -> None:
                self.updates: list[tuple[Panel, bool, bool]] = []

            def request(self, panel, immediate=False, defer_effect=False) -> None:
                self.updates.append((panel, immediate, defer_effect))

        controller = EditorController()
        panel = Panel(photo=PhotoState(path=str(self.photo), src_w=1600, src_h=1200))
        controller.page.panels.append(panel)
        preview = Preview()
        controller.preview = preview

        controller.set_property(panel.photo, "zoom", 1.75, "Zoom foto", merge=True)
        self.assertEqual(panel.photo.zoom, 1.75)
        self.assertEqual(preview.updates, [(panel, True, True)])
        controller.undo.undo()
        self.assertEqual(panel.photo.zoom, 1.0)
        self.assertEqual(preview.updates[-1], (panel, True, True))

    def test_caricamento_foto_seleziona_vignetta_e_prepara_pannelli(self) -> None:
        from PySide6.QtWidgets import QDockWidget

        from ui.main_window import MainWindow

        doc = ComicDocument()
        panel = Panel(x=20, y=20, w=100, h=100)
        doc.pages[0].panels.append(panel)
        window = MainWindow(doc)
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        window.show()
        self.app.processEvents()

        small_photo = Path(self.tmp.name) / "small.png"
        Image.new("RGB", (40, 40), (120, 80, 40)).save(small_photo)
        window.controller.set_panel_photo(panel, str(small_photo))
        self.app.processEvents()

        self.assertIs(window.controller.selection, panel)
        self.assertIs(window.properties._element, panel)
        self.assertIs(window.effects.panel, panel)
        dock_inspector = window.findChild(QDockWidget, "dock_inspector")
        self.assertIsNotNone(dock_inspector)
        self.assertTrue(dock_inspector.isVisible())

    def test_progetto_roundtrip(self) -> None:
        from export.project_io import load_project, save_project

        doc = self._doc()
        doc.pages[0].balloons.append(Balloon(kind="cloud", tail_base_t=0.37, tail_dots=6))
        doc.pages[0].settings.background_image_path = str(self.photo)
        doc.pages[0].title.banner = True
        doc.pages[0].title.banner_image_path = str(self.photo)
        doc.pages[0].title.banner_image_fit = "contain"
        doc.pages[0].title.banner_image_zoom = 1.8
        doc.pages[0].title.banner_image_offset_x_mm = 7.5
        doc.pages[0].title.banner_image_offset_y_mm = -3.0
        doc.pages[0].title.banner_image_rotation_deg = 25.0
        doc.pages[0].title.banner_image_flip_h = True
        doc.pages[0].title.banner_border_style = "zigzag"
        doc.pages.append(Page(name="Pagina 2"))
        path = Path(self.tmp.name) / "progetto.fum"
        save_project(doc, str(path))
        self.assertTrue(path.exists())
        again = load_project(str(path))
        self.assertEqual(len(again.pages), 2)
        photo = again.pages[0].panels[0].photo
        self.assertIsNotNone(photo)
        self.assertTrue(Path(photo.path).exists(), "foto non ritrovata dopo la riapertura")
        background = again.pages[0].settings.background_image_path
        self.assertTrue(Path(background).exists(), "immagine di sfondo non ritrovata dopo la riapertura")
        title_image = again.pages[0].title.banner_image_path
        self.assertTrue(Path(title_image).exists(), "immagine del banner non ritrovata dopo la riapertura")
        self.assertEqual(again.pages[0].title.banner_border_style, "zigzag")
        restored_title = again.pages[0].title
        self.assertEqual(restored_title.banner_image_fit, "contain")
        self.assertEqual(restored_title.banner_image_zoom, 1.8)
        self.assertEqual(restored_title.banner_image_offset_x_mm, 7.5)
        self.assertEqual(restored_title.banner_image_offset_y_mm, -3.0)
        self.assertEqual(restored_title.banner_image_rotation_deg, 25.0)
        self.assertTrue(restored_title.banner_image_flip_h)
        balloon = again.pages[0].balloons[0]
        self.assertAlmostEqual(balloon.tail_base_t, 0.37)
        self.assertEqual(balloon.tail_dots, 6)

    def test_banner_immagine_ritagliata_e_forma_nuvola(self) -> None:
        from PySide6.QtGui import QImage, QPainter

        from core.render import draw_title, title_banner_path
        from models.document import TitleStyle

        image_path = Path(self.tmp.name) / "banner.png"
        Image.new("RGB", (200, 80), (20, 180, 90)).save(image_path)
        title = TitleStyle(
            text="",
            x=20,
            y=20,
            w=100,
            h=30,
            banner=True,
            banner_image_path=str(image_path),
            banner_border_style="cloud",
            shadow=False,
            outline_pt=0,
        )
        canvas = QImage(150, 70, QImage.Format_ARGB32)
        canvas.fill(0xFFFFFFFF)
        painter = QPainter(canvas)
        draw_title(painter, title)
        painter.end()

        self.assertEqual(canvas.pixelColor(70, 35).getRgb()[:3], (20, 180, 90))
        self.assertEqual(canvas.pixelColor(20, 20).getRgb()[:3], (255, 255, 255))
        self.assertNotEqual(
            title_banner_path(title).boundingRect(),
            title_banner_path(TitleStyle(x=20, y=20, w=100, h=30, banner_border_style="rect")).boundingRect(),
        )
        for style in ("rect", "zigzag", "burst", "cloud", "wavy"):
            title.banner_border_style = style
            self.assertFalse(title_banner_path(title).isEmpty(), f"forma non generata: {style}")

    def test_banner_immagine_supporta_zoom_offset_adatta_e_specchio(self) -> None:
        from PySide6.QtGui import QImage, QPainter

        from core.render import draw_title
        from models.document import TitleStyle

        image_path = Path(self.tmp.name) / "banner_controls.png"
        image = Image.new("RGB", (200, 80))
        for x in range(200):
            color = (255, 0, 0) if x < 100 else (0, 0, 255)
            for y in range(80):
                image.putpixel((x, y), color)
        image.save(image_path)
        title = TitleStyle(
            text="",
            x=20,
            y=20,
            w=100,
            h=30,
            banner=True,
            banner_image_path=str(image_path),
            banner_color="#ffff00",
            banner_border_pt=0,
            shadow=False,
        )

        def render_sample(sample_x: int, sample_y: int = 35) -> tuple[int, int, int]:
            canvas = QImage(150, 70, QImage.Format_ARGB32)
            canvas.fill(0xFFFFFFFF)
            painter = QPainter(canvas)
            draw_title(painter, title)
            painter.end()
            return canvas.pixelColor(sample_x, sample_y).getRgb()[:3]

        self.assertEqual(render_sample(75), (0, 0, 255))
        title.banner_image_offset_x_mm = 10.0
        self.assertEqual(render_sample(75), (255, 0, 0))
        title.banner_image_offset_x_mm = 0.0
        title.banner_image_flip_h = True
        self.assertEqual(render_sample(75), (255, 0, 0))
        title.banner_image_flip_h = False
        title.banner_image_fit = "contain"
        # Con fit="contain" l'immagine non riempie tutto il banner, ma il colore di sfondo
        # NON deve essere disegnato quando c'è un'immagine (nuovo comportamento corretto)
        # Il canvas bianco (0xFFFFFFFF) traspare dove l'immagine non copre
        self.assertEqual(render_sample(25, 35), (255, 255, 255))
        title.banner_image_zoom = 2.0
        title.banner_image_offset_x_mm = 10.0
        self.assertEqual(render_sample(75), (255, 0, 0))
        title.banner_image_fit = "cover"
        title.banner_image_zoom = 1.0
        title.banner_image_offset_x_mm = 0.0
        title.banner_image_rotation_deg = 180.0
        self.assertEqual(render_sample(75), (255, 0, 0))

    def test_banner_zigzag_ha_denti_regolari_su_tutti_i_lati(self) -> None:
        from core.render import _zigzag_outline
        from core.geometry import RectMM

        rect = RectMM(0, 0, 170, 30)
        points = _zigzag_outline(rect, spacing_mm=4.0)
        horizontal_steps = 2 * round(round(rect.w / 4.0) / 2)
        vertical_steps = 2 * round(round(rect.h / 4.0) / 2)
        horizontal_spacing = rect.w / horizontal_steps
        vertical_spacing = rect.h / vertical_steps

        self.assertAlmostEqual(horizontal_spacing, vertical_spacing, delta=0.5)
        self.assertEqual(len(points), 2 * horizontal_steps + 2 * vertical_steps)

    def test_immagine_banner_supporta_undo_redo(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        title = controller.page.title
        title.banner = True
        controller.set_title_banner_image(title, str(self.photo))
        self.assertEqual(title.banner_image_path, str(self.photo))
        title.banner_image_fit = "contain"
        title.banner_image_zoom = 2.0
        title.banner_image_offset_x_mm = 12.0
        title.banner_image_offset_y_mm = -5.0
        title.banner_image_rotation_deg = 30.0
        title.banner_image_flip_h = True
        controller.reset_title_banner_image(title)
        self.assertEqual(title.banner_image_fit, "cover")
        self.assertEqual(title.banner_image_zoom, 1.0)
        self.assertEqual(title.banner_image_offset_x_mm, 0.0)
        self.assertEqual(title.banner_image_offset_y_mm, 0.0)
        self.assertEqual(title.banner_image_rotation_deg, 0.0)
        self.assertFalse(title.banner_image_flip_h)
        controller.undo.undo()
        self.assertEqual(title.banner_image_fit, "contain")
        self.assertEqual(title.banner_image_zoom, 2.0)
        self.assertEqual(title.banner_image_offset_x_mm, 12.0)
        self.assertEqual(title.banner_image_offset_y_mm, -5.0)
        self.assertEqual(title.banner_image_rotation_deg, 30.0)
        self.assertTrue(title.banner_image_flip_h)
        controller.undo.redo()
        self.assertEqual(title.banner_image_fit, "cover")
        self.assertEqual(title.banner_image_zoom, 1.0)
        self.assertEqual(title.banner_image_offset_x_mm, 0.0)
        self.assertEqual(title.banner_image_offset_y_mm, 0.0)
        self.assertEqual(title.banner_image_rotation_deg, 0.0)
        self.assertFalse(title.banner_image_flip_h)
        controller.undo.undo()
        controller.undo.undo()
        self.assertEqual(title.banner_image_path, "")
        controller.undo.redo()
        self.assertEqual(title.banner_image_path, str(self.photo))

    def test_proprieta_immagine_banner_offrono_controlli_foto(self) -> None:
        from PySide6.QtWidgets import QCheckBox, QComboBox, QGroupBox, QPushButton

        from models.document import ComicDocument
        from ui.controller import EditorController
        from ui.properties import PropertiesPanel
        from ui.widgets import SliderRow

        controller = EditorController(ComicDocument())
        title = controller.page.title
        title.banner = True
        title.banner_image_path = str(self.photo)
        properties = PropertiesPanel(controller)
        properties.show_element(title)

        fit = next(combo for combo in properties.findChildren(QComboBox) if combo.findData("cover") >= 0)
        self.assertEqual(fit.currentData(), "cover")
        title_group = next(group for group in properties.findChildren(QGroupBox) if group.title() == "Titolo")
        layout_widgets = [
            title_group.layout().itemAt(index).widget()
            for index in range(title_group.layout().count())
            if title_group.layout().itemAt(index).widget() is not None
        ]
        choose_index = next(
            index
            for index, widget in enumerate(layout_widgets)
            if any(button.text() == "Immagine banner…" for button in widget.findChildren(QPushButton))
        )
        fit_index = next(
            index
            for index, widget in enumerate(layout_widgets)
            if any(combo.findData("cover") >= 0 for combo in widget.findChildren(QComboBox))
        )
        self.assertLess(choose_index, fit_index)
        self.assertEqual(layout_widgets[-1].text(), "Ripristina immagine banner")
        rows = {row.label.text(): row for row in properties.findChildren(SliderRow)}
        for label in ("Zoom immagine", "Offset X immagine", "Offset Y immagine", "Rotazione immagine"):
            self.assertIn(label, rows)

        fit.setCurrentIndex(fit.findData("contain"))
        rows["Zoom immagine"].spin.setValue(2.0)
        rows["Offset X immagine"].spin.setValue(10.0)
        rows["Offset Y immagine"].spin.setValue(-5.0)
        rows["Rotazione immagine"].spin.setValue(30.0)
        self.assertEqual(title.banner_image_fit, "contain")
        self.assertEqual(title.banner_image_zoom, 2.0)
        self.assertEqual(title.banner_image_offset_x_mm, 10.0)
        self.assertEqual(title.banner_image_offset_y_mm, -5.0)
        self.assertEqual(title.banner_image_rotation_deg, 30.0)

        specchia = next(
            check for check in properties.findChildren(QCheckBox) if check.text() == "Specchia immagine"
        )
        specchia.setChecked(True)
        self.assertTrue(title.banner_image_flip_h)
        reset = next(
            button
            for button in properties.findChildren(QPushButton)
            if button.text() == "Ripristina immagine banner"
        )
        reset.click()
        self.assertEqual(title.banner_image_fit, "cover")
        self.assertEqual(title.banner_image_zoom, 1.0)
        self.assertEqual(title.banner_image_offset_x_mm, 0.0)
        self.assertEqual(title.banner_image_offset_y_mm, 0.0)
        self.assertEqual(title.banner_image_rotation_deg, 0.0)
        self.assertFalse(title.banner_image_flip_h)
        controller.undo.undo()
        self.assertEqual(title.banner_image_fit, "contain")
        self.assertEqual(title.banner_image_zoom, 2.0)
        self.assertEqual(title.banner_image_offset_x_mm, 10.0)
        self.assertEqual(title.banner_image_offset_y_mm, -5.0)
        self.assertEqual(title.banner_image_rotation_deg, 30.0)
        self.assertTrue(title.banner_image_flip_h)
        controller.undo.redo()
        self.assertEqual(title.banner_image_fit, "cover")
        self.assertEqual(title.banner_image_zoom, 1.0)

    def test_pdf_pagina_e_dimensioni(self) -> None:
        from export.image_export import RenderOptions, render_page
        from export.pdf_export import PdfOptions, export_pdf
        from models.document import CaptionStyle

        try:
            from pypdf import PdfReader
        except ImportError:  # pragma: no cover
            self.skipTest("pypdf non installato")
        doc = self._doc()
        doc.pages[0].panels[0].caption = CaptionStyle(text="Margine test", padding_mm=2.0)
        doc.pages[0].settings.background_image_path = str(self.photo)
        path = Path(self.tmp.name) / "albo.pdf"
        options = PdfOptions(dpi=72, include_bleed=False, crop_marks=False, lossless=True, pages=[0])
        export_pdf(doc, str(path), options)
        reader = PdfReader(str(path))
        self.assertEqual(len(reader.pages), 1)
        resources = reader.pages[0]["/Resources"].get_object()
        image_objects = resources["/XObject"].get_object()
        image_obj = next(
            obj.get_object() for obj in image_objects.values() if obj.get_object().get("/Subtype") == "/Image"
        )
        pdf_image = Image.frombytes(
            "RGB",
            (int(image_obj["/Width"]), int(image_obj["/Height"])),
            image_obj.get_data(),
        )
        rendered = render_page(
            doc.pages[0],
            RenderOptions(dpi=72, include_bleed=False, crop_marks=False),
        ).image
        for x, y in ((100, 100), (rendered.width() // 2, rendered.height() // 2), (rendered.width() - 10, 10)):
            self.assertEqual(pdf_image.getpixel((x, y)), rendered.pixelColor(x, y).getRgb()[:3])
        box = reader.pages[0].mediabox
        mm = (float(box.width) / 72 * 25.4, float(box.height) / 72 * 25.4)
        self.assertAlmostEqual(mm[0], 210.0, delta=0.6)
        self.assertAlmostEqual(mm[1], 297.0, delta=0.6)
        self.assertGreater(path.stat().st_size, 5000)
        jpeg_path = Path(self.tmp.name) / "albo_jpeg.pdf"
        export_pdf(doc, str(jpeg_path), PdfOptions(dpi=72, include_bleed=False, crop_marks=False, pages=[0]))
        jpeg_reader = PdfReader(str(jpeg_path))
        jpeg_objects = jpeg_reader.pages[0]["/Resources"].get_object()["/XObject"].get_object()
        jpeg_obj = next(obj.get_object() for obj in jpeg_objects.values())
        filters = jpeg_obj["/Filter"]
        filters = filters if isinstance(filters, list) else [filters]
        self.assertIn("/DCTDecode", [str(filter_name) for filter_name in filters])

    def test_cbz_esporta_pagine_selezionate_nell_ordine_richiesto(self) -> None:
        import zipfile
        from types import SimpleNamespace
        from unittest.mock import patch

        from PySide6.QtGui import QColor, QImage

        from export.cbz_export import CBZOptions, export_cbz
        from models.document import Page

        doc = self._doc()
        doc.pages[0].title.enabled = False
        doc.pages.append(Page(name="Pagina 2"))
        path = Path(self.tmp.name) / "selezione.cbz"
        rendered_colors = {
            id(doc.pages[0]): QColor("#ff0000"),
            id(doc.pages[1]): QColor("#00ff00"),
        }

        def fake_render(page, options, progress):
            image = QImage(3, 2, QImage.Format_RGB32)
            image.fill(rendered_colors[id(page)])
            return SimpleNamespace(image=image)

        with patch("export.image_export.render_page", side_effect=fake_render) as render:
            export_cbz(doc, str(path), CBZOptions(dpi=72, pages=[1, 0]))

        with zipfile.ZipFile(path) as archive:
            self.assertEqual(archive.namelist(), ["page_0001.jpg", "page_0002.jpg"])
            first = Image.open(archive.open("page_0001.jpg")).convert("RGB")
            second = Image.open(archive.open("page_0002.jpg")).convert("RGB")
            first_pixel = first.getpixel((1, 1))
            second_pixel = second.getpixel((1, 1))
            self.assertGreater(first_pixel[1], 240)
            self.assertLess(first_pixel[0], 15)
            self.assertGreater(second_pixel[0], 240)
            self.assertLess(second_pixel[1], 15)

        options = render.call_args.args[1]
        self.assertEqual(options.dpi, 72)
        self.assertFalse(options.include_bleed)
        self.assertFalse(options.crop_marks)

    def test_cbz_senza_perdita_usa_png(self) -> None:
        import zipfile
        from types import SimpleNamespace
        from unittest.mock import patch

        from PySide6.QtGui import QImage

        from export.cbz_export import CBZOptions, export_cbz

        doc = self._doc()
        path = Path(self.tmp.name) / "senza_perdita.cbz"
        with patch(
            "export.image_export.render_page",
            return_value=SimpleNamespace(image=QImage(2, 2, QImage.Format_RGB32)),
        ):
            export_cbz(doc, str(path), CBZOptions(lossless=True, pages=[0]))

        with zipfile.ZipFile(path) as archive:
            self.assertEqual(archive.namelist(), ["page_0001.png"])
            self.assertTrue(Image.open(archive.open(archive.namelist()[0])).format == "PNG")

    def test_cbz_rasterizza_la_pagina_senza_bleed(self) -> None:
        import zipfile

        from export.cbz_export import CBZOptions, export_cbz
        from export.image_export import RenderOptions, page_pixel_size

        doc = ComicDocument()
        doc.pages[0].title.enabled = False
        doc.pages[0].settings.bleed_mm = 8
        path = Path(self.tmp.name) / "pagina_reale.cbz"
        export_cbz(doc, str(path), CBZOptions(dpi=72, pages=[0]))

        with zipfile.ZipFile(path) as archive:
            with Image.open(archive.open("page_0001.jpg")) as exported:
                self.assertEqual(
                    exported.size,
                    page_pixel_size(doc.pages[0], RenderOptions(dpi=72, include_bleed=False, crop_marks=False)),
                )

    def test_anteprima_usa_dpi_selezionati_e_si_aggiorna(self) -> None:
        from PySide6.QtCore import QEventLoop, QTimer
        from export.image_export import RenderOptions, page_pixel_size
        from ui.print_preview import PrintPreviewDialog

        doc = ComicDocument()
        settings = doc.pages[0].settings
        settings.format_key = "custom"
        settings.custom_w_mm = 40
        settings.custom_h_mm = 50
        dialog = PrintPreviewDialog(doc, 0)
        self.addCleanup(dialog.reject)
        self.assertEqual(dialog.windowTitle(), "Anteprima/Esporta")
        self.assertEqual(dialog.btn_cbz.text(), "Esporta CBZ…")

        def wait_for_width(width: int) -> None:
            loop = QEventLoop()
            timer = QTimer()
            timer.setInterval(10)

            def check() -> None:
                if dialog._last_image is not None and dialog._last_image.width() == width:
                    loop.quit()

            timer.timeout.connect(check)
            timer.start()
            QTimer.singleShot(10000, loop.quit)
            if dialog._last_image is None or dialog._last_image.width() != width:
                loop.exec()
            timer.stop()
            self.assertIsNotNone(dialog._last_image)
            self.assertEqual(dialog._last_image.width(), width)

        preview_opts = RenderOptions(dpi=300, include_bleed=True, crop_marks=True)
        wait_for_width(page_pixel_size(doc.pages[0], preview_opts)[0])
        dialog.dpi.setCurrentIndex(0)
        preview_opts.dpi = 150
        wait_for_width(page_pixel_size(doc.pages[0], preview_opts)[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
