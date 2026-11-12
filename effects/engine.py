"""Effetti "disegno" non distruttivi (OpenCV + NumPy).

Architettura
------------
* Ogni effetto è una funzione ``fn(rgb, params, scale)`` che riceve un array RGB
  uint8 e restituisce l'immagine elaborata.
* ``scale`` è il fattore fra i DPI di riferimento dei parametri e la risoluzione
  dell'immagine ricevuta: all'esportazione a 300/600 DPI si passa
  ``units.scale_for_dpi(ref_dpi, dpi)`` e gli stessi parametri (spessore bordi,
  raggio sfocature, retino) producono lo stesso disegno, solo più definito.
* ``registry`` è il "plugin system": ``register_effect`` aggiunge un nuovo
  effetto (id, etichetta, parametri, funzione) senza toccare l'interfaccia.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np

from models.document import EffectParams

RGB = np.ndarray

MM_PER_INCH = 25.4
TILE_MP = 24.0
"""Megapixel massimi per tassello: oltre si suddivide (memoria sotto controllo a 600 DPI)."""


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------


def _odd(value: float, minimum: int = 1) -> int:
    """Intero dispari ≥ ``minimum`` (richiesto dai kernel di OpenCV)."""
    v = max(minimum, int(round(value)))
    return v if v % 2 == 1 else v + 1


def _scale_px(px: float, scale: float) -> float:
    """Parametro in pixel dai DPI di riferimento ai DPI correnti."""
    return max(0.0, px * scale)


def _gray(rgb: RGB) -> np.ndarray:
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)


def _to_rgb(gray: np.ndarray) -> RGB:
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)


def _adjust(img: RGB, brightness: float, contrast: float, saturation: float) -> RGB:
    """Luminosità/contrasto (-100..100) e saturazione (-100..100)."""
    out = img.astype(np.float32)
    # Contrasto attorno al grigio medio: 1.0 = invariato, 2.0 a +100
    c = 1.0 + contrast / 100.0
    out = (out - 127.5) * c + 127.5
    out = out + brightness * 2.55
    out = np.clip(out, 0, 255)
    out = out.astype(np.uint8)
    if abs(saturation) > 0.5:
        hsv = cv2.cvtColor(out, cv2.COLOR_RGB2HSV).astype(np.float32)
        sat = np.clip(hsv[..., 1] * (1.0 + saturation / 100.0), 0, 255).astype(np.float32)
        hsv[..., 1] = sat
        out = np.asarray(cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB), dtype=np.uint8)
    return out


def _edge_lines(gray: np.ndarray, thickness: float, detail: float = 1.0, sensitivity: float = 1.0) -> np.ndarray:
    """Linee nere (maschera uint8 0/255) dai contorni, con spessore in pixel.

    Args:
        gray: immagine in scala di grigi.
        thickness: spessore delle linee in pixel.
        detail: raggio di sfocatura (più basso = più dettagli piccoli).
        sensitivity: moltiplicatore della soglia; valori bassi catturano anche
            i contorni deboli (tavole molto "inchiostrate"), alti solo i netti.
    """
    blur = cv2.GaussianBlur(gray, (0, 0), max(0.5, 1.5 * detail))
    sx = cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3)
    sy = cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(sx, sy)
    peak = float(np.max(mag))
    if peak > 0:
        mag = np.clip(mag / peak * 255.0, 0, 255)
    mag = mag.astype(np.uint8)
    _, edges = cv2.threshold(mag, max(8, int(45 / max(0.2, sensitivity))), 255, cv2.THRESH_BINARY)
    if thickness > 1.05:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (_odd(thickness, 1), _odd(thickness, 1)))
        edges = cv2.erode(edges, kernel, iterations=1) if thickness < 2.5 else cv2.dilate(edges, kernel, iterations=1)
    return 255 - edges


def _apply_mono(img: RGB, mono: str) -> RGB:
    """Applica la modalità colore: colore, scala di grigi, seppia."""
    if mono == "bw":
        return _to_rgb(_gray(img))
    if mono == "sepia":
        m = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]], dtype=np.float32)
        sep = np.clip(cv2.transform(img.astype(np.float32) / 255.0, m) * 255.0, 0, 255).astype(np.uint8)
        return sep
    return img


def _fill(color_img: RGB, lines: np.ndarray) -> RGB:
    """Moltiplica l'immagine a colori per le linee (nero=0 mantiene il nero)."""
    factor = (lines.astype(np.float32) / 255.0)[..., None]
    return np.clip(color_img.astype(np.float32) * factor, 0, 255).astype(np.uint8)


def _quantize(img: RGB, colors: int) -> RGB:
    """Riduce il numero di colori (posterizzazione non lineare)."""
    levels = max(2, int(colors))
    if levels >= 256:
        return img
    small = cv2.resize(img, (0, 0), fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA) if min(img.shape[:2]) > 800 else img
    data = small.reshape(-1, 3).astype(np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0)
    _, labels, centers = cv2.kmeans(  # type: ignore[call-overload]
        data, levels, None, criteria, 3, cv2.KMEANS_PP_CENTERS
    )
    centers = np.clip(centers, 0, 255).astype(np.uint8)
    out_small = centers[labels.flatten()].reshape(small.shape).astype(np.uint8)
    if small is not img:
        return cv2.resize(out_small, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST)
    return out_small


def _halftone(gray: np.ndarray, lpi_px: float, angle_deg: float, dark_on_light: bool = True) -> np.ndarray:
    """Retino a puntini classico (amplitude modulation) su tutta l'immagine.

    Args:
        gray: immagine in scala di grigi (tono = dimensione del punto).
        lpi_px: distanza in pixel fra i centri dei punti (periodo del retino).
        angle_deg: angolo di rotazione della griglia del retino.
        dark_on_light: True = punti neri su fondo bianco (CMYK "K").

    Il calcolo procede a **blocchi** con sovrapposizione di un periodo, così
    anche un retino a 600 DPI su un A4 (≈ 30 MP) resta leggero in memoria.
    """
    h, w = gray.shape[:2]
    period = max(2.0, float(lpi_px))
    a = np.deg2rad(angle_deg)
    cos_a, sin_a = float(np.cos(a)), float(np.sin(a))
    out = np.zeros((h, w), np.uint8)
    block = max(64, int(np.sqrt(TILE_MP * 1e6)))
    pad = int(np.ceil(period * 2)) + 2
    for y0 in range(0, h, block):
        for x0 in range(0, w, block):
            y1 = min(h, y0 + block)
            x1 = min(w, x0 + block)
            # regione con margine, poi si ritaglia la parte utile
            ry0, rx0 = max(0, y0 - pad), max(0, x0 - pad)
            ry1, rx1 = min(h, y1 + pad), min(w, x1 + pad)
            tile = gray[ry0:ry1, rx0:rx1].astype(np.float32) / 255.0
            yy, xx = np.mgrid[ry0:ry1, rx0:rx1].astype(np.float32)
            # coordinate ruotate della griglia (il pattern deve essere continuo fra i blocchi)
            rot_x = xx * cos_a + yy * sin_a
            rot_y = -xx * sin_a + yy * cos_a
            fx = (rot_x / period) % 1.0 - 0.5
            fy = (rot_y / period) % 1.0 - 0.5
            dist = np.sqrt(fx * fx + fy * fy)
            radius = np.sqrt(np.clip(tile, 0.0, 1.0)) * 0.5
            dots = (dist <= radius).astype(np.uint8) * 255
            out[y0:y1, x0:x1] = dots[y0 - ry0 : y1 - ry0, x0 - rx0 : x1 - rx0]
    return 255 - out if dark_on_light else out


def _hatch(gray: np.ndarray, spacing_px: float, angle_deg: float, passes: int = 2) -> np.ndarray:
    """Tratteggio incrociato: linee nere dove l'immagine è scura.

    Per immagini molto grandi il tratteggio è calcolato a metà risoluzione e poi
    ingrandito: a 600 DPI le linee restano comunque più fini del pixel di stampa.
    """
    h, w = gray.shape[:2]
    down = max(1, int(np.ceil(max(h, w) / 6000.0)))
    g = gray if down == 1 else cv2.resize(gray, (w // down, h // down), interpolation=cv2.INTER_AREA)
    gh, gw = g.shape[:2]
    lines = np.zeros((gh, gw), np.float32)
    tone = 1.0 - g.astype(np.float32) / 255.0  # 1 = nero
    yy, xx = np.mgrid[0:gh, 0:gw].astype(np.float32)
    spacing = max(1.5, spacing_px / down)
    for p in range(max(1, passes)):
        ang = np.deg2rad(angle_deg + p * 45.0)
        d = (xx * np.cos(ang) + yy * np.sin(ang)) / spacing
        stripe = np.sin(d * 2 * np.pi) * 0.5 + 0.5
        lines = np.maximum(lines, stripe * (tone > (0.35 + 0.25 * p)))
    if down > 1:
        lines = cv2.resize(lines, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    mask = np.clip(lines * 255.0, 0, 255).astype(np.uint8)
    return mask


def _screentone(gray: np.ndarray, spacing_px: float, angle_deg: float) -> np.ndarray:
    """Retino manga: grigi a 4 livelli con tratteggio solo nelle zone di tono medio.

    Il tratteggio non copre il bianco (le alte luci restano pulite) e usa un
    retino a puntini per i grigi: è il look dei fogli di retino giapponesi.
    """
    hatch = _hatch(gray, spacing_px, angle_deg, passes=1).astype(np.float32) / 255.0
    # hatch: 255 = tratto nero. Lo attivo solo dove l'immagine non è chiara.
    tone = 1.0 - gray.astype(np.float32) / 255.0
    mix = np.clip((tone - 0.25) * 2.2, 0.0, 1.0)
    levels = np.where(gray > 205, 255, np.where(gray > 140, 205, np.where(gray > 80, 150, 90))).astype(np.float32)
    striped = levels * (1.0 - 0.55 * mix * (1.0 - hatch))
    out = np.clip(striped, 0, 255).astype(np.uint8)
    return _to_rgb(out)


def _oil(img: RGB, radius_px: float, levels: int = 12) -> RGB:
    """Pittura a olio: filtro "oil" in stile Kuwahara semplificato (bilaterale forte)."""
    d = _odd(max(3, radius_px * 2), 3)
    d = min(d, 31)
    if d <= 5:
        # cv2.xphoto non è sempre disponibile: usa bilaterale + quantizzazione.
        return _quantize(cv2.bilateralFilter(img, 15, 80, 15), max(6, levels))
    small = cv2.pyrDown(img) if img.shape[0] > 1600 else img
    out = cv2.bilateralFilter(small, d, 90, max(3.0, radius_px))
    out = cv2.bilateralFilter(out, d, 90, max(3.0, radius_px))
    if out is not img:
        out = cv2.resize(out, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)
    # Sostituisce i pixel con il colore più frequente del vicinato (look "pennellata").
    r = int(max(2, radius_px))
    out = cv2.medianBlur(out, _odd(r, 3))
    return cv2.GaussianBlur(out, (0, 0), 0.6)


def _watercolor(img: RGB, params: EffectParams, scale: float) -> RGB:
    """Acquerello: mediana + bilateral + contorni leggeri + bordatura del colore."""
    r = int(max(2, _scale_px(params.blur_px * 2.5, scale)))
    out = cv2.medianBlur(img, _odd(min(15, r), 3))
    out = cv2.bilateralFilter(out, 9, 120, 9)
    out = _quantize(out, max(6, params.colors))
    # Macchie: oscura il bordo delle aree di colore (bleed dell'acquerello).
    gray = _gray(out)
    edges = cv2.Canny(gray, 40, 120)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8))
    edges_col = _to_rgb(255 - edges)
    return _fill(out, cv2.cvtColor(edges_col, cv2.COLOR_RGB2GRAY))


def _sketch(gray: np.ndarray, intensity: float) -> np.ndarray:
    """Schizzo a matita (Dodge blend: 255 - gray / (255 - blur)).

    La formula classica di GIMP ("color dodge") su sfondo bianco produce toni
    chiari dove l'originale è chiaro e tratti scuri sui bordi.
    """
    inv = 255 - gray
    # Due sfocature sovrapposte: la grande dà il chiaroscuro, la piccola i tratti.
    soft = cv2.GaussianBlur(inv, (0, 0), 18.0)
    fine = cv2.GaussianBlur(inv, (0, 0), 3.0)
    dodge_soft = cv2.divide(gray, 255 - soft, scale=256).astype(np.float32)
    dodge_fine = cv2.divide(gray, 255 - fine, scale=256).astype(np.float32)
    # Il tratto fine (contorni) è più scuro del chiaroscuro: si combinano in
    # "moltiplicazione" per avere matita visibile anche sui toni medi.
    paper = np.minimum(dodge_soft, dodge_fine * 0.9).astype(np.float32)
    c = 1.0 + 1.4 * max(0.0, min(1.0, intensity))
    paper = np.clip((paper - 170.0) * c + 170.0, 0, 255).astype(np.uint8)
    return _to_rgb(paper)


# ---------------------------------------------------------------------------
# Effetti registrati
# ---------------------------------------------------------------------------


@dataclass
class EffectDef:
    """Descrizione di un effetto registrabile (plugin)."""

    id: str
    label: str
    func: Callable[[RGB, EffectParams, float], RGB]
    description: str = ""
    defaults: dict[str, float] = field(default_factory=dict)


EFFECTS: dict[str, EffectDef] = {}


def register_effect(effect: EffectDef) -> None:
    """Registra un effetto nel catalogo (usabile anche da plugin esterni)."""
    EFFECTS[effect.id] = effect


def list_effects() -> list[EffectDef]:
    """Effetti disponibili, nell'ordine di registrazione."""
    return list(EFFECTS.values())


# --- 1. Cartoon -------------------------------------------------------------
def effect_cartoon(img: RGB, p: EffectParams, scale: float) -> RGB:
    d = _odd(min(25, max(5, p.intensity * 18)))
    blur = cv2.bilateralFilter(img, d, 75, 75)
    blur = cv2.bilateralFilter(blur, d, 75, 75)
    flat = _quantize(blur, max(3, int(p.colors)))
    lines = _edge_lines(_gray(img), max(1.0, _scale_px(p.edge_px, scale)))
    out = _fill(flat, lines)
    return _apply_mono(_adjust(out, p.brightness, p.contrast, p.saturation), p.mono)


def effect_adaptive_cartoon(img: RGB, p: EffectParams, scale: float) -> RGB:
    """Colori da fumetto con contorni ricavati dalla luminosità locale."""
    adjusted = _adjust(img, p.brightness, p.contrast, p.saturation)
    diameter = _odd(min(25, max(5, p.intensity * 18)))
    flat = _quantize(cv2.bilateralFilter(adjusted, diameter, 75, 75), max(3, int(p.colors)))
    gray = _gray(adjusted)
    if min(gray.shape) < 3:
        lines = _edge_lines(gray, max(1.0, _scale_px(p.edge_px, scale)))
    else:
        block = min(_odd(_scale_px(15, scale), 3), min(gray.shape) if min(gray.shape) % 2 else min(gray.shape) - 1)
        local_threshold = -4 + 12 * float(np.clip(p.threshold, 0.0, 1.0))
        edges = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, local_threshold
        )
        thickness = _odd(max(1.0, _scale_px(p.edge_px, scale)))
        if thickness > 1:
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (thickness, thickness))
            edges = cv2.dilate(edges, kernel)
        lines = 255 - edges
    return _apply_mono(_fill(flat, lines), p.mono)


def effect_flat_comic(img: RGB, p: EffectParams, scale: float) -> RGB:
    """Campiture nette con spessore dei contorni regolabile."""
    adjusted = _adjust(img, p.brightness, p.contrast, p.saturation)
    smooth = cv2.bilateralFilter(adjusted, _odd(min(25, max(5, p.intensity * 18))), 80, 80)
    flat = _quantize(smooth, max(2, int(p.colors)))
    gray = _gray(adjusted)
    low = max(10, int(25 + 65 * float(np.clip(p.threshold, 0.0, 1.0))))
    edges = cv2.Canny(gray, low, min(255, low * 3))
    thickness = _odd(max(1.0, _scale_px(p.edge_px, scale)))
    if thickness > 1:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (thickness, thickness))
        edges = cv2.dilate(edges, kernel)
    return _apply_mono(_fill(flat, 255 - edges), p.mono)


# --- 2. Matita --------------------------------------------------------------
def effect_pencil(img: RGB, p: EffectParams, scale: float) -> RGB:
    gray = _gray(_adjust(img, p.brightness, p.contrast, 0))
    out = _apply_mono(_sketch(gray, p.intensity), "bw" if p.mono != "sepia" else "sepia")
    return out


def effect_color_pencil(img: RGB, p: EffectParams, scale: float) -> RGB:
    """Mantiene i colori della foto e li attenua secondo la trama della matita."""
    adjusted = _adjust(img, p.brightness, p.contrast, p.saturation + 15)
    sketch = _gray(_sketch(_gray(adjusted), p.intensity)).astype(np.float32) / 255.0
    shading = (0.45 + 0.55 * sketch)[..., None]
    out = np.clip(adjusted.astype(np.float32) * shading, 0, 255).astype(np.uint8)
    return _apply_mono(out, p.mono)


# --- 3. Inchiostro ----------------------------------------------------------
def effect_ink(img: RGB, p: EffectParams, scale: float) -> RGB:
    gray = _gray(img)
    # Pen & Ink: linee scure estratte dai contorni (non una binarizzazione
    # dell'intera foto, che a 110 DPI renderebbe i toni "a macchie").
    detail = _odd(max(3, _scale_px(p.blur_px * 2.0, scale)), 3)
    smooth = cv2.GaussianBlur(gray, (detail, detail), 0)
    ink = cv2.divide(gray, smooth, scale=255).astype(np.float32)
    ink = np.clip((ink - 128.0) * (1.6 + 1.4 * p.intensity) + 60.0, 0, 255).astype(np.uint8)
    lines = _edge_lines(gray, max(1.0, _scale_px(p.edge_px, scale)), detail=1.4)
    combined = cv2.min(ink, lines)
    if p.mono == "color":
        # Pen & Ink a colori: colori piatti (come i tratti di china colorata).
        flat = _quantize(_adjust(img, p.brightness, p.contrast, p.saturation), max(3, int(p.colors)))
        out = _fill(flat, combined)
    else:
        out = _to_rgb(combined)
    return _apply_mono(out, "sepia" if p.mono == "sepia" else "bw")


# --- 4. Acquerello ----------------------------------------------------------
def effect_watercolor(img: RGB, p: EffectParams, scale: float) -> RGB:
    out = _watercolor(_adjust(img, p.brightness, p.contrast, p.saturation), p, scale)
    return _apply_mono(out, p.mono)


# --- 5. Olio ----------------------------------------------------------------
def effect_oil(img: RGB, p: EffectParams, scale: float) -> RGB:
    out = _oil(
        _adjust(img, p.brightness, p.contrast, p.saturation), max(2.0, _scale_px(p.blur_px * 2.0, scale)), int(p.colors)
    )
    return _apply_mono(out, p.mono)


# --- 6. Pop art / Halftone --------------------------------------------------
def effect_halftone(img: RGB, p: EffectParams, scale: float) -> RGB:
    gray = _gray(_adjust(img, p.brightness, p.contrast, 0))
    # Periodo del retino in pixel: LPI → mm → px (scalato con il DPI).
    from core.units import lpi_to_px

    # Periodo in pixel del retino alla risoluzione dell'immagine ricevuta.
    period = lpi_to_px(max(5.0, p.halftone_lpi), max(30.0, float(p.ref_dpi)) * max(0.1, scale))
    dots = _halftone(gray, period, p.halftone_angle, dark_on_light=True)
    out = _to_rgb(dots)
    if p.mono == "color":
        # Pop art: tre retini CMY con angoli diversi, sovrapposti su bianco.
        flat = _quantize(_adjust(img, p.brightness, p.contrast, p.saturation), max(4, int(p.colors)))
        page = np.full_like(flat, 255, dtype=np.float32)
        for ang, ink in ((15.0, 2), (75.0, 1), (0.0, 0)):  # C, M, Y
            channel = flat[..., ink].astype(np.float32)  # 0 = inchiostro pieno
            tone = (255 - channel).astype(np.uint8)  # scuro = più inchiostro
            layer = _halftone(tone, period, ang, dark_on_light=True)  # punti neri
            coverage = 1.0 - layer.astype(np.float32) / 255.0  # 1 = punto
            # Moltiplica il canale corrispondente (CMY sottrattivo).
            page[..., ink] *= 1.0 - coverage * (1.0 - channel / 255.0)
        out = np.clip(page, 0, 255).astype(np.uint8)
    return _apply_mono(out, p.mono)


def effect_color_halftone(img: RGB, p: EffectParams, scale: float) -> RGB:
    """Retino a separazioni CMYK con angoli distinti, adatto alla stampa."""
    adjusted = _adjust(img, p.brightness, p.contrast, p.saturation)
    period = max(2.0, p.halftone_lpi * MM_PER_INCH / max(1.0, p.ref_dpi) * scale)
    red, green, blue = cv2.split(adjusted)
    separations = (
        (255 - red, p.halftone_angle + 15.0, (0, 255, 255)),
        (255 - green, p.halftone_angle + 75.0, (255, 0, 255)),
        (255 - blue, p.halftone_angle, (255, 255, 0)),
        (255 - cv2.max(cv2.max(red, green), blue), p.halftone_angle + 45.0, (0, 0, 0)),
    )
    out = np.full(adjusted.shape, 255, dtype=np.float32)
    for ink_amount, angle, ink_color in separations:
        dots = _halftone(ink_amount, period, angle)
        coverage = 1.0 - dots.astype(np.float32) / 255.0
        for channel, ink_level in enumerate(ink_color):
            out[..., channel] *= 1.0 - coverage * (1.0 - ink_level / 255.0)
    return _apply_mono(np.clip(out, 0, 255).astype(np.uint8), p.mono)


def effect_mezzotint(img: RGB, p: EffectParams, scale: float) -> RGB:
    """Mezzatinta monocromatica con toni graduati e retino fine."""
    gray = _gray(_adjust(img, p.brightness, p.contrast, 0))
    levels = max(2, min(8, int(p.colors)))
    step = 255 / (levels - 1)
    toned = np.clip(np.round(gray.astype(np.float32) / step) * step, 0, 255).astype(np.uint8)
    period = max(2.0, p.halftone_lpi * MM_PER_INCH / max(1.0, p.ref_dpi) * scale * 0.7)
    dots = _halftone(toned, period, p.halftone_angle)
    out = _to_rgb(dots)
    return _apply_mono(out, "sepia" if p.mono == "sepia" else "bw")


def effect_vintage_print(img: RGB, p: EffectParams, scale: float) -> RGB:
    """Stampa vintage seppiata con palette limitata e trama a puntini."""
    adjusted = _adjust(img, p.brightness, p.contrast, p.saturation)
    flat = _quantize(adjusted, max(2, int(p.colors)))
    sepia = _apply_mono(flat, "sepia")
    gray = _gray(sepia)
    period = max(2.0, p.halftone_lpi * MM_PER_INCH / max(1.0, p.ref_dpi) * scale)
    dots = _halftone(gray, period, p.halftone_angle)
    printed = np.minimum(sepia, dots[..., None]).astype(np.float32)
    paper_tint = np.array([34.0, 25.0, 11.0], dtype=np.float32)
    out = np.clip(printed * 0.88 + paper_tint, 0, 255).astype(np.uint8)
    return _apply_mono(out, p.mono)


# --- 7. Retino manga --------------------------------------------------------
def effect_screentone(img: RGB, p: EffectParams, scale: float) -> RGB:
    gray = _gray(_adjust(img, p.brightness, p.contrast, 0))
    spacing = max(2.0, _scale_px(p.hatch_px * 10.0, scale))
    out = _screentone(gray, spacing, p.halftone_angle)
    return _apply_mono(out, p.mono)


# --- 8. Cel shading / Posterize --------------------------------------------
def effect_posterize(img: RGB, p: EffectParams, scale: float) -> RGB:
    adjusted = _adjust(img, p.brightness, p.contrast, p.saturation)
    flat = _quantize(adjusted, max(2, int(p.colors)))
    lines = _edge_lines(_gray(img), max(1.0, _scale_px(p.edge_px, scale)))
    out = _fill(flat, lines)
    return _apply_mono(out, p.mono)


# --- 9. Cross-hatching ------------------------------------------------------
def effect_hatching(img: RGB, p: EffectParams, scale: float) -> RGB:
    gray = _gray(_adjust(img, p.brightness, p.contrast, 0))
    spacing = max(2.0, _scale_px(p.hatch_px * 8.0, scale))
    passes = 2 + int(round(p.intensity * 2))
    hatch = _hatch(gray, spacing, p.halftone_angle, passes=passes)
    out = _to_rgb(255 - hatch)
    return _apply_mono(out, "sepia" if p.mono == "sepia" else "bw")


# --- 10. Noir ---------------------------------------------------------------
def effect_noir(img: RGB, p: EffectParams, scale: float) -> RGB:
    """Alto contrasto stile Sin City: neri pieni, bianchi netti, grigi compressi."""
    gray = _gray(_adjust(img, p.brightness, p.contrast, 0))
    # Soglia di luminanza (0,20…0,90): sotto → nero, sopra → bianco. Il cursore
    # "Soglia" parte da 0,5 (metà scena nera, metà bianca: look Sin City).
    thr = max(0.20, min(0.90, p.threshold))
    g = cv2.GaussianBlur(gray, (0, 0), max(0.5, _scale_px(p.blur_px, scale))).astype(np.float32) / 255.0
    sharp = np.clip((g - thr) * 8.0 + 0.5, 0.0, 1.0)
    lum = (255 * sharp).astype(np.float32)
    # Le linee dei contorni restano NERE (inchiostro su bianco e nero).
    lines = _edge_lines(gray, max(1.5, _scale_px(p.edge_px, scale) * 1.4), detail=0.8, sensitivity=0.6)
    mixed = cv2.min(lum, lines.astype(np.float32))
    return _to_rgb(mixed.astype(np.uint8))


def _none(img: RGB, p: EffectParams, scale: float) -> RGB:
    return _adjust(img, p.brightness, p.contrast, p.saturation)


register_effect(
    EffectDef("none", "Nessuno (foto originale)", _none, "Solo ritocchi di luminosità, contrasto e saturazione.")
)
register_effect(EffectDef("cartoon", "Cartoon", effect_cartoon, "Bilaterale + quantizzazione colori + contorni neri."))
register_effect(
    EffectDef(
        "cartoon_adaptive",
        "Cartoon (contorni adattivi)",
        effect_adaptive_cartoon,
        "Campiture da fumetto con contorni a soglia locale, efficaci con luce irregolare.",
    )
)
register_effect(
    EffectDef(
        "flat_comic",
        "Colori piatti / contorno",
        effect_flat_comic,
        "Palette compatta e contorni Canny regolabili per un risultato da tavola a fumetti.",
    )
)
register_effect(EffectDef("pencil", "Schizzo a matita", effect_pencil, "Dodge blend: restituisce un disegno a matita."))
register_effect(
    EffectDef(
        "color_pencil", "Matita colorata", effect_color_pencil, "Conserva i colori e aggiunge ombreggiatura da disegno."
    )
)
register_effect(EffectDef("ink", "Inchiostro / Pen & Ink", effect_ink, "Soglia adattiva e contorni marcati."))
register_effect(
    EffectDef("watercolor", "Acquerello", effect_watercolor, "Mediana, colori piatti e bordi che sanguinano.")
)
register_effect(EffectDef("oil", "Pittura a olio", effect_oil, "Pennellate a chiazze di colore mediano."))
register_effect(
    EffectDef("halftone", "Pop Art / Retino", effect_halftone, "Retino a puntini con angolo e LPI configurabili.")
)
register_effect(
    EffectDef(
        "color_halftone",
        "Retino colorato CMYK",
        effect_color_halftone,
        "Separazioni a quattro colori con retini angolati per un effetto di stampa.",
    )
)
register_effect(
    EffectDef(
        "mezzotint",
        "Mezzatinta",
        effect_mezzotint,
        "Toni monocromatici graduati convertiti in una trama fine da stampa.",
    )
)
register_effect(
    EffectDef(
        "vintage_print",
        "Stampa vintage",
        effect_vintage_print,
        "Palette seppiata, carta calda e trama a puntini.",
    )
)
register_effect(EffectDef("screentone", "Retino manga", effect_screentone, "Tratteggio + grigi a 4 livelli."))
register_effect(EffectDef("posterize", "Cel-shading / Posterize", effect_posterize, "Colori a strati con contorni."))
register_effect(EffectDef("hatching", "Cross-hatching", effect_hatching, "Tratteggio incrociato in scala di grigi."))
register_effect(EffectDef("noir", "Noir alto contrasto", effect_noir, "Stile Sin City: bianchi e neri netti."))


# ---------------------------------------------------------------------------
# Applicazione + cache
# ---------------------------------------------------------------------------


EFFECT_CACHE: dict[tuple, RGB] = {}
"""Cache globale dei risultati (chiave = parametri + id immagine + dimensione)."""

_CACHE_MAX = 32


def _cache_key(img: RGB, params: EffectParams, image_id: str = "") -> tuple:
    return (image_id, img.shape, tuple(sorted(params.to_dict().items())))


def apply_effect(img: RGB, params: EffectParams, image_id: str = "", use_cache: bool = True) -> RGB:
    """Applica ``params.effect_id`` all'immagine, con cache e gestione della memoria.

    Args:
        img: array RGB uint8.
        params: parametri dell'effetto (``ref_dpi`` + eventuale ``render_dpi``).
        image_id: identificativo per la cache (es. percorso della foto + versione).
        use_cache: disattivabile per i test.

    Returns:
        L'immagine elaborata (stesso formato e dimensioni dell'input).

    Note:
        Le immagini oltre ``TILE_MP`` megapixel sono elaborate a tasselli con
        margine, così a 600 DPI su un A4 la RAM resta limitata.
    """
    effect = EFFECTS.get(params.effect_id)
    if effect is None or not params.enabled:
        return _adjust(img, params.brightness, params.contrast, params.saturation)

    key = _cache_key(img, params, image_id)
    if use_cache and key in EFFECT_CACHE:
        return EFFECT_CACHE[key]

    scale = _estimate_scale(img, params)
    h, w = img.shape[:2]
    try:
        if (h * w) / 1e6 <= TILE_MP:
            out = np.ascontiguousarray(effect.func(img, params, scale))
        else:
            out = _apply_tiled(img, effect.func, params, scale)
    except cv2.error:
        out = img  # immagine troppo piccola per i kernel richiesti

    if use_cache:
        EFFECT_CACHE[key] = out
        while len(EFFECT_CACHE) > _CACHE_MAX:
            EFFECT_CACHE.pop(next(iter(EFFECT_CACHE)))
    return out


def _apply_tiled(img: RGB, fn: Callable[[RGB, EffectParams, float], RGB], params: EffectParams, scale: float) -> RGB:
    """Applica un effetto per tasselli con margine, per limitare la memoria.

    Il margine (≈ 48 px scalati) evita discontinuità su filtri locali come il
    bilaterale o i contorni; i blocchi sono ricomposti nell'immagine finale.
    """
    h, w = img.shape[:2]
    out = np.empty_like(img)
    block = int(np.sqrt(TILE_MP * 1e6))
    pad = int(max(16, min(128, 48 * max(0.5, scale))))
    for y0 in range(0, h, block):
        for x0 in range(0, w, block):
            y1, x1 = min(h, y0 + block), min(w, x0 + block)
            ry0, rx0 = max(0, y0 - pad), max(0, x0 - pad)
            ry1, rx1 = min(h, y1 + pad), min(w, x1 + pad)
            tile = img[ry0:ry1, rx0:rx1]
            processed = fn(np.ascontiguousarray(tile), params, scale)
            out[y0:y1, x0:x1] = processed[y0 - ry0 : y1 - ry0, x0 - rx0 : x1 - rx0]
    return out


def _estimate_scale(img: RGB, params: EffectParams) -> float:
    """Fattore di scala dei parametri in pixel.

    Ordine di priorità:
    1. ``params.render_dpi`` dichiarato dal chiamante (export PNG/PDF): scala =
       ``render_dpi / ref_dpi``, esattamente il rapporto fra i DPI di stampa;
    2. altrimenti stima dalla dimensione dell'array assumendo che l'anteprima
       (``ref_dpi``) sia alta circa 1000 px sul lato lungo.

    Il risultato è limitato a [0.1, 32] per evitare kernel assurdi.
    """
    ref = max(1.0, float(params.ref_dpi))
    if getattr(params, "render_dpi", 0) and params.render_dpi > 0:
        return max(0.1, min(32.0, float(params.render_dpi) / ref))
    approx_dpi = max(img.shape[0], img.shape[1]) / (1000.0 / ref)
    return max(0.1, min(32.0, approx_dpi / ref))


class PreviewCache:
    """Cache LRU dei risultati dell'anteprima (chiave = hash dei parametri)."""

    def __init__(self, max_items: int = 24) -> None:
        self.max_items = max_items
        self._data: dict[tuple, RGB] = {}
        self._order: list[tuple] = []

    def key(self, img_id: str, size: tuple[int, int], params: EffectParams) -> tuple:
        return (img_id, size, tuple(sorted(params.to_dict().items())))

    def get(self, key: tuple) -> RGB | None:
        if key in self._data:
            self._order.remove(key)
            self._order.append(key)
            return self._data[key]
        return None

    def put(self, key: tuple, img: RGB) -> None:
        self._data[key] = img
        self._order.append(key)
        while len(self._order) > self.max_items:
            old = self._order.pop(0)
            self._data.pop(old, None)

    def clear(self) -> None:
        self._data.clear()
        self._order.clear()
