"""Test delle interazioni del cursore numerico condiviso."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QLocale, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionSlider

from ui.widgets import NumericSpinBox, SliderRow


class TestSliderRow(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.row = SliderRow("Valore", 0, 100, 50)
        self.row.resize(300, 60)
        self.row.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.row.close()
        self.row.deleteLater()
        self.app.processEvents()

    def test_drag_da_un_punto_qualsiasi_della_barra(self) -> None:
        slider = self.row.slider
        start = QPoint(slider.width() // 5, slider.height() // 2)
        end = QPoint(slider.width() * 4 // 5, slider.height() // 2)

        QTest.mousePress(slider, Qt.LeftButton, pos=start)
        QTest.mouseMove(slider, end, 50)
        QTest.mouseRelease(slider, Qt.LeftButton, pos=end)
        self.app.processEvents()

        self.assertGreater(self.row.value(), 70)
        self.assertEqual(slider.value(), round(self.row.value()))

    def test_campo_decimale_accetta_punto_e_virgola_in_locale_italiano(self) -> None:
        spin = NumericSpinBox()
        spin.setLocale(QLocale("it_IT"))
        spin.setDecimals(2)

        for value_text in ("1.25", "1,25"):
            with self.subTest(value_text=value_text):
                spin.lineEdit().setText(value_text)
                spin.interpretText()
                self.assertEqual(spin.value(), 1.25)
                self.assertEqual(spin.text(), "1,25")

    def test_drag_dalla_maniglia_segue_il_mouse(self) -> None:
        slider = self.row.slider
        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        handle = slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider)
        start = handle.center()
        end = start + QPoint(40, 0)

        QTest.mousePress(slider, Qt.LeftButton, pos=start)
        QTest.mouseMove(slider, end, 50)
        QTest.mouseRelease(slider, Qt.LeftButton, pos=end)
        self.app.processEvents()

        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        moved_handle = slider.style().subControlRect(
            QStyle.CC_Slider,
            option,
            QStyle.SC_SliderHandle,
            slider,
        )
        self.assertGreater(self.row.value(), 60)
        self.assertLessEqual(abs(moved_handle.center().x() - end.x()), 2)
        self.assertEqual(slider.value(), round(self.row.value()))

    def test_drag_dalla_maniglia_segue_il_mouse_per_intervalli_proprieta(self) -> None:
        cases = (
            (0.2, 4.0, 1.2, 2),
            (-200, 200, 0, 1),
            (-180, 180, 0, 0),
            (-50, 500, 120, 1),
        )
        for minimum, maximum, value, decimals in cases:
            with self.subTest(minimum=minimum, maximum=maximum, decimals=decimals):
                row = SliderRow("Valore", minimum, maximum, value, decimals=decimals)
                row.resize(300, 60)
                row.show()
                self.app.processEvents()
                slider = row.slider
                option = QStyleOptionSlider()
                slider.initStyleOption(option)
                handle = slider.style().subControlRect(
                    QStyle.CC_Slider,
                    option,
                    QStyle.SC_SliderHandle,
                    slider,
                )
                start = handle.center()
                end = start + QPoint(40, 0)

                QTest.mousePress(slider, Qt.LeftButton, pos=start)
                QTest.mouseMove(slider, end, 50)
                QTest.mouseRelease(slider, Qt.LeftButton, pos=end)
                self.app.processEvents()

                option = QStyleOptionSlider()
                slider.initStyleOption(option)
                moved_handle = slider.style().subControlRect(
                    QStyle.CC_Slider,
                    option,
                    QStyle.SC_SliderHandle,
                    slider,
                )
                self.assertLessEqual(abs(moved_handle.center().x() - end.x()), 2)
                row.close()
                row.deleteLater()

    def test_drag_dalla_maniglia_raggiunge_entrambi_gli_estremi(self) -> None:
        slider = self.row.slider
        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        handle = slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider)
        center = handle.center()

        QTest.mousePress(slider, Qt.LeftButton, pos=center + QPoint(5, 0))
        QTest.mouseMove(slider, QPoint(slider.width() - 1, center.y()), 50)
        QTest.mouseRelease(slider, Qt.LeftButton, pos=QPoint(slider.width() - 1, center.y()))
        self.app.processEvents()
        self.assertEqual(slider.value(), slider.maximum())

        slider.setValue(50)
        self.app.processEvents()
        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        handle = slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider)
        center = handle.center()

        QTest.mousePress(slider, Qt.LeftButton, pos=center - QPoint(5, 0))
        QTest.mouseMove(slider, QPoint(0, center.y()), 50)
        QTest.mouseRelease(slider, Qt.LeftButton, pos=QPoint(0, center.y()))
        self.app.processEvents()
        self.assertEqual(slider.value(), slider.minimum())

    def test_drag_aggiorna_spin_e_conferma(self) -> None:
        commits: list[float] = []
        self.row.value_committed.connect(commits.append)
        slider = self.row.slider
        start = QPoint(slider.width() // 2, slider.height() // 2)
        end = QPoint(slider.width() * 3 // 4, slider.height() // 2)

        QTest.mousePress(slider, Qt.LeftButton, pos=start)
        QTest.mouseMove(slider, end, 50)
        QTest.mouseRelease(slider, Qt.LeftButton, pos=end)
        self.app.processEvents()

        self.assertGreater(self.row.value(), 60)
        self.assertEqual(commits, [self.row.value()])

    def test_rotellina_continua_a_modificare_il_valore(self) -> None:
        slider = self.row.slider
        point = QPointF(slider.width() / 2, slider.height() / 2)
        event = QWheelEvent(
            point,
            point,
            QPoint(),
            QPoint(0, 120),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )

        self.app.sendEvent(slider, event)

        self.assertNotEqual(self.row.value(), 50)


if __name__ == "__main__":
    unittest.main(verbosity=2)
