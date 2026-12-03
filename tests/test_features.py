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

from core.templates import TemplateLibrary, apply_template_to_page, template_from_page, template_sort_key
from core.effect_presets import EffectPresetLibrary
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


class TestEffectPresetLibrary(unittest.TestCase):
    """Configurazioni effetti utente persistenti e riutilizzabili."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_save_reload_overwrite_and_remove(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "effect_presets.json"
            library = EffectPresetLibrary(path)
            params = {
                "effect_id": "cartoon",
                "intensity": 0.63,
                "colors": 7,
                "render_dpi": 300.0,
            }
            library.save("Mio fumetto", params)
            self.assertEqual(library.names(), ["Mio fumetto"])

            restored = EffectPresetLibrary(path)
            saved = restored.get("mio FUMETTO")
            self.assertIsNotNone(saved)
            self.assertEqual(saved["effect_id"], "cartoon")
            self.assertEqual(saved["intensity"], 0.63)
            self.assertEqual(saved["colors"], 7)
            self.assertEqual(saved["render_dpi"], 0.0)
            with self.assertRaises(ValueError):
                restored.save("MIO FUMETTO", params)

            restored.save("MIO FUMETTO", {"effect_id": "ink", "mono": "bw"}, overwrite=True)
            self.assertEqual(restored.get("Mio fumetto")["effect_id"], "ink")
            restored.remove("mio fumetto")
            self.assertEqual(EffectPresetLibrary(path).names(), [])

    def test_rejects_invalid_effect_parameters(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            library = EffectPresetLibrary(Path(temp_dir) / "effect_presets.json")
            with self.assertRaises(ValueError):
                library.save("Parametri errati", {"mono": "colore inventato"})

    def test_effect_preset_order_is_persisted_and_repairs_outdated_settings(self) -> None:
        from PySide6.QtCore import QSettings
        from ui.effect_preset_order import (
            PANEL_PRESET_ORDER,
            effect_preset_order,
            save_effect_preset_order,
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            settings = QSettings(str(Path(temp_dir) / "settings.ini"), QSettings.Format.IniFormat)
            settings.setValue("editor/effect_preset_order", ["Sin City", "Sin City", "Removed preset"])

            repaired = effect_preset_order(settings)
            self.assertEqual(repaired[0], "Sin City")
            self.assertEqual(repaired[1:], [name for name in PANEL_PRESET_ORDER if name != "Sin City"])

            expected = list(reversed(PANEL_PRESET_ORDER))
            save_effect_preset_order(expected, settings)
            self.assertEqual(effect_preset_order(settings), expected)

            with self.assertRaises(ValueError):
                save_effect_preset_order(expected[:-1], settings)

    def test_order_dialog_reorders_effect_preset_buttons(self) -> None:
        from PySide6.QtWidgets import QDialog, QListWidget, QPushButton
        from ui.effect_preset_order import PANEL_PRESET_ORDER
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        panel = window.effects
        selected_panel = Panel(photo=PhotoState(path="immagine-di-test.png"))
        window.controller.selection = selected_panel
        panel.show_element(selected_panel)
        saved_orders = []
        expected = list(PANEL_PRESET_ORDER)
        expected[0], expected[1] = expected[1], expected[0]

        def move_and_accept(dialog) -> int:
            preset_list = dialog.findChild(QListWidget, "effectPresetOrderList")
            dialog.findChild(QPushButton, "movePresetDown").click()
            dialog.accept()
            return QDialog.DialogCode.Accepted if preset_list.count() else QDialog.DialogCode.Rejected

        from unittest.mock import patch

        with (
            patch("ui.effect_preset_order.effect_preset_order", return_value=list(PANEL_PRESET_ORDER)),
            patch("ui.effect_preset_order.save_effect_preset_order", side_effect=saved_orders.append),
            patch("ui.effects_panel.effect_preset_order", return_value=expected),
            patch.object(QDialog, "exec", new=move_and_accept),
        ):
            window.edit_effect_preset_order()
        self.app.processEvents()

        self.assertEqual(saved_orders, [expected])
        actual_order = []
        for index in range(panel.body.count()):
            row = panel.body.itemAt(index).widget()
            if row is not None and row.layout() is not None:
                for item_index in range(row.layout().count()):
                    button = row.layout().itemAt(item_index).widget()
                    if button is not None and button.property("effectPresetName"):
                        actual_order.append(button.property("effectPresetName"))
        self.assertEqual(
            expected,
            actual_order,
        )

    def test_pannello_mostra_azioni_configurazioni_personalizzate(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QPushButton, QScrollArea
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        panel = Panel(photo=PhotoState(path="immagine-di-test.png"))
        window.effects.show_element(panel)
        window.resize(900, 600)
        window.show()
        self.app.processEvents()

        self.assertIsNotNone(window.effects.custom_presets)
        button_labels = {button.text() for button in window.effects.findChildren(QPushButton)}
        self.assertIn("Salva configurazione corrente…", button_labels)
        self.assertIn("Applica", button_labels)
        self.assertIn("Elimina", button_labels)
        scroll = window.effects.findChild(QScrollArea)
        self.assertIsNotNone(scroll)
        self.assertTrue(scroll.widgetResizable())
        self.assertEqual(scroll.horizontalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)

    def test_controlli_effetto_si_abilitano_in_base_all_effetto_e_al_colore(self) -> None:
        from PySide6.QtWidgets import QComboBox
        from ui.controller import EditorController
        from ui.effects_panel import EffectsPanel

        controller = EditorController(ComicDocument())
        panel = Panel(photo=PhotoState(path="immagine-di-test.png"))
        controller.page.panels.append(panel)
        effects = EffectsPanel(controller)
        effects.show_element(panel)
        rows = {row.label.text(): row for row in effects._rows}
        effect_combo = effects.findChild(QComboBox, "effectSelection")
        mono_combo = effects.findChild(QComboBox, "effectColorMode")
        self.assertIsNotNone(effect_combo)
        self.assertIsNotNone(mono_combo)

        effect_combo.setCurrentIndex(effect_combo.findData("cartoon"))
        self.assertTrue(rows["Intensità"].isEnabled())
        self.assertTrue(rows["Spessore bordi"].isEnabled())
        self.assertFalse(rows["Soglia"].isEnabled())
        self.assertAlmostEqual(rows["Spessore bordi"].spin.minimum(), 0.1)
        self.assertAlmostEqual(rows["Spessore bordi"].spin.maximum(), 12.0)
        self.assertAlmostEqual(rows["Soglia"].spin.minimum(), 0.1)
        self.assertAlmostEqual(rows["Soglia"].spin.maximum(), 1.0)
        self.assertFalse(rows["Retino (LPI)"].isEnabled())
        self.assertFalse(rows["Soglia"].spin.isEnabled())
        self.assertFalse(rows["Soglia"].slider.isEnabled())
        self.assertIn("QDoubleSpinBox:disabled", rows["Soglia"].spin.styleSheet())
        self.assertIn("QSlider::handle:horizontal", rows["Soglia"].slider.styleSheet())
        self.assertIn("QSlider::sub-page:horizontal:disabled { background-color: #aeb2b7; }", rows["Soglia"].slider.styleSheet())
        self.assertIn("QSlider::add-page:horizontal", rows["Soglia"].slider.styleSheet())
        self.assertEqual(rows["Intensità"].spin.styleSheet(), "")
        self.assertEqual(rows["Intensità"].slider.styleSheet(), "")

        effect_combo.setCurrentIndex(effect_combo.findData("noir"))
        self.assertTrue(rows["Soglia"].isEnabled())
        self.assertTrue(rows["Raggio sfocature"].isEnabled())
        self.assertFalse(rows["Numero colori"].isEnabled())
        self.assertFalse(mono_combo.isEnabled())

        effect_combo.setCurrentIndex(effect_combo.findData("halftone"))
        mono_combo.setCurrentIndex(mono_combo.findData("bw"))
        self.assertFalse(rows["Numero colori"].isEnabled())
        self.assertFalse(rows["Saturazione"].isEnabled())
        mono_combo.setCurrentIndex(mono_combo.findData("color"))
        self.assertTrue(rows["Numero colori"].isEnabled())
        self.assertTrue(rows["Saturazione"].isEnabled())
        self.assertEqual(rows["Numero colori"].slider.styleSheet(), "")

    def test_pannelli_proprieta_ed_effetti_restano_selezionabili_in_tab(self) -> None:
        from unittest.mock import patch
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDockWidget, QTabWidget
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        dock = window.findChild(QDockWidget, "dock_inspector")
        tabs = window.findChild(QTabWidget, "right_panel_tabs")
        self.assertIsNotNone(dock)
        self.assertIsNotNone(tabs)
        self.assertEqual(window.dockWidgetArea(dock), Qt.RightDockWidgetArea)
        self.assertGreaterEqual(dock.minimumWidth(), 360)
        self.assertEqual(
            [tabs.tabText(i) for i in range(tabs.count())],
            ["Proprietà", "Effetti", "Linee cinetiche", "Stickers"],
        )
        self.assertIs(tabs.currentWidget(), window.properties)

        panel = Panel(photo=PhotoState(path="immagine-di-test.png"))
        with patch.object(dock, "raise_") as raise_dock:
            window._on_selection(panel)
        raise_dock.assert_not_called()
        self.assertIs(tabs.currentWidget(), window.properties)

        window.show_effects_panel()
        self.assertIs(tabs.currentWidget(), window.effects)

    def test_pannello_effetti_viene_creato_solo_quando_aperto(self) -> None:
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        tabs = window.right_panel_tabs

        self.assertIsNone(window._effects_panel)
        self.assertIs(tabs.widget(1), window._effects_placeholder)
        self.assertEqual(tabs.tabText(1), "Effetti")

        tabs.setCurrentWidget(window._effects_placeholder)
        self.app.processEvents()

        self.assertIsNotNone(window._effects_panel)
        self.assertIs(tabs.currentWidget(), window._effects_panel)
        self.assertEqual(tabs.widget(1), window._effects_panel)
        self.assertEqual(tabs.tabText(1), "Effetti")

    def test_menu_preset_non_crea_il_pannello_effetti(self) -> None:
        from unittest.mock import patch
        from ui.effect_preset_order import PANEL_PRESET_ORDER
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        expected = list(reversed(PANEL_PRESET_ORDER))

        self.assertIsNone(window._effects_panel)
        with patch("ui.effect_preset_order.effect_preset_order", return_value=expected):
            window._populate_effect_preset_menu()

        self.assertIsNone(window._effects_panel)
        self.assertTrue(window._effect_presets_populated)
        preset_names = [
            action.text().removeprefix("Preset: ")
            for action in window.effect_menu.actions()
            if action.text().startswith("Preset: ")
        ]
        self.assertEqual(preset_names[: len(expected)], expected)

    def test_pannello_sinistro_ha_schede_strumenti_e_pagine_livelli(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDockWidget, QTabWidget
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        dock = window.findChild(QDockWidget, "dock_tools")
        tabs = window.findChild(QTabWidget, "left_panel_tabs")

        self.assertIsNotNone(dock)
        self.assertIsNotNone(tabs)
        self.assertEqual(window.dockWidgetArea(dock), Qt.LeftDockWidgetArea)
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())], ["Strumenti", "Pagine e livelli"])
        self.assertIs(tabs.widget(0), window.tools_panel)
        self.assertIs(tabs.currentWidget(), window.tools_panel)
        self.assertIs(window.pages_panel.parentWidget(), tabs.widget(1))
        self.assertIs(window.layers_panel.parentWidget(), tabs.widget(1))


class TestPhotoDialogDirectory(unittest.TestCase):
    """La scelta della foto parte dalla Home e poi ricorda l'ultima cartella."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_photo_dialog_starts_home_then_uses_last_selected_folder(self) -> None:
        from unittest.mock import patch
        from ui.controller import EditorController

        controller = EditorController(ComicDocument())
        panel = Panel()
        home = Path.home()
        selected_dir = Path(tempfile.gettempdir()) / "fumetto-foto-test"
        selected_paths = [str(selected_dir / "prima.png"), str(selected_dir / "seconda.png")]
        calls: list[str] = []

        def choose_file(_parent, _title, directory, _filter, **_kwargs):
            calls.append(directory)
            return selected_paths[len(calls) - 1], "Immagini"

        with (
            patch("ui.controller.QFileDialog.getOpenFileName", side_effect=choose_file),
            patch.object(controller, "set_panel_photo") as set_photo,
        ):
            controller.choose_photo_for(panel)
            controller.choose_photo_for(panel)

        self.assertEqual(calls, [str(home), str(selected_dir)])
        self.assertEqual(set_photo.call_count, 2)

    def test_background_dialog_shares_last_photo_folder(self) -> None:
        from unittest.mock import patch, MagicMock
        from ui.controller import EditorController
        from ui.properties import PropertiesPanel

        controller = EditorController(ComicDocument())
        chosen_dir = Path(tempfile.gettempdir()) / "sfondo-test"
        controller.last_photo_dir = str(chosen_dir)
        properties = PropertiesPanel(controller)
        calls: list[str] = []

        # Mock QFileDialog.getOpenFileName static method to capture the directory argument
        def mock_get_open_file_name(parent, title, directory, filter=""):
            calls.append(directory)
            return ("", "")  # Empty path simulates user cancellation

        with patch("ui.properties.QFileDialog.getOpenFileName", mock_get_open_file_name):
            properties._choose_page_background_image("")

        self.assertEqual(calls, [str(chosen_dir)])

    def test_selected_background_updates_shared_photo_folder(self) -> None:
        from unittest.mock import patch
        from ui.controller import EditorController

        controller = EditorController(ComicDocument())
        selected_path = Path(tempfile.gettempdir()) / "sfondi" / "pagina.png"
        with patch("ui.controller.imageio.image_size", return_value=(800, 600)):
            controller.set_page_background_image(str(selected_path))

        self.assertEqual(controller.last_photo_dir, str(selected_path.parent))


class TestPageSelectionOutline(unittest.TestCase):
    """Il contorno pagina si ridisegna subito e resta vicino al bordo."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_selection_change_requests_scene_redraw(self) -> None:
        from unittest.mock import patch
        from ui.controller import EditorController

        controller = EditorController(ComicDocument())
        with patch.object(controller.scene, "update") as scene_update:
            controller._on_selection_changed()

        scene_update.assert_called_once_with()

    def test_page_outline_uses_one_pixel_inset_and_stroke(self) -> None:
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QImage, QPainter
        from ui.controller import EditorController

        controller = EditorController(ComicDocument())
        controller.load_page(0)
        scene = controller.scene
        width, height = scene.page.settings.size()
        image = QImage(round(width + 4), round(height + 4), QImage.Format_RGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        scene.drawForeground(painter, QRectF(0, 0, width + 4, height + 4))
        painter.end()

        edge_pixel = image.pixelColor(1, 2)
        outside_pixel = image.pixelColor(0, 2)
        self.assertGreater(edge_pixel.blue(), edge_pixel.red())
        self.assertEqual(outside_pixel, QColor("white"))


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

    def test_icona_applicazione_usa_immagine_fornita(self) -> None:
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QMainWindow
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        self.assertIsInstance(window, QMainWindow)
        icon = window.windowIcon()
        self.assertFalse(icon.isNull())
        self.assertFalse(icon.pixmap(QSize(64, 64)).isNull())

    def test_finestra_principale_mantiene_ridimensionamento(self) -> None:
        from PySide6.QtCore import Qt
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        flags = window.windowFlags()
        self.assertTrue(flags & Qt.WindowType.WindowMinimizeButtonHint)
        self.assertTrue(flags & Qt.WindowType.WindowMaximizeButtonHint)
        self.assertTrue(flags & Qt.WindowType.WindowCloseButtonHint)
        self.assertLessEqual(window.minimumHeight(), 600)
        window.showMaximized()
        self.app.processEvents()
        self.assertTrue(window.isMaximized())
        self.assertFalse(window.isFullScreen())
        self.assertTrue(window.statusBar().isSizeGripEnabled())
        self.assertGreater(window.maximumWidth(), window.minimumWidth())
        self.assertTrue(self.app.primaryScreen().availableGeometry().contains(window.frameGeometry()))
        window.showNormal()
        self.app.processEvents()
        self.assertFalse(window.isMaximized())

    def test_predefiniti_presenti(self) -> None:
        names = [t.name for t in self.lib.all()]
        self.assertEqual(len(names), 23)
        self.assertTrue(any("splash" in n.lower() for n in names))
        classic = sorted(
            (template for template in self.lib.all() if template.name.startswith("Classico ")),
            key=template_sort_key,
        )
        self.assertEqual([template.name for template in classic], [f"Classico {index}" for index in range(1, 10)])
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
            "Classico 5",
            "Classico 6",
            "Classico 7",
            "Classico 8",
            "Classico 9",
            "Oblique x3",
            "Obliquo x4",
        ):
            self.assertIn(name, names)

    def test_template_ordinati_alfabeticamente_nelle_interfacce(self) -> None:
        from ui.main_window import MainWindow
        from ui.template_dialogs import TemplateManagerDialog

        page = Page()
        for name in ("Zeta layout", "Alfa layout"):
            self.lib.add(template_from_page(page, name))

        expected = [template.name for template in sorted(self.lib.all(), key=template_sort_key)]
        manager = TemplateManagerDialog(self.lib)
        manager_names = [
            manager.list.item(index).text() for index in range(manager.list.count())
        ]
        self.assertEqual(manager_names, expected)

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        window.controller.templates = lambda: self.lib
        window.tools_panel.reload_templates()
        window._rebuild_template_menu()
        combo_names = [
            window.tools_panel.templates.itemText(index).removeprefix("★ ")
            for index in range(window.tools_panel.templates.count())
        ]
        self.assertEqual(combo_names, expected)
        menu_names = [
            action.text().removeprefix("★ ")
            for action in window.template_menu.actions()
            if not action.isSeparator() and action not in (window.act_save_template, window.act_manage_templates)
        ]
        self.assertEqual(menu_names, expected)

    def test_anteprima_template_si_aggiorna_al_passaggio_del_mouse(self) -> None:
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        window.controller.templates = lambda: self.lib
        window.tools_panel.reload_templates()
        window.show()
        self.app.processEvents()

        selector = window.tools_panel.templates
        selector.template_hovered.emit(0)
        self.app.processEvents()

        preview = window.tools_panel._template_preview
        self.assertTrue(preview.isVisible())
        self.assertEqual(window.tools_panel._template_preview_name.text(), selector.itemText(0))
        self.assertFalse(window.tools_panel._template_preview_image.pixmap().isNull())
        selector.popup_hidden.emit()
        self.assertFalse(preview.isVisible())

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

    def test_sblocco_da_proprieta_si_applica_a_tutti_gli_oggetti_selezionati(self) -> None:
        from PySide6.QtWidgets import QCheckBox

        from ui.controller import EditorController
        from ui.properties import PropertiesPanel

        controller = EditorController()
        first = Panel(x=20, y=20, w=40, h=30, locked=True)
        second = Panel(x=80, y=20, w=40, h=30, locked=True)
        controller.add_element(first)
        controller.add_element(second)
        controller.scene.item_for(first).setSelected(True)
        controller.scene.item_for(second).setSelected(True)

        properties = PropertiesPanel(controller)
        properties.show_element(first)
        lock_box = next(
            box for box in properties.findChildren(QCheckBox) if box.text() == "Vignetta bloccata"
        )
        lock_box.click()

        self.assertFalse(first.locked)
        self.assertFalse(second.locked)
        controller.undo.undo()
        self.assertTrue(first.locked)
        self.assertTrue(second.locked)
        controller.undo.redo()
        self.assertFalse(first.locked)
        self.assertFalse(second.locked)

    def test_azione_sblocca_tutti_gli_elementi_bloccati_selezionati(self) -> None:
        from ui.main_window import MainWindow

        doc = ComicDocument()
        panels = [
            Panel(x=20 + index * 50, y=20, w=40, h=30, locked=True)
            for index in range(3)
        ]
        doc.pages[0].panels.extend(panels)
        window = MainWindow(doc)

        for panel in panels:
            window.controller.scene.item_for(panel).setSelected(True)
        self.assertEqual(len(window.controller.selected_elements()), len(panels))

        window.act_lock.trigger()

        self.assertTrue(all(not panel.locked for panel in panels))
        window.controller.undo.undo()
        self.assertTrue(all(panel.locked for panel in panels))
        window.controller.undo.redo()
        self.assertTrue(all(not panel.locked for panel in panels))

    def test_tema_scuro_migliora_contrasto_dei_pulsanti(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QImage
        from PySide6.QtWidgets import QPushButton, QToolBar, QToolButton

        from ui.main_window import (
            ALIGNMENT_COMMANDS,
            ANCHOR_ALIGNMENT_COMMANDS,
            SPACING_COMMANDS,
            MainWindow,
        )

        window = MainWindow()
        window.show()
        self.app.processEvents()
        window.apply_theme("dark")
        guide_button = window.tools_panel.guide_buttons["show_grid"]
        self.assertEqual(guide_button.objectName(), "guideToggle")
        snap_button = window.tools_panel.snap_button
        self.assertEqual(snap_button.text(), "Snap")
        self.assertEqual(snap_button.objectName(), "guideToggle")
        guide_button.resize(72, 32)
        guide_button.show()
        snap_button.resize(72, 32)
        snap_button.show()

        def button_sample(button: QToolButton, checked: bool):
            button.setChecked(checked)
            self.app.processEvents()
            image = QImage(button.size(), QImage.Format_ARGB32)
            image.fill(QColor(0, 0, 0, 0))
            button.render(image)
            return image.pixelColor(5, image.height() // 2)

        inactive_color = button_sample(guide_button, False)
        active_color = button_sample(guide_button, True)
        self.assertNotEqual(active_color, inactive_color)
        self.assertGreater(active_color.blue(), active_color.red())
        snap_active_color = button_sample(snap_button, True)
        self.assertLessEqual(
            max(
                abs(active_color.red() - snap_active_color.red()),
                abs(active_color.green() - snap_active_color.green()),
                abs(active_color.blue() - snap_active_color.blue()),
            ),
            1,
        )
        toolbar = window.findChild(QToolBar, "toolbar_main")
        for action in (window.act_undo, window.act_redo, window.act_print):
            button = toolbar.widgetForAction(action)
            self.assertIsInstance(button, QToolButton)
            self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonIconOnly)
        for action in (window.act_undo, window.act_redo):
            icon = action.icon().pixmap(24, 24).toImage()
            self.assertTrue(
                any(
                    (color := icon.pixelColor(x, y)).alpha() > 0
                    and color.red() > 220
                    and color.green() > 220
                    and color.blue() > 220
                    for y in range(icon.height())
                    for x in range(icon.width())
                )
            )
        align_toolbar = window.findChild(QToolBar, "toolbar_alignment")
        self.assertGreater(align_toolbar.geometry().top(), toolbar.geometry().bottom())
        for mode, _label, _glyph in ALIGNMENT_COMMANDS:
            button = align_toolbar.widgetForAction(window.align_actions[mode])
            self.assertIsInstance(button, QToolButton)
            self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonIconOnly)
            self.assertEqual(button.height(), 32)
        for mode, _label, _glyph in ANCHOR_ALIGNMENT_COMMANDS:
            button = align_toolbar.widgetForAction(window.anchor_align_actions[mode])
            self.assertIsInstance(button, QToolButton)
            self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonIconOnly)
            self.assertEqual(button.height(), 32)
        for axis, _label, _glyph in SPACING_COMMANDS:
            button = align_toolbar.widgetForAction(window.spacing_actions[axis])
            self.assertIsInstance(button, QToolButton)
            self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonIconOnly)
            self.assertEqual(button.height(), 32)
        self.assertIs(window.font_combo.parentWidget(), toolbar)
        self.assertIs(window.font_size_spin.parentWidget(), toolbar)
        toolbar_actions = toolbar.actions()
        combo_action = next(action for action in toolbar_actions if toolbar.widgetForAction(action) is window.font_combo)
        self.assertLess(toolbar_actions.index(combo_action), toolbar_actions.index(window.font_toolbar_widget_actions["size"]))
        for action_name, button in window.font_toolbar_buttons.items():
            action = {
                "bigger": window.act_font_bigger,
                "smaller": window.act_font_smaller,
                "bold": window.act_font_bold,
                "italic": window.act_font_italic,
                "uppercase": window.act_font_uppercase,
            }[action_name]
            self.assertIs(button.defaultAction(), action)
            self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonIconOnly)
            self.assertFalse(action.icon().isNull())
            self.assertEqual(button.height(), 32)
            self.assertIs(
                toolbar.widgetForAction(window.font_toolbar_widget_actions[action_name]),
                button,
            )
        self.assertEqual(toolbar_actions[-1], window.font_toolbar_widget_actions["uppercase"])
        toolbar_buttons = window.findChildren(QToolBar)
        self.assertTrue(all(button.height() == 32 for bar in toolbar_buttons for button in bar.findChildren(QToolButton)))
        button = QPushButton(window)
        button.resize(100, 32)
        button.show()
        self.app.processEvents()
        image = QImage(button.size(), QImage.Format_ARGB32)
        image.fill(QColor(0, 0, 0, 0))
        button.render(image)
        dark_top = image.pixelColor(50, 5)
        dark_bottom = image.pixelColor(50, 26)
        self.assertNotEqual(dark_top, dark_bottom)
        self.assertGreater(dark_top.lightness(), dark_bottom.lightness())
        window.apply_theme("light")
        light_inactive = button_sample(guide_button, False)
        light_active = button_sample(guide_button, True)
        self.assertNotEqual(light_active, light_inactive)
        self.assertGreater(light_active.blue(), light_active.red())
        snap_light_active = button_sample(snap_button, True)
        self.assertLessEqual(
            max(
                abs(light_active.red() - snap_light_active.red()),
                abs(light_active.green() - snap_light_active.green()),
                abs(light_active.blue() - snap_light_active.blue()),
            ),
            1,
        )
        window.close()

    def test_checkbox_tema_chiaro_mostra_spunta(self) -> None:
        from PySide6.QtGui import QColor, QImage
        from PySide6.QtWidgets import QCheckBox, QStyle, QStyleOptionButton
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        window.apply_theme("light")
        checkbox = QCheckBox(window)
        checkbox.resize(120, 28)
        checkbox.show()
        checkbox.setChecked(True)
        self.app.processEvents()

        option = QStyleOptionButton()
        option.initFrom(checkbox)
        indicator = checkbox.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, checkbox)
        image = QImage(checkbox.size(), QImage.Format_ARGB32)
        image.fill(QColor(0, 0, 0, 0))
        checkbox.render(image)
        white_tick_pixels = sum(
            1
            for y in range(indicator.top(), indicator.bottom() + 1)
            for x in range(indicator.left(), indicator.right() + 1)
            if (color := image.pixelColor(x, y)).red() > 240
            and color.green() > 240
            and color.blue() > 240
        )
        self.assertGreater(white_tick_pixels, 0)
        window.close()

    def test_eliminazione_rimuove_elemento_dalla_scena_e_aggiorna_canvas(self) -> None:
        from ui.main_window import MainWindow

        doc = ComicDocument()
        panel = Panel(x=20, y=20, w=40, h=30)
        doc.pages[0].panels.append(panel)
        window = MainWindow(doc)
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        window.show()
        self.app.processEvents()
        item = window.controller.scene.item_for(panel)
        self.assertIsNotNone(item)
        item.setSelected(True)
        self.app.processEvents()

        window.controller.delete_selection()
        self.app.processEvents()

        self.assertNotIn(panel, window.controller.page.panels)
        self.assertIsNone(window.controller.scene.item_for(panel))
        self.assertIsNone(item.scene())
        self.assertNotIn(item, window.controller.scene.items())

    def test_pagina_selezionata_mostra_bordo_tratteggiato_blu(self) -> None:
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QImage, QPainter
        from ui.controller import EditorController

        doc = ComicDocument()
        panel = Panel(x=30, y=40, w=50, h=40)
        doc.pages[0].panels.append(panel)
        controller = EditorController(doc)
        controller.scene.set_page(doc, doc.pages[0])

        def blue_border_pixels() -> list[tuple[int, int]]:
            image = QImage(420, 594, QImage.Format_ARGB32)
            image.fill(QColor("#ffffff"))
            painter = QPainter(image)
            painter.scale(2.0, 2.0)
            controller.scene.drawForeground(painter, QRectF(0, 0, 210, 297))
            painter.end()
            return [
                (x, y)
                for x in range(420)
                for y in range(594)
                if (color := image.pixelColor(x, y)).blue() > 180
                and color.blue() > color.red() * 1.4
                and color.blue() > color.green() * 1.2
            ]

        blue_pixels = blue_border_pixels()
        self.assertTrue(blue_pixels)
        self.assertEqual(min(x for x, _y in blue_pixels), 1)
        self.assertEqual(min(y for _x, y in blue_pixels), 1)
        self.assertGreaterEqual(len({x for x, _y in blue_pixels if x < 4}), 2)
        self.assertGreaterEqual(len({y for _x, y in blue_pixels if y < 4}), 2)
        controller.scene.item_for(panel).setSelected(True)
        self.app.processEvents()
        self.assertFalse(blue_border_pixels())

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
        from ui.controller import EditorController

        doc = ComicDocument()
        doc.pages[0].title.enabled = False
        controller = EditorController(doc)
        controller.load_page(0)
        return controller.scene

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

    def test_guide_agganciate_con_snap_attivo_e_libere_con_snap_disattivo(self) -> None:
        scene = self._scene()
        scene.grid_mm = 10
        scene.add_guide("v", 49.2)
        self.assertEqual(scene.guides_x, [50.0])

        scene.move_guide("v", 0, 59.2)
        self.assertEqual(scene.guides_x, [60.0])

        scene.snap_enabled = False
        scene.add_guide("o", 49.2)
        self.assertEqual(scene.guides_y, [49.2])
        scene.move_guide("o", 0, 59.2)
        self.assertEqual(scene.guides_y, [59.2])

    def test_guide_agganciata_al_bordo_di_un_oggetto(self) -> None:
        from models.document import Panel

        scene = self._scene()
        scene.grid_mm = 0
        scene.add_panel_item(Panel(x=30, y=30, w=40, h=40))
        scene.add_guide("v", 72.0)
        self.assertEqual(scene.guides_x, [72.5])

    def test_menu_guide_e_impostazioni_dimensione_griglia(self) -> None:
        from PySide6.QtCore import QSettings
        from ui.main_window import MainWindow

        settings = QSettings()
        had_saved_size = settings.contains("editor/grid_mm")
        previous_size = settings.value("editor/grid_mm") if had_saved_size else None

        def restore_grid_setting() -> None:
            if had_saved_size:
                settings.setValue("editor/grid_mm", previous_size)
            else:
                settings.remove("editor/grid_mm")

        self.addCleanup(restore_grid_setting)
        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        menus = {action.text(): action.menu() for action in window.menuBar().actions()}
        insert_menu = menus["&Inserisci"]
        view_menu = menus["&Visualizza"]
        edit_menu = menus["&Modifica"]
        self.assertIn(window.act_guide_mode, insert_menu.actions())
        self.assertNotIn(window.act_guide_mode, view_menu.actions())

        settings_menu = next(action.menu() for action in edit_menu.actions() if action.text() == "Impostazioni")
        grid_menu = next(action.menu() for action in settings_menu.actions() if action.text() == "Dimensione griglia")
        self.assertEqual(set(window.grid_size_actions), {1, 2, 2.5, 4, 5, 8, 10, 20})

        window.grid_size_actions[10].trigger()
        self.assertEqual(window.controller.scene.grid_mm, 10.0)
        self.assertEqual(settings.value("editor/grid_mm", type=float), 10.0)
        self.assertTrue(window.grid_size_actions[10].isChecked())
        self.assertEqual(len(grid_menu.actions()), 8)
        reopened_window = MainWindow()
        self.addCleanup(lambda: (setattr(reopened_window, "_dirty", False), reopened_window.close()))
        self.assertEqual(reopened_window.controller.scene.grid_mm, 10.0)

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
        scene.grid_mm = 5.0
        snapped = scene.snap_point(QPointF(14.2, 17.2), axes=("x",))

        self.assertAlmostEqual(snapped.x(), 15)
        self.assertAlmostEqual(snapped.y(), 17.2)
        scene.show_grid = False
        unsnapped = scene.snap_point(QPointF(14.2, 17.2), axes=("x",))
        self.assertAlmostEqual(unsnapped.x(), 14.2)
        self.assertAlmostEqual(unsnapped.y(), 17.2)

    def test_snap_posizione_elemento_usa_griglia_solo_se_visibile(self) -> None:
        from PySide6.QtCore import QPointF
        from models.document import Panel

        doc = ComicDocument()
        panel = Panel(x=20, y=20, w=20, h=20)
        doc.pages[0].panels.append(panel)
        from ui.controller import EditorController

        controller = EditorController(doc)
        controller.load_page(0)
        scene = controller.scene
        scene.grid_mm = 5.0
        item = scene.item_for(panel)

        snapped = scene.snap_item_position(item, QPointF(24.2, 29.2))
        self.assertAlmostEqual(snapped.x(), 25)
        self.assertAlmostEqual(snapped.y(), 30)

        scene.show_grid = False
        unsnapped = scene.snap_item_position(item, QPointF(24.2, 29.2))
        self.assertAlmostEqual(unsnapped.x(), 24.2)
        self.assertAlmostEqual(unsnapped.y(), 29.2)

    def test_snap_trascinamento_selezione_multipla_sposta_il_gruppo_insieme(self) -> None:
        from PySide6.QtCore import QPointF
        from models.document import Panel

        doc = ComicDocument()
        first = Panel(x=20, y=20, w=30, h=20)
        second = Panel(x=80, y=60, w=30, h=20)
        doc.pages[0].panels.extend((first, second))
        from ui.controller import EditorController

        controller = EditorController(doc)
        controller.load_page(0)
        scene = controller.scene
        scene.grid_mm = 0
        scene.add_guide("v", 100)
        first_item = scene.item_for(first)
        second_item = scene.item_for(second)
        first_item.setSelected(True)
        second_item.setSelected(True)
        controller.begin_drag(first)
        scene.begin_snap_drag(first_item)

        first_item.setPos(QPointF(99.2, 20))
        second_item.setPos(QPointF(159.2, 60))
        first.x, first.y = first_item.pos().x(), first_item.pos().y()
        controller.end_drag(first)

        self.assertAlmostEqual(first_item.pos().x(), 100)
        self.assertAlmostEqual(second_item.pos().x(), 160)
        self.assertAlmostEqual(first.x, 100)
        self.assertAlmostEqual(second.x, 160)
        self.assertAlmostEqual(first_item.pos().x() - first.x, 0)
        self.assertAlmostEqual(second_item.pos().x() - second.x, 0)
        scene.end_snap_drag()
        controller.undo.undo()
        self.assertAlmostEqual(first.x, 20)
        self.assertAlmostEqual(second.x, 80)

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

    def test_snap_ridimensionamento_aggancia_il_bordo_non_la_posizione_del_cursore(self) -> None:
        from PySide6.QtCore import QPointF

        scene = self._scene()
        scene.add_guide("v", 100)
        scene.add_guide("o", 100)
        cases = (
            ("right", (20, 30, 40, 30), QPointF(61, 45), QPointF(99.2, 45), 100, 80),
            ("left", (120, 30, 40, 30), QPointF(119, 45), QPointF(99.2, 45), 100, 60),
            ("bottom", (30, 20, 30, 40), QPointF(45, 61), QPointF(45, 99.2), 100, 80),
            ("top", (30, 120, 30, 40), QPointF(45, 119), QPointF(45, 99.2), 100, 60),
        )
        for edge, geometry, start, cursor, expected_edge, expected_size in cases:
            with self.subTest(edge=edge):
                panel = Panel(x=geometry[0], y=geometry[1], w=geometry[2], h=geometry[3])
                item = scene.add_panel_item(panel)
                item._resize_edge(
                    edge,
                    cursor,
                    start=start,
                    initial_bounds=geometry,
                    initial_model_bounds=geometry,
                )

                actual_edge = {
                    "right": panel.x + panel.w,
                    "left": panel.x,
                    "bottom": panel.y + panel.h,
                    "top": panel.y,
                }[edge]
                actual_size = panel.w if edge in ("left", "right") else panel.h
                self.assertAlmostEqual(actual_edge, expected_edge)
                self.assertAlmostEqual(actual_size, expected_size)
                scene.removeItem(item)

    def test_snap_ridimensionamento_vignetta_poligonale_aggancia_il_bordo(self) -> None:
        from PySide6.QtCore import QPointF
        from ui.controller import EditorController

        controller = EditorController()
        controller.load_page(0)
        scene = controller.scene
        scene.add_guide("v", 100)
        panel = Panel(shape="polygon", polygon=[(20, 30), (60, 30), (60, 60), (20, 60)])
        item = scene.add_panel_item(panel)
        item._resize_polygon_edge(
            "right",
            QPointF(99.2, 45),
            start=QPointF(61, 45),
            initial_bounds=(20, 30, 40, 30),
            initial_polygon=list(panel.polygon),
        )

        self.assertAlmostEqual(panel.bounds().right, 100)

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

    def test_file_e_toolbar_usano_anteprima_esporta_senza_azione_pdf_separata(self) -> None:
        from PySide6.QtWidgets import QToolBar
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        file_menu = next(action.menu() for action in window.menuBar().actions() if action.text() == "&File")
        file_labels = [action.text() for action in file_menu.actions()]
        toolbar = window.findChild(QToolBar, "toolbar_main")
        toolbar_labels = [action.text() for action in toolbar.actions()]

        self.assertIn("Anteprima/Esporta…", file_labels)
        self.assertNotIn("Esporta PDF…", file_labels)
        self.assertIn("Anteprima/Esporta…", toolbar_labels)
        self.assertNotIn("Esporta PDF…", toolbar_labels)
        self.assertFalse(hasattr(window, "act_export_pdf"))

    def test_pagine_aggiunte_ereditano_titolo_e_banner_riempie_contenuto(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        title = controller.page.title
        title.text = "Capitolo"
        title.enabled = True
        controller.set_property(title, "banner", True)

        content = controller.page.settings.content_rect()
        self.assertAlmostEqual(title.x, content.x)
        self.assertAlmostEqual(title.w, content.w)

        controller.add_page()
        added_title = controller.page.title
        added_content = controller.page.settings.content_rect()
        self.assertTrue(added_title.enabled)
        self.assertEqual(added_title.text, "Capitolo")
        self.assertTrue(added_title.banner)
        self.assertAlmostEqual(added_title.x, added_content.x)
        self.assertAlmostEqual(added_title.w, added_content.w)

        controller.set_property(added_title, "enabled", False)
        self.assertFalse(added_title.enabled)

    def test_pagina_nuova_eredita_titolo_disattivato_e_puo_riattivarlo(self) -> None:
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        controller = window.controller
        source = controller.page.title
        source.text = "Capitolo"
        source.banner = True
        source.enabled = False
        source.visible = False

        controller.add_page()
        new_title = controller.page.title
        self.assertEqual(new_title.text, "Capitolo")
        self.assertTrue(new_title.banner)
        self.assertFalse(new_title.enabled)
        self.assertFalse(new_title.visible)

        insert_menu = next(action.menu() for action in window.menuBar().actions() if action.text() == "&Inserisci")
        add_title_action = next(action for action in insert_menu.actions() if action.text() == "Titolo/banner")
        add_title_action.trigger()
        self.assertTrue(new_title.enabled)
        self.assertTrue(new_title.visible)
        self.assertIs(controller.selection, new_title)
        controller.undo.undo()
        self.assertFalse(new_title.enabled)
        self.assertFalse(new_title.visible)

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
    """Comandi di profondità condivisi fra gli elementi della pagina."""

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
        title_item = controller.scene.item_for(controller.page.title)

        controller.bring_to_front(panel)
        self.assertGreater(controller.scene.item_for(panel).zValue(), controller.scene.item_for(balloon).zValue())
        self.assertGreater(controller.scene.item_for(panel).zValue(), title_item.zValue())
        controller.move_behind(panel)
        self.assertLess(controller.scene.item_for(panel).zValue(), title_item.zValue())
        self.assertGreater(controller.scene.item_for(panel).zValue(), controller.scene.item_for(balloon).zValue())
        controller.undo.undo()
        self.assertGreater(controller.scene.item_for(panel).zValue(), controller.scene.item_for(balloon).zValue())
        self.assertGreater(controller.scene.item_for(panel).zValue(), title_item.zValue())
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

    def test_comandi_ordine_titolo_con_undo_redo(self) -> None:
        from models.document import Balloon, TextBox
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        balloon = Balloon()
        text = TextBox()
        controller.add_element(balloon)
        controller.add_element(text)
        title = controller.page.title
        title_item = controller.scene.item_for(title)
        balloon_item = controller.scene.item_for(balloon)
        text_item = controller.scene.item_for(text)
        original_z = title.z

        controller.bring_to_front(title)
        front_z = title.z
        self.assertGreater(title_item.zValue(), balloon_item.zValue())
        self.assertGreater(title_item.zValue(), text_item.zValue())
        controller.undo.undo()
        self.assertEqual(title.z, original_z)
        controller.undo.redo()
        self.assertEqual(title.z, front_z)
        self.assertGreater(title_item.zValue(), balloon_item.zValue())
        self.assertGreater(title_item.zValue(), text_item.zValue())

        controller.send_to_back(title)
        back_z = title.z
        self.assertLess(title_item.zValue(), balloon_item.zValue())
        self.assertLess(title_item.zValue(), text_item.zValue())
        controller.undo.undo()
        self.assertEqual(title.z, front_z)
        controller.undo.redo()
        self.assertEqual(title.z, back_z)
        self.assertLess(title_item.zValue(), balloon_item.zValue())
        self.assertLess(title_item.zValue(), text_item.zValue())
        controller.bring_to_front(balloon)
        self.assertGreater(balloon_item.zValue(), title_item.zValue())

    def test_sposta_titolo_di_un_posto_con_undo_redo(self) -> None:
        from models.document import Balloon, TextBox
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        balloon = Balloon()
        text = TextBox()
        controller.add_element(balloon)
        controller.add_element(text)
        title = controller.page.title
        title_item = controller.scene.item_for(title)
        balloon_item = controller.scene.item_for(balloon)
        text_item = controller.scene.item_for(text)
        original_z = title.z

        controller.move_behind(title)
        behind_z = title.z
        self.assertGreater(title_item.zValue(), balloon_item.zValue())
        self.assertLess(title_item.zValue(), text_item.zValue())
        controller.undo.undo()
        self.assertEqual(title.z, original_z)
        controller.undo.redo()
        self.assertEqual(title.z, behind_z)
        self.assertGreater(title_item.zValue(), balloon_item.zValue())
        self.assertLess(title_item.zValue(), text_item.zValue())

        controller.move_forward(title)
        forward_z = title.z
        self.assertGreater(title_item.zValue(), balloon_item.zValue())
        self.assertGreater(title_item.zValue(), text_item.zValue())
        controller.undo.undo()
        self.assertEqual(title.z, behind_z)
        controller.undo.redo()
        self.assertEqual(title.z, forward_z)
        self.assertGreater(title_item.zValue(), balloon_item.zValue())

    def test_menu_contestuale_include_comandi_ordine_per_titolo(self) -> None:
        from models.document import Balloon, TextBox
        from PySide6.QtWidgets import QMenu
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        balloon = Balloon()
        text = TextBox()
        controller.add_element(balloon)
        controller.add_element(text)
        title = controller.page.title
        title_item = controller.scene.item_for(title)
        balloon_item = controller.scene.item_for(balloon)
        text_item = controller.scene.item_for(text)
        context_menu = QMenu()
        controller.populate_context_menu(context_menu, title_item)
        actions = {action.text(): action for action in context_menu.actions()}

        self.assertIn("Porta in primo piano", actions)
        self.assertIn("Sposta in avanti", actions)
        self.assertIn("Sposta dietro", actions)
        self.assertIn("Sposta sul fondo", actions)
        original_z = title.z

        actions["Sposta sul fondo"].trigger()
        back_z = title.z
        self.assertLess(title_item.zValue(), balloon_item.zValue())
        self.assertLess(title_item.zValue(), text_item.zValue())
        controller.undo.undo()
        self.assertEqual(title.z, original_z)
        controller.undo.redo()
        self.assertEqual(title.z, back_z)
        self.assertLess(title_item.zValue(), balloon_item.zValue())
        self.assertLess(title_item.zValue(), text_item.zValue())


class TestPanelAlignment(unittest.TestCase):
    """Allineamento e distribuzione delle vignette sulla pagina o fra loro."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_pagina_allinea_tutte_le_vignette_all_area_utile_con_undo_redo(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        first = Panel(x=20, y=30, w=25, h=20)
        locked = Panel(x=70, y=60, w=30, h=25, locked=True)
        controller.add_element(first)
        controller.add_element(locked)
        controller.scene.clearSelection()
        before = (first.x, first.y, locked.x, locked.y)

        self.assertTrue(controller.align_panels("left"))
        self.assertAlmostEqual(first.bounds().x, controller.page.settings.content_rect().x)
        self.assertEqual((locked.x, locked.y), before[2:])

        controller.undo.undo()
        self.assertEqual((first.x, first.y, locked.x, locked.y), before)
        controller.undo.redo()
        self.assertAlmostEqual(first.bounds().x, controller.page.settings.content_rect().x)

    def test_selezione_allinea_vignette_selezionate_alla_pagina(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        first = Panel(x=20, y=30, w=20, h=20)
        second = Panel(x=60, y=50, w=30, h=15)
        outside = Panel(x=120, y=80, w=20, h=20)
        for panel in (first, second, outside):
            controller.add_element(panel)
        controller.scene.clearSelection()
        controller.scene.item_for(first).setSelected(True)
        controller.scene.item_for(second).setSelected(True)
        original_outside = (outside.x, outside.y)

        self.assertTrue(controller.align_panels("left"))
        margin_left = controller.page.settings.content_rect().x
        self.assertAlmostEqual(first.bounds().x, margin_left)
        self.assertAlmostEqual(second.bounds().x, margin_left)
        self.assertEqual((outside.x, outside.y), original_outside)
        controller.undo.undo()
        self.assertEqual((first.x, second.x), (20, 60))

    def test_comandi_di_allineamento_selezione_sui_sei_assi(self) -> None:
        from ui.controller import EditorController

        expectations = {
            "left": lambda r, p: self.assertAlmostEqual(r.x, p.x),
            "center_h": lambda r, p: self.assertAlmostEqual(r.center[0], p.center[0]),
            "right": lambda r, p: self.assertAlmostEqual(r.right, p.right),
            "top": lambda r, p: self.assertAlmostEqual(r.y, p.y),
            "center_v": lambda r, p: self.assertAlmostEqual(r.center[1], p.center[1]),
            "bottom": lambda r, p: self.assertAlmostEqual(r.bottom, p.bottom),
        }
        for mode, check in expectations.items():
            with self.subTest(mode=mode):
                controller = EditorController()
                first = Panel(x=20, y=30, w=20, h=10)
                second = Panel(x=60, y=50, w=30, h=20)
                controller.add_element(first)
                controller.add_element(second)
                controller.scene.clearSelection()
                controller.scene.item_for(first).setSelected(True)
                controller.scene.item_for(second).setSelected(True)

                self.assertTrue(controller.align_panels(mode))
                area = controller.page.settings.content_rect()
                check(first.bounds(), area)
                check(second.bounds(), area)

    def test_allinea_selezione_alla_prima_vignetta_selezionata(self) -> None:
        from ui.controller import EditorController

        expectations = {
            "first_left": lambda r, anchor: self.assertAlmostEqual(r.x, anchor.x),
            "first_center_h": lambda r, anchor: self.assertAlmostEqual(r.center[0], anchor.center[0]),
            "first_right": lambda r, anchor: self.assertAlmostEqual(r.right, anchor.right),
            "first_top": lambda r, anchor: self.assertAlmostEqual(r.y, anchor.y),
            "first_center_v": lambda r, anchor: self.assertAlmostEqual(r.center[1], anchor.center[1]),
            "first_bottom": lambda r, anchor: self.assertAlmostEqual(r.bottom, anchor.bottom),
        }
        for mode, check in expectations.items():
            with self.subTest(mode=mode):
                controller = EditorController()
                anchor = Panel(x=40, y=50, w=20, h=10)
                second = Panel(x=100, y=120, w=30, h=20)
                third = Panel(x=150, y=160, w=10, h=15)
                for panel in (anchor, second, third):
                    controller.add_element(panel)
                controller.scene.clearSelection()
                for panel in (anchor, second, third):
                    controller.scene.item_for(panel).setSelected(True)
                anchor_position = (anchor.x, anchor.y)

                self.assertTrue(controller.align_panels(mode))
                for panel in (second, third):
                    check(panel.bounds(), anchor.bounds())
                self.assertEqual((anchor.x, anchor.y), anchor_position)
                controller.undo.undo()
                self.assertEqual((second.x, second.y), (100, 120))

    def test_imposta_distanza_orizzontale_tra_bordi_mantenendo_ferma_la_prima(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        left = Panel(x=10, y=20, w=15, h=10)
        anchor = Panel(x=60, y=40, w=25, h=12)
        right = Panel(x=120, y=60, w=10, h=14)
        for panel in (left, anchor, right):
            controller.add_element(panel)
        controller.scene.clearSelection()
        for panel in (anchor, right, left):
            controller.scene.item_for(panel).setSelected(True)
        original_anchor = (anchor.x, anchor.y)

        self.assertTrue(controller.set_panel_spacing("x", 7.5))
        self.assertAlmostEqual(anchor.x - left.bounds().right, 7.5)
        self.assertAlmostEqual(right.x - anchor.bounds().right, 7.5)
        self.assertEqual((anchor.x, anchor.y), original_anchor)
        controller.undo.undo()
        self.assertEqual((left.x, anchor.x, right.x), (10, 60, 120))

    def test_imposta_distanza_verticale_tra_bordi(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        top = Panel(x=20, y=10, w=10, h=15)
        anchor = Panel(x=40, y=60, w=12, h=25)
        bottom = Panel(x=60, y=120, w=14, h=10)
        for panel in (top, anchor, bottom):
            controller.add_element(panel)
        controller.scene.clearSelection()
        for panel in (anchor, bottom, top):
            controller.scene.item_for(panel).setSelected(True)

        self.assertTrue(controller.set_panel_spacing("y", 4))
        self.assertAlmostEqual(anchor.y - top.bounds().bottom, 4)
        self.assertAlmostEqual(bottom.y - anchor.bounds().bottom, 4)

    def test_distribuzione_orizzontale_spazia_vignette_con_undo(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        panels = [
            Panel(x=10, y=20, w=10, h=10),
            Panel(x=40, y=30, w=20, h=10),
            Panel(x=100, y=40, w=10, h=10),
            Panel(x=130, y=60, w=15, h=15),
        ]
        for panel in panels:
            controller.add_element(panel)
        controller.scene.clearSelection()
        for panel in panels[:3]:
            controller.scene.item_for(panel).setSelected(True)
        outside_position = (panels[3].x, panels[3].y)

        self.assertTrue(controller.align_panels("distribute_h"))
        area = controller.page.settings.content_rect()
        self.assertAlmostEqual(panels[0].bounds().x, area.x)
        self.assertAlmostEqual(panels[1].bounds().x, area.x + 10 + (area.w - 40) / 2)
        self.assertAlmostEqual(panels[2].bounds().right, area.right)
        first_gap = panels[1].bounds().x - panels[0].bounds().right
        second_gap = panels[2].bounds().x - panels[1].bounds().right
        self.assertAlmostEqual(first_gap, second_gap)
        self.assertEqual((panels[3].x, panels[3].y), outside_position)
        controller.undo.undo()
        self.assertAlmostEqual(panels[1].bounds().x, 40)

    def test_distribuzione_verticale_spazia_vignette(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        panels = [
            Panel(x=20, y=10, w=10, h=10),
            Panel(x=30, y=40, w=10, h=20),
            Panel(x=40, y=100, w=10, h=10),
        ]
        for panel in panels:
            controller.add_element(panel)
        controller.scene.clearSelection()
        for panel in panels:
            controller.scene.item_for(panel).setSelected(True)

        self.assertTrue(controller.align_panels("distribute_v"))
        area = controller.page.settings.content_rect()
        self.assertAlmostEqual(panels[0].bounds().y, area.y)
        self.assertAlmostEqual(panels[1].bounds().y, area.y + 10 + (area.h - 40) / 2)
        self.assertAlmostEqual(panels[2].bounds().bottom, area.bottom)

    def test_distribuzione_orizzontale_con_due_vignette(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        panels = [Panel(x=20, y=30, w=25, h=20), Panel(x=100, y=70, w=35, h=25)]
        for panel in panels:
            controller.add_element(panel)
        controller.scene.clearSelection()
        for panel in panels:
            controller.scene.item_for(panel).setSelected(True)

        self.assertTrue(controller.align_panels("distribute_h"))
        area = controller.page.settings.content_rect()
        self.assertAlmostEqual(panels[0].bounds().x, area.x)
        self.assertAlmostEqual(panels[1].bounds().right, area.right)
        self.assertAlmostEqual(
            panels[1].bounds().x - panels[0].bounds().right,
            area.w - panels[0].bounds().w - panels[1].bounds().w,
        )

    def test_distribuzione_verticale_con_due_vignette(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        panels = [Panel(x=30, y=20, w=20, h=25), Panel(x=70, y=100, w=25, h=35)]
        for panel in panels:
            controller.add_element(panel)
        controller.scene.clearSelection()
        for panel in panels:
            controller.scene.item_for(panel).setSelected(True)

        self.assertTrue(controller.align_panels("distribute_v"))
        area = controller.page.settings.content_rect()
        self.assertAlmostEqual(panels[0].bounds().y, area.y)
        self.assertAlmostEqual(panels[1].bounds().bottom, area.bottom)
        self.assertAlmostEqual(
            panels[1].bounds().y - panels[0].bounds().bottom,
            area.h - panels[0].bounds().h - panels[1].bounds().h,
        )

    def test_vignetta_poligonale_conserva_forma_dopo_allineamento(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        first = Panel(x=20, y=20, w=20, h=20)
        polygon = Panel(shape="polygon", polygon=[(60, 30), (90, 30), (85, 50), (65, 50)])
        controller.add_element(first)
        controller.add_element(polygon)
        controller.scene.clearSelection()
        controller.scene.item_for(first).setSelected(True)
        controller.scene.item_for(polygon).setSelected(True)

        controller.align_panels("top")

        self.assertEqual(polygon.shape, "polygon")
        self.assertEqual([point[1] for point in polygon.polygon], [10, 10, 30, 30])


class TestObjectGroups(unittest.TestCase):
    """Raggruppamento persistente e modifiche di gruppo annullabili."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_ridimensionamento_sticker_dagli_angoli_mantiene_le_proporzioni(self) -> None:
        from PySide6.QtCore import QPointF
        from models.document import Sticker
        from ui.controller import EditorController

        controller = EditorController(ComicDocument())
        sticker = Sticker(x=30, y=40, w=40, h=20, rotation_deg=0)
        controller.add_element(sticker)
        controller.scene.snap_enabled = False
        selection = controller.scene._group_selection_item

        start = selection._handle_centers()["se"]
        selection.mousePressEvent(_FakePanelMouse(start, start))
        end = QPointF(start.x() + 80, start.y() + 10)
        selection.mouseMoveEvent(_FakePanelMouse(end, end))
        selection.mouseReleaseEvent(_FakePanelMouse(end, end))

        self.assertAlmostEqual(sticker.w / sticker.h, 2.0)
        self.assertAlmostEqual(sticker.w, 120.0)
        self.assertAlmostEqual(sticker.h, 60.0)

        controller.undo.undo()
        self.assertAlmostEqual(sticker.w, 40.0)
        self.assertAlmostEqual(sticker.h, 20.0)

        start = selection._handle_centers()["se"]
        selection.mousePressEvent(_FakePanelMouse(start, start))
        end = QPointF(start.x() - 20, start.y() - 5)
        selection.mouseMoveEvent(_FakePanelMouse(end, end))
        selection.mouseReleaseEvent(_FakePanelMouse(end, end))

        self.assertAlmostEqual(sticker.w / sticker.h, 2.0)
        self.assertAlmostEqual(sticker.w, 20.0)
        self.assertAlmostEqual(sticker.h, 10.0)

    def test_il_blocco_di_un_membro_impedisce_il_trascinamento_parziale(self) -> None:
        from PySide6.QtWidgets import QGraphicsItem

        from models.document import ElementGroup
        from ui.controller import EditorController

        doc = ComicDocument()
        movable = Panel(x=30, y=50, w=30, h=20)
        locked = Panel(x=90, y=80, w=30, h=20, locked=True)
        doc.pages[0].panels.extend((movable, locked))
        doc.pages[0].groups.append(ElementGroup(members=[movable.id, locked.id]))

        controller = EditorController(doc)
        controller.load_page(0)
        movable_item = controller.scene.item_for(movable)
        locked_item = controller.scene.item_for(locked)

        self.assertFalse(movable_item.flags() & QGraphicsItem.ItemIsMovable)
        self.assertFalse(locked_item.flags() & QGraphicsItem.ItemIsMovable)
        self.assertFalse(controller.can_move_element(movable))
        self.assertFalse(controller.can_move_element(locked))

    def test_trascinare_un_membro_sposta_solidalmente_il_gruppo(self) -> None:
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtTest import QTest

        from models.document import Balloon, ElementGroup
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        controller = window.controller
        panel = Panel(x=30, y=150, w=40, h=20)
        balloon = Balloon(x=120, y=200, w=50, h=25, tail_x=145, tail_y=240)
        controller.add_element(panel)
        controller.add_element(balloon)
        controller.page.groups.append(ElementGroup(members=[panel.id, balloon.id]))
        controller.refresh()
        window.show()
        self.app.processEvents()

        view = controller.view
        start = view.mapFromScene(QPointF(40, 160))
        end = start + QPoint(25, 20)
        old_positions = ((panel.x, panel.y), (balloon.x, balloon.y))
        old_tail = (balloon.tail_x, balloon.tail_y)

        QTest.mousePress(view.viewport(), Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(view.viewport(), end, 100)
        self.app.processEvents()

        panel_item = controller.scene.item_for(panel)
        panel_delta = (panel_item.pos().x() - old_positions[0][0], panel_item.pos().y() - old_positions[0][1])
        balloon_delta = (balloon.x - old_positions[1][0], balloon.y - old_positions[1][1])
        self.assertNotEqual(panel_delta, (0.0, 0.0))
        self.assertAlmostEqual(panel_delta[0], balloon_delta[0])
        self.assertAlmostEqual(panel_delta[1], balloon_delta[1])
        self.assertAlmostEqual(balloon.tail_x - old_tail[0], panel_delta[0])
        self.assertAlmostEqual(balloon.tail_y - old_tail[1], panel_delta[1])

        QTest.mouseRelease(view.viewport(), Qt.LeftButton, Qt.NoModifier, end)
        self.app.processEvents()

        panel_delta = (panel.x - old_positions[0][0], panel.y - old_positions[0][1])
        balloon_delta = (balloon.x - old_positions[1][0], balloon.y - old_positions[1][1])
        self.assertNotEqual(panel_delta, (0.0, 0.0))
        self.assertAlmostEqual(panel_delta[0], balloon_delta[0])
        self.assertAlmostEqual(panel_delta[1], balloon_delta[1])
        self.assertAlmostEqual(balloon.tail_x - old_tail[0], panel_delta[0])
        self.assertAlmostEqual(balloon.tail_y - old_tail[1], panel_delta[1])

        controller.undo.undo()
        self.assertEqual((panel.x, panel.y), old_positions[0])
        self.assertEqual((balloon.x, balloon.y), old_positions[1])
        self.assertEqual((balloon.tail_x, balloon.tail_y), old_tail)
        controller.undo.redo()
        self.assertAlmostEqual(panel.x - old_positions[0][0], balloon.x - old_positions[1][0])
        self.assertAlmostEqual(panel.y - old_positions[0][1], balloon.y - old_positions[1][1])

    def test_blocco_livello_disabilita_selezione_e_movimento(self) -> None:
        from PySide6.QtWidgets import QGraphicsItem
        from models.document import Balloon, TextBox
        from ui.controller import EditorController

        controller = EditorController()
        controller.load_page(0)
        elements = {
            "panels": Panel(x=20, y=20, w=60, h=40),
            "balloons": Balloon(x=30, y=30, w=40, h=25),
            "text": TextBox(x=80, y=30, w=40, h=20),
            "title": controller.page.title,
        }
        for kind, element in elements.items():
            if kind != "title":
                controller.add_element(element)
            item = controller.scene.item_for(element)
            item.setSelected(True)
            self.assertTrue(item.isSelected())

            controller.set_layer_locked(kind, True)

            self.assertFalse(item.flags() & QGraphicsItem.ItemIsSelectable)
            self.assertFalse(item.flags() & QGraphicsItem.ItemIsMovable)
            self.assertFalse(item.isSelected())
            item.setSelected(True)
            self.assertFalse(item.isSelected())

            controller.set_layer_locked(kind, False)
            self.assertTrue(item.flags() & QGraphicsItem.ItemIsSelectable)
            self.assertTrue(item.flags() & QGraphicsItem.ItemIsMovable)

    def test_intestazioni_checkbox_livelli(self) -> None:
        from PySide6.QtWidgets import QLabel
        from ui.controller import EditorController
        from ui.panels import LayersPanel

        panel = LayersPanel(EditorController())
        labels = {label.text() for label in panel.findChildren(QLabel)}
        self.assertTrue({"Visualizza", "Blocca", "Livello"}.issubset(labels))

    def test_ridimensionamento_vignetta_non_scala_spessore_bordo(self) -> None:
        from ui.controller import EditorController

        controller = EditorController()
        panel = Panel(x=20, y=30, w=60, h=40, border_pt=3.5)
        controller.add_element(panel)
        original_border = panel.border_pt

        controller.begin_group_resize([panel])
        controller.update_group_resize(1.5, 1.25, 20, 30)
        controller.finish_group_resize()

        self.assertAlmostEqual(panel.w, 90)
        self.assertAlmostEqual(panel.h, 50)
        self.assertEqual(panel.border_pt, original_border)
        controller.undo.undo()
        self.assertEqual(panel.border_pt, original_border)
        controller.undo.redo()
        self.assertEqual(panel.border_pt, original_border)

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
        self.assertAlmostEqual(balloon.x, 35)
        self.assertAlmostEqual(balloon.y, 37)
        self.assertAlmostEqual(balloon.tail_x, 50)
        self.assertAlmostEqual(balloon.tail_y, 77)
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

    def test_snap_ridimensionamento_da_maniglia_selezione_vignetta(self) -> None:
        from PySide6.QtCore import QPointF
        from ui.main_window import MainWindow

        window = MainWindow()
        controller = window.controller
        panel = Panel(x=20, y=30, w=40, h=20)
        controller.add_element(panel)
        controller.select(panel)
        controller.scene.show_grid = False
        controller.scene.add_guide("v", 100)
        selection = controller.scene._group_selection_item
        start = selection._handle_centers()["e"]
        selection.mousePressEvent(_FakePanelMouse(start, start))
        end = QPointF(99.2, start.y())
        selection.mouseMoveEvent(_FakePanelMouse(end, end))
        selection.mouseReleaseEvent(_FakePanelMouse(end, end))

        self.assertAlmostEqual(panel.x + panel.w, 100)
        self.assertAlmostEqual(panel.w, 80)

    def test_gruppo_vignette_mostra_bounding_box_e_quattro_maniglie_scalabili(self) -> None:
        from PySide6.QtCore import QPointF, QRectF
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        controller = window.controller
        first = Panel(x=20, y=30, w=40, h=20)
        second = Panel(x=100, y=80, w=50, h=20)
        controller.add_element(first)
        controller.add_element(second)
        controller.scene.clearSelection()
        controller.scene.item_for(first).setSelected(True)
        controller.scene.item_for(second).setSelected(True)
        controller.group_selection()

        selection = controller.scene._group_selection_item
        self.assertTrue(selection.isVisible())
        self.assertEqual(len(selection._handle_centers()), 8)
        self.assertEqual(selection._selection_rect, QRectF(20, 30, 130, 70))

        start = QPointF(150, 100)
        selection.mousePressEvent(_FakePanelMouse(start, start))
        end = QPointF(280, 170)
        selection.mouseMoveEvent(_FakePanelMouse(end, end))
        selection.mouseReleaseEvent(_FakePanelMouse(end, end))

        self.assertAlmostEqual(first.x, 20)
        self.assertAlmostEqual(first.y, 30)
        self.assertAlmostEqual(first.w, 80)
        self.assertAlmostEqual(first.h, 40)
        self.assertAlmostEqual(second.x, 180)
        self.assertAlmostEqual(second.y, 130)
        self.assertAlmostEqual(second.w, 100)
        self.assertAlmostEqual(second.h, 40)
        controller.undo.undo()
        self.assertAlmostEqual(first.w, 40)
        self.assertAlmostEqual(second.x, 100)
        self.assertAlmostEqual(second.h, 20)

    def test_selezione_multipla_di_elementi_bloccati_evidenzia_l_intero_gruppo(self) -> None:
        from PySide6.QtCore import QRectF
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        controller = window.controller
        first = Panel(x=20, y=30, w=40, h=20, locked=True)
        second = Panel(x=100, y=80, w=50, h=20, locked=True)
        controller.add_element(first)
        controller.add_element(second)
        controller.scene.item_for(first).setSelected(True)
        controller.scene.item_for(second).setSelected(True)

        selection = controller.scene._group_selection_item
        self.assertTrue(selection.isVisible())
        self.assertCountEqual(selection._elements, [first, second])
        self.assertEqual(selection._selection_rect, QRectF(20, 30, 130, 70))
        self.assertFalse(selection._can_resize)
        self.assertIsNone(selection._handle_at(selection._handle_centers()["e"]))

        controller.toggle_lock()
        self.assertFalse(first.locked)
        self.assertFalse(second.locked)

    def test_contorno_selezione_segue_il_trascinamento_prima_del_rilascio(self) -> None:
        from PySide6.QtCore import QPointF, QRectF
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        controller = window.controller
        first = Panel(x=20, y=30, w=40, h=20)
        second = Panel(x=100, y=80, w=50, h=20)
        controller.add_element(first)
        controller.add_element(second)
        controller.scene.clearSelection()
        first_item = controller.scene.item_for(first)
        first_item.setSelected(True)
        first_item.setPos(first_item.pos() + QPointF(10, 15))
        selection = controller.scene._group_selection_item
        self.assertEqual(selection._selection_rect, QRectF(30, 45, 40, 20))
        first_item.setPos(QPointF(first.x, first.y))

        second_item = controller.scene.item_for(second)
        second_item.setSelected(True)
        first_item.setPos(first_item.pos() + QPointF(10, 15))
        second_item.setPos(second_item.pos() + QPointF(10, 15))

        self.assertEqual(selection._selection_rect, QRectF(30, 45, 130, 70))
        self.assertEqual((first.x, first.y), (20, 30))
        self.assertEqual((second.x, second.y), (100, 80))

    def test_maniglie_laterali_scalano_un_solo_asse_senza_disallineare(self) -> None:
        from PySide6.QtCore import QPointF
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        controller = window.controller
        first = Panel(x=20, y=30, w=40, h=20)
        second = Panel(x=100, y=80, w=50, h=20)
        controller.add_element(first)
        controller.add_element(second)
        controller.scene.clearSelection()
        controller.scene.item_for(first).setSelected(True)
        controller.scene.item_for(second).setSelected(True)
        controller.group_selection()
        selection = controller.scene._group_selection_item

        start = selection._handle_centers()["e"]
        end = start + QPointF(13, 0)
        selection.mousePressEvent(_FakePanelMouse(start, start))
        selection.mouseMoveEvent(_FakePanelMouse(end, end))
        selection.mouseReleaseEvent(_FakePanelMouse(end, end))

        self.assertAlmostEqual(first.w, 44)
        self.assertAlmostEqual(second.w, 55)
        self.assertAlmostEqual(second.x, 108)
        self.assertAlmostEqual(first.y, 30)
        self.assertAlmostEqual(second.y, 80)
        self.assertAlmostEqual(first.h, 20)
        self.assertAlmostEqual(second.h, 20)
        self.assertAlmostEqual(second.x - (first.x + first.w), 44)
        self.assertAlmostEqual(selection._selection_rect.right(), 163)

        controller.undo.undo()
        start = selection._handle_centers()["s"]
        end = start + QPointF(0, 7)
        selection.mousePressEvent(_FakePanelMouse(start, start))
        selection.mouseMoveEvent(_FakePanelMouse(end, end))
        selection.mouseReleaseEvent(_FakePanelMouse(end, end))
        self.assertAlmostEqual(first.h, 22)
        self.assertAlmostEqual(second.h, 22)
        self.assertAlmostEqual(first.w, 40)
        self.assertAlmostEqual(second.w, 50)
        self.assertAlmostEqual(selection._selection_rect.bottom(), 107)

    def test_maniglie_uniformi_ridimensionano_singoli_elementi(self) -> None:
        from PySide6.QtCore import QPointF
        from models.document import Balloon, TextBox
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        controller = window.controller
        elements = [
            Panel(x=20, y=20, w=40, h=30),
            Balloon(x=80, y=20, w=40, h=30),
            TextBox(x=140, y=20, w=40, h=30),
        ]
        title = controller.page.title
        title.enabled = True
        elements.append(title)
        for element in elements:
            if element is not title:
                controller.add_element(element)
        controller.scene.refresh_from_models()

        for element in elements:
            with self.subTest(element=type(element).__name__):
                controller.scene.clearSelection()
                controller.scene.item_for(element).setSelected(True)
                selection = controller.scene._group_selection_item
                self.assertTrue(selection.isVisible())
                self.assertEqual(len(selection._handle_centers()), 8)

                original_width = element.w
                original_height = element.h
                start = selection._handle_centers()["e"]
                end = start + QPointF(10, 0)
                selection.mousePressEvent(_FakePanelMouse(start, start))
                closed_hand_key = selection.cursor().pixmap().cacheKey()
                self.assertNotEqual(closed_hand_key, 0)
                selection.mouseMoveEvent(_FakePanelMouse(end, end))
                selection.mouseReleaseEvent(_FakePanelMouse(end, end))
                self.assertNotEqual(selection.cursor().pixmap().cacheKey(), closed_hand_key)

                self.assertAlmostEqual(element.w, original_width + 10)
                self.assertAlmostEqual(element.h, original_height)
                controller.undo.undo()
                self.assertAlmostEqual(element.w, original_width)

    def test_ridimensionamento_verticale_textbox_usa_dimensione_casella(self) -> None:
        from PySide6.QtCore import QPointF
        from models.document import TextBox
        from ui.main_window import MainWindow

        window = MainWindow()
        self.addCleanup(lambda: (setattr(window, "_dirty", False), window.close()))
        controller = window.controller
        textbox = TextBox(x=140, y=20, w=40, h=30)
        controller.add_element(textbox)
        controller.scene.refresh_from_models()
        controller.scene.item_for(textbox).setSelected(True)

        selection = controller.scene._group_selection_item
        start = selection._handle_centers()["s"]
        end = start + QPointF(0, 8)
        selection.mousePressEvent(_FakePanelMouse(start, start))
        selection.mouseMoveEvent(_FakePanelMouse(end, end))
        selection.mouseReleaseEvent(_FakePanelMouse(end, end))

        self.assertAlmostEqual(textbox.w, 40)
        self.assertAlmostEqual(textbox.h, 38)
        controller.undo.undo()
        self.assertAlmostEqual(textbox.h, 30)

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
        self.assertGreater(handle.blue(), 180)
        self.assertLess(handle.red(), 100)
        self.assertGreater(handle.green(), 80)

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
