"""Elementi grafici della scena (in millimetri) basati sul motore ``core.render``.

La scena usa **millimetri** come unità: il ``QGraphicsView`` applica solo lo zoom
di visualizzazione, quindi tutte le misure restano coerenti con la stampa.

Principio: questi elementi **non duplicano il disegno**; chiamano le stesse
funzioni di ``core.render`` usate dall'esportazione PNG/PDF, così anteprima e
stampa sono identiche per costruzione.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QTransform,
)
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QStyleOptionGraphicsItem, QWidget

import core.render as R
from core.geometry import RectMM
from core.units import pt_to_mm
from models.document import Balloon, Panel, TextBox, TitleStyle

# ---------------------------------------------------------------------------
# Conversione array → QImage/QPixmap (layout BGR richiesto da Format_RGB32)
# ---------------------------------------------------------------------------


def array_to_qimage(rgb: np.ndarray) -> QImage:
    """Converte un array RGB (H, W, 3) in QImage (RGB32).

    Si compone il buffer in formato ARGB a 32 bit **riga per riga** e lo si copia
    in una QImage: l'ordine dei byte è esplicito, quindi non dipende
    dall'endianness né dai cast impliciti di ``Format_RGB888``.
    """
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("atteso array RGB (H, W, 3)")
    arr = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w = arr.shape[:2]
    buf = np.empty((h, w, 4), dtype=np.uint8)
    buf[..., 0] = arr[..., 2]  # B
    buf[..., 1] = arr[..., 1]  # G
    buf[..., 2] = arr[..., 0]  # R
    buf[..., 3] = 255  # A
    return QImage(buf.data, w, h, 4 * w, QImage.Format_RGB32).copy()


def array_to_pixmap(rgb: np.ndarray) -> QPixmap:
    """QPixmap da array RGB."""
    return QPixmap.fromImage(array_to_qimage(rgb))


def _scene_pos(event) -> QPointF:
    """Posizione del mouse in coordinate di scena.

    Funziona sia con ``QGraphicsSceneMouseEvent`` (``scenePos()``) sia con i
    ``QMouseEvent`` che arrivano in alcuni test/proxy (``scenePosition()``).
    """
    if hasattr(event, "scenePos"):
        try:
            return event.scenePos()
        except TypeError:  # pragma: no cover
            pass
    if hasattr(event, "scenePosition"):
        return event.scenePosition()
    return event.pos()


# ---------------------------------------------------------------------------
# Helper di trasformazione (rotazione attorno al centro)
# ---------------------------------------------------------------------------


def apply_rotation(item: QGraphicsItem, rect: RectMM, angle: float) -> None:
    """Applica la rotazione attorno al centro del rettangolo in mm."""
    item.setTransform(QTransform())
    if abs(angle) > 0.01:
        c = rect.center
        t = QTransform()
        t.translate(c[0], c[1])
        t.rotate(angle)
        t.translate(-c[0], -c[1])
        item.setTransform(t)


# ---------------------------------------------------------------------------
# Vignetta
# ---------------------------------------------------------------------------


class PanelItem(QGraphicsItem):
    """Vignetta: poligono, bordo, foto (con effetto) e didascalia."""

    def __init__(self, panel: Panel, controller=None) -> None:
        super().__init__()
        # NB: il nome ``panel`` ombreggia il metodo di Qt ``QGraphicsItem.panel()``;
        # è voluto per comodità e non è mai usato come metodo in questa classe.
        self.panel = panel  # type: ignore[method-assign]
        self.controller = controller
        self._local_origin: tuple[float, float] = (0.0, 0.0)
        self.pixmap: QPixmap | None = None
        self._photo_array: np.ndarray | None = None  # cache del render della foto
        self._photo_key: str | None = None
        self._pending = False  # effetto in elaborazione
        self._error: str | None = None
        # modalità ritaglio (maniglie sui bordi + trascinamento della foto)
        self.crop_mode = False
        self._crop_drag = None  # ("edge", nome, start_mm) | ("pan", QPointF)
        self.setFlags(
            QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
        self.setCacheMode(QGraphicsItem.NoCache)
        self.sync_from_model()

    # -- modalità ritaglio ---------------------------------------------
    def set_crop_mode(self, active: bool) -> None:
        """Attiva/disattiva le maniglie di ritaglio.

        Con una foto si ritagliano immagine e riquadro; senza foto la modalità
        serve comunque per **ridimensionare le vignette** (anche in gruppo).
        """
        self.crop_mode = bool(active)
        self.setFlag(QGraphicsItem.ItemIsMovable, not self.crop_mode and not self.panel.locked)
        self.setCursor(Qt.CrossCursor if self.crop_mode else Qt.ArrowCursor)
        self.update()

    def _edge_at(self, pos: QPointF, tol: float = 2.2) -> str | None:
        """Bordo della vignetta sotto il cursore (in coordinate locali)."""
        b = self.panel.bounds()
        x, y = pos.x(), pos.y()
        if -tol <= x <= tol:
            return "left"
        if b.w - tol <= x <= b.w + tol:
            return "right"
        if -tol <= y <= tol:
            return "top"
        if b.h - tol <= y <= b.h + tol:
            return "bottom"
        return None

    def _vertex_handles(self) -> list:
        """Maniglie dei vertici (solo per vignette poligonali), in coordinate locali."""
        if self.panel.shape != "polygon" or len(self.panel.polygon) < 3:
            return []
        ox, oy = self._local_origin
        size = 1.8
        return [
            (i, QRectF(x - ox - size, y - oy - size, 2 * size, 2 * size)) for i, (x, y) in enumerate(self.panel.polygon)
        ]

    def _vertex_at(self, pos: QPointF) -> int | None:
        """Indice del vertice sotto il cursore (modalità ritaglio)."""
        for index, rect in self._vertex_handles():
            if rect.contains(pos):
                return index
        return None

    def _grip_rects(self) -> list:
        """Rettangoli delle maniglie (per disegnarle e per il click)."""
        b = self.panel.bounds()
        s = 1.6
        out = []
        for name, (cx, cy) in {
            "left": (0.0, b.h / 2),
            "right": (b.w, b.h / 2),
            "top": (b.w / 2, 0.0),
            "bottom": (b.w / 2, b.h),
        }.items():
            out.append((name, QRectF(cx - s, cy - s, 2 * s, 2 * s)))
        return out

    # -- modello → scena ------------------------------------------------
    def sync_from_model(self) -> None:
        """Riallinea posizione, estensione, rotazione, visibilità, blocco e z."""
        p = self.panel
        # Per le vignette poligonali l'origine locale dell'item è l'angolo del
        # bounding box: i vertici sono memorizzati in coordinate di pagina.
        self._local_origin = (p.bounds().x, p.bounds().y) if p.shape == "polygon" else (0.0, 0.0)
        self.prepareGeometryChange()
        # posizione dell'item = angolo in alto a sinistra della vignetta; le
        # coordinate locali partono sempre da (0, 0) → ``bounds()`` e la scena
        # coincidono con l'origine dell'item.
        b = p.bounds()
        self.setPos(b.x, b.y)
        self.setRotation(0.0)
        self.setVisible(p.visible and (self.controller is None or self.controller.layer_visible(p.layer)))
        self.setZValue(p.z + (self.controller.layer_z(p.layer) if self.controller else 0.0))
        flags = QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges
        if p.locked or self.crop_mode:
            pass  # niente trascinamento libero: si usano le maniglie di ritaglio
        else:
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        self.update()

    # -- geometria ------------------------------------------------------
    def boundingRect(self) -> QRectF:
        r = self.panel.bounds()
        pad = pt_to_mm(self.panel.border_pt) + 1.0
        return QRectF(-pad, -pad, r.w + 2 * pad, r.h + 2 * pad)

    def local_outline(self) -> QPolygonF:
        """Contorno del poligono in coordinate locali (origine = angolo del bounds)."""
        b = self.panel.bounds()
        pts = self.panel.outline()
        return QPolygonF([QPointF(x - b.x, y - b.y) for x, y in pts])

    def scene_rect(self) -> QRectF:
        b = self.panel.bounds()
        return QRectF(b.x, b.y, b.w, b.h)

    def shape(self) -> QPainterPath:
        """Area selezionabile/cliccabile = poligono della vignetta."""
        b = self.panel.bounds()
        path = QPainterPath()
        path.addRect(QRectF(0, 0, b.w, b.h))
        if self.panel.shape == "polygon":
            poly = QPainterPath()
            poly.addPolygon(self.local_outline())
            poly.closeSubpath()
            return poly
        return path

    # -- foto -----------------------------------------------------------
    def photo_local_rect(self) -> RectMM:
        b = self.panel.bounds()
        return RectMM(0.0, 0.0, b.w, b.h)

    def set_photo_pixmap(self, pixmap: QPixmap | None) -> None:
        """Imposta la foto già elaborata (pixmap)."""
        self.pixmap = pixmap
        self.update()

    def set_pending(self, pending: bool) -> None:
        self._pending = pending
        self.update()

    def set_error(self, message: str | None) -> None:
        self._error = message
        self.update()

    # -- disegno --------------------------------------------------------
    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        p = self.panel
        b = p.bounds()
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        # sfondo ciclo (se non c'è foto)
        if self.pixmap is None:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor("#f2f2f2") if not p.photo else QColor("#dddddd")))
            if p.shape == "polygon":
                path = QPainterPath()
                path.addPolygon(self.local_outline())
                path.closeSubpath()
                painter.drawPath(path)
            else:
                painter.drawRect(QRectF(0, 0, b.w, b.h))

        # foto
        if self.pixmap is not None and not self.pixmap.isNull():
            painter.save()
            clip = QPainterPath()
            if p.shape == "polygon":
                clip.addPolygon(self.local_outline())
                clip.closeSubpath()
            else:
                clip.addRect(QRectF(0, 0, b.w, b.h))
            painter.setClipPath(clip)
            # La pixmap è già "finestra" sulla vignetta: si disegna a piena area.
            painter.drawPixmap(
                QRectF(0, 0, b.w, b.h), self.pixmap, QRectF(0, 0, self.pixmap.width(), self.pixmap.height())
            )
            painter.restore()

        # bordo nel sistema locale
        painter.translate(-b.x, -b.y)
        if p.border_pt > 0 or p.border_style == "rough":
            R.draw_panel_border(painter, p)
        if p.caption.enabled and p.caption.text.strip():
            R.draw_caption(painter, p)

        # overlay di ritaglio
        if self.crop_mode:
            painter.setPen(QPen(QColor(255, 200, 0, 230), 0.35, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(QRectF(b.x, b.y, b.w, b.h))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 200, 0))
            for _name, rect in self._grip_rects():
                painter.drawRect(rect.translated(b.x, b.y))
            # vertici trascinabili per le vignette poligonali (oblique/diagonali)
            painter.setBrush(QColor(255, 60, 60))
            painter.setPen(QPen(QColor(255, 255, 255), 0.2))
            for _index, rect in self._vertex_handles():
                painter.drawEllipse(rect)
            painter.setBrush(QColor(0, 0, 0, 90))
            painter.setPen(QPen(QColor(255, 255, 255, 160), 0.2))
            painter.drawText(
                QRectF(b.x + 1, b.y + b.h - 6, b.w - 2, 5),
                Qt.AlignLeft | Qt.AlignVCenter,
                "Ritaglio: trascina i lati o la foto · Invio per uscire",
            )

        # stato: elaborazione / errore
        if self._pending:
            painter.setPen(QPen(QColor(40, 120, 220, 200), 0.4))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(QRectF(b.x + 0.3, b.y + 0.3, b.w - 0.6, b.h - 0.6))
        if self._error:
            painter.setPen(QPen(QColor(210, 40, 40), 0.5))
            painter.setBrush(QColor(255, 230, 230, 200))
            painter.drawRect(QRectF(b.x + 1, b.y + 1, min(b.w - 2, 40), 6))
            painter.setPen(QPen(QColor(140, 0, 0), 0.3))
            painter.drawText(
                QRectF(b.x + 1.6, b.y + 1.6, min(b.w - 2, 40), 6), Qt.AlignVCenter | Qt.AlignLeft, self._error
            )
        painter.restore()

    # -- interazione ----------------------------------------------------
    def hoverMoveEvent(self, event) -> None:
        if self.crop_mode:
            if self._vertex_at(event.pos()) is not None:
                self.setCursor(Qt.SizeAllCursor)
                return
            edge = self._edge_at(event.pos())
            cursors = {
                "left": Qt.SizeHorCursor,
                "right": Qt.SizeHorCursor,
                "top": Qt.SizeVerCursor,
                "bottom": Qt.SizeVerCursor,
            }
            self.setCursor(cursors.get(edge, Qt.OpenHandCursor))
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if self.crop_mode and event.button() == Qt.LeftButton:
            vertex = self._vertex_at(event.pos())
            if vertex is not None:
                self._crop_drag = ("vertex", vertex, _scene_pos(event))
                if self.controller is not None:
                    self.controller.begin_crop(self.panel)
                self.setSelected(True)
                event.accept()
                return
            edge = self._edge_at(event.pos())
            if edge is not None:
                self._crop_drag = ("edge", edge, _scene_pos(event))
                if self.controller is not None:
                    self.controller.begin_crop(self.panel)
                self.setSelected(True)
                event.accept()
                return
            self._crop_drag = ("pan", _scene_pos(event))
            if self.controller is not None:
                self.controller.begin_photo_pan(self.panel)
            self.setSelected(True)
            event.accept()
            return
        if self.controller is not None and not self.panel.locked:
            self.controller.begin_drag(self.panel)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.crop_mode and self._crop_drag is not None:
            kind, payload, *_ = self._crop_drag
            if kind == "vertex":
                self._move_vertex(payload, event.pos())
            elif kind == "edge":
                self._resize_edge(payload, _scene_pos(event), self._crop_drag[2])
            else:
                start = payload
                dx = _scene_pos(event).x() - start.x()
                dy = _scene_pos(event).y() - start.y()
                photo = self.panel.photo
                if photo is not None:
                    photo.offset_x_mm += dx
                    photo.offset_y_mm += dy
                    self._crop_drag = ("pan", _scene_pos(event))
                    if self.controller is not None:
                        self.controller.refresh_photo_preview(self.panel, debounce=True)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self.crop_mode and self._crop_drag is not None:
            kind = self._crop_drag[0]
            self._crop_drag = None
            self.setCursor(Qt.CrossCursor)
            if self.controller is not None:
                if kind in ("edge", "vertex"):
                    self.controller.commit_crop(self.panel)
                else:
                    self.controller.commit_photo_pan(self.panel)
            event.accept()
            return
        super().mouseReleaseEvent(event)
        if self.controller is not None:
            self.controller.end_drag(self.panel)
            b = self.panel.bounds()
            self.panel.x, self.panel.y = self.pos().x(), self.pos().y()
            if self.panel.shape == "polygon":
                self.panel.polygon = [
                    (x - b.x + self.pos().x(), y - b.y + self.pos().y()) for x, y in self.panel.polygon
                ]
            self.update()

    def _move_vertex(self, index: int, local_pos: QPointF) -> None:
        """Sposta un vertice del poligono (posizione **locale** dell'item).

        Per le vignette poligonali l'origine locale è l'angolo del bounding box:
        il vertice si aggiorna in coordinate di pagina sommando l'origine.
        """
        p = self.panel
        if p.shape != "polygon" or not (0 <= index < len(p.polygon)):
            return
        ox, oy = self._local_origin
        page_pos = QPointF(local_pos.x() + ox, local_pos.y() + oy)
        pos = page_pos
        if self.scene() is not None and hasattr(self.scene(), "snap_point"):
            pos = self.scene().snap_point(page_pos, exclude=self)
        points = list(p.polygon)
        points[index] = (pos.x(), pos.y())
        p.polygon = points
        # il bounding box può cambiare: l'item si riposiziona sull'angolo
        b = p.bounds()
        self.prepareGeometryChange()
        self._local_origin = (b.x, b.y)
        self.setPos(b.x, b.y)
        self.update()
        if self.controller is not None:
            self.controller.refresh_photo_preview(p, debounce=True)

    def _resize_edge(self, edge: str, scene_pos: QPointF, start: QPointF | None = None) -> None:
        """Ridimensiona la vignetta trascinando un lato (con snap sulla scena).

        Se ci sono più vignette selezionate, il ridimensionamento si applica al
        **gruppo**: il delta del lato trascinato viene esteso a tutti i riquadri.
        """
        p = self.panel
        b = p.bounds()
        pos = scene_pos
        # snap solo sugli assi "non trascinati": altrimenti il bordo resterebbe
        # agganciato alla posizione di partenza (delta sempre 0)
        if self.scene() is not None and hasattr(self.scene(), "snap_point"):
            pos = self.scene().snap_point(scene_pos, exclude=self, axes=("y" if edge in ("left", "right") else "x",))
        others: list[PanelItem] = []
        if self.scene() is not None:
            others = [
                it
                for it in self.scene().selectedItems()
                if isinstance(it, PanelItem) and it is not self and not it.panel.locked
            ]
        # delta del lato in millimetri rispetto all'inizio del trascinamento:
        # la geometria cambia a ogni movimento, quindi il riferimento è il punto
        # di pressione del mouse, non il bordo corrente.
        if start is None:
            start = QPointF(
                b.right if edge == "right" else (b.x if edge == "left" else b.center[0]),
                b.bottom if edge == "bottom" else (b.y if edge == "top" else b.center[1]),
            )
        if edge == "left" or edge == "right":
            delta = pos.x() - start.x()
        elif edge == "top":
            delta = pos.y() - start.y()
        else:
            delta = pos.y() - start.y()
        targets = [self, *others]
        for item in targets:
            q = item.panel
            qb = q.bounds()
            if edge == "left":
                new_x = qb.x + delta
                if qb.right - new_x < 5.0:
                    continue
                q.w = qb.right - new_x
                q.x = new_x
            elif edge == "right":
                q.w = max(5.0, qb.w + delta)
            elif edge == "top":
                new_y = qb.y + delta
                if qb.bottom - new_y < 5.0:
                    continue
                q.h = qb.bottom - new_y
                q.y = new_y
            else:
                q.h = max(5.0, qb.h + delta)
            if q.shape == "polygon":
                q.shape = "rect"
                q.polygon = []
            item.sync_from_model()
            if self.controller is not None:
                self.controller.refresh_photo_preview(q, debounce=True)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        return super().itemChange(change, value)


# ---------------------------------------------------------------------------
# Fumetto (balloon)
# ---------------------------------------------------------------------------


class BalloonItem(QGraphicsObject):
    """Fumetto: forma, testo, coda trascinabile e **maniglie di ridimensionamento**.

    Interazione (con il fumetto selezionato o semplicemente in hover):

    * trascini il corpo → sposti il fumetto;
    * trascini la **maniglia rotonda bianca/nera sulla punta della coda** → punti
      il personaggio (la coda segue il cursore);
    * trascini una delle **8 maniglie quadrate** sul bordo → ridimensioni
      (lati e angoli, proporzioni libere);
    * doppio click → modifica il testo.
    """

    HANDLE_MM = 2.0      # lato delle maniglie di ridimensionamento (mm)
    TAIL_MM = 2.6        # raggio della maniglia della coda (mm)

    def __init__(self, balloon: Balloon, controller=None) -> None:
        super().__init__()
        self.balloon = balloon
        self.controller = controller
        self.setFlags(
            QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
        self._tail_drag = False
        self._resize_handle: str | None = None
        self._resize_start = QPointF()
        self._resize_bounds: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self.sync_from_model()

    # -- modello → scena ------------------------------------------------
    def sync_from_model(self) -> None:
        b = self.balloon
        self.prepareGeometryChange()
        self.setPos(b.x, b.y)
        self.setTransform(QTransform())
        self.setVisible(b.visible and (self.controller is None or self.controller.layer_visible("balloons")))
        self.setZValue(b.z + (self.controller.layer_z("balloons") if self.controller else 0.0))
        flags = QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges
        if not b.locked:
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        self.update()

    def boundingRect(self) -> QRectF:
        b = self.balloon
        pad = self.HANDLE_MM + 2.0
        x0 = min(b.x, b.tail_x) - pad
        y0 = min(b.y, b.tail_y) - pad
        x1 = max(b.x + b.w, b.tail_x) + pad
        y1 = max(b.y + b.h, b.tail_y) + pad
        return QRectF(x0 - b.x, y0 - b.y, x1 - x0, y1 - y0)

    def outline_scene(self) -> QPainterPath:
        """Percorso del fumetto in coordinate di scena (per il disegno e la coda)."""
        path = R.balloon_path(self.balloon)
        return self.transform().map(path)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.translate(-self.pos())
        R.draw_balloon(painter, self.balloon)
        painter.restore()

        if self.isSelected() and not self.balloon.locked:
            self._paint_handles(painter)

    # -- maniglie -------------------------------------------------------
    def _local_rect(self) -> QRectF:
        b = self.balloon.bounds()
        return QRectF(0.0, 0.0, b.w, b.h)

    def _handle_rects(self) -> dict[str, QRectF]:
        """Le 8 maniglie di ridimensionamento (coordinate locali dell'item)."""
        r = self._local_rect()
        s = self.HANDLE_MM / 2.0
        pts = {
            "nw": (r.left(), r.top()),
            "n": (r.center().x(), r.top()),
            "ne": (r.right(), r.top()),
            "e": (r.right(), r.center().y()),
            "se": (r.right(), r.bottom()),
            "s": (r.center().x(), r.bottom()),
            "sw": (r.left(), r.bottom()),
            "w": (r.left(), r.center().y()),
        }
        return {name: QRectF(x - s, y - s, 2 * s, 2 * s) for name, (x, y) in pts.items()}

    def tail_handle_center(self) -> QPointF:
        """Centro della maniglia della coda in coordinate locali."""
        b = self.balloon
        return QPointF(b.tail_x - b.x, b.tail_y - b.y)

    def tail_handle_rect(self) -> QRectF:
        c = self.tail_handle_center()
        s = self.TAIL_MM
        return QRectF(c.x() - s, c.y() - s, 2 * s, 2 * s)

    def _screen_mm(self, mm: float) -> float:
        """Converte una misura a schermo (mm) in unità della scena."""
        zoom = 1.0
        if self.scene() is not None and self.scene().views():
            zoom = max(1e-3, self.scene().views()[0].transform().m11())
        return mm / zoom

    def _handle_at(self, pos: QPointF) -> str | None:
        """Nome della maniglia sotto il cursore (o None)."""
        if self.balloon.locked:
            return None
        if abs(self.balloon.rotation_deg) > 0.01:
            cx, cy = self.balloon.w / 2.0, self.balloon.h / 2.0
            t = QTransform()
            t.translate(cx, cy)
            t.rotate(-self.balloon.rotation_deg)
            t.translate(-cx, -cy)
            pos = t.map(pos)
        tol = self._screen_mm(self.HANDLE_MM)  # area cliccabile costante a schermo
        if self.balloon.kind not in ("caption", "burst"):
            if self.tail_handle_rect().contains(pos) or (
                (pos - self.tail_handle_center()).manhattanLength() <= tol * 1.6
            ):
                return "tail"
        # si sceglie la maniglia più vicina: evita ambiguità fra angoli e lati
        best: str | None = None
        best_d = tol * 2.0
        for name, rect in self._handle_rects().items():
            center = rect.center()
            if rect.adjusted(-tol, -tol, tol, tol).contains(pos):
                d = (pos - center).manhattanLength()
                if d < best_d:
                    best, best_d = name, d
        return best

    def _paint_handles(self, painter: QPainter) -> None:
        """Disegna maniglie di ridimensionamento (quadrate) e della coda (tonda).

        Le dimensioni sono in millimetri ma **compensate per lo zoom**: a schermo
        restano sempre circa 12 px, così sono visibili e cliccabili a ogni zoom.
        """
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        b = self.balloon
        if abs(b.rotation_deg) > 0.01:
            cx, cy = b.w / 2.0, b.h / 2.0
            painter.translate(cx, cy)
            painter.rotate(b.rotation_deg)
            painter.translate(-cx, -cy)
        # px → mm nella scena (dipende dallo zoom della vista)
        zoom = 1.0
        if self.scene() is not None and self.scene().views():
            zoom = max(1e-3, self.scene().views()[0].transform().m11())
        px_to_mm = 1.0 / zoom
        half = 5.0 * px_to_mm          # metà lato ≈ 5 px
        line = 1.2 * px_to_mm          # spessore ≈ 1,2 px
        tail_r = 6.5 * px_to_mm        # raggio maniglia coda ≈ 6,5 px
        pen = QPen(QColor("#1f6feb"), line)
        brush = QBrush(QColor("#ffffff"))
        r = self._local_rect()
        pts = {
            "nw": (r.left(), r.top()),
            "n": (r.center().x(), r.top()),
            "ne": (r.right(), r.top()),
            "e": (r.right(), r.center().y()),
            "se": (r.right(), r.bottom()),
            "s": (r.center().x(), r.bottom()),
            "sw": (r.left(), r.bottom()),
            "w": (r.left(), r.center().y()),
        }
        for x, y in pts.values():
            painter.setPen(pen)
            painter.setBrush(brush)
            painter.drawRect(QRectF(x - half, y - half, 2 * half, 2 * half))
        # maniglia della coda: cerchio rosso con croce (solo se il tipo prevede la coda)
        if b.kind not in ("caption", "burst"):
            c = self.tail_handle_center()
            painter.setPen(QPen(QColor("#d93a2b"), line * 1.4))
            painter.setBrush(QColor("#fff4f2"))
            painter.drawEllipse(c, tail_r, tail_r)
            painter.drawLine(QPointF(c.x() - tail_r * 0.6, c.y()), QPointF(c.x() + tail_r * 0.6, c.y()))
            painter.drawLine(QPointF(c.x(), c.y() - tail_r * 0.6), QPointF(c.x(), c.y() + tail_r * 0.6))
        painter.restore()

    # -- interazione ----------------------------------------------------
    def hoverMoveEvent(self, event) -> None:
        handle = self._handle_at(event.pos())
        cursors = {
            "nw": Qt.SizeFDiagCursor,
            "se": Qt.SizeFDiagCursor,
            "ne": Qt.SizeBDiagCursor,
            "sw": Qt.SizeBDiagCursor,
            "n": Qt.SizeVerCursor,
            "s": Qt.SizeVerCursor,
            "e": Qt.SizeHorCursor,
            "w": Qt.SizeHorCursor,
            "tail": Qt.CrossCursor,
        }
        self.setCursor(cursors.get(handle, Qt.ArrowCursor) if handle else Qt.OpenHandCursor)
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and not self.balloon.locked:
            handle = self._handle_at(event.pos())
            if handle == "tail":
                self._tail_drag = True
                if self.controller is not None:
                    self.controller.begin_drag(self.balloon)
                self.setSelected(True)
                event.accept()
                return
            if handle is not None:
                self._resize_handle = handle
                self._resize_start = _scene_pos(event)
                b = self.balloon
                self._resize_bounds = (b.x, b.y, b.w, b.h)
                if self.controller is not None:
                    self.controller.begin_drag(self.balloon)
                self.setSelected(True)
                event.accept()
                return
        if self.controller is not None and not self.balloon.locked:
            self.controller.begin_drag(self.balloon)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._tail_drag:
            sp = _scene_pos(event)
            if abs(self.balloon.rotation_deg) > 0.01:
                c = self.balloon.bounds().center
                t = QTransform()
                t.translate(c[0], c[1])
                t.rotate(-self.balloon.rotation_deg)
                t.translate(-c[0], -c[1])
                sp = t.map(sp)
            self.balloon.tail_x, self.balloon.tail_y = sp.x(), sp.y()
            self.prepareGeometryChange()
            self.update()
            event.accept()
            return
        if self._resize_handle is not None:
            self._resize(sp := _scene_pos(event))
            event.accept()
            return
        old_x, old_y = self.balloon.x, self.balloon.y
        super().mouseMoveEvent(event)
        new_x, new_y = self.pos().x(), self.pos().y()
        dx = new_x - old_x
        dy = new_y - old_y
        if abs(dx) > 1e-4 or abs(dy) > 1e-4:
            self.balloon.x = new_x
            self.balloon.y = new_y
            self.balloon.tail_x += dx
            self.balloon.tail_y += dy
            self.prepareGeometryChange()
            self.update()

    def _resize(self, scene_pos: QPointF) -> None:
        """Ridimensiona il fumetto trascinando una maniglia (delta dal punto iniziale)."""
        h = self._resize_handle
        if h is None:
            return
        x0, y0, w0, h0 = self._resize_bounds
        dx = scene_pos.x() - self._resize_start.x()
        dy = scene_pos.y() - self._resize_start.y()
        min_w, min_h = 8.0, 6.0
        x, y, w, hh = x0, y0, w0, h0
        if "w" in h:
            x = min(x0 + dx, x0 + w0 - min_w)
            w = w0 - (x - x0)
        if "e" in h:
            w = max(min_w, w0 + dx)
        if "n" in h:
            y = min(y0 + dy, y0 + h0 - min_h)
            hh = h0 - (y - y0)
        if "s" in h:
            hh = max(min_h, h0 + dy)
        b = self.balloon
        b.x, b.y, b.w, b.h = x, y, w, hh
        self.prepareGeometryChange()
        self.setPos(b.x, b.y)
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        if self.controller is not None:
            self.controller.edit_text(self.balloon)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        was_tail = self._tail_drag
        was_resize = self._resize_handle is not None
        self._tail_drag = False
        self._resize_handle = None
        if not (was_tail or was_resize):
            try:
                super().mouseReleaseEvent(event)
            except TypeError:
                pass
            b = self.balloon
            old_x, old_y = b.x, b.y
            new_x, new_y = self.pos().x(), self.pos().y()
            dx = new_x - old_x
            dy = new_y - old_y
            b.x = new_x
            b.y = new_y
            b.tail_x += dx
            b.tail_y += dy
        self.prepareGeometryChange()
        self.update()
        if self.controller is not None:
            # in tutti i casi (spostamento, coda, ridimensionamento) il comando
            # di undo confronta lo stato salvato in ``begin_drag`` con quello attuale
            self.controller.end_drag(self.balloon)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        return super().itemChange(change, value)


# ---------------------------------------------------------------------------
# Testo libero
# ---------------------------------------------------------------------------


class TextBoxItem(QGraphicsObject):
    """Casella di testo libera (onomatopee, note)."""

    def __init__(self, box: TextBox, controller=None) -> None:
        super().__init__()
        self.box = box
        self.controller = controller
        self.setFlags(
            QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.sync_from_model()

    def sync_from_model(self) -> None:
        b = self.box
        self.prepareGeometryChange()
        self.setPos(b.x, b.y)
        self.setVisible(b.visible and (self.controller is None or self.controller.layer_visible("text")))
        self.setZValue(b.z + (self.controller.layer_z("text") if self.controller else 0.0))
        flags = QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges
        if not b.locked:
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        apply_rotation(self, b.bounds(), b.rotation_deg)
        self.update()

    def boundingRect(self) -> QRectF:
        b = self.box
        pad = 2.0
        return QRectF(-pad, -pad, b.w + 2 * pad, b.h + 2 * pad)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.translate(-self.pos())
        R.draw_textbox(painter, self.box)
        painter.restore()

    def mousePressEvent(self, event) -> None:
        if self.controller is not None and not self.box.locked:
            self.controller.begin_drag(self.box)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.controller is not None:
            self.controller.edit_text(self.box)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        b = self.box
        b.x, b.y = self.pos().x(), self.pos().y()
        self.update()
        if self.controller is not None:
            self.controller.end_drag(b)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        return super().itemChange(change, value)


# ---------------------------------------------------------------------------
# Titolo
# ---------------------------------------------------------------------------


class TitleItem(QGraphicsObject):
    """Titolo / testata (banner opzionale) della pagina."""

    def __init__(self, title: TitleStyle, controller=None) -> None:
        super().__init__()
        self.title = title
        self.controller = controller
        self.setFlags(
            QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.sync_from_model()

    def sync_from_model(self) -> None:
        t = self.title
        self.prepareGeometryChange()
        self.setPos(t.x, t.y)
        self.setVisible(
            t.visible
            and (t.enabled if hasattr(t, "enabled") else True)
            and (self.controller is None or self.controller.layer_visible("title"))
        )
        self.setZValue(t.z + (self.controller.layer_z("title") if self.controller else 0.0) + 10000)
        if t.locked:
            self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        else:
            self.setFlags(
                QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges
            )
        self.update()

    def boundingRect(self) -> QRectF:
        t = self.title
        pad = 3.0
        return QRectF(-pad, -pad, t.w + 2 * pad, t.h + 2 * pad)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.translate(-self.pos())
        R.draw_title(painter, self.title)
        painter.restore()

    def mousePressEvent(self, event) -> None:
        if self.controller is not None and not self.title.locked:
            self.controller.begin_drag(self.title)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.controller is not None:
            self.controller.edit_text(self.title)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        t = self.title
        t.x, t.y = self.pos().x(), self.pos().y()
        self.update()
        if self.controller is not None:
            self.controller.end_drag(t)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        return super().itemChange(change, value)
