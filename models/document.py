"""Modelli dati dell'applicazione (dataclass pure, serializzabili in JSON).

Tutti i campi geometrici sono in **millimetri**; i font in **punti tipografici**;
i parametri degli effetti in pixel riferiti ai DPI di riferimento
(``EffectParams.ref_dpi``) e riscalati automaticamente all'esportazione.
"""

from __future__ import annotations

import copy
import math
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from core.geometry import Point, RectMM, bounds_of, rect_to_polygon, shear_polygon, skew_offsets

# ---------------------------------------------------------------------------
# Costanti di stile
# ---------------------------------------------------------------------------

LAYER_KINDS: dict[str, str] = {
    "background": "Sfondo pagina",
    "panels": "Vignette",
    "photos": "Foto",
    "effects": "Effetti",
    "balloons": "Fumetti",
    "text": "Testo",
    "title": "Titolo",
    "stickers": "Stickers",
    "overlay": "Elementi fuori vignetta",
}

LAYER_ORDER: list[str] = ["background", "panels", "photos", "effects", "overlay", "stickers", "balloons", "text", "title"]

BALLOON_KINDS: dict[str, str] = {
    "rect": "Rettangolare",
    "oval": "Ovale (dialogo)",
    "cloud": "Nuvoletta (pensiero)",
    "dashed": "Tratteggiato (sussurro)",
    "burst": "Urlo / esplosione",
    "caption": "Didascalia narrativa",
    "radio": "Radio / telefono (zig-zag)",
}

BORDER_STYLES: dict[str, str] = {"solid": "Netto", "rough": "A mano libera"}
BANNER_BORDER_STYLES: dict[str, str] = {
    "rect": "Rettangolare",
    "zigzag": "Zig-zag",
    "burst": "Esplosione",
    "cloud": "Nuvola",
    "wavy": "Ondulato",
}

PAPER_KINDS: dict[str, str] = {
    "white": "Bianco",
    "color": "Colore",
    "aged": "Carta ingiallita",
}

FIT_MODES: dict[str, str] = {
    "cover": "Riempi vignetta (ritaglia)",
    "contain": "Intera (bande)",
    "stretch": "Adatta (deforma)",
}

ORIENTATIONS: dict[str, str] = {"portrait": "Verticale", "landscape": "Orizzontale"}


def new_id(prefix: str = "el") -> str:
    """Identificatore breve e unico per gli elementi del documento."""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def clamp(v: float, lo: float, hi: float) -> float:
    """Limita ``v`` nell'intervallo ``[lo, hi]``."""
    return lo if v < lo else hi if v > hi else v


# ---------------------------------------------------------------------------
# Impostazioni della pagina
# ---------------------------------------------------------------------------


@dataclass
class PageSettings:
    """Formato e parametri di stampa di una pagina (tutti in mm)."""

    format_key: str = "a4"
    custom_w_mm: float = 210.0
    custom_h_mm: float = 297.0
    orientation: str = "portrait"
    margin_mm: float = 10.0
    safe_mm: float = 10.0
    bleed_mm: float = 2.0
    gutter_mm: float = 4.0
    paper: str = "white"
    paper_color: str = "#ffffff"
    background_image_path: str = ""
    background_image_rel_path: str = ""
    background_image_effect: EffectParams = field(default_factory=lambda: EffectParams())

    def size(self) -> tuple[float, float]:
        """Dimensioni rifilate ``(larghezza, altezza)`` in mm."""
        from core.page_formats import size_mm

        return size_mm(self.format_key, self.orientation, (self.custom_w_mm, self.custom_h_mm))

    @property
    def width_mm(self) -> float:
        return self.size()[0]

    @property
    def height_mm(self) -> float:
        return self.size()[1]

    def trim_rect(self) -> RectMM:
        """Rettangolo dell'area rifilata, origine ``(0, 0)``."""
        w, h = self.size()
        return RectMM(0.0, 0.0, w, h)

    def bleed_rect(self) -> RectMM:
        """Rettangolo comprensivo di abbondanza (fuori dal rifilo)."""
        w, h = self.size()
        return RectMM(-self.bleed_mm, -self.bleed_mm, w + 2 * self.bleed_mm, h + 2 * self.bleed_mm)

    def safe_rect(self) -> RectMM:
        """Area di sicurezza: entro i margini, sottratti i mm di safe area."""
        w, h = self.size()
        inset = self.margin_mm + self.safe_mm
        return RectMM(inset, inset, max(1.0, w - 2 * inset), max(1.0, h - 2 * inset))

    def content_rect(self) -> RectMM:
        """Area utile per vignette e testi (entro il margine)."""
        w, h = self.size()
        m = self.margin_mm
        return RectMM(m, m, max(1.0, w - 2 * m), max(1.0, h - 2 * m))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> PageSettings:
        base = PageSettings()
        out = PageSettings()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                if k == "background_image_effect":
                    out.background_image_effect = EffectParams.from_dict(v)
                else:
                    setattr(out, k, v)
        return out


# ---------------------------------------------------------------------------
# Effetti
# ---------------------------------------------------------------------------


@dataclass
class EffectParams:
    """Parametri non distruttivi di un effetto "disegno".

    I valori in pixel (``edge_px``, ``blur_px``, ``hatch_px``, ``dot_px``) sono
    riferiti a ``ref_dpi`` e vengono scalati con ``scale_for_dpi`` in export.
    """

    effect_id: str = "none"
    enabled: bool = True
    intensity: float = 0.75  # 0..1
    edge_px: float = 2.0  # spessore bordi (px @ ref_dpi)
    colors: int = 8  # quantizzazione colori
    contrast: float = 0.0  # -100..100
    brightness: float = 0.0  # -100..100
    saturation: float = 0.0  # -100..100
    threshold: float = 0.5  # 0..1 (soglia binarizzazione/hatching)
    mono: str = "color"  # "color" | "bw" | "sepia"
    halftone_lpi: float = 45.0  # linee per pollice
    halftone_angle: float = 45.0  # gradi
    dot_px: float = 0.0  # 0 = automatico (dipende da LPI)
    hatch_px: float = 0.6  # passo tratteggio (px @ ref_dpi)
    blur_px: float = 1.5  # raggio sfocature (px @ ref_dpi)
    ref_dpi: float = 110.0  # DPI di riferimento dei parametri in px
    render_dpi: float = 0.0  # DPI dichiarati dal chiamante (0 = stima automatica)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> EffectParams:
        base = EffectParams()
        out = EffectParams()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                setattr(out, k, v)
        return out


@dataclass
class PhotoState:
    """Foto inserita in una vignetta, con trasformazioni non distruttive."""

    path: str = ""
    rel_path: str = ""
    offset_x_mm: float = 0.0
    offset_y_mm: float = 0.0
    zoom: float = 1.0
    rotation_deg: float = 0.0
    crop: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    fit: str = "cover"
    flip_h: bool = False
    src_w: int = 0
    src_h: int = 0
    effect: EffectParams = field(default_factory=EffectParams)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["crop"] = list(self.crop)
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> PhotoState:
        base = PhotoState()
        out = PhotoState()
        for k, v in (d or {}).items():
            if not hasattr(base, k):
                continue
            if k == "effect":
                out.effect = EffectParams.from_dict(v)
            elif k == "crop" and isinstance(v, (list, tuple)) and len(v) == 4:
                out.crop = tuple(float(x) for x in v)  # type: ignore[assignment]
            else:
                setattr(out, k, v)
        return out


# ---------------------------------------------------------------------------
# Vignette
# ---------------------------------------------------------------------------


@dataclass
class CaptionStyle:
    """Stile della didascalia "piè di pagina" della vignetta."""

    text: str = ""
    enabled: bool = True
    font_family: str = "Bubble Sans"
    font_size_pt: float = 8.0
    color: str = "#111111"
    bg_color: str = "#ffffff"
    border_color: str = "#111111"
    border_pt: float = 0.8
    align: str = "left"  # left | center | right | justify
    bold: bool = False
    italic: bool = False
    auto_height: bool = True
    height_mm: float = 10.0
    uppercase: bool = False
    padding_mm: float = 1.5

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> CaptionStyle:
        base = CaptionStyle()
        out = CaptionStyle()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                setattr(out, k, v)
        return out


@dataclass
class KineticLines:
    """Un livello di linee cinetiche applicato a una vignetta."""

    id: str = field(default_factory=lambda: new_id("kin"))
    preset: str = "radial"  # radial | speed | zoom | impact
    focus_x: float = 0.5
    focus_y: float = 0.5
    direction_deg: float = 0.0
    density: int = 28
    length_mm: float = 80.0
    speed_area_width_mm: float = 70.0
    speed_area_height_mm: float = 35.0
    stroke_mm: float = 0.4
    stroke_growth_mm: float = 0.25
    color: str = "#111111"
    opacity: float = 0.7
    dashed: bool = False
    focal_distance_mm: float = 0.0
    edge_distance_mm: float = 0.0
    focal_zigzag_amplitude_mm: float = 3.0
    focal_zigzag_points: int = 8

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "preset": self.preset,
            "focus_x": self.focus_x,
            "focus_y": self.focus_y,
            "direction_deg": self.direction_deg,
            "density": self.density,
            "length_mm": self.length_mm,
            "focal_distance_mm": self.focal_distance_mm,
            "edge_distance_mm": self.edge_distance_mm,
            "focal_zigzag_amplitude_mm": self.focal_zigzag_amplitude_mm,
            "focal_zigzag_points": self.focal_zigzag_points,
            "speed_area_width_mm": self.speed_area_width_mm,
            "speed_area_height_mm": self.speed_area_height_mm,
            "stroke_mm": self.stroke_mm,
            "stroke_growth_mm": self.stroke_growth_mm,
            "color": self.color,
            "opacity": self.opacity,
            "dashed": self.dashed,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> KineticLines:
        effect = KineticLines()
        for key, value in (data or {}).items():
            if hasattr(effect, key):
                setattr(effect, key, value)
        if effect.preset == "radial" and "outer_length_mm" in (data or {}):
            effect.length_mm = max(1.0, float(data["outer_length_mm"]))
        effect.focus_x = clamp(float(effect.focus_x), 0.0, 1.0)
        effect.focus_y = clamp(float(effect.focus_y), 0.0, 1.0)
        effect.density = max(1, min(120, int(effect.density)))
        effect.length_mm = max(1.0, float(effect.length_mm))
        effect.focal_distance_mm = max(0.0, float(effect.focal_distance_mm))
        effect.speed_area_width_mm = max(1.0, float(effect.speed_area_width_mm))
        effect.speed_area_height_mm = max(1.0, float(effect.speed_area_height_mm))
        effect.stroke_mm = max(0.05, float(effect.stroke_mm))
        effect.stroke_growth_mm = max(0.0, float(effect.stroke_growth_mm))
        effect.opacity = clamp(float(effect.opacity), 0.0, 1.0)
        effect.edge_distance_mm = max(0.0, float(effect.edge_distance_mm))
        effect.focal_zigzag_amplitude_mm = max(0.0, float(effect.focal_zigzag_amplitude_mm))
        effect.focal_zigzag_points = max(3, min(32, int(effect.focal_zigzag_points)))
        return effect


@dataclass
class Panel:
    """Vignetta: poligono (in mm), bordo, foto, effetto e didascalia."""

    id: str = field(default_factory=lambda: new_id("pnl"))
    x: float = 10.0
    y: float = 10.0
    w: float = 60.0
    h: float = 80.0
    shape: str = "rect"  # rect | polygon
    skew_top_mm: float = 0.0
    skew_bottom_mm: float = 0.0
    polygon: list[Point] = field(default_factory=list)
    border_pt: float = 2.0
    border_color: str = "#111111"
    border_style: str = "solid"
    corner_radius_mm: float = 0.0
    layer: str = "panels"
    z: float = 0.0
    visible: bool = True
    locked: bool = False
    photo: PhotoState | None = None
    caption: CaptionStyle = field(default_factory=CaptionStyle)
    kinetic_lines: list[KineticLines] = field(default_factory=list)
    name: str = ""

    # -- geometria -------------------------------------------------------
    def bounds(self) -> RectMM:
        """Bounding box della vignetta."""
        if self.shape == "polygon" and len(self.polygon) >= 3:
            return bounds_of(self.polygon)
        if self.shape != "polygon" and (self.skew_top_mm or self.skew_bottom_mm):
            min_offset = min(0.0, self.skew_top_mm, self.skew_bottom_mm)
            max_offset = max(0.0, self.skew_top_mm, self.skew_bottom_mm)
            return RectMM(
                self.x + min_offset,
                self.y,
                self.w + max_offset - min_offset,
                self.h,
            )
        return RectMM(self.x, self.y, self.w, self.h)

    def outline(self) -> list[Point]:
        """Poligono effettivo della vignetta (inclusa l'inclinazione)."""
        if self.shape == "polygon" and len(self.polygon) >= 3:
            return [(float(px), float(py)) for px, py in self.polygon]
        return shear_polygon(
            rect_to_polygon(RectMM(self.x, self.y, self.w, self.h)), self.skew_top_mm, self.skew_bottom_mm
        )

    def set_outline(self, points: list[Point]) -> None:
        """Imposta il poligono (passando a ``shape='polygon'``)."""
        self.polygon = [(float(px), float(py)) for px, py in points]
        self.shape = "polygon"

    def to_rect(self) -> None:
        """Riporta la vignetta a un rettangolo usando il bounding box corrente."""
        r = self.bounds()
        self.shape = "rect"
        self.polygon = []
        self.skew_top_mm = 0.0
        self.skew_bottom_mm = 0.0
        self.x, self.y, self.w, self.h = r.x, r.y, r.w, r.h

    def caption_height_mm(self) -> float:
        """Altezza effettiva della didascalia (0 se disattivata)."""
        if not self.caption.enabled or not self.caption.text.strip():
            return 0.0
        if self.caption.auto_height:
            # Stima: font in pt → mm, righe calcolate sulla larghezza interna.
            from core.units import pt_to_mm

            r = self.bounds()
            line_h = pt_to_mm(self.caption.font_size_pt) * 1.32
            usable_w = max(4.0, r.w - 2 * self.caption.padding_mm)
            chars_per_line = max(8.0, usable_w / max(0.1, pt_to_mm(self.caption.font_size_pt) * 0.52))
            text = self.caption.text
            lines = 0
            for para in text.split("\n"):
                lines += max(1, math.ceil(len(para) / chars_per_line))
            return lines * line_h + 2 * self.caption.padding_mm
        return self.caption.height_mm

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "x": self.x,
            "y": self.y,
            "w": self.w,
            "h": self.h,
            "shape": self.shape,
            "skew_top_mm": self.skew_top_mm,
            "skew_bottom_mm": self.skew_bottom_mm,
            "polygon": [list(p) for p in self.polygon],
            "border_pt": self.border_pt,
            "border_color": self.border_color,
            "border_style": self.border_style,
            "corner_radius_mm": self.corner_radius_mm,
            "layer": self.layer,
            "z": self.z,
            "visible": self.visible,
            "locked": self.locked,
            "photo": self.photo.to_dict() if self.photo else None,
            "caption": self.caption.to_dict(),
            "kinetic_lines": [effect.to_dict() for effect in self.kinetic_lines],
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Panel:
        out = Panel()
        for k, v in (d or {}).items():
            if k == "photo":
                out.photo = PhotoState.from_dict(v) if v else None
            elif k == "caption":
                out.caption = CaptionStyle.from_dict(v)
            elif k == "kinetic_lines":
                out.kinetic_lines = [KineticLines.from_dict(effect) for effect in (v or [])]
            elif k == "polygon":
                out.polygon = [(float(p[0]), float(p[1])) for p in (v or [])]
            elif hasattr(out, k):
                setattr(out, k, v)
        return out

    def copy(self) -> Panel:
        """Copia profonda con nuovo id."""
        clone = Panel.from_dict(copy.deepcopy(self.to_dict()))
        clone.id = new_id("pnl")
        return clone

    def skew(self) -> tuple[float, float]:
        """Offset superiore/inferiore della inclinazione corrente."""
        if self.shape == "polygon" and len(self.polygon) >= 3:
            return skew_offsets(self.polygon)
        return (self.skew_top_mm, self.skew_bottom_mm)


# ---------------------------------------------------------------------------
# Fumetti (balloon)
# ---------------------------------------------------------------------------


@dataclass
class Balloon:
    """Fumetto / balloon con coda e testo modificabile."""

    id: str = field(default_factory=lambda: new_id("bal"))
    kind: str = "oval"
    text: str = "Ciao!"
    x: float = 40.0
    y: float = 30.0
    w: float = 40.0
    h: float = 24.0
    tail_x: float = 60.0
    tail_y: float = 70.0
    tail_curve: float = 0.0  # scostamento laterale normalizzato della coda
    tail_curve_t: float = 0.5  # posizione normalizzata della maniglia lungo la coda
    tail_base_mm: float = 6.0  # ampiezza base della coda
    tail_base_t: float | None = None  # posizione normalizzata dell'attacco sul contorno
    tail_dots: int = 3  # pallini della coda per nuvolette e fumetti tratteggiati
    corner_radius_mm: float = 3.0
    fill: str = "#ffffff"
    border_color: str = "#111111"
    border_pt: float = 1.8
    opacity: float = 1.0
    padding_mm: float = 3.0
    font_family: str = "Bubble Sans"
    font_size_pt: float = 11.0
    text_color: str = "#111111"
    bold: bool = False
    italic: bool = False
    uppercase: bool = False
    align: str = "center"
    rotation_deg: float = 0.0
    z: float = 0.0
    visible: bool = True
    locked: bool = False
    auto_size: bool = True
    # Immagine di riempimento del fumetto
    image_path: str = ""
    image_rel_path: str = ""
    image_fit: str = "cover"
    image_zoom: float = 1.0
    image_offset_x_mm: float = 0.0
    image_offset_y_mm: float = 0.0
    image_rotation_deg: float = 0.0
    image_flip_h: bool = False
    image_effect: EffectParams = field(default_factory=EffectParams)

    def bounds(self) -> RectMM:
        return RectMM(self.x, self.y, self.w, self.h)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Balloon:
        base = Balloon()
        out = Balloon()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                if k == "image_effect":
                    out.image_effect = EffectParams.from_dict(v)
                else:
                    setattr(out, k, v)
        return out

    def copy(self) -> Balloon:
        clone = Balloon.from_dict(copy.deepcopy(self.to_dict()))
        clone.id = new_id("bal")
        return clone


# ---------------------------------------------------------------------------
# Testo libero
# ---------------------------------------------------------------------------


@dataclass
class TextBox:
    """Casella di testo libera (onomatopee, note, titoli secondari)."""

    id: str = field(default_factory=lambda: new_id("txt"))
    text: str = "BOOM!"
    x: float = 60.0
    y: float = 120.0
    w: float = 50.0
    h: float = 18.0
    font_family: str = "Bangers"
    font_size_pt: float = 36.0
    color: str = "#111111"
    bold: bool = False
    italic: bool = False
    outline_pt: float = 0.0
    outline_color: str = "#000000"
    shadow: bool = False
    shadow_color: str = "#000000"
    shadow_offset_mm: float = 0.8
    align: str = "center"
    line_spacing: float = 1.05
    letter_spacing_mm: float = 0.0
    curvature: float = 0.0  # -10..10, testo su arco
    rotation_deg: float = 0.0
    uppercase: bool = True
    opacity: float = 1.0
    z: float = 0.0
    visible: bool = True
    locked: bool = False

    def bounds(self) -> RectMM:
        return RectMM(self.x, self.y, self.w, self.h)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> TextBox:
        base = TextBox()
        out = TextBox()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                setattr(out, k, v)
        return out

    def copy(self) -> TextBox:
        clone = TextBox.from_dict(copy.deepcopy(self.to_dict()))
        clone.id = new_id("txt")
        return clone


@dataclass
class Sticker:
    """Immagine decorativa trasparente posizionata liberamente sulla pagina."""

    id: str = field(default_factory=lambda: new_id("stk"))
    image_path: str = ""
    image_rel_path: str = ""
    color_mode: str = "color"
    contrast: float = 0.0
    brightness: float = 0.0
    x: float = 80.0
    y: float = 100.0
    w: float = 40.0
    h: float = 30.0
    rotation_deg: float = 0.0
    z: float = 0.0
    visible: bool = True
    locked: bool = False

    def bounds(self) -> RectMM:
        return RectMM(self.x, self.y, self.w, self.h)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict[str, Any]) -> Sticker:
        out = Sticker()
        for key, value in (data or {}).items():
            if hasattr(out, key):
                setattr(out, key, value)
        return out

    def copy(self) -> Sticker:
        clone = Sticker.from_dict(copy.deepcopy(self.to_dict()))
        clone.id = new_id("stk")
        return clone


# ---------------------------------------------------------------------------
# Titolo / testata
# ---------------------------------------------------------------------------


@dataclass
class TitleStyle:
    """Titolo di pagina, opzionalmente su banner stile copertina."""

    text: str = "IL MIO FUMETTO"
    enabled: bool = True
    x: float = 20.0
    y: float = 14.0
    w: float = 170.0
    h: float = 26.0
    font_family: str = "Bangers"
    font_size_pt: float = 48.0
    color: str = "#111111"
    outline_pt: float = 2.0
    outline_color: str = "#ffffff"
    shadow: bool = True
    shadow_color: str = "#000000"
    shadow_offset_mm: float = 1.2
    align: str = "center"
    banner: bool = False
    banner_color: str = "#ffd400"
    banner_border_color: str = "#111111"
    banner_border_pt: float = 2.5
    banner_border_style: str = "rect"
    banner_image_path: str = ""
    banner_image_rel_path: str = ""
    banner_image_fit: str = "cover"
    banner_image_zoom: float = 1.0
    banner_image_offset_x_mm: float = 0.0
    banner_image_offset_y_mm: float = 0.0
    banner_image_rotation_deg: float = 0.0
    banner_image_flip_h: bool = False
    banner_image_effect: EffectParams = field(default_factory=EffectParams)
    rotation_deg: float = 0.0
    uppercase: bool = True
    bold: bool = False
    italic: bool = False
    opacity: float = 1.0
    z: float = 0.0
    visible: bool = True
    locked: bool = False

    def bounds(self) -> RectMM:
        return RectMM(self.x, self.y, self.w, self.h)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> TitleStyle:
        base = TitleStyle()
        out = TitleStyle()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                if k == "banner_image_effect":
                    out.banner_image_effect = EffectParams.from_dict(v)
                else:
                    setattr(out, k, v)
        return out

    def copy(self) -> TitleStyle:
        clone = TitleStyle.from_dict(copy.deepcopy(self.to_dict()))
        return clone


# ---------------------------------------------------------------------------
# Livelli
# ---------------------------------------------------------------------------


@dataclass
class LayerState:
    """Stato di un livello logico (ordine, visibilità, blocco)."""

    kind: str = "panels"
    name: str = "Vignette"
    visible: bool = True
    locked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> LayerState:
        out = LayerState()
        for k, v in (d or {}).items():
            if hasattr(out, k):
                setattr(out, k, v)
        return out


def default_layers() -> list[LayerState]:
    """Livelli predefiniti nell'ordine di disegno (dal fondo alla superficie)."""
    return [LayerState(kind=k, name=LAYER_KINDS[k]) for k in LAYER_ORDER]


@dataclass
class ElementGroup:
    """Gruppo logico di elementi della pagina, identificati da id stabile."""

    id: str = field(default_factory=lambda: new_id("grp"))
    members: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict[str, Any]) -> ElementGroup:
        return ElementGroup(
            id=str(data.get("id") or new_id("grp")),
            members=[str(member) for member in data.get("members", [])],
        )


# ---------------------------------------------------------------------------
# Pagina
# ---------------------------------------------------------------------------


@dataclass
class Page:
    """Una pagina del fumetto con tutti i suoi elementi."""

    id: str = field(default_factory=lambda: new_id("page"))
    name: str = "Pagina 1"
    settings: PageSettings = field(default_factory=PageSettings)
    panels: list[Panel] = field(default_factory=list)
    balloons: list[Balloon] = field(default_factory=list)
    texts: list[TextBox] = field(default_factory=list)
    stickers: list[Sticker] = field(default_factory=list)
    title: TitleStyle = field(default_factory=TitleStyle)
    groups: list[ElementGroup] = field(default_factory=list)
    layers: list[LayerState] = field(default_factory=default_layers)

    # -- utilità ---------------------------------------------------------
    def layer(self, kind: str) -> LayerState:
        for lay in self.layers:
            if lay.kind == kind:
                return lay
        lay = LayerState(kind=kind, name=LAYER_KINDS.get(kind, kind))
        self.layers.append(lay)
        return lay

    def layer_visible(self, kind: str) -> bool:
        return self.layer(kind).visible

    def layer_locked(self, kind: str) -> bool:
        return self.layer(kind).locked

    def layer_index(self, kind: str) -> int:
        for i, lay in enumerate(self.layers):
            if lay.kind == kind:
                return i
        return 0

    def element_z(self, element: Any) -> float:
        """Valore z effettivo condiviso da canvas e rendering di pagina."""
        if isinstance(element, Panel):
            layer = element.layer
            offset = 0.0
        elif isinstance(element, Balloon):
            layer = "balloons"
            offset = 0.0
        elif isinstance(element, TextBox):
            layer = "text"
            offset = 0.0
        elif isinstance(element, Sticker):
            layer = "stickers"
            offset = 0.0
        elif element is self.title:
            layer = "title"
            offset = 10_000.0
        else:
            raise TypeError(f"Elemento non supportato per l'ordine z: {type(element).__name__}")
        return self.layer_index(layer) * 1000.0 + offset + getattr(element, "z", 0.0)

    def all_panels_in_draw_order(self) -> list[Panel]:
        """Vignette ordinate per z crescente."""
        return sorted([p for p in self.panels if p.visible], key=lambda p: p.z)

    def next_z(self, elements: list[Any]) -> float:
        """Valore di z successivo per portare un elemento in primo piano."""
        return max([getattr(e, "z", 0.0) for e in elements] + [0.0]) + 1.0

    def find_element(self, element_id: str) -> Any | None:
        for coll in (self.panels, self.balloons, self.texts, self.stickers):
            for el in coll:
                if el.id == element_id:
                    return el
        if self.title is not None and getattr(self.title, "id", None) == element_id:
            return self.title
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "settings": self.settings.to_dict(),
            "panels": [p.to_dict() for p in self.panels],
            "balloons": [b.to_dict() for b in self.balloons],
            "texts": [t.to_dict() for t in self.texts],
            "stickers": [sticker.to_dict() for sticker in self.stickers],
            "title": self.title.to_dict(),
            "groups": [group.to_dict() for group in self.groups],
            "layers": [lay.to_dict() for lay in self.layers],
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Page:
        out = Page()
        out.id = d.get("id", new_id("page"))
        out.name = d.get("name", "Pagina")
        out.settings = PageSettings.from_dict(d.get("settings", {}))
        out.panels = [Panel.from_dict(p) for p in d.get("panels", [])]
        out.balloons = [Balloon.from_dict(b) for b in d.get("balloons", [])]
        out.texts = [TextBox.from_dict(t) for t in d.get("texts", [])]
        out.stickers = [Sticker.from_dict(sticker) for sticker in d.get("stickers", [])]
        out.title = TitleStyle.from_dict(d.get("title", {}))
        out.groups = [ElementGroup.from_dict(group) for group in d.get("groups", [])]
        layers = [LayerState.from_dict(lay) for lay in d.get("layers", [])]
        out.layers = layers or default_layers()
        # Assicura che tutti i livelli noti esistano.
        for k in LAYER_ORDER:
            out.layer(k)
        return out

    def copy(self) -> Page:
        """Duplica la pagina con nuovi id per tutti gli elementi."""
        clone = Page.from_dict(copy.deepcopy(self.to_dict()))
        clone.id = new_id("page")
        id_map: dict[str, str] = {}
        for p in clone.panels:
            id_map[p.id] = new_id("pnl")
            p.id = id_map[p.id]
        for b in clone.balloons:
            id_map[b.id] = new_id("bal")
            b.id = id_map[b.id]
        for t in clone.texts:
            id_map[t.id] = new_id("txt")
            t.id = id_map[t.id]
        for sticker in clone.stickers:
            id_map[sticker.id] = new_id("stk")
            sticker.id = id_map[sticker.id]
        id_map["title"] = "title"
        for group in clone.groups:
            group.members = [id_map[member] for member in group.members if member in id_map]
        return clone


# ---------------------------------------------------------------------------
# Documento
# ---------------------------------------------------------------------------


@dataclass
class ExportSettings:
    """Impostazioni di esportazione (persistite nel progetto)."""

    dpi: int = 300
    color_mode: str = "rgb"  # rgb | gray | cmyk
    jpeg_quality: int = 92
    lossless: bool = False
    include_bleed: bool = True
    crop_marks: bool = True
    only_selected: bool = False
    max_image_megapixels: float = 200.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> ExportSettings:
        base = ExportSettings()
        out = ExportSettings()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                setattr(out, k, v)
        return out


@dataclass
class ComicDocument:
    """Documento: elenco pagine, titolo globale e impostazioni."""

    title: str = "Il mio fumetto"
    author: str = ""
    pages: list[Page] = field(default_factory=lambda: [Page()])
    export: ExportSettings = field(default_factory=ExportSettings)
    path: str = ""
    version: int = 1

    def __post_init__(self) -> None:
        if not self.pages:
            self.pages = [Page()]

    def page_index(self, page_id: str) -> int:
        for i, p in enumerate(self.pages):
            if p.id == page_id:
                return i
        return -1

    def to_dict(self) -> dict[str, Any]:
        return {
            "app": "Fumetto Studio",
            "version": self.version,
            "title": self.title,
            "author": self.author,
            "export": self.export.to_dict(),
            "pages": [p.to_dict() for p in self.pages],
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> ComicDocument:
        out = ComicDocument()
        out.title = d.get("title", "Il mio fumetto")
        out.author = d.get("author", "")
        out.version = int(d.get("version", 1))
        out.export = ExportSettings.from_dict(d.get("export", {}))
        pages = [Page.from_dict(p) for p in d.get("pages", [])]
        out.pages = pages or [Page()]
        return out


__all__ = [
    "BALLOON_KINDS",
    "BORDER_STYLES",
    "FIT_MODES",
    "LAYER_KINDS",
    "LAYER_ORDER",
    "ORIENTATIONS",
    "PAPER_KINDS",
    "Balloon",
    "CaptionStyle",
    "ComicDocument",
    "EffectParams",
    "ExportSettings",
    "LayerState",
    "Page",
    "PageSettings",
    "Panel",
    "PhotoState",
    "TextBox",
    "Sticker",
    "TitleStyle",
    "clamp",
    "default_layers",
    "new_id",
]
