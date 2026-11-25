"""Test che _apply_state() per poligoni aggiorna le anteprime foto di TUTTE le vignette."""

from __future__ import annotations

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
from models.document import ComicDocument, Page, Panel  # noqa: E402

from ui.controller import EditorController  # noqa: E402
from ui.undo import snapshot  # noqa: E402
from core.geometry import rect_to_polygon  # noqa: E402


class FakePreview:
    """Preview finta che registra le chiamate a invalidate."""

    def __init__(self) -> None:
        self.calls: list[tuple[Panel, bool]] = []

    def invalidate(self, panel: Panel, immediate: bool = False) -> None:
        self.calls.append((panel, immediate))

    def request(self, panel: Panel, immediate: bool = False) -> None:
        pass


class TestPolygonPhotoRefresh(unittest.TestCase):
    """Verifica che convertire in poligono non faccia sparire le foto delle altre vignette."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = EditorController()
        self.preview = FakePreview()
        self.controller.preview = self.preview

        doc = ComicDocument()
        page = Page()
        doc.pages = [page]
        self.controller.doc = doc
        self.controller.page_index = 0
        self.controller.scene.set_page(doc, page)

        # Tre vignette con foto
        self.panel1 = Panel(x=10, y=10, w=60, h=80)
        self.panel1.shape = "rect"
        self.panel1.photo = type("P", (), {
            "path": "/tmp/fake.jpg", "zoom": 1.0, "offset_x_mm": 0.0,
            "offset_y_mm": 0.0, "rotation_deg": 0.0, "fit": "cover",
            "crop": (0, 0, 1, 1), "flip_h": False,
            "effect": type("E", (), {"to_dict": lambda self: {}})(),
        })()

        self.panel2 = Panel(x=80, y=10, w=60, h=80)
        self.panel2.shape = "rect"
        self.panel2.photo = type("P", (), {
            "path": "/tmp/fake.jpg", "zoom": 1.0, "offset_x_mm": 0.0,
            "offset_y_mm": 0.0, "rotation_deg": 0.0, "fit": "cover",
            "crop": (0, 0, 1, 1), "flip_h": False,
            "effect": type("E", (), {"to_dict": lambda self: {}})(),
        })()

        self.panel3 = Panel(x=150, y=10, w=60, h=80)
        self.panel3.shape = "rect"
        self.panel3.photo = type("P", (), {
            "path": "/tmp/fake.jpg", "zoom": 1.0, "offset_x_mm": 0.0,
            "offset_y_mm": 0.0, "rotation_deg": 0.0, "fit": "cover",
            "crop": (0, 0, 1, 1), "flip_h": False,
            "effect": type("E", (), {"to_dict": lambda self: {}})(),
        })()

        page.panels = [self.panel1, self.panel2, self.panel3]

    def test_convert_to_polygon_refreshes_all_photos(self):
        """Convertire una vignetta in poligono deve invalidare le foto di tutte le vignette."""
        self.preview.calls.clear()

        # Costruisce uno stato "nuovo" come farebbe il comando al redo:
        # panel2 diventa poligonale con il poligono derivato dal bounding box.
        new_state = snapshot(self.panel2)
        new_state["shape"] = "polygon"
        new_state["polygon"] = rect_to_polygon(self.panel2.bounds())

        # Ora chiamiamo _apply_state come farebbe il comando
        self.controller._apply_state(self.panel2, new_state)

        invalidated = [p.id for p, _ in self.preview.calls]
        self.assertIn(self.panel1.id, invalidated,
                      "la foto della vignetta 1 (rettangolare) non è stata invalidata")
        self.assertIn(self.panel2.id, invalidated,
                      "la foto della vignetta 2 (poligonale) non è stata invalidata")
        self.assertIn(self.panel3.id, invalidated,
                      "la foto della vignetta 3 (rettangolare) non è stata invalidata")

    def test_polygon_move_updates_x_y_w_h(self):
        """Dopo aver spostato un poligono, x/y/w/h del modello devono coincidere con bounds()."""

        self.panel2.set_outline(rect_to_polygon(self.panel2.bounds()))
        self.panel2.shape = "polygon"

        # Simula _commit_move: sposta il poligono di dx=40
        dx, dy = 40, 0
        self.panel2.polygon = [(x + dx, y + dy) for x, y in self.panel2.polygon]
        b = self.panel2.bounds()
        self.panel2.x = b.x
        self.panel2.y = b.y
        self.panel2.w = b.w
        self.panel2.h = b.h

        self.assertEqual(self.panel2.x, 120.0, f"x dovrebbe essere 120, è {self.panel2.x}")
        self.assertEqual(self.panel2.y, 10.0, f"y dovrebbe essere 10, è {self.panel2.y}")
        self.assertEqual(self.panel2.w, 60.0)
        self.assertEqual(self.panel2.h, 80.0)


if __name__ == "__main__":
    unittest.main()
