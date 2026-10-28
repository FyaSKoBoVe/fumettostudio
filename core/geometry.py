"""Geometria in millimetri e helper per i poligoni delle vignette.

Il modulo è indipendente da Qt: si occupa solo di punti, rettangoli e poligoni
in millimetri. Le conversioni verso le coordinate di scena di QGraphicsScene
(stesse unità, mm) sono dirette; verso i pixel solo al momento del rendering.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

Point = tuple[float, float]


@dataclass(frozen=True)
class RectMM:
    """Rettangolo in millimetri con origine in alto a sinistra."""

    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def center(self) -> Point:
        return (self.x + self.w / 2.0, self.y + self.h / 2.0)

    def shrunk(self, dx: float, dy: float | None = None) -> RectMM:
        """Rettangolo ridotto di ``dx`` orizzontalmente e ``dy`` verticalmente."""
        dy = dx if dy is None else dy
        return RectMM(self.x + dx, self.y + dy, max(0.0, self.w - 2 * dx), max(0.0, self.h - 2 * dy))

    def expanded(self, d: float) -> RectMM:
        return RectMM(self.x - d, self.y - d, self.w + 2 * d, self.h + 2 * d)

    def moved(self, dx: float, dy: float) -> RectMM:
        return RectMM(self.x + dx, self.y + dy, self.w, self.h)

    def intersects(self, other: RectMM) -> bool:
        return not (self.right <= other.x or other.right <= self.x or self.bottom <= other.y or other.bottom <= self.y)

    def to_tuple(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.w, self.h)

    @staticmethod
    def from_tuple(t: Sequence[float]) -> RectMM:
        x, y, w, h = t
        return RectMM(float(x), float(y), float(w), float(h))


def polygon_area(points: Sequence[Point]) -> float:
    """Area (con segno) di un poligono con la formula di Gauss."""
    n = len(points)
    if n < 3:
        return 0.0
    acc = 0.0
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        acc += x1 * y2 - x2 * y1
    return acc / 2.0


def polygon_centroid(points: Sequence[Point]) -> Point:
    """Baricentro dell'area del poligono (fallback: media dei vertici)."""
    a = polygon_area(points)
    if abs(a) < 1e-9:
        n = max(1, len(points))
        return (sum(p[0] for p in points) / n, sum(p[1] for p in points) / n)
    cx = cy = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        cross = x1 * y2 - x2 * y1
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    return (cx / (6 * a), cy / (6 * a))


def bounds_of(points: Iterable[Point]) -> RectMM:
    """Bounding box di un insieme di punti."""
    pts = list(points)
    if not pts:
        return RectMM(0, 0, 0, 0)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return RectMM(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def rect_to_polygon(r: RectMM) -> list[Point]:
    """Vertici (orario) di un rettangolo."""
    return [(r.x, r.y), (r.right, r.y), (r.right, r.bottom), (r.x, r.bottom)]


def shear_polygon(points: Sequence[Point], top_dx: float, bottom_dx: float = 0.0) -> list[Point]:
    """Inclina un poligono spostando orizzontalmente i vertici superiori/inferiori.

    ``top_dx`` e ``bottom_dx`` sono in millimetri: valori opposti producono una
    vignetta diagonale "a parallelogramma" tipica delle tavole dinamiche.
    """
    r = bounds_of(points)
    out: list[Point] = []
    for x, y in points:
        t = 0.0 if r.h <= 0 else (y - r.y) / r.h  # 0 in alto, 1 in basso
        out.append((x + top_dx * (1 - t) + bottom_dx * t, y))
    return out


def skew_offsets(points: Sequence[Point]) -> tuple[float, float]:
    """Ricava gli offset superiore/inferiore di un poligono inclinato."""
    r = bounds_of(points)
    top_dx = bottom_dx = 0.0
    for x, y in points:
        if abs(y - r.y) < 1e-6:
            top_dx = x - (r.x if x < r.center[0] else r.right)
        elif abs(y - r.bottom) < 1e-6:
            bottom_dx = x - (r.x if x < r.center[0] else r.right)
    return (top_dx, bottom_dx)


def smooth_closed_polygon(points: Sequence[Point], segments: int = 8) -> list[Point]:
    """Poligono chiuso "morbido" (Catmull-Rom) per nuvolette e forme organiche."""
    n = len(points)
    if n < 3:
        return list(points)
    out: list[Point] = []
    for i in range(n):
        p0 = points[(i - 1) % n]
        p1 = points[i]
        p2 = points[(i + 1) % n]
        p3 = points[(i + 2) % n]
        for s in range(segments):
            t = s / segments
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * (
                (2 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3
            )
            y = 0.5 * (
                (2 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3
            )
            out.append((x, y))
    return out


def wavy_polygon(points: Sequence[Point], amplitude: float, wavelength: float) -> list[Point]:
    """Rende ondulato il bordo di un poligono (nuvola / esplosione).

    L'ondulazione è applicata lungo ogni lato con ampiezza in mm e lunghezza
    d'onda in mm, così l'effetto scala correttamente con la risoluzione.
    """
    n = len(points)
    if n < 3 or amplitude <= 0:
        return list(points)
    out: list[Point] = []
    wavelength = max(0.5, wavelength)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        length = math.hypot(x2 - x1, y2 - y1)
        steps = max(2, int(round(length / (wavelength / 2.0))))
        nx, ny = (0.0, 0.0)
        if length > 1e-9:
            nx, ny = -(y2 - y1) / length, (x2 - x1) / length
        for s in range(steps):
            t = s / steps
            bulge = math.sin(t * math.pi * steps) * amplitude
            out.append((x1 + (x2 - x1) * t + nx * bulge, y1 + (y2 - y1) * t + ny * bulge))
    return out


def star_polygon(points: Sequence[Point], spikes: int = 14, depth_mm: float = 3.0) -> list[Point]:
    """Trasforma un poligono in un "esplosione" a punte (urlo)."""
    n = len(points)
    if n < 3:
        return list(points)
    cx, cy = polygon_centroid(points)
    # Campionamento del bordo: per ogni punta un vertice esterno e uno interno.
    perimeter = 0.0
    lengths = []
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        d = math.hypot(x2 - x1, y2 - y1)
        lengths.append(d)
        perimeter += d
    if perimeter <= 0:
        return list(points)
    target = perimeter / max(3, spikes)
    out: list[Point] = []
    travelled = 0.0
    seg = 0
    pos = 0.0
    idx = 0
    while travelled < perimeter - 1e-6:
        x1, y1 = points[seg]
        x2, y2 = points[(seg + 1) % n]
        t = 0.0 if lengths[seg] <= 0 else pos / lengths[seg]
        bx = x1 + (x2 - x1) * t
        by = y1 + (y2 - y1) * t
        dx, dy = bx - cx, by - cy
        d = math.hypot(dx, dy) or 1.0
        factor = (d + depth_mm) / d if idx % 2 == 0 else 1.0
        out.append((cx + dx * factor, cy + dy * factor))
        idx += 1
        pos += target
        travelled += target
        while seg < n - 1 and pos > lengths[seg]:
            pos -= lengths[seg]
            seg += 1
    return out


def point_in_polygon(pt: Point, poly: Sequence[Point]) -> bool:
    """Ray casting: vero se ``pt`` è dentro il poligono."""
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            xint = (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi
            if x < xint:
                inside = not inside
        j = i
    return inside


def inset_polygon(points: Sequence[Point], distance: float) -> list[Point]:
    """Poligono spostato verso l'interno di ``distance`` mm (offset semplice per vertici).

    Calcola la bisettrice in ogni vertice e sposta lungo di essa; è un'approssimazione
    robusta per i poligoni convessi usati nelle vignette.
    """
    n = len(points)
    if n < 3 or distance == 0:
        return list(points)
    cx, cy = polygon_centroid(points)
    out: list[Point] = []
    for x, y in points:
        dx, dy = cx - x, cy - y
        d = math.hypot(dx, dy) or 1.0
        out.append((x + dx / d * distance, y + dy / d * distance))
    return out


def fit_rect(inner_w: float, inner_h: float, outer_w: float, outer_h: float) -> tuple[float, float, float, float]:
    """Dimensione ``(w, h, scala_x, scala_y)`` che contiene ``inner`` in ``outer``."""
    if inner_w <= 0 or inner_h <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    s = min(outer_w / inner_w, outer_h / inner_h)
    w, h = inner_w * s, inner_h * s
    return (w, h, s, s)
