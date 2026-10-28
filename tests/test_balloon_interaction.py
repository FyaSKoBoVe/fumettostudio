"""Test dell'interazione con i fumetti: ridimensionamento con maniglie e coda trascinabile."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPointF, Qt

from models.document import Balloon


class _FakeMouse:
    """Evento mouse minimo per i metodi degli item (evita QGraphicsSceneMouseEvent)."""

    def __init__(self, local: QPointF, scene: QPointF) -> None:
        self._local = local
        self._scene = scene

    def pos(self) -> QPointF:
        return self._local

    def scenePos(self) -> QPointF:
        return self._scene

    def button(self):
        return Qt.LeftButton

    def modifiers(self):
        return Qt.NoModifier

    def accept(self) -> None:
        return None


class TestBalloonInteraction(unittest.TestCase):
    """Maniglie di ridimensionamento e maniglia della coda."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        from ui.main_window import MainWindow

        self.w = MainWindow()
        self.c = self.w.controller
        self.balloon = Balloon(x=40, y=40, w=50, h=30, tail_x=65, tail_y=110, text="Ciao")
        self.c.add_element(self.balloon)
        self.c.select(self.balloon)
        self.item = self.c.scene.item_for(self.balloon)

    def test_otto_maniglie(self) -> None:
        self.assertEqual(set(self.item._handle_rects()), {"nw", "n", "ne", "e", "se", "s", "sw", "w"})
        self.assertFalse(self.item.tail_handle_rect().isEmpty())

    def test_ridimensionamento_con_undo(self) -> None:
        center = self.item._handle_rects()["se"].center()
        scene = QPointF(40 + center.x(), 40 + center.y())
        self.item.mousePressEvent(_FakeMouse(center, scene))
        self.assertEqual(self.item._resize_handle, "se")
        self.item.mouseMoveEvent(_FakeMouse(center, QPointF(scene.x() + 12, scene.y() + 8)))
        self.item.mouseReleaseEvent(_FakeMouse(center, QPointF(scene.x() + 12, scene.y() + 8)))
        self.assertAlmostEqual(self.balloon.w, 62.0, places=1)
        self.assertAlmostEqual(self.balloon.h, 38.0, places=1)
        self.c.undo.undo()
        self.assertAlmostEqual(self.balloon.w, 50.0, places=1)
        self.assertAlmostEqual(self.balloon.h, 30.0, places=1)

    def test_ridimensionamento_lato_ovest_sposta_origine(self) -> None:
        center = self.item._handle_rects()["w"].center()
        scene = QPointF(40 + center.x(), 40 + center.y())
        self.item.mousePressEvent(_FakeMouse(center, scene))
        self.item.mouseMoveEvent(_FakeMouse(center, QPointF(scene.x() - 10, scene.y())))
        self.item.mouseReleaseEvent(_FakeMouse(center, QPointF(scene.x() - 10, scene.y())))
        self.assertAlmostEqual(self.balloon.x, 30.0, places=1)
        self.assertAlmostEqual(self.balloon.w, 60.0, places=1)

    def test_coda_trascinabile_con_undo(self) -> None:
        center = self.item.tail_handle_center()
        scene = QPointF(self.balloon.tail_x, self.balloon.tail_y)
        self.item.mousePressEvent(_FakeMouse(center, scene))
        self.assertTrue(self.item._tail_drag)
        self.item.mouseMoveEvent(_FakeMouse(center, QPointF(130, 160)))
        self.item.mouseReleaseEvent(_FakeMouse(center, QPointF(130, 160)))
        self.assertAlmostEqual(self.balloon.tail_x, 130.0, places=1)
        self.assertAlmostEqual(self.balloon.tail_y, 160.0, places=1)
        self.c.undo.undo()
        self.assertAlmostEqual(self.balloon.tail_x, 65.0, places=1)

    def test_fumetto_bloccato_non_si_ridimensiona(self) -> None:
        self.balloon.locked = True
        self.item.sync_from_model()
        self.assertIsNone(self.item._handle_at(self.item._handle_rects()["se"].center()))

    def test_allineamento_maniglie_coordinate_locali(self) -> None:
        # Il centro della maniglia della coda mappato in coordinate di scena deve coincidere con (tail_x, tail_y)
        scene_tail = self.item.mapToScene(self.item.tail_handle_center())
        self.assertAlmostEqual(scene_tail.x(), self.balloon.tail_x, places=2)
        self.assertAlmostEqual(scene_tail.y(), self.balloon.tail_y, places=2)

    def test_spostamento_fumetto_sposta_anche_coda(self) -> None:
        old_bx, old_by = self.balloon.x, self.balloon.y
        old_tx, old_ty = self.balloon.tail_x, self.balloon.tail_y
        # Sposta l'item di (25, 15)
        self.item.setPos(old_bx + 25.0, old_by + 15.0)
        self.item.mouseReleaseEvent(_FakeMouse(QPointF(0, 0), QPointF(0, 0)))
        self.assertAlmostEqual(self.balloon.x, old_bx + 25.0, places=1)
        self.assertAlmostEqual(self.balloon.y, old_by + 15.0, places=1)
        self.assertAlmostEqual(self.balloon.tail_x, old_tx + 25.0, places=1)
        self.assertAlmostEqual(self.balloon.tail_y, old_ty + 15.0, places=1)

    def test_font_toolbar_e_azioni(self) -> None:
        initial_size = self.balloon.font_size_pt
        self.w.font_increase(2.0)
        self.assertAlmostEqual(self.balloon.font_size_pt, initial_size + 2.0, places=1)
        self.w.font_decrease(1.0)
        self.assertAlmostEqual(self.balloon.font_size_pt, initial_size + 1.0, places=1)
        self.w.font_toggle_bold()
        self.assertTrue(self.balloon.bold)
        self.w.font_toggle_italic()
        self.assertTrue(self.balloon.italic)
        self.w.font_toggle_uppercase()
        self.assertTrue(self.balloon.uppercase)
        self.w._set_font_family("Liberation Sans")
        self.assertEqual(self.balloon.font_family, "Liberation Sans")

    def test_manuale_dialog(self) -> None:
        from ui.documentation_dialog import DocumentationDialog

        dlg = DocumentationDialog(self.w)
        self.assertIn("Manuale di Fumetto Studio", dlg.browser.toPlainText())
        self.assertIn("Fumetto Studio", dlg.browser.toPlainText())
        dlg.search_edit.setText("balloon")
        dlg.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)

