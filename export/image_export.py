"""Esportazione immagini: rendering delle pagine a 150/300/600 DPI.

Il renderer rasterizza una pagina in **tasselli** (tiling): ogni tile è disegnato
con un painter in millimetri traslato sulla porzione di pagina corrispondente, poi
unito al resto. Così a 600 DPI su A4 (≈ 30 MP) la memoria resta sotto controllo.

La separazione anteprima/export si realizza qui: la foto di ogni vignetta viene
ricaricata e ricomposta alla risoluzione finale con gli stessi parametri scalati.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

import core.render as R
from core import imageio
from core.geometry import RectMM
from core.units import mm_to_px
from models.document import EffectParams, Page
from ui import photo_pipeline as pp
from ui.items import array_to_qimage

Progress = Callable[[float, str], None]


@dataclass
class RenderOptions:
    """Opzioni di rendering di una pagina."""

    dpi: int = 300
    include_bleed: bool = True
    crop_marks: bool = False
    color_mode: str = "rgb"  # rgb | gray | cmyk
    icc_profile: str = ""  # nome (parziale) del profilo CMYK/grigio
    max_megapixels: float = 200.0
    tile_mm: float = 120.0  # lato indicativo dei tasselli
    jpeg_quality: int = 92


@dataclass
class PageRender:
    """Risultato del render di una pagina."""

    image: QImage
    width_px: int
    height_px: int
    dpi: int
    offset_x_mm: float = 0.0  # origine del foglio rispetto al rifilo
    offset_y_mm: float = 0.0


def page_pixel_size(page: Page, options: RenderOptions) -> tuple[int, int]:
    """Dimensioni in pixel della pagina esportata (con bleed e segni di taglio)."""
    w, h = page.settings.size()
    bleed = page.settings.bleed_mm if options.include_bleed else 0.0
    extra = 0.0
    if options.crop_marks:
        extra = page.settings.margin_mm
    return (
        int(round(mm_to_px(w + 2 * bleed + 2 * extra, options.dpi))),
        int(round(mm_to_px(h + 2 * bleed + 2 * extra, options.dpi))),
    )


def _prepare_photos(page: Page, options: RenderOptions, progress: Progress | None = None) -> dict[str, QImage]:
    """Ricompone le foto delle vignette alla risoluzione di stampa (con effetto).

    Restituisce delle ``QImage`` (in formato RGB32, quello nativo del painter):
    sono il formato più compatto e veloce da disegnare e, a differenza delle
    QPixmap, non occupano memoria della GPU.
    """
    images: dict[str, QImage] = {}
    panels = [p for p in page.panels if p.photo is not None and p.visible]
    total = max(1, len(panels))
    for i, panel in enumerate(panels):
        if progress:
            progress(0.05 + 0.55 * i / total, f"Foto {i + 1}/{total}")
        try:
            src = imageio.load_image(panel.photo.path)
        except (OSError, imageio.ImageLoadError) as exc:
            print(f"[export] foto non disponibile per la vignetta: {exc}")
            continue
        w_px, h_px = pp.photo_window_px(panel, options.dpi, options.max_megapixels * 1e6 * 0.5)
        composed = pp.render_photo(src, panel.photo, panel, w_px, h_px, options.dpi)
        # L'effetto riceve la finestra alla risoluzione finale e scala i parametri.
        effect = panel.photo.effect
        if effect.enabled and effect.effect_id != "none":
            try:
                from effects.engine import apply_effect

                # ``render_dpi`` dichiara la risoluzione reale: la scala dei
                # parametri in pixel è esattamente render_dpi / ref_dpi.
                effect = EffectParams.from_dict(effect.to_dict())
                effect.render_dpi = float(options.dpi)
                composed = apply_effect(composed, effect, image_id=panel.id)
            except Exception as exc:  # pragma: no cover - difensivo
                print(f"[export] effetto non applicato: {exc}")
        images[panel.id] = array_to_qimage(composed)
    return images


def _prepare_stickers(page: Page) -> dict[str, QImage]:
    """Carica gli sticker visibili una sola volta prima del rendering a tasselli."""
    from core.stickers import load_sticker_image

    return {
        sticker.id: load_sticker_image(
            sticker.image_path,
            sticker.color_mode,
            sticker.contrast,
            sticker.brightness,
        )
        for sticker in page.stickers
        if sticker.visible and page.layer_visible("overlay")
    }


def _convert_mode(img: QImage, mode: str) -> np.ndarray:
    """QImage → array NumPy nel formato colore richiesto."""
    img = img.convertToFormat(QImage.Format_RGB32)
    w, h = img.width(), img.height()
    ptr = img.constBits()
    arr = np.frombuffer(ptr, np.uint8).reshape((h, img.bytesPerLine()))[:, : w * 4]
    arr = arr.reshape((h, w, 4))[:, :, [2, 1, 0]]  # BGRA → RGB
    if mode == "gray":
        return np.dot(arr[..., :3], [0.299, 0.587, 0.114]).astype(np.uint8)
    if mode == "cmyk":
        # Conversione approssimativa (senza profili ICC): utile per anteprime.
        rgb = arr.astype(np.float32) / 255.0
        k = 1.0 - rgb.max(axis=2)
        denom = np.maximum(1e-6, 1.0 - k)
        c = (1.0 - rgb[..., 0] - k) / denom
        m = (1.0 - rgb[..., 1] - k) / denom
        y = (1.0 - rgb[..., 2] - k) / denom
        return np.dstack([c, m, y, k])
    return np.ascontiguousarray(arr[..., :3])


def render_page(
    page: Page,
    options: RenderOptions,
    progress: Progress | None = None,
    background: bool = True,
) -> PageRender:
    """Rasterizza una pagina in tasselli e restituisce l'immagine completa.

    Args:
        page: pagina del documento.
        options: DPI, bleed, segni di taglio, modalità colore.
        progress: callback ``(frazione 0..1, messaggio)`` per la barra.
        background: disegna la carta di sfondo (per PNG con trasparenza = False).

    Returns:
        ``PageRender`` con l'immagine, le dimensioni e l'origine del foglio.
    """
    start = time.time()
    w_mm, h_mm = page.settings.size()
    bleed = page.settings.bleed_mm if options.include_bleed else 0.0
    extra = page.settings.margin_mm if options.crop_marks else 0.0
    width_px, height_px = page_pixel_size(page, options)

    images = _prepare_photos(page, options, progress)
    stickers = _prepare_stickers(page)
    balloon_images = _prepare_balloon_images(page, options)
    images.update(stickers)
    images.update(balloon_images)

    px_per_mm = options.dpi / 25.4
    image = QImage(width_px, height_px, QImage.Format_RGB32)
    image.fill(QColor("#ffffff"))

    tile_px = max(256, int(options.tile_mm * px_per_mm))
    cols = max(1, math.ceil(width_px / tile_px))
    rows = max(1, math.ceil(height_px / tile_px))
    total_tiles = cols * rows
    done = 0

    # Trasformazione pagina → pixel dell'immagine: origine in (-bleed-extra)
    ox_mm = -bleed - extra
    oy_mm = -bleed - extra

    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    # Sfondo pagina (carta) su tutta l'area del foglio
    if background:
        background_image = None
        if page.settings.background_image_path:
            background_image = QImage(page.settings.background_image_path)
            if background_image.isNull():
                raise RuntimeError(
                    f"Impossibile caricare l'immagine di sfondo: {page.settings.background_image_path}"
                )
            background_image = R.apply_background_image_effect(
                background_image,
                page.settings,
                float(options.dpi),
            )
        painter.save()
        painter.translate(-ox_mm * px_per_mm, -oy_mm * px_per_mm)
        painter.scale(px_per_mm, px_per_mm)
        R.draw_page_background(
            painter,
            RectMM(0, 0, w_mm, h_mm),
            page.settings.paper,
            page.settings.paper_color,
            background_image,
        )
        painter.restore()

    # Tasselli da disegnare: tutti se ci sono foto, altrimenti solo quelli che
    # contengono elementi vettoriali (memoria e tempo dimezzati su pagine vuote).
    tiles = [(cx, cy) for cy in range(rows) for cx in range(cols)]
    if not images:
        tiles = [t for t in tiles if _tile_has_content(page, t, tile_px, width_px, height_px, px_per_mm, ox_mm, oy_mm)]
    for cx, cy in tiles:
        tx = cx * tile_px
        ty = cy * tile_px
        tw = min(tile_px, width_px - tx)
        th = min(tile_px, height_px - ty)
        if tw <= 0 or th <= 0:
            continue
        painter.save()
        # Mantiene le coordinate della pagina e ritaglia in mm: impostare il
        # clip prima della trasformazione lo faceva scalare/spostare col tile.
        painter.translate(-ox_mm * px_per_mm, -oy_mm * px_per_mm)
        painter.scale(px_per_mm, px_per_mm)
        painter.setClipRect(
            QRectF(
                tx / px_per_mm + ox_mm,
                ty / px_per_mm + oy_mm,
                tw / px_per_mm,
                th / px_per_mm,
            )
        )
        _draw_page_content(painter, page, images, float(options.dpi))
        painter.restore()
        done += 1
        if progress:
            progress(0.6 + 0.35 * done / total_tiles, f"Rendering tassello {done}/{total_tiles}")

    # segni di taglio (fuori dal bleed)
    if options.crop_marks:
        painter.save()
        painter.translate(-ox_mm * px_per_mm, -oy_mm * px_per_mm)
        painter.scale(px_per_mm, px_per_mm)
        R.draw_crop_marks(painter, page.settings)
        painter.restore()
    painter.end()

    if options.color_mode == "gray":
        # conversione in scala di grigi senza allocare un secondo array grande
        if progress:
            progress(0.97, "Conversione in scala di grigi")
        gray = image.convertToFormat(QImage.Format_Grayscale8)
        image = gray.convertToFormat(QImage.Format_RGB32)
    if progress:
        progress(0.99, "Salvataggio")
    elapsed = time.time() - start
    print(f"[export] pagina {width_px}×{height_px} px a {options.dpi} DPI in {elapsed:.1f}s")
    return PageRender(
        image=image, width_px=width_px, height_px=height_px, dpi=options.dpi, offset_x_mm=ox_mm, offset_y_mm=oy_mm
    )


def _prepare_balloon_images(page: Page, options: RenderOptions) -> dict[str, QImage]:
    """Prepara le immagini dei fumetti con effetti applicati alla risoluzione di esportazione."""
    images: dict[str, QImage] = {}
    for balloon in page.balloons:
        if not balloon.visible or not balloon.image_path:
            continue
        if not page.layer_visible("balloons"):
            continue
        image = QImage(balloon.image_path)
        if image.isNull():
            continue

        # Applica effetti se abilitati
        if balloon.image_effect.enabled and balloon.image_effect.effect_id != "none":
            try:
                from effects.engine import apply_effect, EffectParams
                import numpy as np

                img_rgb = image.convertToFormat(QImage.Format_RGB888)
                w, h = img_rgb.width(), img_rgb.height()
                ptr = img_rgb.constBits()
                arr = np.frombuffer(ptr, np.uint8).reshape((h, img_rgb.bytesPerLine()))[:, : w * 3]
                arr = arr.reshape((h, w, 3))

                effect_params = EffectParams.from_dict(balloon.image_effect.to_dict())
                effect_params.render_dpi = float(options.dpi)
                result = apply_effect(arr, effect_params, image_id=balloon.id)

                result_img = QImage(result.data, result.shape[1], result.shape[0], result.strides[0], QImage.Format_RGB888)
                images[balloon.id] = result_img.copy()
            except Exception as exc:
                print(f"[export] effetto immagine fumetto non applicato: {exc}")
                images[balloon.id] = image
        else:
            images[balloon.id] = image
    return images


def _draw_page_content(painter: QPainter, page: Page, images: dict[str, QImage], dpi: float) -> None:
    """Disegna gli elementi nell'ordine z usato dalla scena (painter in mm)."""
    drawable = []
    drawable.extend(
        (page.element_z(panel), "panel", panel)
        for panel in page.panels
        if panel.visible and page.layer_visible(panel.layer)
    )
    drawable.extend(
        (page.element_z(balloon), "balloon", balloon)
        for balloon in page.balloons
        if balloon.visible and page.layer_visible("balloons")
    )
    drawable.extend(
        (page.element_z(box), "text", box)
        for box in page.texts
        if box.visible and page.layer_visible("text")
    )
    drawable.extend(
        (page.element_z(sticker), "sticker", sticker)
        for sticker in page.stickers
        if sticker.visible and page.layer_visible("overlay")
    )
    if page.title.enabled and page.layer_visible("title"):
        drawable.append((page.element_z(page.title), "title", page.title))

    for _z, kind, element in sorted(drawable, key=lambda entry: entry[0]):
        if kind == "panel":
            panel = element
            img = images.get(panel.id)
            if img is not None:
                R.draw_photo_image(painter, img, panel)
            elif panel.photo is not None:
                painter.save()
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#e0e0e0"))
                b = panel.bounds()
                painter.drawRect(QRectF(b.x, b.y, b.w, b.h))
                painter.restore()
            else:
                painter.save()
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#f2f2f2"))
                painter.drawPath(R.panel_path(panel))
                painter.restore()
            R.draw_kinetic_lines(painter, panel)
            R.draw_panel_border(painter, panel)
            if panel.caption.enabled:
                R.draw_caption(painter, panel)
        elif kind == "balloon":
            R.draw_balloon(painter, element, dpi=dpi)
        elif kind == "text":
            R.draw_textbox(painter, element)
        elif kind == "sticker":
            R.draw_sticker(painter, images.get(element.id, QImage()), element)
        else:
            R.draw_title(painter, element, dpi)


def _tile_has_content(
    page: Page, tile, tile_px: int, width_px: int, height_px: int, px_per_mm: float, ox_mm: float, oy_mm: float
) -> bool:
    """Vero se il tassello interseca bordo/didascalia di una vignetta, fumetti, testi o titolo."""
    cx, cy = tile
    tx, ty = cx * tile_px, cy * tile_px
    tw = min(tile_px, width_px - tx)
    th = min(tile_px, height_px - ty)
    # rettangolo del tassello in mm
    x0 = tx / px_per_mm + ox_mm
    y0 = ty / px_per_mm + oy_mm
    x1 = (tx + tw) / px_per_mm + ox_mm
    y1 = (ty + th) / px_per_mm + oy_mm

    def hits(b) -> bool:
        return not (b.right < x0 or b.x > x1 or b.bottom < y0 or b.y > y1)

    if any(p.visible and page.layer_visible(p.layer) and hits(p.bounds()) for p in page.panels):
        return True
    if page.layer_visible("balloons") and any(b.visible and hits(b.bounds()) for b in page.balloons):
        return True
    if page.layer_visible("text") and any(t.visible and hits(t.bounds()) for t in page.texts):
        return True
    if page.layer_visible("overlay") and any(
        sticker.visible and hits(sticker.bounds()) for sticker in page.stickers
    ):
        return True
    return page.layer_visible("title") and page.title.enabled and hits(page.title.bounds())


def render_page_array(page: Page, options: RenderOptions, progress: Progress | None = None) -> np.ndarray:
    """Rendering di una pagina come array NumPy nel formato colore richiesto.

    Con ``color_mode="cmyk"`` e un profilo ICC disponibile la conversione è
    fatta con littleCMS (e il risultato ha 4 canali); senza profilo si usa la
    formula sottrattiva approssimata.
    """
    if options.color_mode == "cmyk":
        from core import color

        rgb_result = render_page(page, RenderOptions(**{**options.__dict__, "color_mode": "rgb"}), progress)
        arr = _convert_mode(rgb_result.image, "rgb")
        return color.convert_rgb(arr, "cmyk", options.icc_profile)
    if options.color_mode == "gray":
        from core import color

        rgb_result = render_page(page, RenderOptions(**{**options.__dict__, "color_mode": "rgb"}), progress)
        arr = _convert_mode(rgb_result.image, "rgb")
        if options.icc_profile:
            return color.convert_rgb(arr, "gray", options.icc_profile)
        return np.dot(arr[..., :3], [0.299, 0.587, 0.114]).astype(np.uint8)
    result = render_page(page, options, progress)
    return _convert_mode(result.image, options.color_mode)


def export_page_image(
    page: Page,
    path: str,
    options: RenderOptions,
    progress: Progress | None = None,
) -> str:
    """Esporta una singola pagina in PNG/JPG/TIFF con i metadati DPI corretti."""
    arr = render_page_array(page, options, progress)
    if options.color_mode == "cmyk":
        if not path.lower().endswith((".tif", ".tiff")):
            print("[export] CMYK richiede TIFF: salvo come TIFF")
            path = str(Path(path).with_suffix(".tif"))
        imageio.save_cmyk_tiff(arr, path, options.dpi, options.icc_profile)
        return path
    imageio.save_array(
        arr,
        path,
        dpi=options.dpi,
        quality=options.jpeg_quality,
        lossless=options.jpeg_quality >= 100,
        color_mode="gray" if options.color_mode == "gray" else "rgb",
    )
    return path


def estimate_output(page: Page, options: RenderOptions) -> tuple[int, int, float]:
    """Stima ``(larghezza_px, altezza_px, megapixel)`` del file esportato."""
    w, h = page_pixel_size(page, options)
    return w, h, (w * h) / 1e6
