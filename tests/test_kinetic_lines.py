"""Test delle linee cinetiche, salvataggio, rendering e controlli."""

from __future__ import annotations

import os
import math
import random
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
                focal_distance_mm=12.0,
                density=36,
                speed_area_width_mm=42.0,
                speed_area_height_mm=16.0,
                stroke_growth_mm=0.7,
            )
        ]
        restored = Panel.from_dict(panel.to_dict())
        self.assertEqual(len(restored.kinetic_lines), 1)
        self.assertEqual(restored.kinetic_lines[0].to_dict(), panel.kinetic_lines[0].to_dict())
        self.assertEqual(KineticLines.from_dict({"stroke_growth_mm": -2}).stroke_growth_mm, 0.0)
        legacy = KineticLines.from_dict({"preset": "radial"})
        self.assertEqual(legacy.length_mm, 80.0)
        self.assertEqual(legacy.focal_distance_mm, 0.0)
        self.assertEqual(legacy.focal_zigzag_amplitude_mm, 3.0)
        self.assertEqual(legacy.focal_zigzag_points, 8)
        self.assertEqual(KineticLines.from_dict({"focal_distance_mm": -3}).focal_distance_mm, 0.0)
        self.assertEqual(KineticLines.from_dict({"edge_distance_mm": -3}).edge_distance_mm, 0.0)
        self.assertEqual(
            KineticLines.from_dict({"focal_zigzag_amplitude_mm": -2}).focal_zigzag_amplitude_mm,
            0.0,
        )
        self.assertEqual(KineticLines.from_dict({"focal_zigzag_points": 100}).focal_zigzag_points, 32)
        legacy_radial = KineticLines.from_dict({"preset": "radial", "length_mm": 80, "outer_length_mm": 25})
        self.assertEqual(legacy_radial.length_mm, 25.0)
        self.assertEqual(Panel.from_dict({"name": "legacy"}).kinetic_lines, [])

    def test_distanza_focale_zoom_ha_profilo_a_zigzag_regolabile(self) -> None:
        from core.render import _zoom_focal_distance

        effect = KineticLines(
            preset="zoom",
            focal_distance_mm=8.0,
            focal_zigzag_amplitude_mm=3.0,
            focal_zigzag_points=6,
        )
        period = math.tau / effect.focal_zigzag_points
        valley = _zoom_focal_distance(effect, 0.0, 0.0)
        peak = _zoom_focal_distance(effect, period / 2.0, 0.0)
        next_valley = _zoom_focal_distance(effect, period, 0.0)

        self.assertAlmostEqual(valley, 5.0)
        self.assertAlmostEqual(peak, 11.0)
        self.assertAlmostEqual(next_valley, valley)
        effect.focal_zigzag_amplitude_mm = 0.0
        self.assertAlmostEqual(_zoom_focal_distance(effect, period / 2.0, 0.0), 8.0)

    def test_zoom_rispetta_la_distanza_dal_punto_focale(self) -> None:
        panel = Panel(x=0, y=0, w=100, h=100)
        effect = KineticLines(
            id="zoom-focus-gap",
            preset="zoom",
            focus_x=0.5,
            focus_y=0.5,
            direction_deg=0.0,
            density=48,
            length_mm=100,
            focal_distance_mm=10,
            stroke_mm=0.4,
            color="#e00000",
            opacity=1.0,
        )
        panel.kinetic_lines = [effect]
        image = QImage(400, 400, QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        painter.scale(4.0, 4.0)
        draw_kinetic_lines(painter, panel)
        painter.end()

        center = QPointF(200, 200)
        near_focus_pixels = [
            image.pixelColor(x, y)
            for y in range(image.height())
            for x in range(image.width())
            if math.hypot(x - center.x(), y - center.y()) < 7 * 4
        ]
        self.assertFalse(any(color.red() > 150 and color.green() < 80 and color.alpha() > 0 for color in near_focus_pixels))

    def test_lunghezza_radiali_e_zoom_corrisponde_al_tratto_renderizzato(self) -> None:
        for preset in ("radial", "zoom"):
            with self.subTest(preset=preset):
                panel = Panel(x=0, y=0, w=100, h=100)
                panel.kinetic_lines = [
                    KineticLines(
                        id=f"{preset}-actual-length",
                        preset=preset,
                        focus_x=0.5,
                        focus_y=0.5,
                        density=1,
                        length_mm=20,
                        focal_distance_mm=5,
                        focal_zigzag_amplitude_mm=0,
                        edge_distance_mm=10,
                        stroke_mm=0.4,
                        color="#e00000",
                        opacity=1.0,
                    )
                ]
                image = QImage(400, 400, QImage.Format_ARGB32)
                image.fill(0)
                painter = QPainter(image)
                painter.scale(4.0, 4.0)
                draw_kinetic_lines(painter, panel)
                painter.end()

                red_x = [
                    x
                    for y in range(image.height())
                    for x in range(image.width())
                    if (color := image.pixelColor(x, y)).red() > 150 and color.green() < 80 and color.alpha() > 0
                ]
                self.assertTrue(red_x)
                self.assertAlmostEqual(max(red_x) - min(red_x), 80, delta=4)

    def test_radiali_e_zoom_si_ispessiscono_dal_fuoco_verso_il_bordo(self) -> None:
        for preset in ("radial", "zoom"):
            with self.subTest(preset=preset):
                panel = Panel(x=0, y=0, w=200, h=200)
                panel.kinetic_lines = [
                    KineticLines(
                        id=f"{preset}-taper",
                        preset=preset,
                        focus_x=0.5,
                        focus_y=0.5,
                        direction_deg=0,
                        density=1,
                        length_mm=80,
                        focal_distance_mm=10,
                        focal_zigzag_amplitude_mm=0,
                        edge_distance_mm=0,
                        stroke_mm=0.2,
                        stroke_growth_mm=2.0,
                        color="#e00000",
                        opacity=1.0,
                    )
                ]
                image = QImage(800, 800, QImage.Format_ARGB32)
                image.fill(0)
                painter = QPainter(image)
                painter.scale(4.0, 4.0)
                draw_kinetic_lines(painter, panel)
                painter.end()

                angle = random.Random(f"{preset}-taper").uniform(-0.035, 0.035)
                inner_distance = 20.5 if preset == "radial" else 10.5
                outer_distance = 98.0 if preset == "radial" else 88.0

                def red_width_at(distance: float) -> int:
                    point_x = 400 + distance * 4.0 * math.cos(angle)
                    point_y = 400 + distance * 4.0 * math.sin(angle)
                    normal_x, normal_y = -math.sin(angle), math.cos(angle)
                    pixels = {
                        (round(point_x + normal_x * offset), round(point_y + normal_y * offset))
                        for offset in range(-20, 21)
                    }
                    return sum(
                        1
                        for x, y in pixels
                        if (color := image.pixelColor(x, y)).red() > 150
                        and color.green() < 80
                        and color.alpha() > 0
                    )

                self.assertGreater(red_width_at(outer_distance), red_width_at(inner_distance))

    def test_pannello_mostra_distanza_focale_solo_per_zoom(self) -> None:
        from models.document import ComicDocument
        from ui.controller import EditorController
        from ui.kinetic_panel import KineticLinesPanel

        controller = EditorController(ComicDocument())
        panel = Panel()
        controller.add_element(panel)
        effect = KineticLines(preset="radial")
        panel.kinetic_lines = [effect]
        editor = KineticLinesPanel(controller)
        editor.show_element(panel)
        row = editor._control_rows["focal_distance_mm"]

        self.assertEqual(row.label.text(), "Distanza dal punto focale")
        self.assertFalse(row.isEnabled())
        editor.effect_combo.setCurrentIndex(0)
        panel.kinetic_lines[0].preset = "zoom"
        editor.show_element(panel, selected_id=effect.id)
        row = editor._control_rows["focal_distance_mm"]
        self.assertTrue(row.isEnabled())
        row.spin.setValue(12)
        self.assertEqual(panel.kinetic_lines[0].focal_distance_mm, 12)

    def test_incremento_spessore_e_disponibile_solo_per_radiali_e_zoom(self) -> None:
        from models.document import ComicDocument
        from ui.controller import EditorController
        from ui.kinetic_panel import KineticLinesPanel

        controller = EditorController(ComicDocument())
        panel = Panel()
        effect = KineticLines(preset="radial")
        panel.kinetic_lines = [effect]
        editor = KineticLinesPanel(controller)
        editor.show_element(panel)
        growth = editor._control_rows["stroke_growth_mm"]
        self.assertEqual(growth.label.text(), "Incremento spessore")
        self.assertTrue(growth.isEnabled())
        growth.spin.setValue(0.8)
        self.assertEqual(panel.kinetic_lines[0].stroke_growth_mm, 0.8)

        panel.kinetic_lines[0].preset = "speed"
        editor.show_element(panel, selected_id=effect.id)
        self.assertFalse(editor._control_rows["stroke_growth_mm"].isEnabled())
        panel.kinetic_lines[0].preset = "zoom"
        editor.show_element(panel, selected_id=effect.id)
        self.assertTrue(editor._control_rows["stroke_growth_mm"].isEnabled())

    def test_comandi_disabilitati_se_non_previsti_dal_preset(self) -> None:
        from models.document import ComicDocument
        from ui.controller import EditorController
        from ui.kinetic_panel import KineticLinesPanel

        controller = EditorController(ComicDocument())
        panel = Panel()
        effect = KineticLines()
        panel.kinetic_lines = [effect]
        editor = KineticLinesPanel(controller)
        expected_enabled = {
            "radial": {
                "direction_deg",
                "density",
                "length_mm",
                "edge_distance_mm",
                "stroke_mm",
                "stroke_growth_mm",
                "focus_x",
                "focus_y",
                "opacity",
            },
            "speed": {
                "direction_deg",
                "density",
                "length_mm",
                "speed_area_height_mm",
                "speed_area_width_mm",
                "stroke_mm",
                "focus_x",
                "focus_y",
                "opacity",
            },
            "zoom": {
                "direction_deg",
                "density",
                "length_mm",
                "focal_distance_mm",
                "focal_zigzag_amplitude_mm",
                "focal_zigzag_points",
                "edge_distance_mm",
                "stroke_mm",
                "stroke_growth_mm",
                "focus_x",
                "focus_y",
                "opacity",
            },
            "impact": {
                "direction_deg",
                "density",
                "length_mm",
                "stroke_mm",
                "focus_x",
                "focus_y",
                "opacity",
            },
        }

        for preset, enabled_controls in expected_enabled.items():
            with self.subTest(preset=preset):
                if preset == "radial":
                    panel.kinetic_lines[0].focal_distance_mm = 24.0
                    panel.kinetic_lines[0].speed_area_width_mm = 42.0
                panel.kinetic_lines[0].preset = preset
                editor.show_element(panel, selected_id=effect.id)
                self.assertEqual(
                    {attr for attr, row in editor._control_rows.items() if row.isEnabled()},
                    enabled_controls,
                )
                for attr, row in editor._control_rows.items():
                    if attr in enabled_controls:
                        self.assertEqual(row.label.styleSheet(), "")
                        self.assertEqual(row.spin.styleSheet(), "")
                        self.assertEqual(row.slider.styleSheet(), "")
                    else:
                        self.assertIn("#777b80", row.label.styleSheet())
                        self.assertIn("#777b80", row.spin.styleSheet())
                        self.assertIn("QSlider::sub-page:horizontal:disabled", row.slider.styleSheet())
                        self.assertIn("#aeb2b7", row.slider.styleSheet())
                        self.assertIn("QSlider::handle:horizontal:disabled", row.slider.styleSheet())
                        self.assertIn("height: 4px", row.slider.styleSheet())
                        self.assertFalse(row.isEnabled())
                if preset == "radial":
                    focal_distance = editor._control_rows["focal_distance_mm"]
                    speed_width = editor._control_rows["speed_area_width_mm"]
                    self.assertEqual(focal_distance.value(), 24.0)
                    self.assertEqual(speed_width.value(), 42.0)
                    self.assertEqual(focal_distance.slider.value(), 24)

    def test_pannello_ricrea_combo_effetti_se_widget_gia_eliminato(self) -> None:
        import shiboken6

        from models.document import ComicDocument
        from ui.controller import EditorController
        from ui.kinetic_panel import KineticLinesPanel

        controller = EditorController(ComicDocument())
        panel = Panel()
        panel.kinetic_lines = [KineticLines(preset="radial"), KineticLines(preset="speed")]
        editor = KineticLinesPanel(controller)
        editor.show_element(panel)
        shiboken6.delete(editor.effect_combo)

        editor.show_element(panel)

        self.assertTrue(shiboken6.isValid(editor.effect_combo))
        self.assertEqual(editor.effect_combo.currentData(), panel.kinetic_lines[0].id)

    def test_pannello_mostra_regolazioni_zigzag_solo_per_zoom(self) -> None:
        from models.document import ComicDocument
        from ui.controller import EditorController
        from ui.kinetic_panel import KineticLinesPanel

        controller = EditorController(ComicDocument())
        panel = Panel()
        controller.add_element(panel)
        effect = KineticLines(preset="radial")
        panel.kinetic_lines = [effect]
        editor = KineticLinesPanel(controller)
        editor.show_element(panel)

        amplitude = editor._control_rows["focal_zigzag_amplitude_mm"]
        points = editor._control_rows["focal_zigzag_points"]
        self.assertFalse(amplitude.isEnabled())
        self.assertFalse(points.isEnabled())

        effect.preset = "zoom"
        editor.show_element(panel, selected_id=effect.id)
        amplitude = editor._control_rows["focal_zigzag_amplitude_mm"]
        points = editor._control_rows["focal_zigzag_points"]
        self.assertTrue(amplitude.isEnabled())
        self.assertTrue(points.isEnabled())
        amplitude.spin.setValue(5.5)
        points.spin.setValue(12)
        self.assertEqual(panel.kinetic_lines[0].focal_zigzag_amplitude_mm, 5.5)
        self.assertEqual(panel.kinetic_lines[0].focal_zigzag_points, 12)

    def test_pannello_mostra_distanza_bordo_solo_per_zoom_e_radiali(self) -> None:
        from models.document import ComicDocument
        from ui.controller import EditorController
        from ui.kinetic_panel import KineticLinesPanel

        controller = EditorController(ComicDocument())
        panel = Panel()
        controller.add_element(panel)
        effect = KineticLines(preset="speed")
        panel.kinetic_lines = [effect]
        editor = KineticLinesPanel(controller)
        editor.show_element(panel)
        row = editor._control_rows["edge_distance_mm"]

        self.assertEqual(row.label.text(), "Distanza dal bordo")
        self.assertFalse(row.isEnabled())
        for preset in ("radial", "zoom"):
            effect.preset = preset
            editor.show_element(panel, selected_id=effect.id)
            row = editor._control_rows["edge_distance_mm"]
            self.assertTrue(row.isEnabled())
            row.spin.setValue(14)
            self.assertEqual(panel.kinetic_lines[0].edge_distance_mm, 14)

    def test_zoom_e_radiali_lasciano_libera_la_distanza_dal_bordo(self) -> None:
        for preset in ("radial", "zoom"):
            with self.subTest(preset=preset):
                panel = Panel(x=0, y=0, w=100, h=100)
                panel.kinetic_lines = [
                    KineticLines(
                        id=f"{preset}-edge-gap",
                        preset=preset,
                        focus_x=0.5,
                        focus_y=0.5,
                        density=64,
                        length_mm=100,
                        edge_distance_mm=10,
                        stroke_mm=0.4,
                        color="#e00000",
                        opacity=1.0,
                    )
                ]
                image = QImage(400, 400, QImage.Format_ARGB32)
                image.fill(0)
                painter = QPainter(image)
                painter.scale(4.0, 4.0)
                draw_kinetic_lines(painter, panel)
                painter.end()

                edge_band = [
                    image.pixelColor(x, y)
                    for y in range(image.height())
                    for x in range(image.width())
                    if x < 20 or x >= 380 or y < 20 or y >= 380
                ]
                self.assertFalse(
                    any(color.red() > 150 and color.green() < 80 and color.alpha() > 0 for color in edge_band)
                )

    def test_raggi_radiali_partono_dal_bordo_e_lasciano_libero_il_fuoco(self) -> None:
        panel = Panel(x=10, y=10, w=50, h=40)
        panel.kinetic_lines = [
            KineticLines(
                preset="radial",
                length_mm=5.0,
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
        self.assertEqual(labels, ["Proprietà", "Effetti", "Linee cinetiche", "Stickers"])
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
        self.assertTrue(editor._control_rows["length_mm"].isEnabled())
        editor._control_rows["length_mm"].spin.setValue(18)
        self.assertEqual(panel.kinetic_lines[0].length_mm, 18)
        editor.effect_combo.setCurrentIndex(1)
        self.assertTrue(editor._control_rows["length_mm"].isEnabled())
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
