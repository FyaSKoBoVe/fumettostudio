"""Esportazione PDF multipagina con reportlab.

Strategia per la qualità tipografica:

* **Foto**: compresse in JPEG (qualità scelta) o PNG senza perdita, alla
  risoluzione del DPI richiesto, ritagliate al poligono della vignetta;
* **Bordi, fumetti, testi e titoli**: disegnati *come vettori* in un PDF
  ''stato'' (una "pagina" per ogni pagina del fumetto) stampato su una pagina
  trasparente, poi sovrapposto alle foto. Il testo viene emesso come **contorni
  dei glifi** (``QPainterPath``): è vettoriale e identico all'anteprima, senza
  dipendere dall'incorporamento del TTF (che cambierebbe le metriche di Qt).
* **Segni di taglio**: vettoriali, fuori dall'area di bleed.

Il risultato è un PDF stampabile: dimensioni pagina esatte in mm, bleed
opzionale, testo/forme vettoriali, immagini alla risoluzione scelta.
"""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageSize, QPainter, QPdfWriter
from reportlab.lib.utils import ImageReader

import core.render as R
from core import imageio
from core.units import scale_for_dpi
from models.document import ComicDocument, EffectParams, Page
from ui import photo_pipeline as pp

Progress = Callable[[float, str], None]

PT_PER_MM = 72.0 / 25.4


@dataclass
class PdfOptions:
    """Opzioni dell'esportazione PDF."""

    dpi: int = 300
    include_bleed: bool = True
    crop_marks: bool = True
    color_mode: str = "rgb"  # rgb | gray | cmyk
    icc_profile: str = ""  # profilo CMYK/grigio (vuoto = primo disponibile)
    jpeg_quality: int = 92  # 100 = compressione senza perdita (PNG/Flate)
    lossless: bool = False
    pages: list[int] | None = None  # indici 0-based; None = tutte
    title: str = ""
    author: str = ""
    max_megapixels: float = 200.0


def _page_size_pt(page: Page, opts: PdfOptions) -> tuple[float, float]:
    w, h = page.settings.size()
    bleed = page.settings.bleed_mm if opts.include_bleed else 0.0
    extra = page.settings.margin_mm if opts.crop_marks else 0.0
    return ((w + 2 * bleed + 2 * extra) * PT_PER_MM, (h + 2 * bleed + 2 * extra) * PT_PER_MM)


def _vector_layer(page: Page, opts: PdfOptions, out_pdf: str) -> tuple[float, float]:
    """Scrive un PDF con i soli elementi vettoriali della pagina (trasparente)."""
    w_pt, h_pt = _page_size_pt(page, opts)
    dpi = 72.0 * 16  # risoluzione interna alta: i path vengono convertiti in vettori nel PDF
    writer = QPdfWriter(out_pdf)
    writer.setResolution(int(dpi))
    writer.setPageSize(QPageSize(QSizeF(w_pt / 72.0 * 25.4, h_pt / 72.0 * 25.4), QPageSize.Millimeter))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    writer.setTitle(opts.title or page.name)
    writer.setCreator("Fumetto Studio")
    painter = QPainter(writer)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    painter.fillRect(QRectF(0, 0, writer.width(), writer.height()), Qt.transparent)
    # La pagina del PDF è PDF-friendly: gli elementi (0,0)-(w,h) del rifilo
    # vanno spostati della parte di bleed e del margine dei segni di taglio.
    px_per_mm = dpi / 25.4
    bleed = page.settings.bleed_mm if opts.include_bleed else 0.0
    extra = page.settings.margin_mm if opts.crop_marks else 0.0
    painter.translate((bleed + extra) * px_per_mm, (bleed + extra) * px_per_mm)
    painter.scale(px_per_mm, px_per_mm)
    _draw_vectors(painter, page)
    if opts.crop_marks:
        R.draw_crop_marks(painter, page.settings)
    painter.end()
    return w_pt, h_pt


def _draw_vectors(painter: QPainter, page: Page) -> None:
    """Elementi vettoriali (bordi, fumetti, testi, titolo) di una pagina.

    ``skip_panels`` contiene gli id delle vignette con foto: il loro bordo e la
    loro didascalia sono già stati disegnati *sopra* la foto nel livello base,
    così restano leggibili anche su foto scure.
    """
    order = [lay.kind for lay in page.layers]
    panel_balloon_start = min(
        (
            order.index(kind)
            for kind in ("panels", "balloons")
            if kind in order and page.layer_visible(kind)
        ),
        default=-1,
    )
    panel_balloon_drawn = False
    for layer_index, kind in enumerate(order):
        lay = page.layer(kind)
        if not lay.visible:
            continue
        if kind in ("panels", "balloons"):
            if panel_balloon_drawn or layer_index != panel_balloon_start:
                continue
            panel_balloon_drawn = True
            drawable = []
            if page.layer_visible("panels"):
                drawable.extend(
                    (page.layer_index(panel.layer) * 1000.0 + panel.z, "panel", panel)
                    for panel in page.panels
                    if panel.visible
                )
            if page.layer_visible("balloons"):
                drawable.extend(
                    (page.layer_index("balloons") * 1000.0 + balloon.z, "balloon", balloon)
                    for balloon in page.balloons
                    if balloon.visible
                )
            for _z, element_kind, element in sorted(drawable, key=lambda entry: entry[0]):
                if element_kind == "panel":
                    if element.border_pt > 0:
                        R.draw_panel_border(painter, element)
                    if element.caption.enabled and element.photo is None:
                        R.draw_caption(painter, element)
                else:
                    R.draw_balloon(painter, element)
        elif kind == "text":
            for box in sorted(page.texts, key=lambda t: t.z):
                R.draw_textbox(painter, box)
        elif kind == "title" and page.title.enabled:
            R.draw_title(painter, page.title)


def _unused_photo_streams(page: Page, opts: PdfOptions, progress: Progress | None = None) -> dict:
    """Prepara (JPEG/PNG bytes, larghezza mm, altezza mm, offset mm) per vignetta."""
    from reportlab.lib.utils import ImageReader

    streams: dict = {}
    panels = [p for p in page.panels if p.photo is not None and p.visible]
    total = max(1, len(panels))
    for i, panel in enumerate(panels):
        if progress:
            progress(0.05 + 0.5 * i / total, f"Foto {i + 1}/{total}")
        try:
            src = imageio.load_image(panel.photo.path)
        except (OSError, imageio.ImageLoadError) as exc:
            print(f"[pdf] foto non disponibile: {exc}")
            continue
        w_px, h_px = pp.photo_window_px(panel, opts.dpi, opts.max_megapixels * 1e6 * 0.5)
        composed = pp.render_photo(src, panel.photo, panel, w_px, h_px, opts.dpi)
        effect = panel.photo.effect
        if effect.enabled and effect.effect_id != "none":
            try:
                from effects.engine import EFFECTS

                fn = EFFECTS.get(effect.effect_id)
                if fn is not None:
                    composed = fn.func(composed, effect, scale_for_dpi(max(1.0, effect.ref_dpi), opts.dpi))
            except Exception as exc:  # pragma: no cover
                print(f"[pdf] effetto non applicato: {exc}")
        # Ritaglio al poligono della vignetta (maschera razionale per corner radius)
        mask, bbox = _panel_mask(panel, composed.shape[1], composed.shape[0], opts.dpi)
        masked = np.dstack([composed, mask])
        if opts.color_mode == "gray":
            gray = np.dot(composed[..., :3], [0.299, 0.587, 0.114]).astype(np.uint8)
            masked = np.dstack([gray, gray, gray, mask])
        if opts.lossless:
            blob = imageio.encode_png_bytes(masked[..., :3], opts.dpi)
            # la trasparenza non è supportata da reportlab su JPEG: usiamo il bianco per il bordo
            masked = np.where(mask[..., None] > 0, masked, 255)
            blob = imageio.encode_png_bytes(masked[..., :3].astype(np.uint8), opts.dpi)
        else:
            white_bg = np.where(mask[..., None] > 0, masked, 255)
            blob = imageio.encode_jpeg_bytes(white_bg[..., :3].astype(np.uint8), opts.jpeg_quality, opts.dpi)
        streams[panel.id] = (blob, bbox, ImageReader)
    return streams


def _panel_mask(panel, w: int, h: int):
    """Maschera (0/255) del poligono della vignetta e bounding box in mm."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainter, QPainterPath, QPolygonF

    b = panel.bounds()
    img = QImage(w, h, QImage.Format_Grayscale8)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, False)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#ffffff"))
    pts = [(x - b.x, y - b.y) for x, y in panel.outline()]
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    path.closeSubpath()
    p.drawPath(path)
    p.end()
    m = np.frombuffer(img.constBits(), np.uint8).reshape((h, img.bytesPerLine()))[:, :w].copy()
    return m, b


def _photo_blob(panel, opts: PdfOptions) -> bytes:
    """Renderizza la foto di una vignetta (con effetto) e la comprime per il PDF."""
    src = imageio.load_image(panel.photo.path)
    w_px, h_px = pp.photo_window_px(panel, opts.dpi, opts.max_megapixels * 1e6 * 0.5)
    composed = pp.render_photo(src, panel.photo, panel, w_px, h_px, opts.dpi)
    effect = panel.photo.effect
    if effect.enabled and effect.effect_id != "none":
        try:
            from effects.engine import apply_effect

            effect = EffectParams.from_dict(effect.to_dict())
            effect.render_dpi = float(opts.dpi)
            composed = apply_effect(composed, effect, image_id=panel.id)
        except Exception as exc:  # pragma: no cover
            print(f"[pdf] effetto non applicato: {exc}")
    if opts.color_mode == "gray":
        from core import color

        if opts.icc_profile:
            gray = color.convert_rgb(composed, "gray", opts.icc_profile)
        else:
            gray = np.dot(composed[..., :3], [0.299, 0.587, 0.114]).astype(np.uint8)
        composed = np.dstack([gray, gray, gray])
    elif opts.color_mode == "cmyk":
        # Nel PDF la foto resta RGB, ma i colori vengono prima convertiti in
        # CMYK con il profilo scelto e poi riportati in RGB: è l'aspetto che
        # avrà la stampa su quella carta/condizione (soft proof).
        from core import color

        cmyk = color.convert_rgb(composed, "cmyk", opts.icc_profile)
        composed = color.cmyk_to_rgb(cmyk, opts.icc_profile) if cmyk.shape[2] == 4 else composed
    # Nessuna maschera qui: il ritaglio al poligono lo fa il PDF disegnando la
    # foto dentro il path della vignetta. (Una verifica binarizzazione della
    # maschera renderebbe tutta l'immagine bianca.)
    composed = np.ascontiguousarray(composed, dtype=np.uint8)
    if opts.lossless:
        return imageio.encode_png_bytes(composed, opts.dpi)
    return imageio.encode_jpeg_bytes(composed, max(40, min(100, opts.jpeg_quality)), opts.dpi)


def _clip_path(canvas, panel, offset_mm: float, page_h_pt: float) -> None:
    """Ritaglia il canvas PDF al poligono della vignetta (clip vettoriale)."""
    path = canvas.beginPath()
    pts = panel.outline()
    if not pts:
        return
    first = True
    for x, y in pts:
        px = (x + offset_mm) * PT_PER_MM
        py = page_h_pt - (y + offset_mm) * PT_PER_MM
        if first:
            path.moveTo(px, py)
            first = False
        else:
            path.lineTo(px, py)
    path.close()
    canvas.saveState()
    canvas.clipPath(path, stroke=0, fill=0)


def _register_ttf(pdf_canvas, font_path, family: str) -> str | None:
    """Registra un TTF nel PDF (incorporamento) e restituisce il nome da usare.

    Se il file non è leggibile (font mancante) restituisce ``None``: il
    chiamante ripiega su Helvetica.
    """
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    name = f"FS-{family.replace(' ', '')}"
    if name in pdfmetrics.getRegisteredFontNames():
        return name
    try:
        pdfmetrics.registerFont(TTFont(name, str(font_path)))
        return name
    except Exception as exc:  # pragma: no cover - dipende dal file font
        print(f"[pdf] font {family} non incorporabile: {exc}")
        return None


def _font_for(cap, pdf_canvas=None) -> tuple[str, str]:
    """(nome_font_reportlab, path) per la didascalia: TTF incorporato o ripiego."""
    from core.fonts import registry

    style = "bold" if cap.bold else "regular"
    path, base = registry().pdf_font(cap.font_family, style)
    if path is not None and pdf_canvas is not None:
        name = _register_ttf(pdf_canvas, path, f"{cap.font_family}-{style}")
        if name:
            return name, str(path)
    return base or "Helvetica", ""


def _draw_panel_caption_searchable(canvas, panel, offset_mm: float, page_h_pt: float) -> None:
    """Disegna la didascalia della vignetta nel PDF mantenendo il testo selezionabile."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    b = panel.bounds()
    cap = panel.caption
    h_cap = panel.caption_height_mm()
    if not cap.enabled or not cap.text.strip() or h_cap <= 0:
        return
    x0 = (b.x + offset_mm) * PT_PER_MM
    y0 = page_h_pt - (b.bottom + offset_mm) * PT_PER_MM
    w = b.w * PT_PER_MM
    h = h_cap * PT_PER_MM
    canvas.setFillColor(_hex_color(cap.bg_color))
    canvas.setStrokeColor(_hex_color(cap.border_color))
    canvas.setLineWidth(max(0.1, cap.border_pt) * PT_PER_MM)
    canvas.rect(x0, y0, w, h, stroke=1, fill=1)
    canvas.setFillColor(_hex_color(cap.color))
    size = cap.font_size_pt
    font_name, _font_path = _font_for(cap, canvas)
    canvas.setFont(font_name, size)
    text = cap.text.upper() if cap.uppercase else cap.text
    text_rect = R.caption_text_rect(panel)
    text_x = (text_rect.x + offset_mm) * PT_PER_MM
    text_bottom = page_h_pt - (text_rect.y + text_rect.h + offset_mm) * PT_PER_MM
    max_w = text_rect.w * PT_PER_MM
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if stringWidth(candidate, font_name, size) <= max_w or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    y = text_bottom + text_rect.h * PT_PER_MM - size * 0.85
    for line in lines:
        if y < text_bottom:
            break
        canvas.drawString(text_x, y, line)
        y -= size * 1.18


def _hex_color(value: str) -> tuple[float, float, float]:
    """Colore CSS → tupla RGB 0..1 per reportlab."""
    c = QColor(value)
    if not c.isValid():
        c = QColor("#000000")
    return (c.redF(), c.greenF(), c.blueF())


def _revision_color(page: Page) -> tuple[float, float, float]:
    """Colore di fondo della carta (RGB 0..1)."""
    if page.settings.paper == "aged":
        c = QColor("#f3e7c7")
    elif page.settings.paper == "color":
        c = QColor(page.settings.paper_color)
    else:
        c = QColor("#ffffff")
    return (c.redF(), c.greenF(), c.blueF())


def export_pdf(
    doc: ComicDocument,
    path: str,
    opts: PdfOptions | None = None,
    progress: Progress | None = None,
) -> str:
    """Esporta l'albo in PDF multipagina.

    Args:
        doc: documento completo.
        path: file PDF di destinazione.
        opts: opzioni (default: tutte le pagine, 300 DPI, bleed e crop marks).
        progress: callback ``(frazione, messaggio)`` per la barra di avanzamento.

    Returns:
        Il percorso del PDF creato.
    """
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas as rl_canvas

    opts = opts or PdfOptions()
    indices = opts.pages if opts.pages is not None else list(range(len(doc.pages)))
    if not indices:
        raise ValueError("Nessuna pagina da esportare.")
    tmpdir = tempfile.mkdtemp(prefix="fumetto_pdf_")
    base_pdf = os.path.join(tmpdir, "base.pdf")
    canvas = rl_canvas.Canvas(base_pdf, pagesize=(595, 842), pageCompression=1)
    canvas.setTitle(opts.title or doc.title)
    canvas.setAuthor(opts.author or doc.author)
    canvas.setCreator("Fumetto Studio")
    total = len(indices)
    start = time.time()
    layers: list[str] = []
    try:
        for n, idx in enumerate(indices):
            page = doc.pages[idx]
            w_pt, h_pt = _page_size_pt(page, opts)
            canvas.setPageSize((w_pt, h_pt))
            bleed = page.settings.bleed_mm if opts.include_bleed else 0.0
            extra = page.settings.margin_mm if opts.crop_marks else 0.0
            # 1) fondo della carta
            if page.settings.paper != "white":
                canvas.setFillColorRGB(*_revision_color(page))
                canvas.rect(0, 0, w_pt, h_pt, stroke=0, fill=1)
            if page.settings.background_image_path:
                background_path = page.settings.background_image_path
                if not os.path.isfile(background_path):
                    raise FileNotFoundError(f"Immagine di sfondo non trovata: {background_path}")
                canvas.drawImage(
                    background_path,
                    (bleed + extra) * PT_PER_MM,
                    (bleed + extra) * PT_PER_MM,
                    width=page.settings.width_mm * PT_PER_MM,
                    height=page.settings.height_mm * PT_PER_MM,
                    preserveAspectRatio=False,
                    mask="auto",
                )
            # 2) foto, nell'ordine delle vignette (poi bordo e didascalia sopra)
            for panel in sorted(page.panels, key=lambda p: p.z):
                if not panel.visible or panel.photo is None:
                    continue
                if progress:
                    progress((n + 0.4) / total, f"Pagina {n + 1}/{total}: foto")
                try:
                    blob = _photo_blob(panel, opts)
                except Exception as exc:  # pragma: no cover
                    print(f"[pdf] vignetta saltata: {exc}")
                    continue
                b = panel.bounds()
                x = (b.x + bleed + extra) * PT_PER_MM
                y = h_pt - (b.y + b.h + bleed + extra) * PT_PER_MM
                # La foto è ritagliata al poligono della vignetta (clip PDF).
                _clip_path(canvas, panel, bleed + extra, h_pt)
                canvas.drawImage(
                    ImageReader(io.BytesIO(blob)),
                    x,
                    y,
                    width=b.w * PT_PER_MM,
                    height=b.h * PT_PER_MM,
                    preserveAspectRatio=False,
                    mask=None,
                )
                canvas.restoreState()
                _draw_panel_caption_searchable(canvas, panel, bleed + extra, h_pt)
            canvas.showPage()
            if progress:
                progress((n + 0.6) / total, f"Pagina {n + 1}/{total}: testi e bordi")
            # 3) livello vettoriale della pagina
            layer_pdf = os.path.join(tmpdir, f"layer_{n}.pdf")
            _vector_layer(page, opts, layer_pdf)
            layers.append(layer_pdf)
        canvas.save()

        # 4) sovrapposizione dei livelli vettoriali
        if progress:
            progress(0.92, "Unione dei livelli")
        writer = PdfWriter()
        base_reader = PdfReader(base_pdf)
        for i, base_page in enumerate(base_reader.pages):
            layer_reader = PdfReader(layers[i]) if i < len(layers) else None
            if layer_reader is not None and layer_reader.pages:
                base_page.merge_page(layer_reader.pages[0])
            writer.add_page(base_page)
        if opts.color_mode == "cmyk":
            from core import color as _color

            prof = _color.find_profile(opts.icc_profile, "cmyk")
            print(
                f"[pdf] foto convertite in CMYK con «{prof.name if prof else 'formula approssimata'}» "
                f"e riportate in RGB per il PDF (soft proof)."
            )
        descriptor, tmp_out = tempfile.mkstemp(suffix=".pdf", dir=tmpdir)
        os.close(descriptor)
        with open(tmp_out, "wb") as fh:
            writer.write(fh)
        os.replace(tmp_out, path)
    finally:
        for name in os.listdir(tmpdir):
            with contextlib.suppress(OSError):
                os.remove(os.path.join(tmpdir, name))
        with contextlib.suppress(OSError):
            os.rmdir(tmpdir)
    print(f"[pdf] {total} pagine in {time.time() - start:.1f}s → {path}")
    return path


# --- stime basate su misure reali (calibrate sul campo, non su valori a caso) ---
SECONDS_PER_MEGAPIXEL = 1.35
"""Tempo misurato per ricomporre + applicare un effetto a 1 MP (300/600 DPI)."""
SECONDS_PER_PAGE = 0.35
"""Overhead per pagina (livello vettoriale + unione)."""


def estimate_pdf_size(doc: ComicDocument, opts: PdfOptions | None = None, pages: list[int] | None = None) -> float:
    """Stima in MB del PDF esportato (foto JPEG + vettori).

    La stima usa megapixel delle vignette, bytes/pixel del JPEG alla qualità
    scelta (o del PNG senza perdita) e una quota fissa per i vettori.
    """
    opts = opts or PdfOptions()
    indices = pages if pages is not None else list(range(len(doc.pages)))
    total_bytes = 0.0
    q = max(40, min(100, opts.jpeg_quality)) / 100.0
    bytes_per_px = 0.06 + 0.55 * q**2  # JPEG: ~0,06–0,6 B/px
    if opts.lossless:
        bytes_per_px = 1.1
    for idx in indices:
        page = doc.pages[idx]
        for panel in page.panels:
            if panel.photo is None or not panel.visible:
                continue
            w_px, h_px = pp.photo_window_px(panel, opts.dpi, opts.max_megapixels * 1e6 * 0.5)
            total_bytes += w_px * h_px * bytes_per_px
        total_bytes += 120_000  # vettori, font, metadati per pagina
    return total_bytes / (1024 * 1024)


def estimate_time_seconds(doc: ComicDocument, opts: PdfOptions | None = None, pages: list[int] | None = None) -> float:
    """Stima del tempo di esportazione (secondi) a partire dai megapixel."""
    opts = opts or PdfOptions()
    indices = pages if pages is not None else list(range(len(doc.pages)))
    mp = 0.0
    for idx in indices:
        for panel in doc.pages[idx].panels:
            if panel.photo is None or not panel.visible:
                continue
            w_px, h_px = pp.photo_window_px(panel, opts.dpi, opts.max_megapixels * 1e6 * 0.5)
            mp += w_px * h_px / 1e6
    return SECONDS_PER_PAGE * len(indices) + SECONDS_PER_MEGAPIXEL * mp
