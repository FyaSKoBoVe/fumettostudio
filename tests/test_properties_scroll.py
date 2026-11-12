"""Test per la posizione di scorrimento delle proprietà."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QStyle, QStyleOptionSlider

from models.document import Balloon, ComicDocument, Panel, PhotoState
from ui.controller import EditorController
from ui.properties import PropertiesPanel
from ui.widgets import SliderRow


class TestPropertiesScroll(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = EditorController(ComicDocument())
        self.balloon = Balloon()
        self.other_balloon = Balloon()
        self.controller.page.balloons.extend((self.balloon, self.other_balloon))
        self.controller.selection = self.balloon
        self.panel = PropertiesPanel(self.controller)
        self.panel.show_element(self.balloon)
        self.panel.resize(360, 300)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.panel.close()
        self.controller.deleteLater()
        self.app.processEvents()

    def test_modifica_proprieta_conserva_posizione_scroll(self) -> None:
        scrollbar = self.panel.verticalScrollBar()
        self.assertGreater(scrollbar.maximum(), 0)
        scrollbar.setValue(scrollbar.maximum())
        self.app.processEvents()
        previous_value = scrollbar.value()
        bold_checkbox = next(
            checkbox for checkbox in self.panel.findChildren(QCheckBox) if checkbox.text() == "Grassetto"
        )

        bold_checkbox.click()
        self.app.processEvents()
        self.app.processEvents()

        self.assertTrue(self.balloon.bold)
        self.assertEqual(scrollbar.value(), previous_value)

    def test_nuova_selezione_riporta_proprieta_in_cima(self) -> None:
        scrollbar = self.panel.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        self.app.processEvents()
        self.assertGreater(scrollbar.value(), 0)

        self.controller.selection_changed.emit(self.other_balloon)
        self.app.processEvents()

        self.assertEqual(scrollbar.value(), scrollbar.minimum())

    def test_drag_zoom_foto_non_ricostruisce_pannello_e_aggiorna_preview(self) -> None:
        class Preview:
            def __init__(self) -> None:
                self.updates: list[tuple[Panel, bool]] = []

            def invalidate(self, panel, immediate=False) -> None:
                self.updates.append((panel, immediate))

        panel = Panel(photo=PhotoState(path="foto-test.jpg"))
        panel.photo.src_w = 1600
        panel.photo.src_h = 1200
        self.controller.page.panels.append(panel)
        self.controller.selection = panel
        preview = Preview()
        self.controller.preview = preview
        self.panel.resize(500, 900)
        self.panel.show_element(panel)
        self.app.processEvents()

        zoom_row = next(row for row in self.panel.findChildren(SliderRow) if row.label.text() == "Zoom")
        generation = self.panel._show_generation
        slider = zoom_row.slider
        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        handle = slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider)
        start = handle.center()

        QTest.mousePress(slider, Qt.LeftButton, pos=start)
        QTest.mouseMove(slider, start + QPoint(15, 0), 30)
        QTest.mouseMove(slider, start + QPoint(35, 0), 30)
        self.app.processEvents()

        self.assertEqual(self.panel._show_generation, generation)
        self.assertGreater(panel.photo.zoom, 1.0)
        self.assertGreaterEqual(len(preview.updates), 2)
        self.assertTrue(all(updated_panel is panel and immediate for updated_panel, immediate in preview.updates))

        QTest.mouseRelease(slider, Qt.LeftButton, pos=start + QPoint(35, 0))
        self.app.processEvents()


if __name__ == "__main__":
    unittest.main(verbosity=2)
