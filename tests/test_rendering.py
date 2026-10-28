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

from models.document import ComicDocument, EffectParams, Page, Panel, PhotoState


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
        export_page_image(self._doc().pages[0], str(out), RenderOptions(dpi=72, include_bleed=False, crop_marks=False))
        im = Image.open(out)
        s = 72 / 25.4
        # cover su un riquadro 170×120 mm (più largo della foto 4:3): la foto
        # riempie la larghezza e viene ritagliata in verticale, quindi la metà
        # alta resta in alto e la metà bassa in basso (orientamento corretto).
        top = im.getpixel((int(100 * s), int(30 * s)))
        bottom = im.getpixel((int(100 * s), int(130 * s)))
        self.assertGreater(top[0], 120, f"alto non rosso: {top}")
        self.assertGreater(bottom[2], 120, f"basso non blu: {bottom}")

    def test_pixel_e_dpi_pagina(self) -> None:
        from export.image_export import RenderOptions, export_page_image, page_pixel_size

        page = self._doc().pages[0]
        opts = RenderOptions(dpi=150, include_bleed=True, crop_marks=True)
        w_px, h_px = page_pixel_size(page, opts)
        # A4 210×297 + bleed 6 + margini 20 = 236×323 mm a 150 DPI
        self.assertEqual(w_px, round(236 * 150 / 25.4))
        out = Path(self.tmp.name) / "a4.png"
        export_page_image(page, str(out), opts)
        with Image.open(out) as im:
            self.assertEqual(im.size, (w_px, h_px))
            self.assertAlmostEqual(im.info["dpi"][0], 150, delta=0.5)

    def test_effetti_non_distruttivi(self) -> None:
        from effects.engine import apply_effect

        arr = np.random.randint(0, 255, (120, 160, 3), dtype=np.uint8)
        for eid in ("cartoon", "pencil", "ink", "halftone", "noir", "hatching"):
            out = apply_effect(arr, EffectParams(effect_id=eid, colors=6))
            self.assertEqual(out.shape, arr.shape, f"forma cambiata per {eid}")
            self.assertEqual(out.dtype, np.uint8)

    def test_progetto_roundtrip(self) -> None:
        from export.project_io import load_project, save_project

        doc = self._doc()
        doc.pages.append(Page(name="Pagina 2"))
        path = Path(self.tmp.name) / "progetto.fum"
        save_project(doc, str(path))
        self.assertTrue(path.exists())
        again = load_project(str(path))
        self.assertEqual(len(again.pages), 2)
        photo = again.pages[0].panels[0].photo
        self.assertIsNotNone(photo)
        self.assertTrue(Path(photo.path).exists(), "foto non ritrovata dopo la riapertura")

    def test_pdf_pagina_e_dimensioni(self) -> None:
        from export.pdf_export import PdfOptions, export_pdf

        try:
            from pypdf import PdfReader
        except ImportError:  # pragma: no cover
            self.skipTest("pypdf non installato")
        doc = self._doc()
        path = Path(self.tmp.name) / "albo.pdf"
        export_pdf(doc, str(path), PdfOptions(dpi=150, pages=[0]))
        reader = PdfReader(str(path))
        self.assertEqual(len(reader.pages), 1)
        box = reader.pages[0].mediabox
        mm = (float(box.width) / 72 * 25.4, float(box.height) / 72 * 25.4)
        # A4 + bleed 3 mm per lato + margine 10 mm per i segni di taglio
        self.assertAlmostEqual(mm[0], 236.0, delta=0.6)
        self.assertAlmostEqual(mm[1], 323.0, delta=0.6)
        self.assertGreater(path.stat().st_size, 5000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
