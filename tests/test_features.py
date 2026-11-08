"""Test di funzionalità: template, guide, poligoni, colori ICC, stime."""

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

from core.templates import TemplateLibrary, apply_template_to_page, template_from_page
from models.document import ComicDocument, Page, Panel, PhotoState


class _FakeGuidePress:
    def __init__(self, position) -> None:
        self._position = position

    def pos(self):
        return self._position

    def button(self):
        from PySide6.QtCore import Qt

        return Qt.LeftButton

    def modifiers(self):
        from PySide6.QtCore import Qt

        return Qt.NoModifier

    def accept(self) -> None:
        pass


class _FakePanelMouse:
    def __init__(self, local, scene) -> None:
        self._local = local
        self._scene = scene

    def pos(self):
        return self._local

    def scenePos(self):
        return self._scene

    def button(self):
        from PySide6.QtCore import Qt

        return Qt.LeftButton

    def accept(self) -> None:
        pass


def _cursor_is_blue_hand(cursor) -> bool:
    image = cursor.pixmap().toImage()
    return any(
        (color := image.pixelColor(x, y)).blue() > color.red() * 2
        and color.blue() > color.green()
        for x in range(image.width())
        for y in range(image.height())
    )


class TestTemplates(unittest.TestCase):
    """Template personalizzati: salvataggio, normalizzazione, riuso su formati diversi."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = TemplateLibrary(Path(self.tmp.name) / "templates.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_predefiniti_presenti(self) -> None:
        names = [t.name for t in self.lib.all()]
        self.assertEqual(len(names), 23)
        self.assertTrue(any("splash" in n.lower() for n in names))
        for name in (
            "Classico 1",
            "Layout open",
            "Azione dinamica",
            "Struttura narrativa",
            "Flusso orizzontale",
            "Griglia sfalsata",
            "Classico 2",
            "Manga style",
            "Manga style 2",
            "Classico 3",
            "Classico 4",
            "Classica 5",
            "Classica 6",
            "Classica 7",
            "Classica 8",
            "Classica 9",
            "Oblique x3",
            "Obliquo x4",
        ):
            self.assertIn(name, names)

    def test_template_crea_vignette_con_nome_e_bloccate_sbloccabili(self) -> None:
        from PySide6.QtWidgets import QCheckBox

        from ui.controller import EditorController
        from ui.properties import PropertiesPanel

        controller = EditorController()
        controller.apply_template("builtin_2x2")

        self.assertEqual(
            [panel.name for panel in controller.page.panels],
            ["Vignetta 1", "Vignetta 2", "Vignetta 3", "Vignetta 4"],
        )
        self.assertTrue(all(panel.locked for panel in controller.page.panels))
        panel = controller.page.panels[0]
        properties = PropertiesPanel(controller)
        properties.show_element(panel)
        lock_box = next(
            box for box in properties.findChildren(QCheckBox) if box.text() == "Vignetta bloccata"
        )
        lock_box.click()
        self.assertFalse(panel.locked)
        self.assertEqual(Panel.from_dict(panel.to_dict()).name, "Vignetta 1")

    def test_tema_scuro_migliora_contrasto_dei_pulsanti(self) -> None:
        from PySide6.QtGui import QColor, QImage
        from PySide6.QtWidgets import QPushButton

        from ui.main_window import MainWindow

        window = MainWindow()
        window.apply_theme("dark")
        button = QPushButton(window)
        button.resize(100, 32)
        button.show()
        self.app.processEvents()
        image = QImage(button.size(), QImage.Format_ARGB32)
        image.fill(QColor(0, 0, 0, 0))
        button.render(image)
        self.assertEqual(image.pixelColor(50, 16), QColor("#3a3d43"))
        window.apply_theme("light")
        window.close()

    def test_template_richiesti_non_compaiono_piu_nei_predefiniti(self) -> None:
        removed = {
            "builtin_strips",
            "builtin_manga",
            "builtin_reference_classic",
            "builtin_reference_symmetric",
            "builtin_reference_action",
            "builtin_reference_horizontal",
            "builtin_reference_manga",
            "builtin_reference_narrative",
            "builtin_reference_offset",
            "builtin_reference_webcomic",
            "builtin_reference_asymmetric",
            "builtin_reference_open",
        }
        self.assertTrue(removed.isdisjoint({template.id for template in self.lib.all()}))

    def test_template_predefinito_mantenuto_si_applica(self) -> None:
        page = Page()
        page.settings.format_key = "manga_b6"
        page_width, page_height = page.settings.size()

        template = self.lib.get("builtin_3x3")
        self.assertIsNotNone(template)
        created = apply_template_to_page(page, template)
        self.assertEqual(len(created), 9)
        for panel in created:
            bounds = panel.bounds()
            self.assertGreater(bounds.w, 5.0)
            self.assertGreater(bounds.h, 5.0)
            self.assertGreaterEqual(bounds.x, -0.01)
            self.assertGreaterEqual(bounds.y, -0.01)
            self.assertLessEqual(bounds.right, page_width + 0.01)
            self.assertLessEqual(bounds.bottom, page_height + 0.01)

    def test_salva_e_ricarica(self) -> None:
        page = Page()
        apply_template_to_page(page, self.lib.get("builtin_big_small"))
        tpl = template_from_page(page, "Il mio layout")
        self.lib.add(tpl)
        # nuova istanza: deve rileggere da disco
        again = TemplateLibrary(self.lib.path)
        self.assertEqual([t.name for t in again.user_templates()], ["Il mio layout"])

    def test_adattamento_a_formato_diverso(self) -> None:
        page = Page()  # A4
        apply_template_to_page(page, self.lib.get("builtin_big_small"))
        a4 = [(p.x, p.y, p.w, p.h) for p in page.panels]
        tpl = template_from_page(page, "layout")
        page2 = Page()
        page2.settings.format_key = "manga_b6"
        apply_template_to_page(page2, tpl)
        self.assertEqual(len(page2.panels), len(a4))
        w2, h2 = page2.settings.size()
        # le vignette restano dentro il foglio e coprono proporzioni simili
        for p in page2.panels:
            self.assertGreaterEqual(p.x, 0)
            self.assertLessEqual(p.bounds().right, w2 + 0.01)
            self.assertLessEqual(p.bounds().bottom, h2 + 0.01)

    def test_template_personalizzato_preserva_geometria_e_gutter(self) -> None:
        page = Page()
        page.settings.gutter_mm = 7.0
        rect_panel = Panel(
            x=22,
            y=34,
            w=73,
            h=58,
            skew_top_mm=9,
            skew_bottom_mm=-4,
            corner_radius_mm=3,
        )
        polygon_panel = Panel(
            shape="polygon",
            polygon=[(108.0, 40.0), (157.0, 45.0), (150.0, 102.0), (101.0, 91.0)],
        )
        page.panels = [rect_panel, polygon_panel]
        original_geometry = [
            (panel.bounds().x, panel.bounds().y, panel.bounds().w, panel.bounds().h, panel.outline())
            for panel in page.panels
        ]

        template = template_from_page(page, "Il mio layout")
        self.lib.add(template)
        loaded_template = TemplateLibrary(self.lib.path).user_templates()[0]
        apply_template_to_page(page, loaded_template)

        restored_geometry = [
            (panel.bounds().x, panel.bounds().y, panel.bounds().w, panel.bounds().h, panel.outline())
            for panel in page.panels
        ]
        self.assertEqual(len(restored_geometry), len(original_geometry))
        for expected, actual in zip(original_geometry, restored_geometry):
            for expected_value, actual_value in zip(expected[:4], actual[:4]):
                self.assertAlmostEqual(expected_value, actual_value, places=6)
            for expected_point, actual_point in zip(expected[4], actual[4]):
                self.assertAlmostEqual(expected_point[0], actual_point[0], places=6)
                self.assertAlmostEqual(expected_point[1], actual_point[1], places=6)

    def test_sovrascrittura_per_nome(self) -> None:
        page = Page()
        apply_template_to_page(page, self.lib.get("builtin_2x2"))
        tpl = template_from_page(page, "Prova")
        self.lib.add(tpl)
        with self.assertRaises(ValueError):
            self.lib.add(template_from_page(page, "Prova"))
        self.lib.add(template_from_page(page, "Prova"), overwrite=True)
        self.assertEqual(len([t for t in self.lib.user_templates() if t.name == "Prova"]), 1)

    def test_export_import(self) -> None:
        page = Page()
        apply_template_to_page(page, self.lib.get("builtin_2x2"))
        tpl = self.lib.add(template_from_page(page, "Strisce mie"))
        out = Path(self.tmp.name) / "t.fumtpl"
        self.lib.export_file(tpl.id, str(out))
        other = TemplateLibrary(Path(self.tmp.name) / "other.json")
        imported = other.import_file(str(out))
        self.assertEqual(len(imported), 1)
        self.assertEqual(imported[0].name, "Strisce mie")
        self.assertEqual(len(imported[0].panels), len(tpl.panels))


class TestGuides(unittest.TestCase):
    """Guide personalizzate: aggiunta, spostamento, rimozione."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def _scene(self):
        from ui.scene import PageScene

        doc = ComicDocument()
        scene = PageScene(None)
        scene.set_page(doc, doc.pages[0])
        return scene

    def test_guide(self) -> None:
        from PySide6.QtCore import QPointF

        scene = self._scene()
        scene.add_guide("v", 100)
        scene.add_guide("o", 150)
        self.assertEqual(scene.guides_x, [100.0])
        self.assertEqual(scene.guides_y, [150.0])
        # vicinanza (tolleranza ~1.2 mm)
        self.assertEqual(scene.guide_at(QPointF(100.5, 40)), ("v", 0))
        self.assertEqual(scene.guide_at(QPointF(40, 149.2)), ("o", 0))
        self.assertIsNone(scene.guide_at(QPointF(50, 50)))
        scene.move_guide("v", 0, 120)
        self.assertEqual(scene.guides_x, [120.0])
        scene.remove_guide("v", 0)
        self.assertEqual(scene.guides_x, [])
        scene.clear_guides()
        self.assertEqual(scene.guides_y, [])

    def test_guide_fuori_pagina_vincolate(self) -> None:
        scene = self._scene()
        scene.add_guide("v", 9999)
        self.assertLessEqual(scene.guides_x[0], scene.page.settings.size()[0])

    def test_snap_alle_guide_personalizzate_e_rispetto_assi(self) -> None:
        from PySide6.QtCore import QPointF

        scene = self._scene()
        scene.add_guide("v", 100)
        scene.add_guide("o", 120)
        scene.grid_mm = 0

        snapped = scene.snap_point(QPointF(99.2, 119.3))
        self.assertAlmostEqual(snapped.x(), 100)
        self.assertAlmostEqual(snapped.y(), 120)

        x_only = scene.snap_point(QPointF(99.2, 119.3), axes=("x",))
        self.assertAlmostEqual(x_only.x(), 100)
        self.assertAlmostEqual(x_only.y(), 119.3)

        scene.set_guides_visible(False)
        hidden = scene.snap_point(QPointF(99.2, 119.3))
        self.assertAlmostEqual(hidden.x(), 99.2)
        self.assertAlmostEqual(hidden.y(), 119.3)

    def test_snap_griglia_rispetta_gli_assi_richiesti(self) -> None:
        from PySide6.QtCore import QPointF

        scene = self._scene()
        scene.show_grid = False
        scene.grid_mm = 5.0
        snapped = scene.snap_point(QPointF(14.2, 17.2), axes=("x",))

        self.assertAlmostEqual(snapped.x(), 15)
        self.assertAlmostEqual(snapped.y(), 17.2)

    def test_snap_ai_margini_pagina(self) -> None:
        from PySide6.QtCore import QPointF

        scene = self._scene()
        scene.grid_mm = 0
        snapped = scene.snap_point(QPointF(9.2, 9.5))

        self.assertAlmostEqual(snapped.x(), 10.0)
        self.assertAlmostEqual(snapped.y(), 10.0)

    def test_segnaposto_nome_vignetta_visibile_nell_editor(self) -> None:
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QImage, QPainter
        from ui.scene import PageScene

        doc = ComicDocument()
        page = doc.pages[0]
        panel = Panel(x=20, y=20, w=60, h=40, name="Apertura")
        page.panels.append(panel)
        scene = PageScene(None)
        scene.set_page(doc, page)
        image = QImage(600, 400, QImage.Format_ARGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        scene.render(painter, QRectF(0, 0, 600, 400), QRectF(20, 20, 60, 40))
        painter.end()

        placeholder_pixels = sum(
            image.pixelColor(x, y) == QColor("#73777d")
            for x in range(image.width())
            for y in range(image.height())
        )
        self.assertGreater(placeholder_pixels, 0)

    def test_snap_oggetti_alla_guida_durante_trascinamento(self) -> None:
        from PySide6.QtCore import QPointF

        scene = self._scene()
        scene.add_guide("v", 100)
        panel = Panel(x=20, y=30, w=40, h=30)
        item = scene.add_panel_item(panel)
        item._snap_dragging = True
        item.setPos(QPointF(99.2, 45))

        self.assertAlmostEqual(item.pos().x(), 100)
        self.assertAlmostEqual(item.pos().y(), 45)
        item._snap_dragging = False

    def test_snap_ridimensionamento_lato_sullasse_trascinato(self) -> None:
        from PySide6.QtCore import QPointF

        scene = self._scene()
        scene.add_guide("v", 100)
        panel = Panel(x=20, y=30, w=40, h=30)
        item = scene.add_panel_item(panel)
        item._resize_edge("right", QPointF(99.2, 45), QPointF(60, 45))

        self.assertAlmostEqual(panel.w, 80)

    def test_inserimento_guida_chiede_orientamento(self) -> None:
        from unittest.mock import patch
        from PySide6.QtCore import QPointF
        from ui.canvas import EditorView

        for label, expected_kind in (("Verticale", "v"), ("Orizzontale", "o")):
            with self.subTest(orientation=label):
                scene = self._scene()
                view = EditorView(scene)
                view.set_guide_mode(True)
                scene_pos = QPointF(120, 140)
                click = view.mapFromScene(scene_pos)
                event = _FakeGuidePress(click)
                with patch(
                    "PySide6.QtWidgets.QInputDialog.getItem",
                    return_value=(label, True),
                ) as prompt:
                    view.mousePressEvent(event)

                prompt.assert_called_once()
                guides = scene.guides_x if expected_kind == "v" else scene.guides_y
                expected_value = scene_pos.x() if expected_kind == "v" else scene_pos.y()
                self.assertEqual(len(guides), 1)
                self.assertAlmostEqual(guides[0], expected_value, delta=0.01)

    def test_quote_dimensioni_distaccate_e_altezza_centrata(self) -> None:
        from ui.scene import PAGE_DIMENSION_FONT_SIZE_PT, PAGE_DIMENSION_GAP_MM, _page_dimension_label_layout

        scene = self._scene()
        width, height = scene.page.settings.size()
        width_rect, height_rect, _anchor = _page_dimension_label_layout(width, height)

        self.assertEqual(PAGE_DIMENSION_FONT_SIZE_PT, 4.5)
        self.assertAlmostEqual(width_rect.top() - height, PAGE_DIMENSION_GAP_MM)
        self.assertAlmostEqual(height_rect.left() - width, PAGE_DIMENSION_GAP_MM)
        self.assertAlmostEqual(height_rect.center().y(), height / 2)
        self.assertTrue(scene.sceneRect().contains(width_rect))
        self.assertTrue(scene.sceneRect().contains(height_rect))


class TestPageTitleFormat(unittest.TestCase):
    """Il titolo mantiene proporzioni relative al cambiare del formato pagina."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_cambio_formato_adatta_titolo_con_undo_redo(self) -> None:
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        page = controller.page
        old_settings = page.settings.to_dict()
        old_title = page.title.to_dict()
        old_width, old_height = page.settings.size()

        page.settings.format_key = "manga_b6"
        new_settings = page.settings.to_dict()
        new_width, new_height = page.settings.size()
        controller.undo_push_settings("Cambia formato", old_settings, new_settings)

        scale_x = new_width / old_width
        scale_y = new_height / old_height
        self.assertAlmostEqual(page.title.x, old_title["x"] * scale_x)
        self.assertAlmostEqual(page.title.y, old_title["y"] * scale_y)
        self.assertAlmostEqual(page.title.w, old_title["w"] * scale_x)
        self.assertAlmostEqual(page.title.h, old_title["h"] * scale_y)

        new_title = page.title.to_dict()
        controller.undo.undo()
        self.assertEqual(page.settings.to_dict(), old_settings)
        self.assertEqual(page.title.to_dict(), old_title)
        controller.undo.redo()
        self.assertEqual(page.settings.to_dict(), new_settings)
        self.assertEqual(page.title.to_dict(), new_title)

    def test_dimensioni_millimetri_mostrano_il_formato_selezionato(self) -> None:
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QComboBox, QSpinBox

        from ui.main_window import MainWindow

        window = MainWindow()
        def refreshed_widgets():
            QCoreApplication.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            QCoreApplication.processEvents()
            return (
                window.properties.findChild(QComboBox, "pageFormat"),
                window.properties.findChild(QSpinBox, "pageWidthMm"),
                window.properties.findChild(QSpinBox, "pageHeightMm"),
            )

        format_combo = window.properties.findChild(QComboBox, "pageFormat")
        width_spin = window.properties.findChild(QSpinBox, "pageWidthMm")
        height_spin = window.properties.findChild(QSpinBox, "pageHeightMm")
        self.assertIsNotNone(format_combo)
        self.assertIsNotNone(width_spin)
        self.assertIsNotNone(height_spin)
        self.assertEqual((width_spin.value(), height_spin.value()), (210, 297))
        self.assertFalse(width_spin.isEnabled())
        self.assertFalse(height_spin.isEnabled())

        format_combo.setCurrentIndex(format_combo.findData("a5"))
        format_combo, width_spin, height_spin = refreshed_widgets()
        self.assertEqual((width_spin.value(), height_spin.value()), (148, 210))

        format_combo.setCurrentIndex(format_combo.findData("custom"))
        format_combo, width_spin, height_spin = refreshed_widgets()
        self.assertTrue(width_spin.isEnabled())
        self.assertTrue(height_spin.isEnabled())
        orientation = window.properties.findChild(QComboBox, "pageOrientation")
        orientation.setCurrentIndex(orientation.findData("landscape"))
        _format_combo, width_spin, height_spin = refreshed_widgets()
        self.assertEqual((width_spin.value(), height_spin.value()), (210, 148))
        width_spin.setValue(230)
        self.assertEqual(window.controller.page.settings.size(), (230.0, 148.0))

    def test_cambio_formato_scala_tutti_gli_elementi_con_undo_redo(self) -> None:
        from models.document import Balloon, TextBox
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        page = controller.page
        panel = Panel(x=20, y=30, w=60, h=40)
        panel.set_outline([(20, 30), (80, 30), (75, 70), (25, 70)])
        balloon = Balloon(x=90, y=50, w=40, h=24, tail_x=145, tail_y=100)
        text = TextBox(x=25, y=140, w=50, h=20)
        page.panels.append(panel)
        page.balloons.append(balloon)
        page.texts.append(text)
        controller.scene.set_page(controller.doc, page)

        before = {
            "panel": panel.to_dict(),
            "balloon": balloon.to_dict(),
            "text": text.to_dict(),
            "title": page.title.to_dict(),
        }
        old_settings = page.settings.to_dict()
        old_width, old_height = page.settings.size()
        page.settings.format_key = "manga_b6"
        new_settings = page.settings.to_dict()
        new_width, new_height = page.settings.size()
        scale_x, scale_y = new_width / old_width, new_height / old_height
        controller.undo_push_settings("Cambia formato", old_settings, new_settings)

        self.assertAlmostEqual(panel.x, before["panel"]["x"] * scale_x)
        self.assertAlmostEqual(panel.polygon[2][0], before["panel"]["polygon"][2][0] * scale_x)
        self.assertAlmostEqual(panel.polygon[2][1], before["panel"]["polygon"][2][1] * scale_y)
        self.assertAlmostEqual(balloon.tail_x, before["balloon"]["tail_x"] * scale_x)
        self.assertAlmostEqual(balloon.tail_y, before["balloon"]["tail_y"] * scale_y)
        self.assertAlmostEqual(text.w, before["text"]["w"] * scale_x)

        after = {
            "panel": panel.to_dict(),
            "balloon": balloon.to_dict(),
            "text": text.to_dict(),
            "title": page.title.to_dict(),
        }
        controller.undo.undo()
        self.assertEqual(page.settings.to_dict(), old_settings)
        self.assertEqual(panel.to_dict(), before["panel"])
        self.assertEqual(balloon.to_dict(), before["balloon"])
        self.assertEqual(text.to_dict(), before["text"])
        self.assertEqual(page.title.to_dict(), before["title"])
        controller.undo.redo()
        self.assertEqual(page.settings.to_dict(), new_settings)
        self.assertEqual(panel.to_dict(), after["panel"])
        self.assertEqual(balloon.to_dict(), after["balloon"])
        self.assertEqual(text.to_dict(), after["text"])


class TestPanelBalloonOrdering(unittest.TestCase):
    """Comandi di profondità condivisi fra vignette e fumetti."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_comandi_ordine_funzionano_fra_vignette_e_fumetti(self) -> None:
        from models.document import Balloon
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        panel = Panel(x=20, y=20, w=60, h=40)
        balloon = Balloon(x=25, y=25, w=40, h=25)
        other_panel = Panel(x=30, y=30, w=50, h=30)
        controller.add_element(panel)
        controller.add_element(balloon)
        controller.add_element(other_panel)

        controller.bring_to_front(panel)
        self.assertGreater(controller.scene.item_for(panel).zValue(), controller.scene.item_for(balloon).zValue())
        controller.move_behind(panel)
        self.assertLess(controller.scene.item_for(panel).zValue(), controller.scene.item_for(balloon).zValue())
        controller.undo.undo()
        self.assertGreater(controller.scene.item_for(panel).zValue(), controller.scene.item_for(balloon).zValue())
        controller.send_to_back(other_panel)
        self.assertLess(controller.scene.item_for(other_panel).zValue(), controller.scene.item_for(panel).zValue())

    def test_sposta_in_avanti_tra_vignette_e_fumetti_con_undo_redo(self) -> None:
        from models.document import Balloon
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        balloon = Balloon(x=20, y=20, w=40, h=25)
        panel = Panel(x=20, y=20, w=60, h=40)
        controller.add_element(balloon)
        controller.add_element(panel)
        before = controller.scene.item_for(panel).zValue()

        controller.move_forward(panel)

        self.assertGreater(controller.scene.item_for(panel).zValue(), before)
        self.assertGreater(controller.scene.item_for(panel).zValue(), controller.scene.item_for(balloon).zValue())
        controller.undo.undo()
        self.assertAlmostEqual(controller.scene.item_for(panel).zValue(), before)
        controller.undo.redo()
        self.assertGreater(controller.scene.item_for(panel).zValue(), controller.scene.item_for(balloon).zValue())

    def test_sposta_avanti_e_indietro_su_testo_libero_con_undo_redo(self) -> None:
        from models.document import Balloon, TextBox
        from PySide6.QtWidgets import QMenu
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        text = TextBox(x=20, y=20)
        balloon = Balloon(x=30, y=30)
        controller.add_element(text)
        controller.add_element(balloon)
        text_item = controller.scene.item_for(text)
        balloon_item = controller.scene.item_for(balloon)
        context_menu = QMenu()
        controller.populate_context_menu(context_menu, text_item)
        actions = {action.text(): action for action in context_menu.actions()}
        self.assertIn("Sposta in avanti", actions)
        self.assertIn("Sposta dietro", actions)

        self.assertGreater(text_item.zValue(), balloon_item.zValue())
        actions["Sposta dietro"].trigger()
        self.assertLess(text_item.zValue(), balloon_item.zValue())
        controller.undo.undo()
        self.assertGreater(text_item.zValue(), balloon_item.zValue())
        controller.undo.redo()
        self.assertLess(text_item.zValue(), balloon_item.zValue())

        controller.move_forward(text)
        self.assertGreater(text_item.zValue(), balloon_item.zValue())
        controller.undo.undo()
        self.assertLess(text_item.zValue(), balloon_item.zValue())
        controller.undo.redo()
        self.assertGreater(text_item.zValue(), balloon_item.zValue())


class TestObjectGroups(unittest.TestCase):
    """Raggruppamento persistente e modifiche di gruppo annullabili."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_cancellazione_batch_svuota_la_selezione_prima_di_rimuovere_gli_item(self) -> None:
        from models.document import Balloon, TextBox
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        elements = [
            Panel(x=20, y=20, w=60, h=40),
            Balloon(x=30, y=30, w=40, h=25),
            TextBox(x=80, y=30, w=40, h=20),
        ]
        for element in elements:
            controller.add_element(element)
        controller.scene.clearSelection()
        for element in elements:
            controller.scene.item_for(element).setSelected(True)

        selected_counts = []

        def on_selection_changed() -> None:
            selected_counts.append(len(controller.scene.selectedItems()))

        controller.scene.selectionChanged.connect(on_selection_changed)
        controller.delete_selection()
        controller.scene.selectionChanged.disconnect(on_selection_changed)

        self.assertEqual(selected_counts, [0])
        self.assertEqual(controller.page.panels, [])
        self.assertEqual(controller.page.balloons, [])
        self.assertEqual(controller.page.texts, [])
        controller.undo.undo()
        self.assertEqual(len(controller.page.panels), 1)
        self.assertEqual(len(controller.page.balloons), 1)
        self.assertEqual(len(controller.page.texts), 1)

    def test_gruppa_separa_e_persistenza_su_duplicazione_pagina(self) -> None:
        from models.document import Balloon, ElementGroup, TitleStyle
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        panel = Panel(x=20, y=20, w=60, h=40)
        balloon = Balloon(x=30, y=30, w=40, h=25)
        controller.add_element(panel)
        controller.add_element(balloon)
        controller.scene.item_for(panel).setSelected(True)
        controller.scene.item_for(balloon).setSelected(True)

        controller.group_selection()

        self.assertEqual(len(controller.page.groups), 1)
        self.assertEqual(
            set(controller.page.groups[0].members),
            {panel.id, balloon.id},
        )
        controller.undo.undo()
        self.assertEqual(controller.page.groups, [])
        controller.undo.redo()
        duplicate = controller.page.copy()
        duplicate_member_ids = {panel.id for panel in duplicate.panels} | {balloon.id for balloon in duplicate.balloons}
        self.assertEqual(set(duplicate.groups[0].members), duplicate_member_ids)
        duplicate.groups.append(ElementGroup(members=["title", duplicate.panels[0].id]))
        duplicate_copy = duplicate.copy()
        self.assertIn("title", duplicate_copy.groups[-1].members)
        self.assertIn(duplicate_copy.panels[0].id, duplicate_copy.groups[-1].members)
        controller.ungroup_selection()
        self.assertEqual(controller.page.groups, [])
        controller.undo.undo()
        self.assertEqual(len(controller.page.groups), 1)
        self.assertIsInstance(controller.page.title, TitleStyle)
        self.assertIsInstance(ElementGroup.from_dict(controller.page.groups[0].to_dict()), ElementGroup)

    def test_trascinamento_e_cancellazione_del_gruppo_undo_redo(self) -> None:
        from models.document import Balloon
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        panel = Panel(x=20, y=20, w=60, h=40)
        balloon = Balloon(x=30, y=30, w=40, h=25, tail_x=45, tail_y=70)
        controller.add_element(panel)
        controller.add_element(balloon)
        controller.scene.item_for(panel).setSelected(True)
        controller.scene.item_for(balloon).setSelected(True)
        controller.group_selection()

        controller.begin_drag(panel)
        panel_item = controller.scene.item_for(panel)
        panel_item.setPos(panel_item.pos().x() + 5, panel_item.pos().y() + 7)
        panel.x += 5
        panel.y += 7
        balloon_item = controller.scene.item_for(balloon)
        balloon_item.setPos(balloon_item.pos().x() + 5, balloon_item.pos().y() + 7)
        controller.end_drag(panel)
        self.assertAlmostEqual(balloon.x, 35)
        self.assertAlmostEqual(balloon.y, 37)
        controller.undo.undo()
        self.assertAlmostEqual(panel.x, 20)
        self.assertAlmostEqual(balloon.x, 30)

        controller.delete_selection()
        self.assertEqual(controller.page.panels, [])
        self.assertEqual(controller.page.balloons, [])
        controller.undo.undo()
        self.assertEqual(len(controller.page.panels), 1)
        self.assertEqual(len(controller.page.balloons), 1)
        self.assertEqual(len(controller.page.groups), 1)
        controller.undo.redo()
        self.assertEqual(controller.page.panels, [])
        self.assertEqual(controller.page.balloons, [])

    def test_ridimensionamento_da_proprieta_scala_il_gruppo_in_entrambi_gli_assi(self) -> None:
        from models.document import Balloon, ElementGroup, TextBox
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        balloon = Balloon(x=20, y=30, w=40, h=20, tail_x=80, tail_y=90)
        text = TextBox(x=100, y=80, w=50, h=20)
        controller.add_element(balloon)
        controller.add_element(text)
        group = ElementGroup(members=[balloon.id, text.id])
        controller.page.groups.append(group)

        controller.set_property(balloon, "w", 80.0, text="Larghezza", merge=True)
        self.assertAlmostEqual(balloon.w, 80.0)
        self.assertAlmostEqual(text.x, 160.0)
        self.assertAlmostEqual(text.w, 100.0)
        self.assertAlmostEqual(balloon.tail_x, 120.0)
        controller.undo.undo()
        self.assertAlmostEqual(balloon.w, 40.0)
        self.assertAlmostEqual(text.x, 100.0)
        self.assertAlmostEqual(text.w, 50.0)

        controller.set_property(balloon, "h", 40.0, text="Altezza")
        self.assertAlmostEqual(balloon.h, 40.0)
        self.assertAlmostEqual(text.y, 120.0)
        self.assertAlmostEqual(text.h, 40.0)
        controller.undo.undo()
        self.assertAlmostEqual(balloon.h, 20.0)
        self.assertAlmostEqual(text.y, 80.0)
        self.assertAlmostEqual(text.h, 20.0)

    def test_ridimensionamento_da_maniglia_scala_tutto_il_gruppo(self) -> None:
        from models.document import Balloon, ElementGroup, TextBox
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        balloon = Balloon(x=20, y=30, w=40, h=20)
        text = TextBox(x=100, y=80, w=50, h=20)
        controller.add_element(balloon)
        controller.add_element(text)
        controller.page.groups.append(ElementGroup(members=[balloon.id, text.id]))

        controller.begin_drag(balloon, resize_handle="e")
        balloon.w = 80.0
        controller.end_drag(balloon)

        self.assertAlmostEqual(balloon.w, 80.0)
        self.assertAlmostEqual(text.x, 180.0)
        self.assertAlmostEqual(text.w, 100.0)
        controller.undo.undo()
        self.assertAlmostEqual(balloon.w, 40.0)
        self.assertAlmostEqual(text.x, 100.0)
        self.assertAlmostEqual(text.w, 50.0)

    def test_ridimensionamento_lato_vignetta_scala_tutto_il_gruppo(self) -> None:
        from models.document import ElementGroup, TextBox
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        panel = Panel(x=20, y=30, w=40, h=20)
        text = TextBox(x=100, y=80, w=50, h=20)
        controller.add_element(panel)
        controller.add_element(text)
        controller.page.groups.append(ElementGroup(members=[panel.id, text.id]))

        controller.begin_crop(panel, resize_handle="right")
        panel.w = 80.0
        controller.commit_crop(panel)

        self.assertAlmostEqual(panel.w, 80.0)
        self.assertAlmostEqual(text.x, 180.0)
        self.assertAlmostEqual(text.w, 100.0)
        controller.undo.undo()
        self.assertAlmostEqual(panel.w, 40.0)
        self.assertAlmostEqual(text.x, 100.0)
        self.assertAlmostEqual(text.w, 50.0)


class TestPolygon(unittest.TestCase):
    """Vignette poligonali: vertici modificabili con undo."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_vertice_mobile_e_undo(self) -> None:
        from ui.main_window import MainWindow

        w = MainWindow()
        c = w.controller
        p = Panel(x=20, y=20, w=100, h=80)
        c.add_element(p)
        c.select(p)
        c.polygon_from_rect(p)
        self.assertEqual(p.shape, "polygon")
        self.assertEqual(len(p.polygon), 4)
        item = c.scene.item_for(p)
        self.assertEqual(len(item._vertex_handles()), 4)
        # spostamento del vertice con comando annullabile (come il trascinamento)
        before = list(p.polygon)
        c.begin_crop(p)
        item._move_vertex(1, __import__("PySide6.QtCore", fromlist=["QPointF"]).QPointF(98, -2))
        self.assertNotEqual(p.polygon[1], (120.0, 20.0))
        c.commit_crop(p)
        c.undo.undo()
        self.assertEqual(len(p.polygon), 4)
        self.assertEqual(p.polygon[1], before[1])

    def test_altre_vignette_restano_spostabili_dopo_conversione_poligonale(self) -> None:
        from PySide6.QtCore import QPointF
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QGraphicsItem
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        polygon_panel = Panel(x=20, y=20, w=60, h=45)
        movable_panel = Panel(x=100, y=80, w=60, h=45)
        controller.add_element(polygon_panel)
        controller.add_element(movable_panel)
        controller.select(polygon_panel)
        controller.polygon_from_rect(polygon_panel)
        self.assertTrue(controller.crop_mode)

        controller.select(movable_panel)
        self.assertFalse(controller.crop_mode)
        item = controller.scene.item_for(movable_panel)
        self.assertTrue(item.flags() & QGraphicsItem.ItemIsMovable)
        controller.begin_drag(movable_panel)
        item._move_start = (item.pos().x(), item.pos().y())
        item.setPos(item.pos() + QPointF(5, 7))
        item._commit_move()
        self.assertAlmostEqual(movable_panel.x, 105)
        self.assertAlmostEqual(movable_panel.y, 87)

        event = QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier)
        window.view.keyPressEvent(event)
        self.assertEqual(movable_panel.x, 106)

    def test_conversione_poligono_rettangolo_ripristina_spostamento_e_cancellazione(self) -> None:
        from PySide6.QtCore import QPointF
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        panel = Panel(x=25, y=35, w=70, h=55)
        controller.add_element(panel)
        controller.select(panel)
        controller.polygon_from_rect(panel)
        self.assertTrue(controller.crop_mode)

        panel.polygon[1] = (panel.polygon[1][0] + 8, panel.polygon[1][1] + 5)
        controller.panel_to_rect(panel)

        item = controller.scene.item_for(panel)
        self.assertFalse(controller.crop_mode)
        self.assertFalse(item.crop_mode)
        initial = (panel.x, panel.y)
        controller.begin_drag(panel)
        item._move_start = (item.pos().x(), item.pos().y())
        item.setPos(item.pos() + QPointF(12, 9))
        item._commit_move()
        self.assertAlmostEqual(panel.x, initial[0] + 12)
        self.assertAlmostEqual(panel.y, initial[1] + 9)

        controller.select(panel)
        controller.delete_selection()
        self.assertNotIn(panel, controller.page.panels)
        self.assertIsNone(controller.scene.item_for(panel))
        self.assertIsNone(controller.selection)

        controller.undo.undo()
        self.assertIn(panel, controller.page.panels)
        self.assertIsNotNone(controller.scene.item_for(panel))

    def test_vignetta_poligonale_deformata_si_sposta_con_tutti_i_vertici(self) -> None:
        from PySide6.QtCore import QPointF
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        panel = Panel(x=25, y=35, w=70, h=55)
        controller.add_element(panel)
        controller.select(panel)
        controller.polygon_from_rect(panel)
        panel.polygon[1] = (panel.polygon[1][0] + 8, panel.polygon[1][1] + 5)
        controller.set_crop_mode(False)

        item = controller.scene.item_for(panel)
        original_points = list(panel.polygon)
        controller.begin_drag(panel)
        item._move_start = (item.pos().x(), item.pos().y())
        item.setPos(item.pos() + QPointF(-11, 14))
        item._commit_move()

        self.assertEqual(
            panel.polygon,
            [(x - 11, y + 14) for x, y in original_points],
        )
        self.assertAlmostEqual(item.pos().x(), panel.bounds().x)
        self.assertAlmostEqual(item.pos().y(), panel.bounds().y)

    def test_vignetta_bloccata_non_si_ridimensiona_in_modalita_ritaglio(self) -> None:
        from PySide6.QtCore import QPointF
        from ui.scene import PageScene

        doc = ComicDocument()
        scene = PageScene(None)
        scene.set_page(doc, doc.pages[0])
        panel = Panel(x=20, y=30, w=60, h=40, locked=True)
        item = scene.add_panel_item(panel)
        item.set_crop_mode(True)
        before = (panel.x, panel.y, panel.w, panel.h)
        edge_press = _FakePanelMouse(
            QPointF(panel.w, panel.h / 2),
            QPointF(panel.x + panel.w, panel.y + panel.h / 2),
        )

        item.mousePressEvent(edge_press)

        self.assertIsNone(item._crop_drag)
        self.assertEqual((panel.x, panel.y, panel.w, panel.h), before)

    def test_cursore_maniglia_vignetta_aperto_al_rilascio_chiuso_mentre_trascina(self) -> None:
        from PySide6.QtCore import QPointF, Qt
        from ui.scene import PageScene
        from ui.items import _hand_cursor

        doc = ComicDocument()
        scene = PageScene(None)
        scene.set_page(doc, doc.pages[0])
        panel = Panel(x=20, y=30, w=60, h=40)
        item = scene.add_panel_item(panel)
        item.set_crop_mode(True)
        local_handle = QPointF(panel.w, panel.h / 2)
        scene_handle = QPointF(panel.x + panel.w, panel.y + panel.h / 2)

        item._update_handle_cursor(local_handle)
        self.assertTrue(_cursor_is_blue_hand(item.cursor()))
        item.mousePressEvent(_FakePanelMouse(local_handle, scene_handle))
        self.assertEqual(item.cursor().pixmap().toImage(), _hand_cursor(True).pixmap().toImage())
        item.mouseReleaseEvent(_FakePanelMouse(local_handle, scene_handle))
        self.assertEqual(item.cursor().pixmap().toImage(), _hand_cursor().pixmap().toImage())

        body = QPointF(panel.w / 2, panel.h / 2)
        item._update_handle_cursor(body)
        self.assertEqual(item.cursor().shape(), Qt.CrossCursor)

    def test_maniglie_laterali_vignetta_inclinata_ridimensionano_in_entrambi_i_lati(self) -> None:
        from PySide6.QtCore import QPointF
        from ui.scene import PageScene

        for edge, delta in (("left", -8.0), ("right", 8.0)):
            with self.subTest(edge=edge):
                doc = ComicDocument()
                scene = PageScene(None)
                scene.set_page(doc, doc.pages[0])
                scene.snap_enabled = False
                panel = Panel(x=20, y=30, w=60, h=40, skew_top_mm=12, skew_bottom_mm=-8)
                item = scene.add_panel_item(panel)
                item.set_crop_mode(True)
                bounds = panel.bounds()
                grip = dict(item._grip_rects())[edge].center()
                start = QPointF(bounds.x + grip.x(), bounds.y + grip.y())

                self.assertTrue(item.shape().contains(grip))
                self.assertEqual(item._edge_at(grip), edge)
                item.mousePressEvent(_FakePanelMouse(grip, start))
                item.mouseMoveEvent(_FakePanelMouse(grip, start + QPointF(delta, 0)))
                item.mouseReleaseEvent(_FakePanelMouse(grip, start + QPointF(delta, 0)))

                self.assertAlmostEqual(panel.w, 60 + abs(delta))

    def test_maniglie_vertici_disegnate_sui_vertici_della_vignetta(self) -> None:
        from PySide6.QtGui import QImage, QPainter
        from ui.scene import PageScene

        doc = ComicDocument()
        scene = PageScene(None)
        scene.set_page(doc, doc.pages[0])
        points = [(50.0, 40.0), (110.0, 48.0), (100.0, 100.0), (45.0, 90.0)]
        panel = Panel(shape="polygon", polygon=points, border_pt=0)
        item = scene.add_panel_item(panel)
        item.set_crop_mode(True)
        image = QImage(160, 140, QImage.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        painter = QPainter(image)
        bounds = panel.bounds()
        painter.translate(bounds.x, bounds.y)
        item.paint(painter, None)
        painter.end()

        for x, y in points:
            with self.subTest(vertex=(x, y)):
                color = image.pixelColor(round(x), round(y))
                self.assertGreater(color.red(), 220)
                self.assertLess(color.green(), 100)
                self.assertLess(color.blue(), 100)

    def test_maniglie_vignetta_selezionata_visibili_fuori_da_modalita_ritaglio(self) -> None:
        from PySide6.QtGui import QImage, QPainter
        from ui.scene import PageScene

        doc = ComicDocument()
        scene = PageScene(None)
        scene.set_page(doc, doc.pages[0])
        panel = Panel(x=30, y=25, w=60, h=40, border_pt=0)
        item = scene.add_panel_item(panel)
        item.setSelected(True)
        image = QImage(120, 90, QImage.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        painter = QPainter(image)
        painter.translate(panel.x, panel.y)
        item.paint(painter, None)
        painter.end()

        handle = image.pixelColor(round(panel.x + panel.w), round(panel.y + panel.h / 2))
        self.assertGreater(handle.red(), 180)
        self.assertGreater(handle.green(), 130)
        self.assertLess(handle.blue(), 100)

    def test_ridimensionamento_agisce_solo_sulla_vignetta_agganciata(self) -> None:
        from PySide6.QtCore import QPointF
        from ui.scene import PageScene

        doc = ComicDocument()
        scene = PageScene(None)
        scene.set_page(doc, doc.pages[0])
        first = Panel(x=20, y=30, w=60, h=40)
        second = Panel(x=150, y=30, w=60, h=40)
        first_item = scene.add_panel_item(first)
        second_item = scene.add_panel_item(second)
        first_item.setSelected(True)
        second_item.setSelected(True)
        second_before = (second.x, second.y, second.w, second.h)
        handle = QPointF(first.w, first.h / 2)
        start = QPointF(first.x + first.w, first.y + first.h / 2)
        first_item.mousePressEvent(_FakePanelMouse(handle, start))
        first_item.mouseMoveEvent(_FakePanelMouse(handle, start + QPointF(12, 0)))
        first_item.mouseReleaseEvent(_FakePanelMouse(handle, start + QPointF(12, 0)))

        self.assertAlmostEqual(first.w, 72)
        self.assertEqual((second.x, second.y, second.w, second.h), second_before)

    def test_maniglia_lato_vignetta_segue_spostamento_assoluto_del_mouse(self) -> None:
        from PySide6.QtCore import QPointF
        from ui.scene import PageScene

        for edge, direction in (
            ("right", QPointF(1, 0)),
            ("left", QPointF(1, 0)),
            ("bottom", QPointF(0, 1)),
            ("top", QPointF(0, 1)),
        ):
            with self.subTest(edge=edge):
                doc = ComicDocument()
                scene = PageScene(None)
                scene.set_page(doc, doc.pages[0])
                scene.snap_enabled = False
                panel = Panel(x=20, y=30, w=60, h=40)
                item = scene.add_panel_item(panel)
                item.setSelected(True)
                local_handle = {
                    "right": QPointF(panel.w, panel.h / 2),
                    "left": QPointF(0, panel.h / 2),
                    "bottom": QPointF(panel.w / 2, panel.h),
                    "top": QPointF(panel.w / 2, 0),
                }[edge]
                start = QPointF(panel.x + local_handle.x(), panel.y + local_handle.y())
                item.mousePressEvent(_FakePanelMouse(local_handle, start))

                for delta in (4, 8, 12, 16):
                    cursor = start + direction * delta
                    item.mouseMoveEvent(_FakePanelMouse(local_handle, cursor))
                    if edge in ("right", "left"):
                        actual_edge = panel.x + panel.w if edge == "right" else panel.x
                        self.assertAlmostEqual(actual_edge, cursor.x())
                        self.assertAlmostEqual(panel.w, 60 + (delta if edge == "right" else -delta))
                    else:
                        actual_edge = panel.y + panel.h if edge == "bottom" else panel.y
                        self.assertAlmostEqual(actual_edge, cursor.y())
                        self.assertAlmostEqual(panel.h, 40 + (delta if edge == "bottom" else -delta))

                cursor = start + direction * 16
                item.mouseReleaseEvent(_FakePanelMouse(local_handle, cursor))

    def test_aggiungi_rimuovi_vertice(self) -> None:
        from ui.main_window import MainWindow

        w = MainWindow()
        c = w.controller
        p = Panel(x=10, y=10, w=50, h=50)
        c.add_element(p)
        c.select(p)
        c.polygon_from_rect(p)
        c.add_vertex(p, 35, 70)
        self.assertEqual(len(p.polygon), 5)
        c.remove_vertex(p, 2)
        self.assertEqual(len(p.polygon), 4)


class TestColorAndEstimates(unittest.TestCase):
    """Conversioni colore con profili ICC e stime di esportazione."""

    def test_profili_disponibili(self) -> None:
        from core import color

        profiles = color.discover_profiles()
        self.assertTrue(profiles, "nessun profilo ICC trovato sul sistema")
        kinds = {p.kind for p in profiles}
        self.assertTrue(kinds & {"rgb", "cmyk", "gray"})

    def test_round_trip_cmyk(self) -> None:
        from core import color

        if not color.profiles_by_kind("cmyk"):
            self.skipTest("nessun profilo CMYK disponibile")
        arr = np.full((4, 4, 3), (200, 60, 60), dtype=np.uint8)
        cmyk = color.convert_rgb(arr, "cmyk")
        self.assertEqual(cmyk.shape[2], 4)
        back = color.cmyk_to_rgb(cmyk)
        # la conversione CMYK→RGB resta vicina al colore di partenza
        # tolleranza ampia: la stampa su carta patinata riduce i colori vivi
        for i, (got, want) in enumerate(zip(back[0, 0], (200, 60, 60))):
            self.assertLess(abs(int(got) - want), 70, f"canale {i}: {got} vs {want}")

    def test_naive_fallback(self) -> None:
        from core import color

        arr = np.full((2, 2, 3), (0, 0, 0), dtype=np.uint8)
        cmyk = color.rgb_to_cmyk_naive(arr)
        self.assertEqual(cmyk[0, 0].tolist(), [0, 0, 0, 255])

    def test_stime_crescono_con_dpi(self) -> None:
        from export.pdf_export import PdfOptions, estimate_pdf_size, estimate_time_seconds

        doc = ComicDocument()
        panel = Panel(
            x=10,
            y=10,
            w=100,
            h=100,
            photo=PhotoState(path=str(ROOT / "examples" / "foto_prova.jpg"), src_w=1800, src_h=2400),
        )
        doc.pages[0].panels.append(panel)
        size300 = estimate_pdf_size(doc, PdfOptions(dpi=300), [0])
        size600 = estimate_pdf_size(doc, PdfOptions(dpi=600), [0])
        self.assertGreater(size600, size300 * 2)
        t300 = estimate_time_seconds(doc, PdfOptions(dpi=300), [0])
        t600 = estimate_time_seconds(doc, PdfOptions(dpi=600), [0])
        self.assertGreater(t600, t300)


if __name__ == "__main__":
    unittest.main(verbosity=2)
