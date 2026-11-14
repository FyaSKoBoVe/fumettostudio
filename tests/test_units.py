"""Test delle conversioni mm ⇄ pixel ⇄ punti ⇄ DPI e della scalatura dei parametri.

Esegui con::

    python -m pytest tests -q        (oppure: python -m unittest discover tests)

I test non richiedono Qt: verificano solo il nucleo "puro" (``core.units``,
``core.page_formats``, ``core.geometry``), che è alla base della correttezza
di anteprima ed esportazione a 300/600 DPI.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import geometry as geo
from core import page_formats as pf
from core import units as u


class TestUnits(unittest.TestCase):
    """Conversioni fondamentali fra unità di stampa."""

    def test_mm_pollici(self) -> None:
        self.assertAlmostEqual(u.mm_to_inch(25.4), 1.0)
        self.assertAlmostEqual(u.inch_to_mm(1.0), 25.4)
        self.assertAlmostEqual(u.inch_to_mm(u.mm_to_inch(210.0)), 210.0)

    def test_mm_px_a_300_dpi(self) -> None:
        # 25.4 mm = 1 pollice = 300 px
        self.assertAlmostEqual(u.mm_to_px(25.4, 300), 300.0)
        self.assertAlmostEqual(u.mm_to_px(210.0, 300), 2480.31, places=2)
        self.assertAlmostEqual(u.px_to_mm(300.0, 300), 25.4)

    def test_mm_px_a_600_dpi(self) -> None:
        self.assertAlmostEqual(u.mm_to_px(25.4, 600), 600.0)
        self.assertEqual(u.mm_to_px_int(25.4, 600), 600)
        self.assertAlmostEqual(u.px_to_mm(600.0, 600), 25.4)

    def test_andata_ritorno(self) -> None:
        for mm in (0.5, 3.0, 9.7, 168.275, 297.0):
            for dpi in (72, 110, 150, 300, 600, 1200):
                px = u.mm_to_px(mm, dpi)
                self.assertAlmostEqual(u.px_to_mm(px, dpi), mm, places=9)

    def test_dpi_non_validi(self) -> None:
        with self.assertRaises(ValueError):
            u.px_to_mm(10, 0)
        with self.assertRaises(ValueError):
            u.px_to_inch(10, -300)

    def test_punti_tipografici(self) -> None:
        # 72 pt = 1 pollice = 25.4 mm
        self.assertAlmostEqual(u.mm_to_pt(25.4), 72.0)
        self.assertAlmostEqual(u.pt_to_mm(72.0), 25.4)
        self.assertAlmostEqual(u.pt_to_px(72.0, 300), 300.0)
        self.assertAlmostEqual(u.px_to_pt(300.0, 300), 72.0)
        self.assertAlmostEqual(u.MM_PER_PT, 25.4 / 72.0)

    def test_retino_lpi(self) -> None:
        # 25.4 LPI = 1 linea per mm
        self.assertAlmostEqual(u.lpi_to_mm(25.4), 1.0)
        self.assertAlmostEqual(u.lpi_to_px(25.4, 300), 300.0 / 25.4)
        with self.assertRaises(ValueError):
            u.lpi_to_mm(0)

    def test_scala_parametri_tra_dpi(self) -> None:
        # Il parametro (es. spessore bordo) deve scalare linearmente con il DPI:
        # 2 px a 110 DPI di anteprima ⇒ ~5.45 px a 300 DPI.
        f = u.scale_for_dpi(110, 300)
        self.assertAlmostEqual(f, 300 / 110)
        self.assertAlmostEqual(2.0 * f, 5.4545, places=3)
        with self.assertRaises(ValueError):
            u.scale_for_dpi(0, 300)

    def test_dpi_effettivi_e_pixel_richiesti(self) -> None:
        # metà pagina A4 (105 mm) con foto da 1240 px ⇒ 300 DPI
        self.assertAlmostEqual(u.effective_dpi(1240, 105.0), 300.0, places=1)
        self.assertEqual(u.required_px(105.0, 300), 1240)
        self.assertEqual(u.required_px(25.4, 600), 600)

    def test_formato_mm(self) -> None:
        self.assertEqual(u.fmt_mm(210.04), "210.0 mm")


class TestPageFormats(unittest.TestCase):
    """Formati pagina e guide (bleed / safe area)."""

    def test_a4(self) -> None:
        self.assertEqual(pf.size_mm("a4"), (210.0, 297.0))
        self.assertEqual(pf.size_mm("a4", "landscape"), (297.0, 210.0))

    def test_comic_usa(self) -> None:
        w, h = pf.size_mm("us_comic")
        self.assertAlmostEqual(w, 168.275, places=3)
        self.assertAlmostEqual(h, 260.35, places=3)
        self.assertAlmostEqual(pf.size_in("us_comic")[0], 6.625, places=6)

    def test_personalizzato(self) -> None:
        self.assertEqual(pf.size_mm("custom", "portrait", (100.0, 150.0)), (100.0, 150.0))
        self.assertEqual(pf.size_mm("custom", "landscape", (100.0, 150.0)), (150.0, 100.0))

    def test_formato_sconosciuto_ripiega_su_a4(self) -> None:
        self.assertEqual(pf.size_mm("non_esiste"), (210.0, 297.0))


class TestPageSettings(unittest.TestCase):
    """Geometria delle guide di pagina (usa models.PageSettings)."""

    def test_valori_predefiniti_safe_area_e_bleed(self) -> None:
        from models.document import PageSettings

        settings = PageSettings()
        self.assertEqual(settings.safe_mm, 10.0)
        self.assertEqual(settings.bleed_mm, 2.0)

        restored = PageSettings.from_dict({"format_key": "a4"})
        self.assertEqual(restored.safe_mm, 10.0)
        self.assertEqual(restored.bleed_mm, 2.0)

    def test_bleed_safe_content(self) -> None:
        from models.document import PageSettings

        s = PageSettings(format_key="a4", margin_mm=10, safe_mm=5, bleed_mm=3)
        self.assertEqual(s.size(), (210.0, 297.0))
        bleed = s.bleed_rect()
        self.assertEqual((bleed.x, bleed.y, bleed.w, bleed.h), (-3.0, -3.0, 216.0, 303.0))
        safe = s.safe_rect()
        self.assertEqual((safe.x, safe.y), (15.0, 15.0))
        content = s.content_rect()
        self.assertEqual((content.x, content.y, content.w, content.h), (10.0, 10.0, 190.0, 277.0))

    def test_pixel_pagina_a4_nei_vari_dpi(self) -> None:
        from models.document import PageSettings

        s = PageSettings(format_key="a4")
        w_mm, h_mm = s.size()
        self.assertEqual(u.mm_to_px_int(w_mm, 300), 2480)
        self.assertEqual(u.mm_to_px_int(h_mm, 300), 3508)
        self.assertEqual(u.mm_to_px_int(w_mm, 600), 4961)
        self.assertEqual(u.mm_to_px_int(h_mm, 600), 7016)


class TestGeometry(unittest.TestCase):
    """Rettangoli, poligoni, inclinazioni e forme delle vignette."""

    def test_rect_basics(self) -> None:
        r = geo.RectMM(10, 20, 100, 50)
        self.assertEqual((r.right, r.bottom), (110, 70))
        self.assertEqual(r.center, (60, 45))
        self.assertEqual(r.shrunk(5).to_tuple(), (15, 25, 90, 40))
        self.assertFalse(r.intersects(geo.RectMM(200, 200, 10, 10)))
        self.assertTrue(r.intersects(geo.RectMM(100, 60, 30, 30)))

    def test_area_e_baricentro_poligono(self) -> None:
        square = [(0, 0), (10, 0), (10, 10), (0, 10)]
        self.assertAlmostEqual(abs(geo.polygon_area(square)), 100.0)
        cx, cy = geo.polygon_centroid(square)
        self.assertAlmostEqual(cx, 5.0)
        self.assertAlmostEqual(cy, 5.0)

    def test_inclinazione(self) -> None:
        pts = geo.rect_to_polygon(geo.RectMM(0, 0, 100, 50))
        sheared = geo.shear_polygon(pts, top_dx=10, bottom_dx=-10)
        top = [p for p in sheared if abs(p[1]) < 1e-9]
        bottom = [p for p in sheared if abs(p[1] - 50) < 1e-9]
        self.assertTrue(all(p[0] in (10, 110) for p in top))
        self.assertTrue(all(p[0] in (-10, 90) for p in bottom))

    def test_ondulazione_e_punte(self) -> None:
        pts = geo.rect_to_polygon(geo.RectMM(0, 0, 60, 40))
        wavy = geo.wavy_polygon(pts, amplitude=1.5, wavelength=4)
        self.assertGreater(len(wavy), len(pts))
        burst = geo.star_polygon(pts, spikes=12, depth_mm=3)
        self.assertGreater(len(burst), 10)

    def test_punto_in_poligono(self) -> None:
        tri = [(0, 0), (10, 0), (0, 10)]
        self.assertTrue(geo.point_in_polygon((1, 1), tri))
        self.assertFalse(geo.point_in_polygon((8, 8), tri))


class TestFonts(unittest.TestCase):
    """Il registro font deve sempre restituire un ripiego utilizzabile."""

    def test_famiglia_nota_e_ripiego(self) -> None:
        from core.fonts import registry

        reg = registry()
        fams = reg.families()
        self.assertIn("Bangers", fams)
        path, base = reg.pdf_font("Bangers", "regular")
        # O il TTF è presente e viene incorporato, oppure si usa un font base PDF.
        self.assertTrue(path is not None or base in ("Helvetica", "Helvetica-Bold"))
        self.assertTrue(reg.display_family("Bangers"))

    def test_manifest_font(self) -> None:
        from core.fonts import download_manifest

        manifest = download_manifest()
        self.assertTrue(all(name.lower().endswith((".ttf", ".otf")) for name in manifest))

    def test_file_mancanti_rispecchiano_solo_il_manifest_di_download(self) -> None:
        import tempfile

        from core.fonts import download_manifest, missing_font_files

        manifest = download_manifest()
        with tempfile.TemporaryDirectory() as temp_dir:
            fonts_dir = Path(temp_dir)
            self.assertEqual(set(missing_font_files(fonts_dir)), set(manifest))
            self.assertNotIn("DejaVuSans.ttf", missing_font_files(fonts_dir))

            for name in manifest:
                (fonts_dir / name).touch()
            self.assertEqual(missing_font_files(fonts_dir), [])

    def test_bubble_sans_disponibile_nel_registro_font(self) -> None:
        from core.fonts import registry

        reg = registry()
        self.assertIn("Bubble Sans", reg.families())
        self.assertEqual(reg.path_for("Bubble Sans").name, "BubbleSans-Regular.otf")

    def test_font_predefinito_per_fumetti_e_didascalie(self) -> None:
        from models.document import Balloon, CaptionStyle

        self.assertEqual(Balloon().font_family, "Bubble Sans")
        self.assertEqual(CaptionStyle().font_family, "Bubble Sans")
        self.assertEqual(Balloon.from_dict({"text": "Test"}).font_family, "Bubble Sans")
        self.assertEqual(CaptionStyle.from_dict({"text": "Test"}).font_family, "Bubble Sans")


if __name__ == "__main__":
    unittest.main(verbosity=2)
