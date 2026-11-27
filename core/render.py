"""Pittura vettoriale degli elementi (vignette, nuvole, testo) via QPainter.

Lo stesso modulo serve a tre scenari:

1. anteprima nell'editor (``QGraphicsItem.paint`` a DPI di schermo),
2. tile rasterizzate per l'esportazione PNG,
3. rendering per l'esportazione PDF: le pagine vengono rasterizzate dal modulo
   di esportazione usando le stesse primitive di disegno.

Convenzione: il painter arriva **già trasformato in millimetri** (1 unità = 1 mm),
con origine nell'angolo in alto a sinistra della pagina.
"""

from __future__ import annotations

import math
import random
from bisect import bisect_right
from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
    QTextLayout,
    QTextOption,
)

from core.geometry import (
    Point,
    RectMM,
    polygon_centroid,
    smooth_closed_polygon,
    star_polygon,
)
from core.units import pt_to_mm
from models.document import Balloon, CaptionStyle, Panel, TextBox, TitleStyle

MM = 1.0  # i painter sono in millimetri: costante per leggibilità

_UNITS_PER_MM: float = 1.0
"""Quante unità del painter corrispondono a 1 mm (1.0 = painter in mm)."""

PX_PER_PT: float = 25.4 / 72.0 * 10.0
"""Pixel per punto tipografico nelle metriche dei layout Qt (1 pt = 3,5277 px)."""


# ---------------------------------------------------------------------------
# Helper di colore
# ---------------------------------------------------------------------------


def qcolor(css: str, alpha: float = 1.0) -> QColor:
    """QColor da stringa CSS, con opacità applicata."""
    col = QColor(css)
    if not col.isValid():
        col = QColor("#000000")
    col.setAlphaF(max(0.0, min(1.0, alpha)))
    return col


def _pen(color: str, width_mm: float, opacity: float = 1.0, style: Qt.PenStyle = Qt.SolidLine) -> QPen:
    pen = QPen(qcolor(color, opacity))
    pen.setWidthF(max(0.01, width_mm))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setStyle(style)
    return pen


def _pen_color(color: QColor, width: float) -> QPen:
    """Penna piena del colore e dello spessore dati (giunzioni arrotondate)."""
    pen = QPen(color)
    pen.setWidthF(max(0.01, width))
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setCapStyle(Qt.RoundCap)
    return pen


def _border_width_mm(panel: Panel) -> float:
    return max(0.01, pt_to_mm(panel.border_pt))


# ---------------------------------------------------------------------------
# Percorsi delle forme
# ---------------------------------------------------------------------------


def rounded_polygon_path(points: Sequence[Point], radius_mm: float) -> QPainterPath:
    """Poligono con angoli arrotondati di raggio ``radius_mm`` (mm)."""
    path = QPainterPath()
    n = len(points)
    if n < 3:
        return path
    if radius_mm <= 0.05:
        path.moveTo(*points[0])
        for p in points[1:]:
            path.lineTo(*p)
        path.closeSubpath()
        return path
    for i in range(n):
        prev_p = points[(i - 1) % n]
        cur = points[i]
        nxt = points[(i + 1) % n]
        v1 = (prev_p[0] - cur[0], prev_p[1] - cur[1])
        v2 = (nxt[0] - cur[0], nxt[1] - cur[1])
        l1 = math.hypot(*v1) or 1e-6
        l2 = math.hypot(*v2) or 1e-6
        r = min(radius_mm, l1 / 2.0, l2 / 2.0)
        a = (cur[0] + v1[0] / l1 * r, cur[1] + v1[1] / l1 * r)
        b = (cur[0] + v2[0] / l2 * r, cur[1] + v2[1] / l2 * r)
        if i == 0:
            path.moveTo(*a)
        else:
            path.lineTo(*a)
        path.quadTo(cur[0], cur[1], b[0], b[1])
    path.closeSubpath()
    return path


def panel_path(panel: Panel, inset_mm: float = 0.0) -> QPainterPath:
    """Percorso della vignetta (bordo), eventualmente ridotto di ``inset_mm``."""
    pts = panel.outline()
    if inset_mm > 0 and len(pts) >= 3:
        cx, cy = polygon_centroid(pts)
        new_pts: list[Point] = []
        for x, y in pts:
            dx, dy = cx - x, cy - y
            d = math.hypot(dx, dy) or 1.0
            new_pts.append((x + dx / d * inset_mm, y + dy / d * inset_mm))
        pts = new_pts
    return rounded_polygon_path(pts, panel.corner_radius_mm)


def rough_pen_path(pts: Sequence[Point], seed: int, jitter_mm: float, steps_per_mm: float = 2.0) -> QPainterPath:
    """Percorso "a mano libera": polilinea con micro-irregolarità deterministica."""
    rnd = random.Random(seed)
    path = QPainterPath()
    n = len(pts)
    if n < 2:
        return path
    first = True
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        length = math.hypot(x2 - x1, y2 - y1)
        steps = max(2, int(length * steps_per_mm))
        for s in range(steps):
            t = s / steps
            x = x1 + (x2 - x1) * t
            y = y1 + (y2 - y1) * t
            if not (first and s == 0):
                x += rnd.uniform(-jitter_mm, jitter_mm)
                y += rnd.uniform(-jitter_mm, jitter_mm)
            if first and s == 0:
                path.moveTo(x, y)
                first = False
            else:
                path.lineTo(x, y)
    path.closeSubpath()
    return path


def balloon_outline_path(baloon: Balloon) -> QPainterPath:
    """Percorso del contorno del corpo del fumetto, senza coda."""
    r = baloon.bounds()
    base = QPainterPath()

    if baloon.kind in ("rect", "caption"):
        base = rounded_polygon_path(
            [(r.x, r.y), (r.right, r.y), (r.right, r.bottom), (r.x, r.bottom)],
            baloon.corner_radius_mm if baloon.kind == "rect" else 0.0,
        )
    elif baloon.kind == "oval" or baloon.kind == "dashed":
        base.addEllipse(r.x, r.y, r.w, r.h)
    elif baloon.kind == "cloud":
        base = _cloud_path(r)
    elif baloon.kind == "burst":
        pts = star_polygon(
            [(r.x, r.y), (r.right, r.y), (r.right, r.bottom), (r.x, r.bottom)],
            spikes=max(10, int(2 * math.pi * max(r.w, r.h) / 6.0)),
            depth_mm=min(r.w, r.h) * 0.16,
        )
        base = rounded_polygon_path(pts, 0.0)
    elif baloon.kind == "radio":
        pts = _zigzag_outline(r, teeth=max(6, int(r.w / 5.0)))
        base = rounded_polygon_path(pts, 0.0)
    else:
        base.addRoundedRect(r.x, r.y, r.w, r.h, baloon.corner_radius_mm, baloon.corner_radius_mm)
    return base


def tail_attachment_point(baloon: Balloon) -> Point:
    """Punto del contorno a cui si collega la coda."""
    if baloon.tail_base_t is not None:
        point = balloon_outline_path(baloon).pointAtPercent(min(1.0, max(0.0, baloon.tail_base_t)))
        return (point.x(), point.y())
    r = baloon.bounds()
    center = r.center
    target = (baloon.tail_x, baloon.tail_y)
    if baloon.kind == "oval":
        return _nearest_point_on_ellipse(r, center, target)
    if baloon.kind in ("cloud", "dashed", "burst"):
        path = balloon_outline_path(baloon)
        parameter = _nearest_path_parameter(path, target)
        point = path.pointAtPercent(parameter)
        return (point.x(), point.y())
    return _nearest_point_on_rect(r, center, target)


def tail_attachment_parameter(baloon: Balloon, target: Point) -> float:
    """Parametro normalizzato del punto del contorno più vicino a ``target``."""
    return _nearest_path_parameter(balloon_outline_path(baloon), target)


def _nearest_path_parameter(path: QPainterPath, target: Point) -> float:
    """Trova il punto più vicino sul contorno con campionamento e raffinamento."""
    tx, ty = target
    samples = 512
    best_t = 0.0
    best_distance = math.inf
    for i in range(samples + 1):
        t = i / samples
        point = path.pointAtPercent(t)
        distance = (point.x() - tx) ** 2 + (point.y() - ty) ** 2
        if distance < best_distance:
            best_t, best_distance = t, distance

    step = 1.0 / samples
    for _ in range(8):
        step /= 2.0
        for t in (best_t - step, best_t + step):
            t = min(1.0, max(0.0, t))
            point = path.pointAtPercent(t)
            distance = (point.x() - tx) ** 2 + (point.y() - ty) ** 2
            if distance < best_distance:
                best_t, best_distance = t, distance
    return best_t


def _tail_base_points(
    path: QPainterPath, parameter: float, half_width: float
) -> tuple[Point, Point, list[Point]]:
    """Estremi interni della base e arco del contorno che li collega."""
    start_distance, end_distance, total_length, start_parameter, end_parameter = _tail_base_geometry(
        path, parameter, half_width
    )
    if total_length <= 1e-9:
        point = path.pointAtPercent(parameter)
        same_point = (point.x(), point.y())
        return same_point, same_point, [same_point]

    points: list[Point] = []
    for point_parameter in (start_parameter, end_parameter):
        point = path.pointAtPercent(point_parameter)
        tangent_step = min(0.01, max(1e-5, 0.2 / total_length))
        before = path.pointAtPercent((point_parameter - tangent_step) % 1.0)
        after = path.pointAtPercent((point_parameter + tangent_step) % 1.0)
        dx, dy = after.x() - before.x(), after.y() - before.y()
        length = math.hypot(dx, dy) or 1.0
        normal = (-dy / length, dx / length)
        inset = min(1.2, total_length * 0.02)
        probe = max(0.1, inset * 0.25)
        probe_point = QPointF(point.x() + normal[0] * probe, point.y() + normal[1] * probe)
        if not path.contains(probe_point):
            normal = (-normal[0], -normal[1])
        points.append((point.x() + normal[0] * inset, point.y() + normal[1] * inset))

    arc_steps = max(12, int((end_distance - start_distance) % total_length * 4))
    contour_arc = []
    arc_span = (end_parameter - start_parameter) % 1.0
    for i in range(arc_steps + 1):
        point_parameter = (start_parameter + arc_span * i / arc_steps) % 1.0
        point = path.pointAtPercent(point_parameter)
        contour_arc.append((point.x(), point.y()))
    return points[0], points[1], contour_arc


def _tail_base_geometry(
    path: QPainterPath, parameter: float, half_width: float
) -> tuple[float, float, float, float, float]:
    """Lunghezze d'arco e parametri dei due lati della base della coda."""
    total_length = path.length()
    if total_length <= 1e-9:
        return 0.0, 0.0, 0.0, parameter, parameter

    sample_count = max(128, min(1024, int(total_length * 2)))
    cumulative = [0.0]
    previous = path.pointAtPercent(0.0)
    for i in range(1, sample_count + 1):
        point = path.pointAtPercent(i / sample_count)
        cumulative.append(cumulative[-1] + math.hypot(point.x() - previous.x(), point.y() - previous.y()))
        previous = point
    total_length = cumulative[-1]

    scaled = min(1.0, max(0.0, parameter)) * sample_count
    index = min(sample_count - 1, int(scaled))
    fraction = scaled - index
    attachment_length = cumulative[index] + (cumulative[index + 1] - cumulative[index]) * fraction
    inset = min(1.2, total_length * 0.02)
    side_length = min(max(0.5, half_width) + inset, total_length * 0.12)
    start_distance = (attachment_length - side_length) % total_length
    end_distance = (attachment_length + side_length) % total_length

    def parameter_at_distance(distance: float) -> float:
        distance %= total_length
        index = max(0, min(sample_count - 1, bisect_right(cumulative, distance) - 1))
        segment_length = cumulative[index + 1] - cumulative[index]
        fraction = (distance - cumulative[index]) / segment_length if segment_length > 1e-9 else 0.0
        return (index + fraction) / sample_count

    return (
        start_distance,
        end_distance,
        total_length,
        parameter_at_distance(start_distance),
        parameter_at_distance(end_distance),
    )


def balloon_path(baloon: Balloon, include_tail: bool = True) -> QPainterPath:
    """Percorso completo del fumetto (forma + coda)."""
    base = balloon_outline_path(baloon)
    if not include_tail or baloon.kind == "caption":
        return base

    bx, by = tail_attachment_point(baloon)
    tail = QPainterPath()
    tx, ty = baloon.tail_x, baloon.tail_y
    control = tail_control_point(baloon)
    if baloon.kind == "cloud":
        # Mantieni le bolle staccate dal corpo e vicine al punto di attacco.
        count = min(20, max(1, int(baloon.tail_dots)))
        first_radius = max(0.8, min(baloon.w, baloon.h) * 0.09)
        dx, dy = tx - bx, ty - by
        length = math.hypot(dx, dy)
        start = min(0.9, (first_radius + 0.8) / length) if length > 1e-9 else 0.0
        for i in range(count):
            frac = start if count == 1 else start + (0.9 - start) * i / (count - 1)
            x, y = _quadratic_point((bx, by), control, (tx, ty), frac)
            size = 0.09 if count == 1 else 0.09 - 0.044 * i / (count - 1)
            rad = max(0.8, min(baloon.w, baloon.h) * size)
            tail.addEllipse(x - rad, y - rad, 2 * rad, 2 * rad)
        return base.united(tail)
    if baloon.kind == "dashed":
        # Anelli del sussurro staccati dal corpo, lungo la coda curva.
        dx, dy = tx - bx, ty - by
        count = min(20, max(1, int(baloon.tail_dots)))
        first_radius = max(0.6, min(baloon.w, baloon.h) * 0.22 * 0.5)
        length = math.hypot(dx, dy)
        start = min(0.9, (first_radius + 0.8) / length) if length > 1e-9 else 0.0
        for i in range(count):
            frac = start if count == 1 else start + (0.85 - start) * i / (count - 1)
            size = 0.28 if count == 1 else 0.22 - 0.13 * i / (count - 1)
            radius = max(0.6, min(baloon.w, baloon.h) * size * 0.5)
            x, y = _quadratic_point((bx, by), control, (tx, ty), frac)
            tail.addEllipse(x - radius, y - radius, 2 * radius, 2 * radius)
        return base.united(tail)

    # Coda triangolare con curvatura su entrambi i lati (stessa direzione).
    half = max(1.0, baloon.tail_base_mm / 2.0)
    attachment_parameter = (
        baloon.tail_base_t
        if baloon.tail_base_t is not None
        else _nearest_path_parameter(base, (bx, by))
    )
    _start_distance, _end_distance, total_length, start_parameter, end_parameter = _tail_base_geometry(
        base, attachment_parameter, half
    )
    base_start = base.pointAtPercent(start_parameter)
    base_end = base.pointAtPercent(end_parameter)
    mx_right, my_right = control
    tail.moveTo(base_start)
    tail.quadTo(QPointF(mx_right, my_right), QPointF(tx, ty))
    tail.quadTo(QPointF(mx_right, my_right), base_end)
    remaining_span = (start_parameter - end_parameter) % 1.0
    contour_steps = max(64, min(8192, int(total_length * remaining_span * 16)))
    for index in range(1, contour_steps + 1):
        parameter = (end_parameter + remaining_span * index / contour_steps) % 1.0
        tail.lineTo(base.pointAtPercent(parameter))
    tail.closeSubpath()
    return tail


def _nearest_point_on_rect(r: RectMM, center: Point, target: Point) -> Point:
    """Punto del bordo del rettangolo lungo la direzione ``center → target``."""
    cx, cy = center
    dx, dy = target[0] - cx, target[1] - cy
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return (cx, cy)
    hw, hh = r.w / 2.0, r.h / 2.0
    scale = min(hw / abs(dx) if abs(dx) > 1e-9 else math.inf, hh / abs(dy) if abs(dy) > 1e-9 else math.inf)
    return (cx + dx * scale, cy + dy * scale)


def tail_control_point(baloon: Balloon) -> tuple[float, float]:
    """Punto di controllo della coda in base alla posizione e allo scostamento laterale."""
    bx, by = tail_attachment_point(baloon)
    tx, ty = baloon.tail_x, baloon.tail_y
    dx, dy = tx - bx, ty - by
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return (bx, by)
    nx, ny = -dy / length, dx / length
    t = min(1.0, max(0.0, baloon.tail_curve_t))
    lateral = baloon.tail_curve * length * 0.175
    return (bx + dx * t + nx * lateral, by + dy * t + ny * lateral)



def tail_centerline_point(baloon: Balloon, t: float) -> Point:
    """Punto sulla curva quadratica centrale della coda."""
    bx, by = tail_attachment_point(baloon)
    tx, ty = baloon.tail_x, baloon.tail_y
    cx, cy = tail_control_point(baloon)
    return _quadratic_point((bx, by), (cx, cy), (tx, ty), t)


def _quadratic_point(start: Point, control: Point, end: Point, t: float) -> Point:
    """Valuta una curva di Bézier quadratica."""
    t = min(1.0, max(0.0, t))
    inv = 1.0 - t
    return (
        inv * inv * start[0] + 2.0 * inv * t * control[0] + t * t * end[0],
        inv * inv * start[1] + 2.0 * inv * t * control[1] + t * t * end[1],
    )
def _nearest_point_on_ellipse(r: RectMM, center: Point, target: Point) -> Point:
    """Punto del bordo dell'ellisse lungo la direzione ``center → target``."""
    cx, cy = center
    dx, dy = target[0] - cx, target[1] - cy
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return (cx, cy)
    # angle from center to target
    theta = math.atan2(dy, dx)
    return (cx + (r.w / 2.0) * math.cos(theta), cy + (r.h / 2.0) * math.sin(theta))

def _cloud_outline(r: RectMM) -> list[Point]:
    """Profilo a lobi morbidi per una nuvoletta."""
    pts: list[Point] = []
    lobes = 8
    n = lobes * 12
    cx, cy = r.center
    amp = min(r.w, r.h) * 0.13
    for i in range(n):
        a = 2 * math.pi * i / n
        bulge = amp * (0.5 + 0.5 * math.cos(lobes * a))
        x = cx + math.cos(a) * (r.w / 2.0 - amp + bulge)
        y = cy + math.sin(a) * (r.h / 2.0 - amp + bulge)
        pts.append((x, y))
    return pts


def _cloud_path(r: RectMM) -> QPainterPath:
    """Nuvoletta asimmetrica a lobi, con curve simili a un tratto disegnato."""
    path = QPainterPath()

    def point(x: float, y: float) -> Point:
        return (r.x + x * r.w, r.y + y * r.h)

    path.moveTo(*point(0.13, 0.37))
    curves = (
        ((0.10, 0.35), (0.08, 0.38), (0.08, 0.43)),
        ((0.02, 0.46), (0.01, 0.56), (0.06, 0.61)),
        ((0.04, 0.71), (0.10, 0.77), (0.17, 0.75)),
        ((0.16, 0.84), (0.22, 0.88), (0.30, 0.84)),
        ((0.32, 0.96), (0.43, 0.98), (0.49, 0.88)),
        ((0.56, 0.98), (0.67, 0.93), (0.70, 0.84)),
        ((0.79, 0.91), (0.89, 0.84), (0.88, 0.74)),
        ((0.99, 0.69), (1.00, 0.57), (0.92, 0.50)),
        ((0.99, 0.41), (0.94, 0.29), (0.83, 0.29)),
        ((0.80, 0.17), (0.69, 0.13), (0.61, 0.20)),
        ((0.57, 0.02), (0.40, 0.02), (0.34, 0.20)),
        ((0.27, 0.08), (0.15, 0.13), (0.16, 0.29)),
        ((0.14, 0.31), (0.13, 0.34), (0.13, 0.37)),
    )
    for control1, control2, end in curves:
        path.cubicTo(*point(*control1), *point(*control2), *point(*end))
    path.closeSubpath()
    return path


def _zigzag_outline(r: RectMM, teeth: int = 10, spacing_mm: float | None = None) -> list[Point]:
    """Profilo a zig-zag (radio/telefono) attorno al rettangolo."""
    pts: list[Point] = []
    amp = min(r.w, r.h) * 0.06
    corners = [(r.x, r.y), (r.right, r.y), (r.right, r.bottom), (r.x, r.bottom)]
    for i in range(4):
        x1, y1 = corners[i]
        x2, y2 = corners[(i + 1) % 4]
        length = math.hypot(x2 - x1, y2 - y1) or 1.0
        if spacing_mm is None:
            steps = max(2, teeth // 4 * 2)
        else:
            target_spacing = max(0.5, spacing_mm)
            approximate_steps = max(2, round(length / target_spacing))
            steps = max(2, 2 * round(approximate_steps / 2))
        nx, ny = -(y2 - y1) / length, (x2 - x1) / length
        for s in range(steps):
            t = s / steps
            off = amp if s % 2 == 0 else -amp
            pts.append((x1 + (x2 - x1) * t + nx * off, y1 + (y2 - y1) * t + ny * off))
    return pts


def wobbly_ellipse_path(r: RectMM, amplitude_mm: float, seed: int = 7) -> QPainterPath:
    """Ellisse irregolare (fumetto "disegnato a mano")."""
    pts = _cloud_outline(r)
    rnd = random.Random(seed)
    jittered = [
        (x + rnd.uniform(-amplitude_mm, amplitude_mm), y + rnd.uniform(-amplitude_mm, amplitude_mm)) for x, y in pts
    ]
    return rounded_polygon_path(smooth_closed_polygon(jittered, 4), 0.0)


# ---------------------------------------------------------------------------
# Testo
# ---------------------------------------------------------------------------


def make_font(family: str, size_pt: float, bold: bool = False, italic: bool = False, uppercase: bool = False) -> QFont:
    """QFont per il painter in millimetri: ``size_pt`` punti tipografici reali.

    Il painter dei contenuti è in mm (1 unità = 1 mm), quindi 1 pt = 25.4/72 mm:
    ``setPixelSize`` con valore arrotondato al decimo mantiene i font leggibili
    anche a 300/600 DPI, dove il fattore di scala è grande.
    """
    # ``setPixelSize`` sostituisce il corpo in punti: per conservare il corpo in
    # punti (usato dal fattore di scala) si tiene una copia e si imposta UNA sola
    # delle due proprietà. Qui servono i pixel per i glifi, quindi il corpo in pt
    # è ricavabile come ``pixelSize / PX_PER_PT``.
    font = QFont(family)
    # Un solo corpo per volta: ``setPixelSize`` annulla il corpo in punti.
    # Il pixelSize è alta risoluzione (28 px per punto) => metriche stabili.
    font.setPixelSize(max(1, int(round(PX_PER_PT * float(size_pt)))))
    font.setBold(bold)
    font.setItalic(italic)
    font.setCapitalization(QFont.AllUppercase if uppercase else QFont.MixedCase)
    font.setHintingPreference(QFont.PreferNoHinting)
    font.setKerning(True)
    return font


def font_px(font: QFont) -> float:
    """Corpo del font in punti tipografici."""
    return font.pixelSize() / float(PX_PER_PT)


def layout_to_units(font: QFont) -> float:
    """Fattore metriche-Qt (pixel) → unità del painter (mm).

    Le metriche di testo di Qt sono in pixel (1 pt = 3,5277 px); nel painter dei
    contenuti 1 unità = 1 mm e 1 pt = 25.4/72 mm. Quindi
    ``k = 25.4/72 / 3.5277 ≈ 0.1``: un testo da 10 pt occupa circa 3.5 mm di
    altezza e la larghezza in pixel ``L`` diventa ``L · k`` mm.
    """
    return (25.4 / 72.0) / PX_PER_PT


def _qt_align(align: str) -> Qt.AlignmentFlag:
    return {
        "left": Qt.AlignLeft,
        "center": Qt.AlignHCenter,
        "right": Qt.AlignRight,
        "justify": Qt.AlignJustify,
    }.get(align, Qt.AlignLeft)


def layout_text(
    text: str,
    font: QFont,
    width_mm: float,
    align: str = "left",
    line_spacing: float = 1.1,
) -> QTextLayout:
    """Compone il testo su una larghezza in millimetri.

    Le metriche restituite da Qt sono in design-pixel: la conversione in mm è
    ``layout_to_units(font)`` (vedi ``draw_layout`` e ``block_size_mm``).
    """
    layout = QTextLayout(text if text else "", font)
    opt = QTextOption(_qt_align(align))
    opt.setUseDesignMetrics(True)  # metriche in design-pixel (stabili a ogni DPI)
    opt.setWrapMode(QTextOption.WordWrap)
    layout.setTextOption(opt)
    width_px = max(1.0, width_mm * 10.0)  # 10x scale per metriche ad alta risoluzione
    fm = QFontMetricsF(font)
    layout.beginLayout()
    y = 0.0
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(width_px)
        line.setLeadingIncluded(True)
        line.setPosition(QPointF(0.0, y))
        y += line.height() + (line_spacing - 1.0) * fm.height()
    layout.endLayout()
    return layout


def draw_layout(
    painter: QPainter,
    layout: QTextLayout,
    text: str,
    origin: QPointF,
    color: QColor,
    outline_mm: float = 0.0,
    outline_color: QColor | None = None,
) -> None:
    """Disegna un ``QTextLayout`` riga per riga e in modo **vettoriale**.

    Ogni riga del layout viene resa come un unico ``QPainterPath`` (contorni dei
    glifi) scalato con la trasformazione del painter: il testo è quindi nitido a
    schermo e nel PDF (300/600 DPI) e identico in anteprima ed esportazione.

    Args:
        painter: painter attivo (unità = millimetri del contenuto).
        layout: layout già composto (``layout_text``), metriche in design-pixel.
        text: testo originale (usato per ritagliare le righe del layout).
        origin: angolo in alto a sinistra del blocco, in mm.
        color: colore di riempimento del testo.
        outline_mm: spessore del contorno in mm (0 = nessun contorno).
        outline_color: colore del contorno.
    """
    font = layout.font()
    k = layout_to_units(font)

    if k <= 0:
        return
    fm = QFontMetricsF(font)
    painter.save()
    painter.setPen(Qt.NoPen)
    painter.setBrush(color)
    for li in range(layout.lineCount()):
        line = layout.lineAt(li)
        sub = text[line.textStart() : line.textStart() + line.textLength()]
        if not sub.strip():
            continue
        line_path = QPainterPath()
        line_path.addText(0.0, 0.0, font, sub)
        off_x = origin.x() + line.position().x() * k
        # Allineamento orizzontale dentro la colonna (la riga può essere più corta).
        width_units = layout.textOption().alignment()
        text_w = line.naturalTextWidth() * k
        col_w = max(line.width(), line.naturalTextWidth()) * k
        if width_units & Qt.AlignHCenter:
            off_x = origin.x() + (col_w - text_w) / 2.0
        elif width_units & Qt.AlignRight:
            off_x = origin.x() + col_w - text_w
        y_base = origin.y() + line.position().y() * k + fm.ascent() * k
        painter.save()
        painter.translate(off_x, y_base)
        painter.scale(k, k)
        if outline_mm > 0 and outline_color is not None:
            painter.setPen(_pen_color(outline_color, outline_mm * 2.0 / k))
            painter.setBrush(color)
            painter.drawPath(line_path)
            painter.setPen(Qt.NoPen)
        else:
            painter.drawPath(line_path)
        painter.restore()
    painter.restore()


def set_units_per_mm(units: float) -> None:
    """Imposta quante unità del painter corrispondono a 1 mm (default 1.0 = mm)."""
    global _UNITS_PER_MM
    _UNITS_PER_MM = max(1e-6, float(units))


def text_height_mm(text: str, font: QFont, width_mm: float, line_spacing: float = 1.1) -> float:
    """Altezza occupata dal testo composto nella larghezza ``width_mm``."""
    if not text.strip():
        return 0.0
    layout = layout_text(text, font, width_mm, "left", line_spacing)
    k = layout_to_units(font)
    fm = QFontMetricsF(font)
    n = layout.lineCount()
    # Il boundingRect di QTextLayout include solo le righe effettive (la riga
    # vuota finale non è una riga di testo): usiamo n · altezza riga.
    return (n * fm.height() + max(0.0, (line_spacing - 1.0) * fm.height()) * max(0, n - 1)) * k


def _text_fits_in_box(
    text: str,
    family: str,
    size_pt: float,
    box_w_mm: float,
    box_h_mm: float,
    bold: bool = False,
    italic: bool = False,
    uppercase: bool = False,
    line_spacing: float = 1.08,
) -> bool:
    if box_w_mm <= 0.0 or box_h_mm <= 0.0:
        return False
    if not text.strip():
        return True
    font = make_font(family, size_pt, bold, italic, uppercase)
    if text_height_mm(text, font, box_w_mm, line_spacing) > box_h_mm:
        return False
    layout = layout_text(text, font, box_w_mm, line_spacing=line_spacing)
    k = layout_to_units(font)
    return all(
        layout.lineAt(index).naturalTextWidth() * k <= box_w_mm
        for index in range(layout.lineCount())
    )


def _balloon_text_padding_mm(painter: QPainter, balloon: Balloon) -> tuple[float, float]:
    """Converte il margine minimo di 2 px in mm nella scala del painter."""
    transform = painter.deviceTransform()
    origin = transform.map(QPointF(0.0, 0.0))
    x_unit = transform.map(QPointF(1.0, 0.0))
    y_unit = transform.map(QPointF(0.0, 1.0))
    scale_x = math.hypot(x_unit.x() - origin.x(), x_unit.y() - origin.y())
    scale_y = math.hypot(y_unit.x() - origin.x(), y_unit.y() - origin.y())
    # Il bordo è centrato sul percorso: il margine parte dal suo lato interno.
    border_half_mm = max(0.0, pt_to_mm(balloon.border_pt)) / 2.0
    padding = max(0.0, balloon.padding_mm)
    return (
        max(padding, border_half_mm + 2.0 / max(scale_x, 1e-9)),
        max(padding, border_half_mm + 2.0 / max(scale_y, 1e-9)),
    )


def block_size_mm(text: str, font: QFont, width_mm: float, line_spacing: float = 1.1) -> tuple[float, float]:
    """Dimensioni ``(larghezza, altezza)`` occupate dal testo in millimetri."""
    layout = layout_text(text, font, width_mm, line_spacing=line_spacing)
    k = layout_to_units(font)
    w = max([layout.lineAt(i).naturalTextWidth() for i in range(layout.lineCount())] + [0.0]) * k
    return (w, text_height_mm(text, font, width_mm, line_spacing))


def draw_text_block(
    painter: QPainter,
    text: str,
    font: QFont,
    rect: RectMM,
    color: str,
    align: str = "left",
    valign: str = "top",
    line_spacing: float = 1.1,
    outline_mm: float = 0.0,
    outline_color: str = "#ffffff",
    opacity: float = 1.0,
    shadow: bool = False,
    shadow_color: str = "#000000",
    shadow_offset_mm: float = 0.6,
) -> None:
    """Disegna un blocco di testo con eventuale contorno e ombra.

    Il testo è composto con ``QTextLayout`` e disegnato glifo per glifo come
    ``QPainterPath``: così è **sempre vettoriale**, identico a schermo e nel PDF.
    """
    if not text or not text.strip():
        return
    layout = layout_text(text, font, rect.w, align, line_spacing)
    total_h = text_height_mm(text, font, rect.w, line_spacing)
    if valign == "middle":
        dy = rect.y + max(0.0, (rect.h - total_h) / 2.0)
    elif valign == "bottom":
        dy = rect.y + max(0.0, rect.h - total_h)
    else:
        dy = rect.y

    fill = qcolor(color, opacity)
    if shadow:
        draw_layout(
            painter,
            layout,
            text,
            QPointF(rect.x + shadow_offset_mm, dy + shadow_offset_mm),
            qcolor(shadow_color, 0.85 * opacity),
        )
    draw_layout(
        painter,
        layout,
        text,
        QPointF(rect.x, dy),
        fill,
        outline_mm=outline_mm,
        outline_color=qcolor(outline_color, opacity),
    )


def text_path(
    text: str,
    font: QFont,
    width_mm: float,
    align: str = "left",
    line_spacing: float = 1.1,
) -> QPainterPath:
    """Percorso dei contorni del testo (per misure, effetti e PDF vettoriale)."""
    path = QPainterPath()
    if not text:
        return path
    layout = layout_text(text, font, width_mm, align, line_spacing)
    fm = QFontMetricsF(font)
    for i in range(layout.lineCount()):
        line = layout.lineAt(i)
        sub = text[line.textStart() : line.textStart() + line.textLength()]
        if not sub:
            continue
        line_path = QPainterPath()
        line_path.addText(0.0, 0.0, font, sub)
        offset_x = 0.0
        if align == "center":
            offset_x = (width_mm - fm.horizontalAdvance(sub)) / 2.0
        elif align == "right":
            offset_x = width_mm - fm.horizontalAdvance(sub)
        offset_y = line.position().y() + line.ascent()
        path.addPath(line_path.translated(offset_x, offset_y))
    return path


def fitted_font_size(
    text: str,
    family: str,
    base_size_pt: float,
    box_w_mm: float,
    box_h_mm: float,
    bold: bool = False,
    italic: bool = False,
    line_spacing: float = 1.08,
    min_size_pt: float = 4.0,
    uppercase: bool = False,
) -> float:
    """Riduce la dimensione del font finché il testo entra nel box (auto-fit)."""
    if not text.strip():
        return base_size_pt

    def fits(size: float) -> bool:
        return _text_fits_in_box(
            text,
            family,
            size,
            box_w_mm,
            box_h_mm,
            bold,
            italic,
            uppercase,
            line_spacing,
        )

    size = base_size_pt
    while size > min_size_pt:
        if fits(size):
            return size
        size -= max(0.5, size * 0.06)
    return min_size_pt


def max_fitted_font_size(
    text: str,
    family: str,
    box_w_mm: float,
    box_h_mm: float,
    bold: bool = False,
    italic: bool = False,
    uppercase: bool = False,
    line_spacing: float = 1.08,
    min_size_pt: float = 1.0,
) -> float:
    """Trova il corpo massimo che entra nel box, rispettando a capo e interlinea."""
    if not text.strip():
        return min_size_pt

    def fits(size: float) -> bool:
        return _text_fits_in_box(
            text,
            family,
            size,
            box_w_mm,
            box_h_mm,
            bold,
            italic,
            uppercase,
            line_spacing,
        )

    low = min_size_pt
    high = max(low, min(1000.0, box_h_mm * 72.0 / 25.4 * 2.0))
    if not fits(low):
        return low
    if fits(high):
        return high
    for _ in range(24):
        mid = (low + high) / 2.0
        if fits(mid):
            low = mid
        else:
            high = mid
    return low


# ---------------------------------------------------------------------------
# Disegno dei singoli elementi
# ---------------------------------------------------------------------------


def draw_page_background(
    painter: QPainter,
    rect: RectMM,
    paper: str,
    color: str,
    background_image: QImage | None = None,
) -> None:
    """Sfondo pagina: carta, tinta unita o immagine, eventualmente con texture."""
    painter.save()
    if paper == "aged":
        grad = QLinearGradient(rect.x, rect.y, rect.right, rect.bottom)
        grad.setColorAt(0.0, QColor("#f6ecd2"))
        grad.setColorAt(0.45, QColor("#f0e2c0"))
        grad.setColorAt(1.0, QColor("#e6d3a9"))
        painter.fillRect(QRectF(rect.x, rect.y, rect.w, rect.h), QBrush(grad))
        # Fibre e macchie: deterministiche per essere identiche in export.
        rnd = random.Random(1234)
        painter.setPen(Qt.NoPen)
        for _ in range(220):
            x = rect.x + rnd.random() * rect.w
            y = rect.y + rnd.random() * rect.h
            r = rnd.uniform(0.15, 1.1)
            painter.setBrush(QColor(150, 120, 70, rnd.randint(6, 18)))
            painter.drawEllipse(QPointF(x, y), r, r)
        for _ in range(60):
            x1 = rect.x + rnd.random() * rect.w
            y1 = rect.y + rnd.random() * rect.h
            painter.setPen(QPen(QColor(120, 100, 60, rnd.randint(8, 20)), rnd.uniform(0.05, 0.18)))
            painter.drawLine(QPointF(x1, y1), QPointF(x1 + rnd.uniform(-6, 6), y1 + rnd.uniform(-6, 6)))
    else:
        col = color if paper == "color" else "#ffffff"
        painter.fillRect(QRectF(rect.x, rect.y, rect.w, rect.h), qcolor(col))
    if background_image is not None and not background_image.isNull():
        painter.setClipRect(QRectF(rect.x, rect.y, rect.w, rect.h), Qt.IntersectClip)
        painter.drawImage(QRectF(rect.x, rect.y, rect.w, rect.h), background_image)
    painter.restore()


def draw_panel_border(painter: QPainter, panel: Panel, opacity: float = 1.0) -> None:
    """Disegna il bordo della vignetta (netto o a mano libera)."""
    width = _border_width_mm(panel)
    if width <= 0.001:
        return
    painter.save()
    painter.setBrush(Qt.NoBrush)
    if panel.border_style == "rough":
        seed = abs(hash(panel.id)) % 100000
        pts = panel.outline()
        outer = rough_pen_path(pts, seed, jitter_mm=max(0.08, width * 0.45))
        pen = _pen(panel.border_color, width * 1.15, opacity)
        painter.setPen(pen)
        painter.drawPath(outer)
        inner = rough_pen_path(pts, seed + 1, jitter_mm=max(0.06, width * 0.35))
        painter.setPen(_pen(panel.border_color, width * 0.6, opacity * 0.9))
        painter.drawPath(inner)
    else:
        painter.setPen(_pen(panel.border_color, width, opacity))
        painter.drawPath(panel_path(panel))
    painter.restore()


def caption_text_rect(panel: Panel) -> RectMM:
    """Riquadro interno del testo, con padding costante rispetto al bordo."""
    cap: CaptionStyle = panel.caption
    h = panel.caption_height_mm()
    bounds = panel.bounds()
    pad_x = min(max(0.0, cap.padding_mm), max(0.0, (bounds.w - 1.0) / 2.0))
    pad_y = min(max(0.0, cap.padding_mm), max(0.0, (h - 1.0) / 2.0))
    return RectMM(
        bounds.x + pad_x,
        bounds.bottom - h + pad_y,
        max(1.0, bounds.w - 2.0 * pad_x),
        max(1.0, h - 2.0 * pad_y),
    )


def draw_caption(painter: QPainter, panel: Panel) -> None:
    """Disegna la didascalia "piè di pagina" dentro la striscia bianca."""
    cap: CaptionStyle = panel.caption
    h = panel.caption_height_mm()
    if h <= 0:
        return
    r = panel.bounds()
    strip = RectMM(r.x, r.bottom - h, r.w, h)
    painter.save()
    painter.setClipPath(panel_path(panel), Qt.IntersectClip)
    # Il bordo della vignetta è centrato sul contorno: la striscia copre il lato inferiore.
    painter.setPen(_pen(cap.border_color, pt_to_mm(cap.border_pt)))
    painter.setBrush(qcolor(cap.bg_color))
    painter.drawRect(QRectF(strip.x, strip.y, strip.w, strip.h))
    font = make_font(cap.font_family, cap.font_size_pt, cap.bold, cap.italic, cap.uppercase)
    draw_text_block(
        painter,
        cap.text,
        font,
        caption_text_rect(panel),
        cap.color,
        align=cap.align,
        valign="middle",
        line_spacing=1.18,
    )
    painter.restore()


def _zoom_focal_distance(effect, angle: float, base_angle: float) -> float:
    """Distanza dal fuoco modulata in un profilo triangolare a zig-zag."""
    points = max(3, int(effect.focal_zigzag_points))
    phase = ((angle - base_angle) / math.tau * points) % 1.0
    triangle = 1.0 - 4.0 * abs(phase - 0.5)
    return max(0.0, effect.focal_distance_mm + effect.focal_zigzag_amplitude_mm * triangle)


def _draw_tapered_kinetic_line(
    painter: QPainter,
    start: QPointF,
    end: QPointF,
    effect,
) -> None:
    """Disegna una linea puntiforme all'inizio e più spessa verso l'esterno."""
    dx, dy = end.x() - start.x(), end.y() - start.y()
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return

    original_pen = painter.pen()
    pen = QPen(original_pen)
    pen.setStyle(Qt.SolidLine)
    pen.setCapStyle(Qt.RoundCap)
    start_width = 0.02
    end_width = max(0.05, effect.stroke_mm + effect.stroke_growth_mm)

    def draw_interval(begin: float, finish: float) -> None:
        steps = max(1, int(math.ceil((finish - begin) * length / 1.0)))
        for step in range(steps):
            t0 = begin + (finish - begin) * step / steps
            t1 = begin + (finish - begin) * (step + 1) / steps
            middle = (t0 + t1) / 2.0
            pen.setWidthF(max(0.05, start_width + (end_width - start_width) * middle))
            painter.setPen(pen)
            painter.drawLine(
                QPointF(start.x() + dx * t0, start.y() + dy * t0),
                QPointF(start.x() + dx * t1, start.y() + dy * t1),
            )

    if effect.dashed:
        dash_length = max(0.25, effect.stroke_mm * 4.0)
        gap_length = max(0.25, effect.stroke_mm * 2.0)
        cursor = 0.0
        while cursor < length:
            dash_end = min(length, cursor + dash_length)
            draw_interval(cursor / length, dash_end / length)
            cursor = dash_end + gap_length
    else:
        draw_interval(0.0, 1.0)
    painter.setPen(original_pen)


def draw_kinetic_lines(painter: QPainter, panel: Panel) -> None:
    """Disegna i livelli cinetici vettoriali ritagliati alla sagoma della vignetta."""
    if not panel.kinetic_lines:
        return
    bounds = panel.bounds()
    clip = panel_path(panel)
    painter.save()
    painter.setClipPath(clip, Qt.IntersectClip)
    painter.setBrush(Qt.NoBrush)

    for effect in panel.kinetic_lines:
        rng = random.Random(effect.id)
        focus = QPointF(
            bounds.x + effect.focus_x * bounds.w,
            bounds.y + effect.focus_y * bounds.h,
        )
        base_angle = math.radians(effect.direction_deg)
        color = qcolor(effect.color)
        color.setAlphaF(max(0.0, min(1.0, effect.opacity)))
        pen = QPen(color, max(0.05, effect.stroke_mm))
        pen.setStyle(Qt.DashLine if effect.dashed else Qt.SolidLine)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)

        if effect.preset in ("radial", "zoom", "impact"):
            count = max(1, int(effect.density))
            for index in range(count):
                angle = base_angle + math.tau * index / count + rng.uniform(-0.035, 0.035)
                dx, dy = math.cos(angle), math.sin(angle)
                distances = []
                if dx > 1e-9:
                    distances.append((bounds.right - focus.x()) / dx)
                elif dx < -1e-9:
                    distances.append((bounds.x - focus.x()) / dx)
                if dy > 1e-9:
                    distances.append((bounds.bottom - focus.y()) / dy)
                elif dy < -1e-9:
                    distances.append((bounds.y - focus.y()) / dy)
                positive = [distance for distance in distances if distance >= 0.0]
                if not positive:
                    continue
                radius = min(positive)
                if effect.preset == "radial":
                    end = max(0.0, radius - effect.edge_distance_mm)
                    length = min(effect.length_mm, end)
                    start = end - length
                elif effect.preset == "zoom":
                    end = max(0.0, radius - effect.edge_distance_mm)
                    focal_distance = _zoom_focal_distance(effect, angle, base_angle)
                    start = min(end, focal_distance)
                    length = min(effect.length_mm, end - start)
                else:
                    length = min(effect.length_mm, radius)
                if effect.preset == "impact":
                    start = rng.uniform(0.0, max(0.0, radius - length))
                    length = min(length * rng.uniform(0.25, 0.65), radius - start)
                elif effect.preset not in ("radial", "zoom"):
                    start = 0.0
                line_start = QPointF(focus.x() + dx * start, focus.y() + dy * start)
                line_end = QPointF(focus.x() + dx * (start + length), focus.y() + dy * (start + length))
                if effect.preset in ("radial", "zoom"):
                    _draw_tapered_kinetic_line(painter, line_start, line_end, effect)
                else:
                    painter.drawLine(line_start, line_end)
        elif effect.preset == "speed":
            angle = base_angle
            dx, dy = math.cos(angle), math.sin(angle)
            nx, ny = -dy, dx
            corners = (
                (bounds.x, bounds.y),
                (bounds.right, bounds.y),
                (bounds.right, bounds.bottom),
                (bounds.x, bounds.bottom),
            )
            projections = [x * nx + y * ny for x, y in corners]
            along = [x * dx + y * dy for x, y in corners]
            low, high = min(projections), max(projections)
            along_low, along_high = min(along), max(along)
            focus_projection = focus.x() * nx + focus.y() * ny
            focus_along = focus.x() * dx + focus.y() * dy
            normal_low = max(low, focus_projection - effect.speed_area_height_mm / 2.0)
            normal_high = min(high, focus_projection + effect.speed_area_height_mm / 2.0)
            speed_low = max(along_low, focus_along - effect.speed_area_width_mm / 2.0)
            speed_high = min(along_high, focus_along + effect.speed_area_width_mm / 2.0)
            if normal_high <= normal_low or speed_high <= speed_low:
                continue
            count = max(1, int(effect.density))
            for index in range(count):
                fraction = (index + 0.5 + rng.uniform(-0.35, 0.35)) / count
                offset = normal_low + max(0.0, min(1.0, fraction)) * (normal_high - normal_low)
                segment_length = min(effect.length_mm, speed_high - speed_low)
                start = rng.uniform(speed_low, speed_high - segment_length)
                end = start + segment_length
                painter.drawLine(
                    QPointF(dx * start + nx * offset, dy * start + ny * offset),
                    QPointF(dx * end + nx * offset, dy * end + ny * offset),
                )
    painter.restore()


def _draw_balloon_image(painter: QPainter, balloon: Balloon, dpi: float = 72.0) -> None:
    """Disegna l'immagine del fumetto ritagliata al percorso del fumetto (incluso coda)."""
    if not balloon.image_path:
        return
    image = QImage(balloon.image_path)
    if image.isNull():
        return

    r = balloon.bounds()
    painter.save()

    # Crea il percorso di ritaglio (include la coda)
    clip_path = balloon_path(balloon)
    painter.setClipPath(clip_path, Qt.IntersectClip)

    # Applica effetti se abilitati (per export DPI > 72)
    if dpi > 72.0:
        image = _apply_balloon_image_effects(image, balloon, dpi)

    # Applica trasformazioni: rotazione, flip
    cx = r.center[0] + balloon.image_offset_x_mm
    cy = r.center[1] + balloon.image_offset_y_mm

    if abs(balloon.image_rotation_deg) > 0.01:
        painter.translate(cx, cy)
        painter.rotate(balloon.image_rotation_deg)
        painter.translate(-cx, -cy)

    if balloon.image_flip_h:
        painter.translate(cx, 0)
        painter.scale(-1, 1)
        painter.translate(-cx, 0)

    # Calcola dimensioni in base alla modalità di adattamento
    draw_w, draw_h = _fit_size(
        image.width(), image.height(), r.w, r.h, balloon.image_fit
    )
    zoom = max(0.01, balloon.image_zoom)
    draw_w *= zoom
    draw_h *= zoom

    target = QRectF(cx - draw_w / 2.0, cy - draw_h / 2.0, draw_w, draw_h)

    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.setOpacity(max(0.0, min(1.0, balloon.opacity)))
    painter.drawImage(target, image, QRectF(0.0, 0.0, image.width(), image.height()))

    painter.restore()


def _apply_balloon_image_effects(image: QImage, balloon: Balloon, dpi: float) -> QImage:
    """Applica gli effetti all'immagine del fumetto e restituisce una nuova QImage."""
    if not balloon.image_effect.enabled or balloon.image_effect.effect_id == "none":
        return image

    try:
        from effects.engine import apply_effect, EffectParams
        import numpy as np
        from PySide6.QtGui import QImage

        # Converte QImage in array RGB
        img_rgb = image.convertToFormat(QImage.Format_RGB888)
        w, h = img_rgb.width(), img_rgb.height()
        ptr = img_rgb.constBits()
        arr = np.frombuffer(ptr, np.uint8).reshape((h, img_rgb.bytesPerLine()))[:, : w * 3]
        arr = arr.reshape((h, w, 3))

        # Crea una copia dei parametri effetto con render_dpi
        effect_params = EffectParams.from_dict(balloon.image_effect.to_dict())
        effect_params.render_dpi = float(dpi)

        # Applica l'effetto
        result = apply_effect(arr, effect_params, image_id=balloon.id)

        # Converte di nuovo in QImage
        result_img = QImage(result.data, result.shape[1], result.shape[0], result.strides[0], QImage.Format_RGB888)
        return result_img.copy()  # Forza copia per evitare problemi di lifetime
    except Exception as exc:
        print(f"[render] effetto immagine fumetto non applicato: {exc}")
        return image


def draw_balloon(painter: QPainter, baloon: Balloon, preview_fonts: dict | None = None, dpi: float = 72.0) -> None:
    """Disegna un fumetto con testo auto-adattato e opzionale immagine interna."""
    if not baloon.visible:
        return
    painter.save()
    if abs(baloon.rotation_deg) > 0.01:
        c = baloon.bounds().center
        painter.translate(c[0], c[1])
        painter.rotate(baloon.rotation_deg)
        painter.translate(-c[0], -c[1])

    path = balloon_path(baloon)

    # Prima disegna il riempimento e il bordo (sfondo del fumetto)
    painter.setBrush(qcolor(baloon.fill, baloon.opacity))
    if baloon.kind == "dashed" or baloon.kind == "radio":
        pen = _pen(baloon.border_color, pt_to_mm(baloon.border_pt), baloon.opacity, Qt.DashLine)
    else:
        pen = _pen(baloon.border_color, pt_to_mm(baloon.border_pt), baloon.opacity)
    painter.setPen(pen)
    painter.drawPath(path)

    # Poi disegna l'immagine CLIPPATA al path del fumetto (sopra il riempimento)
    if baloon.image_path:
        # Applica effetti per export DPI > 72
        _draw_balloon_image(painter, baloon, dpi)

    pad_x, pad_y = _balloon_text_padding_mm(painter, baloon)
    inner = RectMM(
        baloon.x + pad_x,
        baloon.y + pad_y,
        baloon.w - 2.0 * pad_x,
        baloon.h - 2.0 * pad_y,
    )
    if inner.w <= 0.0 or inner.h <= 0.0:
        painter.restore()
        return
    if baloon.auto_size:
        size = max_fitted_font_size(
            baloon.text,
            baloon.font_family,
            inner.w,
            inner.h,
            baloon.bold,
            baloon.italic,
            baloon.uppercase,
            line_spacing=1.12,
        )
    else:
        size = fitted_font_size(
            baloon.text,
            baloon.font_family,
            baloon.font_size_pt,
            inner.w,
            inner.h,
            baloon.bold,
            baloon.italic,
            line_spacing=1.12,
            min_size_pt=1.0,
            uppercase=baloon.uppercase,
        )
    if not _text_fits_in_box(
        baloon.text,
        baloon.font_family,
        size,
        inner.w,
        inner.h,
        baloon.bold,
        baloon.italic,
        baloon.uppercase,
        line_spacing=1.12,
    ):
        painter.restore()
        return
    font = make_font(baloon.font_family, size, baloon.bold, baloon.italic, baloon.uppercase)
    draw_text_block(
        painter,
        baloon.text,
        font,
        inner,
        baloon.text_color,
        align=baloon.align,
        valign="middle",
        line_spacing=1.12,
        opacity=baloon.opacity,
    )
    painter.restore()


def _textbox_lines(text: str) -> list[str]:
    """Divide il testo conservando anche le righe vuote finali."""
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _textbox_font(box: TextBox, font: QFont) -> QFont:
    """Applica la spaziatura in mm come letter spacing nelle unità metriche Qt."""
    spaced_font = QFont(font)
    spaced_font.setLetterSpacing(
        QFont.AbsoluteSpacing,
        box.letter_spacing_mm / layout_to_units(spaced_font),
    )
    return spaced_font


def _textbox_straight_paths(box: TextBox, font: QFont) -> tuple[QPainterPath, QPainterPath]:
    """Crea i tracciati delle righe di testo diritto e della relativa ombra."""
    font = _textbox_font(box, font)
    text_path = QPainterPath()
    shadow_path = QPainterPath()
    rect = box.bounds()
    k = layout_to_units(font)
    fm = QFontMetricsF(font)
    line_height = fm.height() * k
    lines = _textbox_lines(box.text)
    layouts = [layout_text(line, font, rect.w, box.align, box.line_spacing) for line in lines]
    heights = [
        max(line_height, text_height_mm(line, font, rect.w, box.line_spacing))
        for line in lines
    ]
    paragraph_gap = max(0.0, (box.line_spacing - 1.0) * line_height)
    total_height = sum(heights) + paragraph_gap * max(0, len(heights) - 1)
    y = rect.y + max(0.0, (rect.h - total_height) / 2.0)

    for line_text, layout, height in zip(lines, layouts, heights, strict=True):
        for index in range(layout.lineCount()):
            line = layout.lineAt(index)
            sub = line_text[line.textStart() : line.textStart() + line.textLength()]
            if not sub.strip():
                continue
            glyphs = QPainterPath()
            glyphs.addText(0.0, 0.0, font, sub)
            text_width = line.naturalTextWidth() * k
            column_width = max(line.width(), line.naturalTextWidth()) * k
            if box.align == "center":
                x = rect.x + (column_width - text_width) / 2.0
            elif box.align == "right":
                x = rect.x + column_width - text_width
            else:
                x = rect.x + line.position().x() * k
            transform = QTransform()
            transform.translate(x, y + line.position().y() * k + fm.ascent() * k)
            transform.scale(k, k)
            mapped_glyphs = transform.map(glyphs)
            text_path.addPath(mapped_glyphs)
            if box.shadow:
                shadow_path.addPath(
                    mapped_glyphs.translated(box.shadow_offset_mm, box.shadow_offset_mm)
                )
        y += height + paragraph_gap
    return text_path, shadow_path


def _textbox_curved_paths(box: TextBox, font: QFont) -> tuple[QPainterPath, QPainterPath]:
    """Crea i tracciati delle righe curve e delle relative ombre."""
    font = _textbox_font(box, font)
    text_path = QPainterPath()
    shadow_path = QPainterPath()
    fm = QFontMetricsF(font)
    k = layout_to_units(font)
    lines = _textbox_lines(box.text if not box.uppercase else box.text.upper())
    rect = box.bounds()
    radius = max(rect.w, rect.h) / max(0.08, abs(box.curvature))
    cx, center_y = rect.center

    for line_index, line_text in enumerate(lines):
        widths_px = [fm.horizontalAdvance(ch) for ch in line_text]
        widths_mm = [width * k for width in widths_px]
        total = sum(widths_mm) or 1.0
        angle_total = total / radius if radius else 0.0
        start = -angle_total / 2.0 if box.align == "center" else -angle_total
        cy = center_y + (line_index - (len(lines) - 1) / 2.0) * fm.height() * k
        base_y = cy + (radius if box.curvature > 0 else -radius)
        acc = 0.0
        for char, char_width_px, char_width_mm in zip(line_text, widths_px, widths_mm, strict=True):
            angle = start + (acc + char_width_mm / 2.0) / radius
            px = cx + math.sin(angle) * radius
            py = (
                base_y - math.cos(angle) * radius
                if box.curvature > 0
                else base_y + math.cos(angle) * radius
            )
            glyph = QPainterPath()
            glyph.addText(-char_width_px / 2.0, fm.ascent(), font, char)
            transform = QTransform()
            transform.translate(px, py)
            transform.rotate(math.degrees(angle) * (1 if box.curvature > 0 else -1))
            transform.scale(k, k)
            text_path.addPath(transform.map(glyph))
            if box.shadow:
                shadow_path.addPath(
                    transform.map(glyph.translated(box.shadow_offset_mm, box.shadow_offset_mm))
                )
            acc += char_width_mm
    return text_path, shadow_path


def _textbox_visual_bounds(
    text_path: QPainterPath, shadow_path: QPainterPath, box: TextBox
) -> QRectF:
    bounds = text_path.boundingRect()
    if box.shadow:
        bounds = bounds.united(shadow_path.boundingRect())
    if box.outline_pt > 0:
        outline = pt_to_mm(box.outline_pt)
        bounds.adjust(-outline, -outline, outline, outline)
    return bounds


def _rotate_textbox_paths(
    text_path: QPainterPath, shadow_path: QPainterPath, box: TextBox
) -> tuple[QPainterPath, QPainterPath]:
    if abs(box.rotation_deg) <= 0.01:
        return text_path, shadow_path
    bounds = _textbox_visual_bounds(text_path, shadow_path, box)
    cx, cy = bounds.center().x(), bounds.center().y()
    rotation = QTransform()
    rotation.translate(cx, cy)
    rotation.rotate(box.rotation_deg)
    rotation.translate(-cx, -cy)
    return rotation.map(text_path), rotation.map(shadow_path)


def draw_textbox(painter: QPainter, box: TextBox) -> None:
    """Disegna una casella di testo libera, con rotazione e curvatura."""
    if not box.visible or not box.text.strip():
        return
    painter.save()
    font = make_font(box.font_family, box.font_size_pt, box.bold, box.italic, box.uppercase)
    if abs(box.curvature) > 0.02:
        text_path, shadow_path = _textbox_curved_paths(box, font)
    else:
        text_path, shadow_path = _textbox_straight_paths(box, font)
    text_path, shadow_path = _rotate_textbox_paths(text_path, shadow_path, box)

    if box.shadow:
        painter.fillPath(shadow_path, qcolor(box.shadow_color, 0.85 * box.opacity))
    if box.outline_pt > 0:
        painter.setPen(_pen(box.outline_color, pt_to_mm(box.outline_pt) * 2.0, box.opacity))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(text_path)
        painter.fillPath(text_path, qcolor(box.color, box.opacity))
    else:
        painter.setPen(Qt.NoPen)
        painter.fillPath(text_path, qcolor(box.color, box.opacity))
    painter.restore()


def textbox_text_bounds(box: TextBox) -> RectMM:
    """Limiti effettivi del testo libero, inclusi rotazione, contorno e ombra."""
    path = QPainterPath()
    shadow_path = QPainterPath()
    if not box.text.strip():
        return RectMM(box.x, box.y, box.w, box.h)

    font = make_font(box.font_family, box.font_size_pt, box.bold, box.italic, box.uppercase)
    if abs(box.curvature) > 0.02:
        path, shadow_path = _textbox_curved_paths(box, font)
    else:
        path, shadow_path = _textbox_straight_paths(box, font)
    path, shadow_path = _rotate_textbox_paths(path, shadow_path, box)
    bounds = _textbox_visual_bounds(path, shadow_path, box)
    return RectMM(bounds.x(), bounds.y(), bounds.width(), bounds.height())


def title_banner_path(title: TitleStyle) -> QPainterPath:
    """Forma del banner del titolo, in coordinate pagina."""
    rect = title.bounds()
    corners = [(rect.x, rect.y), (rect.right, rect.y), (rect.right, rect.bottom), (rect.x, rect.bottom)]
    style = title.banner_border_style
    if style == "zigzag":
        return rounded_polygon_path(_zigzag_outline(rect, spacing_mm=4.0), 0.0)
    if style == "burst":
        points = star_polygon(
            corners,
            spikes=max(12, int(2 * math.pi * max(rect.w, rect.h) / 7.0)),
            depth_mm=min(rect.w, rect.h) * 0.14,
        )
        return rounded_polygon_path(points, 0.0)
    if style == "cloud":
        return _cloud_path(rect)
    if style == "wavy":
        points: list[Point] = []
        edges = list(zip(corners, corners[1:] + corners[:1], strict=True))
        for (x1, y1), (x2, y2) in edges:
            length = math.hypot(x2 - x1, y2 - y1) or 1.0
            cycles = max(2, round(length / 8.0))
            amplitude = min(rect.w, rect.h) * 0.06
            nx, ny = (y2 - y1) / length, -(x2 - x1) / length
            for step in range(max(4, cycles * 8)):
                t = step / max(4, cycles * 8)
                offset = amplitude * math.sin(2.0 * math.pi * cycles * t)
                points.append((x1 + (x2 - x1) * t + nx * offset, y1 + (y2 - y1) * t + ny * offset))
        return rounded_polygon_path(smooth_closed_polygon(points, 4), 0.0)
    path = QPainterPath()
    path.addRect(QRectF(rect.x, rect.y, rect.w, rect.h))
    return path


def _apply_banner_image_effects(image: QImage, title: TitleStyle, dpi: float) -> QImage:
    """Applica gli effetti all'immagine del banner e restituisce una nuova QImage."""
    if not title.banner_image_effect.enabled or title.banner_image_effect.effect_id == "none":
        return image

    try:
        from effects.engine import apply_effect, EffectParams
        import numpy as np
        from PySide6.QtGui import QImage

        # Converte QImage in array RGB
        img_rgb = image.convertToFormat(QImage.Format_RGB888)
        w, h = img_rgb.width(), img_rgb.height()
        ptr = img_rgb.constBits()
        arr = np.frombuffer(ptr, np.uint8).reshape((h, img_rgb.bytesPerLine()))[:, : w * 3]
        arr = arr.reshape((h, w, 3))

        # Crea una copia dei parametri effetto con render_dpi
        effect_params = EffectParams.from_dict(title.banner_image_effect.to_dict())
        effect_params.render_dpi = float(dpi)

        # Applica l'effetto
        result = apply_effect(arr, effect_params, image_id=f"banner_{id(title)}")

        # Converte di nuovo in QImage
        result_img = QImage(result.data, result.shape[1], result.shape[0], result.strides[0], QImage.Format_RGB888)
        return result_img.copy()  # Forza copia per evitare problemi di lifetime
    except Exception as exc:
        print(f"[render] effetto immagine banner non applicato: {exc}")
        return image


def _draw_banner_image(painter: QPainter, title: TitleStyle, target: QRectF, clip: QPainterPath, dpi: float = 72.0) -> bool:
    if not title.banner_image_path:
        return False
    image = QImage(title.banner_image_path)
    if image.isNull():
        return False

    # Applica effetti se abilitati (per export DPI > 72)
    if dpi > 72.0:
        print(f"[DEBUG] _draw_banner_image: applying effects, dpi={dpi}, effect_id={title.banner_image_effect.effect_id}")
        image = _apply_banner_image_effects(image, title, dpi)
        print(f"[DEBUG] _draw_banner_image: effects applied, result size={image.width()}x{image.height()}")

    draw_w, draw_h = _fit_size(
        image.width(), image.height(), target.width(), target.height(), title.banner_image_fit
    )
    zoom = max(0.01, title.banner_image_zoom)
    draw_w *= zoom
    draw_h *= zoom
    center_x = target.center().x() + title.banner_image_offset_x_mm
    center_y = target.center().y() + title.banner_image_offset_y_mm
    image_target = QRectF(center_x - draw_w / 2.0, center_y - draw_h / 2.0, draw_w, draw_h)
    painter.save()
    painter.setClipPath(clip, Qt.IntersectClip)
    if abs(title.banner_image_rotation_deg) > 0.01:
        painter.translate(center_x, center_y)
        painter.rotate(title.banner_image_rotation_deg)
        painter.translate(-center_x, -center_y)
    if title.banner_image_flip_h:
        painter.translate(center_x, 0.0)
        painter.scale(-1.0, 1.0)
        painter.translate(-center_x, 0.0)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.setOpacity(max(0.0, min(1.0, title.opacity)))
    painter.drawImage(image_target, image, QRectF(0.0, 0.0, image.width(), image.height()))
    painter.restore()
    return True


def draw_title(painter: QPainter, title: TitleStyle, dpi: float = 72.0) -> None:
    """Disegna il titolo/testata, eventualmente su banner."""
    if not title.visible or (not title.text.strip() and not title.banner):
        return
    painter.save()
    r = title.bounds()
    c = r.center
    if abs(title.rotation_deg) > 0.01:
        painter.translate(c[0], c[1])
        painter.rotate(title.rotation_deg)
        painter.translate(-c[0], -c[1])
    if title.banner:
        banner_path = title_banner_path(title)
        banner_rect = banner_path.boundingRect()

        # Draw background color ONLY if there's no banner image
        has_banner_image = bool(title.banner_image_path)
        if not has_banner_image:
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(title.banner_color, title.opacity))
            painter.drawPath(banner_path)

        # Draw banner image (with effects for export DPI > 72)
        image_drawn = _draw_banner_image(painter, title, banner_rect, banner_path, dpi)

        # Draw border on top
        if title.banner_border_pt > 0:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(_pen(title.banner_border_color, pt_to_mm(title.banner_border_pt), title.opacity))
            painter.drawPath(banner_path)
    if title.text.strip():
        size = fitted_font_size(
            title.text, title.font_family, title.font_size_pt, r.w * 0.96, r.h * 0.9, title.bold, title.italic, 1.0
        )
        font = make_font(title.font_family, size, title.bold, title.italic, title.uppercase)
        draw_text_block(
            painter,
            title.text,
            font,
            RectMM(r.x + r.w * 0.02, r.y, r.w * 0.96, r.h),
            title.color,
            align=title.align,
            valign="middle",
            line_spacing=1.0,
            outline_mm=pt_to_mm(title.outline_pt),
            outline_color=title.outline_color,
            opacity=title.opacity,
            shadow=title.shadow,
            shadow_color=title.shadow_color,
            shadow_offset_mm=title.shadow_offset_mm,
        )
    painter.restore()


def draw_photo_pixmap(painter: QPainter, pixmap: QPixmap, panel: Panel) -> None:
    """Disegna la foto (già pronta) dentro la vignetta, con ritaglio al poligono.

    La foto è posizionata secondo il ``PhotoState``: offset e zoom sono in mm
    (riferiti al centro della vignetta), quindi identici a ogni risoluzione.
    """
    if panel.photo is None or pixmap.isNull():
        return
    r = panel.bounds()
    painter.save()
    clip = panel_path(panel, inset_mm=0.0)
    painter.setClipPath(clip, Qt.IntersectClip)
    pw, ph = pixmap.width(), pixmap.height()
    base_w, base_h = _fit_size(pw, ph, r.w, r.h, panel.photo.fit)
    scale = max(0.01, panel.photo.zoom)
    draw_w, draw_h = base_w * scale, base_h * scale
    cx = r.center[0] + panel.photo.offset_x_mm
    cy = r.center[1] + panel.photo.offset_y_mm
    target = QRectF(cx - draw_w / 2.0, cy - draw_h / 2.0, draw_w, draw_h)
    if abs(panel.photo.rotation_deg) > 0.01:
        painter.translate(cx, cy)
        painter.rotate(panel.photo.rotation_deg)
        painter.translate(-cx, -cy)
    if panel.photo.flip_h:
        painter.translate(cx, 0)
        painter.scale(-1, 1)
        painter.translate(-cx, 0)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.drawPixmap(target, pixmap, QRectF(0, 0, pw, ph))
    painter.restore()


def draw_photo_image(painter: QPainter, image, panel: Panel) -> None:
    """Come ``draw_photo_pixmap`` ma accetta una ``QImage`` (export senza GPU).

    ``QImage`` è il formato giusto per il rendering fuori schermo: nessuna
    conversione in QPixmap e nessun uso di memoria grafica.
    """
    if panel.photo is None or image is None or image.isNull():
        return
    r = panel.bounds()
    painter.save()
    painter.setClipPath(panel_path(panel), Qt.IntersectClip)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.drawImage(QRectF(r.x, r.y, r.w, r.h), image, QRectF(0, 0, image.width(), image.height()))
    painter.restore()


def draw_sticker(painter: QPainter, image: QImage, sticker) -> None:
    """Disegna uno sticker raster con alpha nella sua geometria di pagina."""
    if image.isNull():
        return
    bounds = sticker.bounds()
    center_x, center_y = bounds.center
    painter.save()
    if abs(sticker.rotation_deg) > 0.01:
        painter.translate(center_x, center_y)
        painter.rotate(sticker.rotation_deg)
        painter.translate(-center_x, -center_y)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.drawImage(
        QRectF(bounds.x, bounds.y, bounds.w, bounds.h),
        image,
        QRectF(0.0, 0.0, image.width(), image.height()),
    )
    painter.restore()


def _fit_size(src_w: float, src_h: float, box_w: float, box_h: float, fit: str) -> tuple[float, float]:
    """Dimensioni di disegno della foto nel box, secondo la modalità di adattamento."""
    if src_w <= 0 or src_h <= 0:
        return (box_w, box_h)
    if fit == "stretch":
        return (box_w, box_h)
    sx = box_w / src_w
    sy = box_h / src_h
    s = max(sx, sy) if fit == "cover" else min(sx, sy)
    return (src_w * s, src_h * s)


# ---------------------------------------------------------------------------
# Segni di taglio e abbondanza
# ---------------------------------------------------------------------------


def draw_crop_marks(painter: QPainter, settings, offset_x: float = 0.0, offset_y: float = 0.0) -> None:
    """Segni di taglio (crop marks) negli angoli del formato rifilato."""
    w, h = settings.size()
    m = settings.margin_mm
    bleed = settings.bleed_mm
    len_mm = max(2.0, m * 0.55)
    gap = max(0.5, bleed * 0.35)
    painter.save()
    painter.setPen(QPen(QColor(0, 0, 0), 0.25))
    corners = [
        (0.0, 0.0, 1, 1),
        (w, 0.0, -1, 1),
        (0.0, h, 1, -1),
        (w, h, -1, -1),
    ]
    for cx, cy, dx, dy in corners:
        x = cx + offset_x
        y = cy + offset_y
        painter.drawLine(QPointF(x + dx * gap, y), QPointF(x + dx * (gap + len_mm), y))
        painter.drawLine(QPointF(x, y + dy * gap), QPointF(x, y + dy * (gap + len_mm)))
    painter.restore()
