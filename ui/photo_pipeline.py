"""Gestione delle foto: caricamento proxy ad alta qualità, composizione nella vignetta.

Separazione anteprima/export:

* **Anteprima**: la foto viene ridotta una volta a ``PREVIEW_DPI`` equivalenti
  sulla vignetta e l'effetto gira su quell'array (cache + thread pool).
* **Export**: si ricarica l'originale, si ritaglia/ruota alla posizione voluta e
  si calcola la porzione visibile nel riquadro alla risoluzione richiesta
  (300/600 DPI), poi si applica lo stesso effetto con ``scale_for_dpi``.

La geometria (offset in mm, zoom, rotazione, ritaglio) è identica nei due casi:
cambia solo il numero di pixel prodotto.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

import cv2
import numpy as np

from core import imageio
from models.document import EffectParams, Panel, PhotoState

PREVIEW_DPI = 110
"""DPI equivalenti dell'anteprima: proxy leggeri ma sufficienti per gli effetti."""

MAX_EXPORT_PX = 12000
"""Limite di sicurezza per lato (evita crash di memoria a 600 DPI)."""


@dataclass
class PhotoSource:
    """Foto caricata (proxy o originale) con il suo identificativo per la cache."""

    key: str
    rgb: np.ndarray
    scale: float = 1.0  # pixel della foto originale / pixel di questa versione


class PhotoCache:
    """Cache dei proxy caricati (una voce per percorso + dimensione massima)."""

    def __init__(self, max_items: int = 16) -> None:
        self.max_items = max_items
        self._items: dict[str, PhotoSource] = {}
        self._order: list[str] = []

    def get(self, path: str, max_px: int) -> PhotoSource:
        key = f"{path}|{max_px}"
        if key in self._items:
            self._order.remove(key)
            self._order.append(key)
            return self._items[key]
        rgb = imageio.load_image(path, max_px=max_px)
        full_w, _full_h = imageio.image_size(path)
        scale = full_w / float(rgb.shape[1]) if rgb.shape[1] else 1.0
        src = PhotoSource(key=key, rgb=rgb, scale=scale)
        self._items[key] = src
        self._order.append(key)
        while len(self._order) > self.max_items:
            old = self._order.pop(0)
            self._items.pop(old, None)
        return src

    def clear(self) -> None:
        self._items.clear()
        self._order.clear()

    @staticmethod
    def key(
        image_key: str,
        size: tuple[float, float],
        params: EffectParams,
        photo: PhotoState | None = None,
    ) -> str:
        """Chiave di cache per una specifica combinazione immagine/parametri."""
        dims = (round(float(size[0]), 2), round(float(size[1]), 2))
        photo_transform = ()
        if photo is not None:
            photo_transform = (
                photo.zoom,
                photo.offset_x_mm,
                photo.offset_y_mm,
                photo.rotation_deg,
                photo.crop,
                photo.fit,
                photo.flip_h,
            )
        return (
            f"{image_key}|{dims}|{hash(tuple(sorted(params.to_dict().items())))}"
            f"|{hash(photo_transform)}"
        )


def preview_target_px(panel: Panel, dpi: int = PREVIEW_DPI) -> int:
    """Lato lungo in pixel necessario per l'anteprima della vignetta a ``dpi``."""
    from core.units import mm_to_px_int

    r = panel.bounds()
    w = mm_to_px_int(max(5.0, r.w), dpi)
    h = mm_to_px_int(max(5.0, r.h), dpi)
    # Un po' di margine per lo zoom/pan senza perdere definizione.
    return int(max(w, h) * 1.6)


def available_photo_px(photo: PhotoState, panel: Panel) -> int:
    """Risoluzione (lato lungo) che serve alla vignetta per i DPI di stampa."""
    from core.units import mm_to_px_int

    r = panel.bounds()
    return max(64, mm_to_px_int(max(r.w, r.h), 600))


# ---------------------------------------------------------------------------
# Composizione geometrica
# ---------------------------------------------------------------------------


def _fit_scale(src_w: int, src_h: int, box_w: float, box_h: float, fit: str) -> float:
    """Fattore di adattamento "fit" (in pixel per mm)."""
    if src_w <= 0 or src_h <= 0 or box_w <= 0 or box_h <= 0:
        return 1.0
    sx = box_w / float(src_w)
    sy = box_h / float(src_h)
    if fit == "stretch":
        return sx  # la deformazione è gestita a parte
    return max(sx, sy) if fit == "cover" else min(sx, sy)


@dataclass
class PhotoGeometry:
    """Geometria della foto nella vignetta (stessa formula per schermo ed export).

    Attributes:
        visible: porzione di immagine sorgente (px) mostrata nella vignetta.
        dest: rettangolo di disegno in unità della vignetta (mm o px, coerenti).
        zoom: zoom applicato (già compreso in ``dest``).
        box: riquadro della vignetta (mm o px).
    """

    visible: tuple[int, int, int, int]
    dest: tuple[float, float, float, float]
    zoom: float
    box: tuple[float, float]


def photo_geometry(
    src_w: int, src_h: int, photo: PhotoState, box_w: float, box_h: float, mm_per_unit: float = 1.0
) -> PhotoGeometry:
    """Calcola cosa mostrare della foto e dove, per un riquadro ``box_w × box_h``.

    La stessa funzione è usata dall'anteprima (unità = mm) e dall'esportazione
    (unità = px alla risoluzione di stampa): il risultato stampato è quindi
    geometricamente identico a quello visto a schermo.

    Args:
        src_w, src_h: dimensioni della foto (dopo il ritaglio percentuale).
        photo: stato della foto (zoom, offset in mm, rotazione, crop, flip).
        box_w, box_h: riquadro della vignetta (in mm o px secondo il chiamante).
        mm_per_unit: quanti millimetri vale una unità di ``box_w`` (1 con mm,
            ``25.4/dpi`` con i pixel).

    Returns:
        ``PhotoGeometry`` con la regione sorgente e il rettangolo di disegno.
    """
    if src_w <= 0 or src_h <= 0 or box_w <= 0 or box_h <= 0:
        return PhotoGeometry((0, 0, 1, 1), (0.0, 0.0, box_w, box_h), 1.0, (box_w, box_h))
    zoom = max(0.05, float(photo.zoom))
    # Conversione mm → unità del chiamante: con unità = mm il fattore è 1; con
    # unità = pixel dell'export si usa il rapporto fra riquadro e vignetta.
    # rotazione: il rettangolo di disegno è quello che contiene la foto ruotata
    if abs(photo.rotation_deg) > 0.01:
        theta = math.radians(photo.rotation_deg)
        c, s = abs(math.cos(theta)), abs(math.sin(theta))
        rot_w = src_w * c + src_h * s
        rot_h = src_w * s + src_h * c
    else:
        rot_w, rot_h = float(src_w), float(src_h)
    if photo.fit == "stretch":
        draw_w, draw_h = box_w * zoom, box_h * zoom
    elif photo.fit == "contain":
        scale = min(box_w / rot_w, box_h / rot_h) * zoom
        draw_w, draw_h = rot_w * scale, rot_h * scale
    else:  # cover (default)
        scale = max(box_w / rot_w, box_h / rot_h) * zoom
        draw_w, draw_h = rot_w * scale, rot_h * scale
    # offset in mm → unità del chiamante (mm per l'anteprima, px per l'export)
    dest_x = box_w / 2.0 + photo.offset_x_mm * mm_per_unit - draw_w / 2.0
    dest_y = box_h / 2.0 + photo.offset_y_mm * mm_per_unit - draw_h / 2.0
    # porzione visibile (in px della foto ruotata) → si risale alla sorgente
    vis_x0 = max(0.0, (0.0 - dest_x) / draw_w * rot_w)
    vis_y0 = max(0.0, (0.0 - dest_y) / draw_h * rot_h)
    vis_x1 = min(rot_w, (box_w - dest_x) / draw_w * rot_w)
    vis_y1 = min(rot_h, (box_h - dest_y) / draw_h * rot_h)
    if vis_x1 <= vis_x0 or vis_y1 <= vis_y0:
        vis_x0, vis_y0, vis_x1, vis_y1 = 0.0, 0.0, rot_w, rot_h
    # riporta la finestra ruotata nel sistema della foto originale
    if abs(photo.rotation_deg) > 0.01:
        theta = math.radians(photo.rotation_deg)
        cx, cy = rot_w / 2.0, rot_h / 2.0
        corners = []
        for x, y in ((vis_x0, vis_y0), (vis_x1, vis_y0), (vis_x0, vis_y1), (vis_x1, vis_y1)):
            dx, dy = x - cx, y - cy
            rx = dx * math.cos(-theta) - dy * math.sin(-theta) + src_w / 2.0
            ry = dx * math.sin(-theta) + dy * math.cos(-theta) + src_h / 2.0
            corners.append((rx, ry))
        sx0 = max(0.0, min(c[0] for c in corners))
        sy0 = max(0.0, min(c[1] for c in corners))
        sx1 = min(float(src_w), max(c[0] for c in corners))
        sy1 = min(float(src_h), max(c[1] for c in corners))
    else:
        scale_x = src_w / max(1e-6, rot_w)
        scale_y = src_h / max(1e-6, rot_h)
        sx0, sx1 = vis_x0 * scale_x, vis_x1 * scale_x
        sy0, sy1 = vis_y0 * scale_y, vis_y1 * scale_y
    visible = (int(round(sx0)), int(round(sy0)), max(1, int(round(sx1))), max(1, int(round(sy1))))
    return PhotoGeometry(visible, (dest_x, dest_y, draw_w, draw_h), zoom, (box_w, box_h))


def photo_offset_limits(panel: Panel) -> tuple[float, float]:
    """Massimo offset X/Y che consente di spostare la foto da un bordo all'altro."""
    photo = panel.photo
    if photo is None:
        return 0.0, 0.0

    src_w, src_h = max(1, int(photo.src_w)), max(1, int(photo.src_h))
    x0, y0, x1, y1 = photo.crop
    x0, x1 = sorted((float(np.clip(x0, 0.0, 1.0)), float(np.clip(x1, 0.0, 1.0))))
    y0, y1 = sorted((float(np.clip(y0, 0.0, 1.0)), float(np.clip(y1, 0.0, 1.0))))
    crop_x0, crop_y0 = int(x0 * src_w), int(y0 * src_h)
    crop_x1, crop_y1 = max(crop_x0 + 1, int(x1 * src_w)), max(crop_y0 + 1, int(y1 * src_h))
    if crop_x0 >= src_w or crop_y0 >= src_h:
        crop_w, crop_h = src_w, src_h
    else:
        crop_w, crop_h = crop_x1 - crop_x0, crop_y1 - crop_y0
    bounds = panel.bounds()
    _, _, draw_w, draw_h = photo_geometry(crop_w, crop_h, photo, bounds.w, bounds.h).dest
    return abs(draw_w - bounds.w) / 2.0, abs(draw_h - bounds.h) / 2.0


def render_photo(
    img: np.ndarray, photo: PhotoState, panel: Panel, target_w: int, target_h: int, dpi: float
) -> np.ndarray:
    """Compone la foto (già con effetto) nella finestra ``target_w × target_h`` px.

    Usa la stessa geometria di ``photo_geometry`` (applicata in pixel): il
    risultato è identico a quello mostrato in anteprima, solo alla risoluzione
    di stampa.

    Args:
        img: foto RGB (eventualmente con effetto applicato).
        photo: trasformazioni (zoom, offset in mm, rotazione, ritaglio).
        panel: vignetta di destinazione (dà il rapporto d'aspetto).
        target_w, target_h: dimensioni in pixel del risultato.
        dpi: risoluzione di uscita (per convertire mm ↔ pixel).

    Returns:
        Array RGB di dimensioni ``target_h × target_w``.
    """

    src_h, src_w = img.shape[:2]
    target_w = max(1, int(target_w))
    target_h = max(1, int(target_h))
    # 1) ritaglio percentuale (crop = x0, y0, x1, y1 con valori 0..1)
    x0, y0, x1, y1 = photo.crop
    x0, x1 = sorted((np.clip(x0, 0, 1), np.clip(x1, 0, 1)))
    y0, y1 = sorted((np.clip(y0, 0, 1), np.clip(y1, 0, 1)))
    cx0, cx1 = int(x0 * src_w), max(int(x0 * src_w) + 1, int(x1 * src_w))
    cy0, cy1 = int(y0 * src_h), max(int(y0 * src_h) + 1, int(y1 * src_h))
    cropped = img[cy0:cy1, cx0:cx1]
    if cropped.size == 0:
        cropped = img
    if photo.flip_h:
        cropped = cropped[:, ::-1]
    ch, cw = cropped.shape[:2]

    # 2) geometria in pixel (stessa formula dell'anteprima, unità = px)
    from core.units import mm_to_px as _mm_to_px

    r = panel.bounds()
    # quante unità (px) vale 1 mm nel riquadro di destinazione
    px_per_mm = _mm_to_px(1.0, dpi) * (float(target_w) / max(1e-6, _mm_to_px(r.w, dpi)))
    geo = photo_geometry(cw, ch, photo, float(target_w), float(target_h), mm_per_unit=1.0 / max(1e-9, px_per_mm))
    dest_x, dest_y, draw_w, draw_h = geo.dest
    if abs(photo.rotation_deg) > 0.01:
        # Ruota prima di applicare il fit, così il rettangolo segue l'ingombro reale.
        theta = math.radians(photo.rotation_deg)
        cos_t, sin_t = math.cos(theta), math.sin(theta)
        rot_w = cw * abs(cos_t) + ch * abs(sin_t)
        rot_h = cw * abs(sin_t) + ch * abs(cos_t)
        m = cv2.getRotationMatrix2D((cw / 2.0, ch / 2.0), -photo.rotation_deg, 1.0)
        m[0, 2] += rot_w / 2.0 - cw / 2.0
        m[1, 2] += rot_h / 2.0 - ch / 2.0
        cropped = cv2.warpAffine(
            cropped,
            m,
            (max(1, int(round(rot_w))), max(1, int(round(rot_h)))),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )

    draw_px_w = max(1, int(round(draw_w)))
    draw_px_h = max(1, int(round(draw_h)))
    interp = (
        cv2.INTER_AREA
        if cropped.shape[1] > draw_px_w or cropped.shape[0] > draw_px_h
        else cv2.INTER_CUBIC
    )
    drawn = cv2.resize(cropped, (draw_px_w, draw_px_h), interpolation=interp)
    left, top = int(round(dest_x)), int(round(dest_y))
    right, bottom = left + draw_px_w, top + draw_px_h
    dst_x0, dst_y0 = max(0, left), max(0, top)
    dst_x1, dst_y1 = min(target_w, right), min(target_h, bottom)
    output = np.full((target_h, target_w, 3), 255, dtype=np.uint8)
    if dst_x0 < dst_x1 and dst_y0 < dst_y1:
        src_x0, src_y0 = dst_x0 - left, dst_y0 - top
        output[dst_y0:dst_y1, dst_x0:dst_x1] = drawn[
            src_y0 : src_y0 + dst_y1 - dst_y0,
            src_x0 : src_x0 + dst_x1 - dst_x0,
        ]
    return np.ascontiguousarray(output)


def photo_window_px(panel: Panel, dpi: int, max_pixels: float = 200e6) -> tuple[int, int]:
    """Dimensioni in pixel della foto da comporre per l'export della vignetta.

    Il numero di pixel è limitato da ``max_pixels`` (protezione memoria) mantenendo
    il rapporto d'aspetto della vignetta.
    """
    from core.units import mm_to_px

    r = panel.bounds()
    w = max(1.0, mm_to_px(r.w, dpi))
    h = max(1.0, mm_to_px(r.h, dpi))
    scale = min(1.0, (max_pixels / (w * h)) ** 0.5) if w * h > max_pixels else 1.0
    scale = min(scale, MAX_EXPORT_PX / max(w, h))
    return max(1, int(w * scale)), max(1, int(h * scale))


def check_photo_resolution(photo: PhotoState, panel: Panel, dpi: int) -> tuple[float, bool]:
    """DPI effettivi della foto nella vignetta e se sono sufficienti.

    Returns:
        ``(dpi_effettivi, ok)``: ``ok`` è vero se ≥ 90% del DPI richiesto.
    """
    from core.units import effective_dpi

    if photo.src_w <= 0 or photo.src_h <= 0:
        return (0.0, False)
    r = panel.bounds()
    # Frazione dell'immagine visibile nella vignetta (in base al "cover").
    cover = max(r.w / max(1e-6, photo.src_w), r.h / max(1e-6, photo.src_h))
    zoom = max(0.05, photo.zoom)
    px_across = min(photo.src_w, photo.src_h) * zoom  # stima prudente
    dpi_eff = effective_dpi(px_across * cover if cover > 0 else 0, min(r.w, r.h))
    return (dpi_eff if np.isfinite(dpi_eff) else 0.0, dpi_eff >= dpi * 0.9)


def file_fingerprint(path: str) -> str:
    """Chiave breve e stabile per un file immagine (per la cache)."""
    return hashlib.md5(path.encode("utf-8")).hexdigest()[:12]


def default_params(ref_dpi: float = PREVIEW_DPI) -> EffectParams:
    """Parametri effetto predefiniti riferiti ai DPI di anteprima."""
    return EffectParams(effect_id="none", ref_dpi=ref_dpi)
