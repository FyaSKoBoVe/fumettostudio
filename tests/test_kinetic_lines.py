"""Test delle linee cinetiche, salvataggio, rendering e controlli."""

from __future__ import annotations

import os
import math
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter

from core.render import draw_kinetic_lines
from models.document import KineticLines, Panel


class TestKineticLines(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_presets_renderizzati_e_ritagliati_dentro_la_vignetta(self) -> None:
        for preset in ("radial", "speed", "zoom", "impact"):
            with self.subTest(preset=preset):
                panel = Panel(x=10, y=10, w=50, h=40)
                panel.kinetic_lines = [
                    KineticLines(
                        id=f"test-{preset}",
                        preset=preset,
                        density=18,
                        length_mm=45,
                        stroke_mm=0.45,
                        color="#e00000",
                        opacity=1.0,
                        focus_x=0.5,
                        focus_y=0.5,
                    )
                ]
                image = QImage(300, 240, QImage.Format_ARGB32)
                image.fill(0)
                painter = QPainter(image)
                painter.scale(4.0, 4.0)
                draw_kinetic_lines(painter, panel)
                painter.end()

                red_pixels = []
                for y in range(image.height()):
                    for x in range(image.width()):
                        color = image.pixelColor(x, y)
                        if color.red() > 150 and color.green() < 80 and color.alpha() > 0:
                            red_pixels.append((x, y))
                self.assertTrue(red_pixels)
                self.assertTrue(all(40 <= x < 240 and 40 <= y < 200 for x, y in red_pixels))

    def test_linee_cinetiche_serializzabili_e_compatibili_con_progetti_vecchi(self) -> None:
        panel = Panel()
        panel.kinetic_lines = [
            KineticLines(
                preset="speed",
                focus_x=0.2,
                focus_y=0.7,
                dashed=True,
                density=36,
                speed_area_width_mm=42.0,
                speed_area_height_mm=16.0,
            )
        ]
        restored = Panel.from_dict(panel.to_dict())
        self.assertEqual(len(restored.kinetic_lines), 1)
        self.assertEqual(restored.kinetic_lines[0].to_dict(), panel.kinetic_lines[0].to_dict())
        legacy = KineticLines.from_dict({"preset": "radial"})
        self.assertEqual(legacy.outer_length_mm, 25.0)
        self.assertEqual(Panel.from_dict({"name": "legacy"}).kinetic_lines, [])

    def test_raggi_radiali_partono_dal_bordo_e_lasciano_libero_il_fuoco(self) -> None:
        panel = Panel(x=10, y=10, w=50, h=40)
        panel.kinetic_lines = [
            KineticLines(
                preset="radial",
                outer_length_mm=5.0,
                stroke_mm=0.35,
                color="#e00000",
                opacity=1.0,
            )
        ]
        image = QImage(300, 240, QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        painter.scale(4.0, 4.0)
        draw_kinetic_lines(painter, panel)
        painter.end()

        # Il fuoco è a (35, 30) mm: con raggi lunghi 5 mm il centro deve restare vuoto.
        center = QPointF(140.0, 120.0)
        for y in range(image.height()):
            for x in range(image.width()):
                if math.hypot(x - center.x(), y - center.y()) < 35.0:
                    color = image.pixelColor(x, y)
                    self.assertFalse(color.red() > 150 and color.green() < 80 and color.alpha() > 0)

    def test_linee_velocita_contenute_nell_area_attorno_all_ancoraggio(self) -> None:
        panel = Panel(x=10, y=10, w=100, h=80)
        panel.kinetic_lines = [
            KineticLines(
                preset="speed",
                density=50,
                length_mm=15,
                speed_area_width_mm=20,
                speed_area_height_mm=10,
                stroke_mm=0.25,
                color="#e00000",
                opacity=1.0,
            )
        ]
        image = QImage(480, 400, QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        painter.scale(4.0, 4.0)
        draw_kinetic_lines(painter, panel)
        painter.end()

        red_pixels = [
            (x, y)
            for y in range(image.height())
            for x in range(image.width())
            if (color := image.pixelColor(x, y)).red() > 150 and color.green() < 80 and color.alpha() > 0
        ]
        self.assertTrue(red_pixels)
        # Punto d'ancoraggio (60, 50) mm; area 20 × 10 mm, con tolleranza antialias.
        self.assertGreaterEqual(min(x for x, _ in red_pixels), 200 - 2)
        self.assertLessEqual(max(x for x, _ in red_pixels), 280 + 2)
        self.assertGreaterEqual(min(y for _, y in red_pixels), 180 - 2)
        self.assertLessEqual(max(y for _, y in red_pixels), 220 + 2)

    def test_scheda_dedicata_dopo_proprieta_ed_effetti(self) -> None:
        from ui.main_window import MainWindow

        window = MainWindow()
        labels = [window.right_panel_tabs.tabText(index) for index in range(window.right_panel_tabs.count())]
        self.assertEqual(labels, ["Proprietà", "Effetti", "Linee cinetiche"])
        window.close()

    def test_linee_incluse_nell_esportazione_immagine(self) -> None:
        from export.image_export import RenderOptions, render_page
        from models.document import Page

        page = Page()
        panel = Panel(x=20, y=20, w=60, h=45)
        panel.kinetic_lines = [
            KineticLines(preset="speed", density=24, length_mm=60, color="#e00000", opacity=1.0)
        ]
        page.panels.append(panel)
        result = render_page(page, RenderOptions(dpi=72, include_bleed=False, tile_mm=120))
        red_pixels = 0
        for y in range(result.image.height()):
            for x in range(result.image.width()):
                color = result.image.pixelColor(x, y)
                if color.red() > 150 and color.green() < 80 and color.alpha() > 0:
                    red_pixels += 1
        self.assertGreater(red_pixels, 0)

    def test_linee_incluse_nell_export_vettoriale_pdf(self) -> None:
        from export.pdf_export import _draw_vectors
        from models.document import Page

        page = Page()
        panel = Panel(x=10, y=10, w=50, h=40)
        panel.kinetic_lines = [
            KineticLines(preset="radial", density=20, color="#e00000", opacity=1.0)
        ]
        page.panels.append(panel)
        image = QImage(300, 240, QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        painter.scale(4.0, 4.0)
        _draw_vectors(painter, page)
        painter.end()
        self.assertTrue(
            any(
                image.pixelColor(x, y).red() > 150
                and image.pixelColor(x, y).green() < 80
                and image.pixelColor(x, y).alpha() > 0
                for y in range(image.height())
                for x in range(image.width())
            )
        )

    def test_pannello_aggiunge_e_rimuove_livelli_indipendenti(self) -> None:
        from models.document import ComicDocument
        from ui.controller import EditorController
        from ui.kinetic_panel import KineticLinesPanel

        controller = EditorController(ComicDocument())
        panel = Panel()
        controller.page.panels.append(panel)
        controller.scene.add_panel_item(panel)
        controller.select(panel)
        editor = KineticLinesPanel(controller)
        editor.show_element(panel)

        editor.add_button.click()
        first_id = panel.kinetic_lines[0].id
        editor.add_preset.setCurrentIndex(editor.add_preset.findData("speed"))
        editor.add_button.click()
        self.assertEqual([effect.preset for effect in panel.kinetic_lines], ["radial", "speed"])
        self.assertNotEqual(first_id, panel.kinetic_lines[1].id)
        selected_effect_id = panel.kinetic_lines[1].id
        self.assertEqual(editor.effect_combo.currentData(), selected_effect_id)
        density_row = editor._control_rows["density"]
        density_row.spin.setValue(35)
        self.assertEqual(panel.kinetic_lines[1].density, 35)
        self.assertIsInstance(panel.kinetic_lines[1].density, int)
        self.assertEqual(editor.effect_combo.currentData(), selected_effect_id)
        self.assertIs(editor._control_rows["density"], density_row)
        panel.kinetic_lines[1].color = "#e00000"
        panel.kinetic_lines[1].opacity = 1.0
        from export.image_export import RenderOptions, render_page

        rendered = render_page(
            controller.page,
            RenderOptions(dpi=72, include_bleed=False, tile_mm=120),
        )
        self.assertTrue(
            any(
                (color := rendered.image.pixelColor(x, y)).red() > 150 and color.green() < 80
                for y in range(rendered.image.height())
                for x in range(rendered.image.width())
            )
        )
        controller.undo.undo()
        self.assertEqual(panel.kinetic_lines[1].density, 24)
        self.assertEqual(editor.effect_combo.currentData(), selected_effect_id)
        controller.undo.redo()
        self.assertEqual(panel.kinetic_lines[1].density, 35)
        self.assertEqual(editor.effect_combo.currentData(), selected_effect_id)

        editor.effect_combo.setCurrentIndex(0)
        self.assertTrue(editor._control_rows["outer_length_mm"].isEnabled())
        editor._control_rows["outer_length_mm"].spin.setValue(18)
        self.assertEqual(panel.kinetic_lines[0].outer_length_mm, 18)
        editor.effect_combo.setCurrentIndex(1)
        self.assertFalse(editor._control_rows["outer_length_mm"].isEnabled())
        self.assertTrue(editor._control_rows["speed_area_height_mm"].isEnabled())
        self.assertTrue(editor._control_rows["speed_area_width_mm"].isEnabled())
        editor._control_rows["speed_area_height_mm"].spin.setValue(18)
        editor._control_rows["speed_area_width_mm"].spin.setValue(42)
        self.assertEqual(panel.kinetic_lines[1].speed_area_height_mm, 18)
        self.assertEqual(panel.kinetic_lines[1].speed_area_width_mm, 42)
        editor.effect_combo.setCurrentIndex(0)
        self.assertFalse(editor._control_rows["speed_area_height_mm"].isEnabled())
        self.assertFalse(editor._control_rows["speed_area_width_mm"].isEnabled())
        editor._remove_effect()
        self.assertEqual([effect.preset for effect in panel.kinetic_lines], ["speed"])
        controller.undo.undo()
        self.assertEqual([effect.preset for effect in panel.kinetic_lines], ["radial", "speed"])

    def test_fuoco_trascinabile_nella_vignetta_e_annullabile(self) -> None:
        from models.document import ComicDocument
        from ui.controller import EditorController

        class MouseEvent:
            def __init__(self, x: float = 0.0, y: float = 0.0) -> None:
                self._position = QPointF(x, y)

            def button(self):
                return Qt.LeftButton

            def scenePos(self):
                return self._position

            def accept(self):
                pass

        controller = EditorController(ComicDocument())
        panel = Panel(x=10, y=20, w=60, h=40, kinetic_lines=[KineticLines()])
        controller.page.panels.append(panel)
        controller.scene.add_panel_item(panel)
        controller.select(panel)
        effect = panel.kinetic_lines[0]
        controller.scene.set_active_kinetic_effect(effect.id)
        controller.scene.set_kinetic_editing(True)
        handle = controller.scene._kinetic_focus_item
        self.assertTrue(handle.isVisible())

        handle.mousePressEvent(MouseEvent())
        handle.mouseMoveEvent(MouseEvent(40, 50))
        handle.mouseReleaseEvent(MouseEvent())
        self.assertAlmostEqual(panel.kinetic_lines[0].focus_x, 0.5)
        self.assertAlmostEqual(panel.kinetic_lines[0].focus_y, 0.75)
        controller.undo.undo()
        self.assertAlmostEqual(panel.kinetic_lines[0].focus_y, 0.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
