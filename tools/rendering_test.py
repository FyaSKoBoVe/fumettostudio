"""Test end-to-end headless: crea un fumetto, salva, riapre ed esporta.

Non serve uno schermo (``QT_QPA_PLATFORM=offscreen``): genera un progetto
d'esempio, verifica il round-trip JSON, rende una pagina a 150 DPI e produce un
PDF, controllando dimensioni e numero pagine.

Uso::

    python tools/rendering_test.py            # crea example/ e stampa il report
    python -m unittest tests.test_rendering   # solo i controlli automatici
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image
from PySide6.QtWidgets import QApplication

from models.document import (
    Balloon,
    ComicDocument,
    EffectParams,
    PageSettings,
    Panel,
    PhotoState,
    TextBox,
    TitleStyle,
    new_id,
)


def sample_photo(path: Path, w: int = 1800, h: int = 2400) -> Path:
    """Crea una foto di prova (gradiente + soggetto) se non esiste."""
    if path.exists():
        return path
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    base = np.stack(
        [
            120 + 80 * np.sin(xx / 180.0),
            110 + 70 * np.cos(yy / 220.0),
            150 + 60 * np.sin((xx + yy) / 260.0),
        ],
        axis=-1,
    )
    # "soggetto" centrale
    mask = ((xx - w * 0.5) ** 2 / (w * 0.25) ** 2 + (yy - h * 0.45) ** 2 / (h * 0.28) ** 2) < 1
    base[mask] = base[mask] * 0.55 + np.array([150, 60, 50]) * 0.45
    img = np.clip(base, 0, 255).astype(np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img).save(path, quality=92)
    return path


def build_demo(photo: Path) -> ComicDocument:
    """Costruisce un documento d'esempio con due pagine."""
    doc = ComicDocument(title="La Città Senza Luce", author="Studio di prova")
    page = doc.pages[0]
    page.name = "Pagina 1"
    page.settings = PageSettings(format_key="a4", margin_mm=10, safe_mm=6, bleed_mm=3, gutter_mm=4)
    w, h = page.settings.size()
    # template 1 grande + 2 piccole
    big = Panel(id=new_id("pnl"), x=10, y=55, w=190, h=150, border_pt=2.2, z=0)
    small1 = Panel(id=new_id("pnl"), x=10, y=210, w=92, h=77, border_pt=2.2, z=1)
    small2 = Panel(id=new_id("pnl"), x=108, y=210, w=92, h=77, border_pt=2.2, z=2)
    small1.caption.text = "La città dorme. Io no."
    small2.caption.text = "«Un altro caso impossibile.»"
    small2.caption.font_family = "Comic Neue"
    for panel in (big, small1, small2):
        panel.photo = PhotoState(path=str(photo), src_w=1800, src_h=2400)
        panel.photo.effect = EffectParams(effect_id="cartoon", colors=6, mono="color", ref_dpi=110)
        page.panels.append(panel)
    small2.photo.effect = EffectParams(effect_id="noir", threshold=0.5, mono="bw", ref_dpi=110)
    page.balloons.append(
        Balloon(
            id=new_id("bal"),
            kind="oval",
            x=30,
            y=70,
            w=50,
            h=26,
            tail_x=55,
            tail_y=120,
            text="Che silenzio…",
            font_family="Comic Neue",
            z=1,
        )
    )
    page.texts.append(
        TextBox(
            id=new_id("txt"),
            text="CRASH!",
            x=110,
            y=60,
            w=80,
            h=26,
            font_family="Bangers",
            font_size_pt=54,
            rotation_deg=-12,
            outline_pt=1.2,
            shadow=True,
            z=1,
        )
    )
    page.title = TitleStyle(
        text="LA CITTÀ SENZA LUCE", enabled=True, banner=True, x=10, y=12, w=190, h=32, font_size_pt=44
    )
    # seconda pagina con altro layout
    page2 = page.copy()
    page2.name = "Pagina 2"
    page2.title.text = "CAPITOLO 2"
    doc.pages.append(page2)
    return doc


def run() -> int:
    """Esegue il test completo e stampa un report."""
    QApplication.instance() or QApplication(sys.argv)
    out = ROOT / "examples"
    out.mkdir(exist_ok=True)
    photo = sample_photo(out / "foto_prova.jpg")
    doc = build_demo(photo)

    from export.image_export import RenderOptions, export_page_image, page_pixel_size
    from export.pdf_export import PdfOptions, export_pdf
    from export.project_io import load_project, save_project

    t0 = time.time()
    proj = save_project(doc, out / "esempio.fum")
    reopened = load_project(proj)
    assert len(reopened.pages) == 2, "pagine perse nel salvataggio"
    assert reopened.pages[0].panels[0].photo is not None
    assert Path(reopened.pages[0].panels[0].photo.path).exists(), "foto non ritrovata"
    print(f"✓ progetto salvato e riaperto: {proj} ({os.path.getsize(proj) / 1024:.0f} kB)")

    opts = RenderOptions(dpi=150, include_bleed=True, crop_marks=True, color_mode="rgb")
    w_px, h_px = page_pixel_size(doc.pages[0], opts)
    png = out / "pagina1_150dpi.png"
    export_page_image(doc.pages[0], str(png), opts)
    from PIL import Image as PILImage

    with PILImage.open(png) as im:
        dpi = im.info.get("dpi")
        assert im.size == (w_px, h_px), f"dimensioni immagine {im.size} != {(w_px, h_px)}"
        assert dpi and abs(dpi[0] - 150) < 1, f"DPI non scritti: {dpi}"
    print(f"✓ PNG {w_px}×{h_px} px, DPI {dpi}")

    pdf = out / "esempio.pdf"
    export_pdf(doc, str(pdf), PdfOptions(dpi=300, jpeg_quality=90, pages=[0]))
    size = os.path.getsize(pdf)
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf))
        box = reader.pages[0].mediabox
        mm = (float(box.width) / 72 * 25.4, float(box.height) / 72 * 25.4)
        print(f"✓ PDF {len(reader.pages)} pagina/e, {mm[0]:.1f}×{mm[1]:.1f} mm, {size / 1e6:.2f} MB")
    except ImportError:  # pragma: no cover
        print(f"✓ PDF creato ({size / 1e6:.2f} MB) — installa pypdf per verificare le pagine")
    print(f"totale {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
