"""Elementi grafici della scena (in millimetri) basati sul motore ``core.render``.

La scena usa **millimetri** come unità: il ``QGraphicsView`` applica solo lo zoom
di visualizzazione, quindi tutte le misure restano coerenti con la stampa.

Principio: questi elementi **non duplicano il disegno**; chiamano le stesse
funzioni di ``core.render`` usate dall'esportazione PNG/PDF, così anteprima e
stampa sono identiche per costruzione.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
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
from models.document import Balloon, Panel, Sticker, TextBox, TitleStyle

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


_HAND_CURSORS: dict[bool, QCursor] = {}


def _hand_cursor(closed: bool = False) -> QCursor:
    """Cursore a mano blu usato esclusivamente sulle maniglie trascinabili."""
    cursor = _HAND_CURSORS.get(closed)
    if cursor is not None:
        return cursor

    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(QPen(QColor("#ffffff"), 1.1))
    painter.setBrush(QColor("#1f6feb"))
    path = QPainterPath()
    if closed:
        path.moveTo(5.0, 9.0)
        path.lineTo(6.7, 6.7)
        path.quadTo(7.5, 5.7, 8.6, 6.4)
        path.lineTo(10.0, 7.3)
        path.lineTo(10.8, 5.5)
        path.quadTo(11.5, 4.4, 12.6, 5.2)
        path.lineTo(14.1, 6.5)
        path.lineTo(15.1, 5.4)
        path.quadTo(16.2, 4.6, 17.1, 5.7)
        path.lineTo(19.8, 9.3)
        path.lineTo(19.0, 16.3)
        path.quadTo(18.5, 21.0, 13.7, 21.5)
        path.lineTo(9.2, 20.8)
        path.quadTo(6.0, 20.0, 5.2, 17.0)
        path.lineTo(3.2, 12.5)
        path.quadTo(2.5, 10.1, 5.0, 9.0)
    else:
        path.moveTo(5.8, 13.2)
        path.lineTo(5.8, 5.3)
        path.quadTo(5.8, 3.2, 7.7, 3.2)
        path.quadTo(9.4, 3.2, 9.4, 5.3)
        path.lineTo(9.4, 10.0)
        path.lineTo(9.4, 4.2)
        path.quadTo(9.4, 2.2, 11.3, 2.2)
        path.quadTo(13.1, 2.2, 13.1, 4.2)
        path.lineTo(13.1, 10.0)
        path.lineTo(13.1, 5.3)
        path.quadTo(13.1, 3.5, 14.9, 3.5)
        path.quadTo(16.7, 3.5, 16.7, 5.3)
        path.lineTo(16.7, 10.8)
        path.lineTo(16.7, 7.8)
        path.quadTo(16.7, 6.0, 18.5, 6.0)
        path.quadTo(20.3, 6.0, 20.3, 7.8)
        path.lineTo(20.3, 14.4)
        path.quadTo(20.3, 21.2, 14.2, 21.8)
        path.lineTo(10.5, 21.4)
        path.quadTo(7.6, 21.0, 6.4, 18.5)
        path.lineTo(3.2, 15.0)
        path.quadTo(1.7, 13.3, 3.5, 12.1)
        path.quadTo(4.5, 11.5, 5.8, 13.2)
    path.closeSubpath()
    painter.drawPath(path)
    painter.end()
    cursor = QCursor(pixmap, 6, 5)
    _HAND_CURSORS[closed] = cursor
    return cursor


def _selection_overlay_active(item: QGraphicsItem) -> bool:
    scene = item.scene()
    overlay = getattr(scene, "_group_selection_item", None) if scene is not None else None
    return overlay is not None and overlay.isVisible()


def _sync_selection_overlay(item: QGraphicsItem, change: QGraphicsItem.GraphicsItemChange) -> None:
    if change != QGraphicsItem.ItemPositionHasChanged:
        return
    scene = item.scene()
    overlay = getattr(scene, "_group_selection_item", None) if scene is not None else None
    if overlay is not None and overlay.isVisible():
        overlay.sync_bounds()


def _paint_lock_indicator(
    painter: QPainter, width: float, height: float, scene, rotation_deg: float = 0.0
) -> None:
    """Disegna un piccolo lucchetto UI nell'angolo superiore destro dell'elemento."""
    zoom = 1.0
    if scene is not None and scene.views():
        zoom = max(1e-3, abs(scene.views()[0].transform().m11()))
    unit = min(1.0 / zoom, width / 12.0, height / 14.0)
    if unit <= 0:
        return

    icon_w = 11.0 * unit
    x, y = width - icon_w - unit, unit
    painter.save()
    if abs(rotation_deg) > 0.01:
        center = QPointF(width / 2.0, height / 2.0)
        painter.translate(center)
        painter.rotate(rotation_deg)
        painter.translate(-center)

    pen = QPen(QColor("#263238"), 0.8 * unit)
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    shackle = QPainterPath()
    shackle.moveTo(x + 2.5 * unit, y + 6.0 * unit)
    shackle.lineTo(x + 2.5 * unit, y + 4.2 * unit)
    shackle.cubicTo(
        x + 2.5 * unit,
        y + 0.8 * unit,
        x + 8.5 * unit,
        y + 0.8 * unit,
        x + 8.5 * unit,
        y + 4.2 * unit,
    )
    shackle.lineTo(x + 8.5 * unit, y + 6.0 * unit)
    painter.drawPath(shackle)
    painter.setBrush(QColor("#f2c94c"))
    painter.drawRoundedRect(
        QRectF(x + 1.0 * unit, y + 5.5 * unit, 9.0 * unit, 7.0 * unit),
        1.2 * unit,
        1.2 * unit,
    )
    painter.setBrush(QColor("#263238"))
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(QPointF(x + 5.5 * unit, y + 8.2 * unit), 0.8 * unit, 0.8 * unit)
    painter.drawRect(QRectF(x + 5.1 * unit, y + 8.7 * unit, 0.8 * unit, 1.7 * unit))
    painter.restore()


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
        self._snap_dragging = False
        self._move_start: tuple[float, float] | None = None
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
        serve comunque per **ridimensionare la vignetta selezionata**.
        Una vignetta bloccata non espone maniglie di ridimensionamento.
        """
        self.crop_mode = bool(active)
        layer_locked = self.controller is not None and self.controller.layer_locked(self.panel.layer)
        self.setFlag(
            QGraphicsItem.ItemIsMovable,
            not self.crop_mode
            and not self.panel.locked
            and not layer_locked
            and (self.controller is None or self.controller.can_move_element(self.panel)),
        )
        self.setCursor(Qt.CrossCursor if self.crop_mode else Qt.ArrowCursor)
        self.update()

    def _edge_at(self, pos: QPointF) -> str | None:
        """Nome della maniglia laterale esattamente sotto il cursore."""
        for name, rect in self._grip_rects():
            if rect.contains(pos):
                return name
        return None

    def _vertex_handles(self) -> list:
        """Maniglie dei vertici (solo per vignette poligonali), in coordinate locali."""
        if self.panel.shape != "polygon" or len(self.panel.polygon) < 3:
            return []
        b = self.panel.bounds()
        size = 2.16
        handles = []
        for i, (x, y) in enumerate(self.panel.polygon):
            local_x = x - b.x
            local_y = y - b.y
            handles.append((i, QRectF(local_x - size, local_y - size, 2 * size, 2 * size)))
        return handles

    def _vertex_at(self, pos: QPointF) -> int | None:
        """Indice del vertice sotto il cursore (modalità ritaglio)."""
        for index, rect in self._vertex_handles():
            if rect.contains(pos):
                return index
        return None

    def _grip_rects(self) -> list:
        """Rettangoli delle maniglie (per disegnarle e per il click)."""
        b = self.panel.bounds()
        s = 1.92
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
        # Per le vignette poligonali, l'origine locale è sempre (0,0) come le rettangolari
        # i vertici sono memorizzati in coordinate di scena
        self._local_origin = (0.0, 0.0)
        self.prepareGeometryChange()
        # posizione dell'item = angolo in alto a sinistra della vignetta; le
        # coordinate locali partono sempre da (0, 0) → ``bounds()`` e la scena
        # coincidono con l'origine dell'item.
        b = p.bounds()
        self.setPos(b.x, b.y)
        self.setRotation(0.0)
        self.setVisible(p.visible and (self.controller is None or self.controller.layer_visible(p.layer)))
        self.setZValue(self.controller.page.element_z(p) if self.controller else p.z)
        layer_locked = self.controller is not None and self.controller.layer_locked(p.layer)
        flags = QGraphicsItem.ItemSendsGeometryChanges
        if not layer_locked:
            flags |= QGraphicsItem.ItemIsSelectable
        if (
            p.locked
            or self.crop_mode
            or layer_locked
            or (self.controller is not None and not self.controller.can_move_element(p))
        ):
            pass  # niente trascinamento libero: si usano le maniglie di ritaglio
        else:
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        self.update()

    # -- geometria ------------------------------------------------------
    def boundingRect(self) -> QRectF:
        outline = self.local_outline().boundingRect()
        pad = max(pt_to_mm(self.panel.border_pt) + 1.0, 2.5)
        return outline.adjusted(-pad, -pad, pad, pad)

    def local_outline(self) -> QPolygonF:
        """Contorno del poligono in coordinate locali."""
        b = self.panel.bounds()
        pts = self.panel.outline()
        return QPolygonF([QPointF(x - b.x, y - b.y) for x, y in pts])

    def scene_rect(self) -> QRectF:
        b = self.panel.bounds()
        return QRectF(b.x, b.y, b.w, b.h)

    def shape(self) -> QPainterPath:
        """Area della vignetta, con le maniglie incluse quando sono visibili."""
        path = QPainterPath()
        path.addPolygon(self.local_outline())
        path.closeSubpath()
        overlay_active = _selection_overlay_active(self)
        if (self.crop_mode or self.isSelected()) and not self.panel.locked and not overlay_active:
            for _name, rect in self._grip_rects():
                path.addRect(rect)
            for _index, rect in self._vertex_handles():
                path.addEllipse(rect)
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
            path = QPainterPath()
            path.addPolygon(self.local_outline())
            path.closeSubpath()
            painter.drawPath(path)

        # foto
        if self.pixmap is not None and not self.pixmap.isNull():
            painter.save()
            clip = QPainterPath()
            clip.addPolygon(self.local_outline())
            clip.closeSubpath()
            painter.setClipPath(clip)
            # La pixmap è già "finestra" sulla vignetta: si disegna a piena area.
            painter.drawPixmap(
                QRectF(0, 0, b.w, b.h), self.pixmap, QRectF(0, 0, self.pixmap.width(), self.pixmap.height())
            )
            painter.restore()

        # bordo nel sistema locale
        painter.translate(-b.x, -b.y)
        R.draw_kinetic_lines(painter, p)
        if p.border_pt > 0 or p.border_style == "rough":
            R.draw_panel_border(painter, p)
        if p.caption.enabled and p.caption.text.strip():
            R.draw_caption(painter, p)
        if self.pixmap is None or self.pixmap.isNull():
            name = p.name.strip()
            if not name and self.controller is not None:
                try:
                    name = f"Vignetta {self.controller.page.panels.index(p) + 1}"
                except ValueError:
                    name = "Vignetta"
            name = name or "Vignetta"
            caption_height = p.caption_height_mm()
            placeholder_rect = QRectF(
                b.x + 2,
                b.y + max(2, (b.h - caption_height) * 0.35),
                max(0, b.w - 4),
                max(2, b.h - caption_height - 4),
            )
            placeholder_font = QFont()
            placeholder_font.setPixelSize(4)
            painter.setFont(placeholder_font)
            painter.setPen(QColor("#73777d"))
            placeholder_clip = QPainterPath()
            placeholder_clip.addPolygon(QPolygonF([QPointF(x, y) for x, y in p.outline()]))
            placeholder_clip.closeSubpath()
            painter.save()
            painter.setClipPath(placeholder_clip)
            painter.drawText(placeholder_rect, Qt.AlignCenter | Qt.TextWordWrap, name)
            painter.restore()

        # Le maniglie della vignetta selezionata sono sempre visibili; R aggiunge
        # l'overlay di ritaglio anche quando la selezione cambia.
        overlay_active = _selection_overlay_active(self)
        if self.crop_mode or (self.isSelected() and not overlay_active):
            painter.setPen(QPen(QColor(255, 200, 0, 230), 0.35, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(QRectF(b.x, b.y, b.w, b.h))
            if not p.locked:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#1f6feb"))
                for _name, rect in self._grip_rects():
                    painter.drawRect(rect.translated(b.x, b.y))
                # vertici trascinabili per le vignette poligonali (oblique/diagonali)
                painter.setBrush(QColor(255, 60, 60))
                painter.setPen(QPen(QColor(255, 255, 255), 0.2))
                for _index, rect in self._vertex_handles():
                    painter.drawEllipse(rect.translated(b.x, b.y))
            if self.crop_mode:
                painter.setBrush(QColor(0, 0, 0, 90))
                painter.setPen(QPen(QColor(255, 255, 255, 160), 0.2))
                painter.drawText(
                    QRectF(b.x + 1, b.y + b.h - 6, b.w - 2, 5),
                    Qt.AlignLeft | Qt.AlignVCenter,
                    "Vignetta bloccata: trascina la foto · Invio per uscire"
                    if p.locked and p.photo is not None
                    else "Vignetta bloccata · Invio per uscire"
                    if p.locked
                    else "Ritaglio: trascina i lati o la foto · Invio per uscire",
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
        if p.locked:
            painter.save()
            painter.translate(b.x, b.y)
            _paint_lock_indicator(painter, b.w, b.h, self.scene())
            painter.restore()
        painter.restore()

    # -- interazione ----------------------------------------------------
    def _update_handle_cursor(self, pos: QPointF) -> None:
        on_handle = (
            self.crop_mode or self.isSelected()
        ) and not self.panel.locked and (
            self._vertex_at(pos) is not None or self._edge_at(pos) is not None
        )
        self.setCursor(_hand_cursor() if on_handle else Qt.CrossCursor if self.crop_mode else Qt.ArrowCursor)

    def hoverMoveEvent(self, event) -> None:
        self._update_handle_cursor(event.pos())
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if self.controller is not None and self.controller.layer_locked(self.panel.layer):
            event.ignore()
            return
        if event.button() == Qt.LeftButton and self.isSelected() and not self.panel.locked:
            vertex = self._vertex_at(event.pos())
            if vertex is not None:
                self._crop_drag = ("vertex", vertex, _scene_pos(event))
                if self.controller is not None:
                    self.controller.begin_crop(self.panel)
                self.setCursor(_hand_cursor(True))
                event.accept()
                return
            edge = self._edge_at(event.pos())
            if edge is not None:
                b = self.panel.bounds()
                self._crop_drag = (
                    "edge",
                    edge,
                    _scene_pos(event),
                    (b.x, b.y, b.w, b.h),
                    list(self.panel.polygon),
                    (self.panel.x, self.panel.y, self.panel.w, self.panel.h),
                )
                if self.controller is not None:
                    self.controller.begin_crop(self.panel, resize_handle=edge)
                self.setCursor(_hand_cursor(True))
                event.accept()
                return
        if self.crop_mode and event.button() == Qt.LeftButton:
            vertex = self._vertex_at(event.pos())
            edge = self._edge_at(event.pos())
            if self.panel.locked:
                if vertex is not None or edge is not None or self.panel.photo is None:
                    event.accept()
                    return
                self._crop_drag = ("pan", _scene_pos(event))
                if self.controller is not None:
                    self.controller.begin_photo_pan(self.panel)
                self.setSelected(True)
                event.accept()
                return
            if vertex is not None:
                self._crop_drag = ("vertex", vertex, _scene_pos(event))
                if self.controller is not None:
                    self.controller.begin_crop(self.panel)
                self.setSelected(True)
                self.setCursor(_hand_cursor(True))
                event.accept()
                return
            if edge is not None:
                b = self.panel.bounds()
                self._crop_drag = (
                    "edge",
                    edge,
                    _scene_pos(event),
                    (b.x, b.y, b.w, b.h),
                    list(self.panel.polygon),
                    (self.panel.x, self.panel.y, self.panel.w, self.panel.h),
                )
                if self.controller is not None:
                    self.controller.begin_crop(self.panel, resize_handle=edge)
                self.setSelected(True)
                self.setCursor(_hand_cursor(True))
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
        self._snap_dragging = not self.panel.locked
        if not self.panel.locked:
            self._move_start = (self.pos().x(), self.pos().y())
        super().mousePressEvent(event)
        if not self.panel.locked and self.scene() is not None:
            self.scene().begin_snap_drag(self)

    def mouseMoveEvent(self, event) -> None:
        if self._crop_drag is not None:
            kind, payload, *_ = self._crop_drag
            if kind == "vertex":
                self._move_vertex(payload, event.pos())
            elif kind == "edge":
                self._resize_edge(
                    payload,
                    _scene_pos(event),
                    self._crop_drag[2],
                    self._crop_drag[3],
                    self._crop_drag[4],
                    self._crop_drag[5],
                )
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
        if self._crop_drag is not None:
            kind = self._crop_drag[0]
            self._crop_drag = None
            if self.controller is not None:
                if kind in ("edge", "vertex"):
                    self.controller.commit_crop(self.panel)
                else:
                    self.controller.commit_photo_pan(self.panel)
            self._update_handle_cursor(event.pos())
            event.accept()
            return
        super().mouseReleaseEvent(event)
        self._snap_dragging = False
        self._commit_move()
        if self.scene() is not None:
            self.scene().end_snap_drag()

    def _commit_move(self) -> None:
        """Propaga al modello lo spostamento dell'item dopo il drag."""
        if self._move_start is not None:
            dx = self.pos().x() - self._move_start[0]
            dy = self.pos().y() - self._move_start[1]
            if self.panel.shape == "polygon" and len(self.panel.polygon) >= 3:
                self.panel.polygon = [(x + dx, y + dy) for x, y in self.panel.polygon]
                # Mantieni coerenti anche x/y (e w/h) col bounding box del
                # poligono spostato, così il resto del codice che li legge
                # (anziché bounds()) vede la posizione aggiornata.
                b = self.panel.bounds()
                self.panel.x = b.x
                self.panel.y = b.y
                self.panel.w = b.w
                self.panel.h = b.h
            else:
                self.panel.x += dx
                self.panel.y += dy
            self._move_start = None
            self.sync_from_model()
            if self.controller is not None:
                self.controller.end_drag(self.panel)
            self.update()

    def _move_vertex(self, index: int, local_pos: QPointF) -> None:
        """Sposta un vertice del poligono (posizione **locale** dell'item)."""
        p = self.panel
        if p.shape != "polygon" or not (0 <= index < len(p.polygon)):
            return
        b = p.bounds()
        # Convertiamo da coordinate locali a coordinate di scena usando bounds()
        page_pos = QPointF(local_pos.x() + b.x, local_pos.y() + b.y)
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

    def _resize_edge(
        self,
        edge: str,
        scene_pos: QPointF,
        start: QPointF | None = None,
        initial_bounds: tuple[float, float, float, float] | None = None,
        initial_polygon: list[tuple[float, float]] | None = None,
        initial_model_bounds: tuple[float, float, float, float] | None = None,
    ) -> None:
        """Ridimensiona la vignetta trascinando un lato (con snap sulla scena).

        Il delta è sempre calcolato rispetto alla geometria iniziale del drag:
        così il lato resta agganciato al puntatore senza accumulare il movimento
        già applicato negli eventi precedenti.
        """
        p = self.panel
        b = RectMM(*initial_bounds) if initial_bounds is not None else p.bounds()

        # Per vignette poligonali, usa il movimento dei vertici
        if p.shape == "polygon":
            self._resize_polygon_edge(edge, scene_pos, start, initial_bounds, initial_polygon)
            return

        # delta del lato in millimetri rispetto all'inizio del trascinamento:
        # la geometria cambia a ogni movimento, quindi il riferimento è il punto
        # di pressione del mouse, non il bordo corrente.
        if start is None:
            start = QPointF(
                b.right if edge == "right" else (b.x if edge == "left" else b.center[0]),
                b.bottom if edge == "bottom" else (b.y if edge == "top" else b.center[1]),
            )
        horizontal = edge in ("left", "right")
        initial_edge = b.right if edge == "right" else b.x if edge == "left" else b.bottom if edge == "bottom" else b.y
        requested_edge = initial_edge + (
            scene_pos.x() - start.x() if horizontal else scene_pos.y() - start.y()
        )
        snap_point = QPointF(requested_edge, scene_pos.y()) if horizontal else QPointF(scene_pos.x(), requested_edge)
        if self.scene() is not None and hasattr(self.scene(), "snap_point"):
            pointer_offset = abs((start.x() if horizontal else start.y()) - initial_edge)
            snapped_edge = self.scene().snap_point(
                snap_point,
                exclude=self,
                axes=("x",) if horizontal else ("y",),
                threshold_mm=1.6 + pointer_offset,
            )
            requested_edge = snapped_edge.x() if horizontal else snapped_edge.y()
        delta = requested_edge - initial_edge
        q = p
        model_x, model_y, model_w, model_h = initial_model_bounds or (p.x, p.y, p.w, p.h)
        if edge == "left":
            if model_w - delta < 5.0:
                return
            q.w = model_w - delta
            q.x = model_x + delta
        elif edge == "right":
            q.w = max(5.0, model_w + delta)
        elif edge == "top":
            if model_h - delta < 5.0:
                return
            q.h = model_h - delta
            q.y = model_y + delta
        else:
            q.h = max(5.0, model_h + delta)
        self.sync_from_model()
        if self.controller is not None:
            self.controller.refresh_photo_preview(q, debounce=True)

    def _resize_polygon_edge(
        self,
        edge: str,
        scene_pos: QPointF,
        start: QPointF | None = None,
        initial_bounds: tuple[float, float, float, float] | None = None,
        initial_polygon: list[tuple[float, float]] | None = None,
    ) -> None:
        """Ridimensiona una vignetta poligonale spostando i vertici del lato."""
        p = self.panel
        if p.shape != "polygon" or len(p.polygon) < 3:
            return

        b = RectMM(*initial_bounds) if initial_bounds is not None else p.bounds()
        if start is None:
            start = QPointF(
                b.right if edge == "right" else (b.x if edge == "left" else b.center[0]),
                b.bottom if edge == "bottom" else (b.y if edge == "top" else b.center[1]),
            )

        horizontal = edge in ("left", "right")
        initial_edge = b.right if edge == "right" else b.x if edge == "left" else b.bottom if edge == "bottom" else b.y
        requested_edge = initial_edge + (
            scene_pos.x() - start.x() if horizontal else scene_pos.y() - start.y()
        )
        snap_point = QPointF(requested_edge, scene_pos.y()) if horizontal else QPointF(scene_pos.x(), requested_edge)
        if self.scene() is not None and hasattr(self.scene(), "snap_point"):
            pointer_offset = abs((start.x() if horizontal else start.y()) - initial_edge)
            snapped_edge = self.scene().snap_point(
                snap_point,
                exclude=self,
                axes=("x",) if horizontal else ("y",),
                threshold_mm=1.6 + pointer_offset,
            )
            requested_edge = snapped_edge.x() if horizontal else snapped_edge.y()
        delta = requested_edge - initial_edge
        delta_x = delta if horizontal else 0.0
        delta_y = 0.0 if horizontal else delta

        # Identifica i vertici da spostare basandosi sulla loro posizione relativa nel poligono
        points = list(initial_polygon) if initial_polygon is not None else list(p.polygon)

        # Calcola il centro del poligono
        center_x = sum(px for px, py in points) / len(points)
        center_y = sum(py for px, py in points) / len(points)

        for i, (px, py) in enumerate(points):
            if edge == "left" and px < center_x:
                points[i] = (px + delta_x, py)
            elif edge == "right" and px > center_x:
                points[i] = (px + delta_x, py)
            elif edge == "top" and py < center_y:
                points[i] = (px, py + delta_y)
            elif edge == "bottom" and py > center_y:
                points[i] = (px, py + delta_y)

        p.polygon = points
        self.prepareGeometryChange()
        b = p.bounds()
        self._local_origin = (b.x, b.y)
        self.setPos(b.x, b.y)
        self.update()
        if self.controller is not None:
            self.controller.refresh_photo_preview(p, debounce=True)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        if change == QGraphicsItem.ItemPositionChange and self._snap_dragging and self.scene() is not None:
            return self.scene().snap_item_position(self, value)
        result = super().itemChange(change, value)
        _sync_selection_overlay(self, change)
        return result


# ---------------------------------------------------------------------------
# Fumetto (balloon)
# ---------------------------------------------------------------------------


class BalloonItem(QGraphicsObject):
    """Fumetto: forma, testo, coda trascinabile e **maniglie di ridimensionamento**.

    Interazione (con il fumetto selezionato o semplicemente in hover):

    * trascini il corpo → sposti il fumetto;
    * trascini la maniglia viola sul contorno → riposizioni l'attacco della coda;
    * trascini la **maniglia rotonda bianca/nera sulla punta della coda** → punti
      il personaggio (la coda segue il cursore);
    * trascini una delle **8 maniglie quadrate** sul bordo → ridimensioni
      (lati e angoli, proporzioni libere);
    * doppio click → modifica il testo.
    """

    HANDLE_MM = 2.4      # lato delle maniglie di ridimensionamento (mm)
    TAIL_MM = 3.12       # raggio della maniglia della coda (mm)
    CURVE_MM = 2.64      # raggio della maniglia di curvatura (mm)

    def __init__(self, balloon: Balloon, controller=None) -> None:
        super().__init__()
        self.balloon = balloon
        self.controller = controller
        self.setFlags(
            QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
        self._tail_drag = False
        self._tail_base_drag = False
        self._curve_drag = False
        self._resize_handle: str | None = None
        self._resize_start = QPointF()
        self._resize_bounds: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self._resize_anchor = QPointF()
        self._resize_rotation = 0.0
        self._snap_dragging = False
        self.sync_from_model()

    # -- modello → scena ------------------------------------------------
    def sync_from_model(self) -> None:
        b = self.balloon
        self.prepareGeometryChange()
        self.setPos(b.x, b.y)
        self.setTransform(QTransform())
        self.setVisible(b.visible and (self.controller is None or self.controller.layer_visible("balloons")))
        self.setZValue(self.controller.page.element_z(b) if self.controller else b.z)
        layer_locked = self.controller is not None and self.controller.layer_locked("balloons")
        flags = QGraphicsItem.ItemSendsGeometryChanges
        if not layer_locked:
            flags |= QGraphicsItem.ItemIsSelectable
        if (
            not b.locked
            and not layer_locked
            and (self.controller is None or self.controller.can_move_element(b))
        ):
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        self.update()

    def boundingRect(self) -> QRectF:
        b = self.balloon
        path_bounds = R.balloon_outline_path(b).boundingRect()
        attach_x, attach_y = R.tail_attachment_point(b)
        curve_x, curve_y = R.tail_control_point(b)
        dot_radius = min(b.w, b.h) * 0.11 if b.kind in ("cloud", "dashed") else 0.0
        pad = max(self.HANDLE_MM + 2.0, 9.0, dot_radius + 2.0)
        x0 = min(path_bounds.left(), attach_x, curve_x, b.tail_x) - pad
        y0 = min(path_bounds.top(), attach_y, curve_y, b.tail_y) - pad
        x1 = max(path_bounds.right(), attach_x, curve_x, b.tail_x) + pad
        y1 = max(path_bounds.bottom(), attach_y, curve_y, b.tail_y) + pad
        return QRectF(x0 - b.x, y0 - b.y, x1 - x0, y1 - y0)

    def outline_scene(self) -> QPainterPath:
        """Percorso del fumetto in coordinate di scena (per il disegno e la coda)."""
        path = R.balloon_path(self.balloon)
        return self.transform().map(path)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.translate(-self.pos())
        # Pass preview DPI so balloon image effects work correctly in preview
        from ui.photo_pipeline import PREVIEW_DPI
        R.draw_balloon(painter, self.balloon, dpi=float(PREVIEW_DPI))
        painter.restore()

        if self.balloon.locked:
            _paint_lock_indicator(
                painter,
                self.balloon.w,
                self.balloon.h,
                self.scene(),
                self.balloon.rotation_deg,
            )
        if self.isSelected() and not self.balloon.locked:
            self._paint_handles(painter)

    # -- maniglie -------------------------------------------------------
    def _local_rect(self) -> QRectF:
        b = self.balloon.bounds()
        return QRectF(0.0, 0.0, b.w, b.h)

    def _handle_rects(self) -> dict[str, QRectF]:
        """Le 8 maniglie di ridimensionamento (coordinate locali dell'item)."""
        r = self._local_rect()
        s = self._screen_px(6.0)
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
        s = self._screen_px(7.8)
        return QRectF(c.x() - s, c.y() - s, 2 * s, 2 * s)

    def tail_base_handle_center(self) -> QPointF:
        """Centro della maniglia di attacco della coda, in coordinate locali."""
        x, y = R.tail_attachment_point(self.balloon)
        center = self.balloon.bounds().center
        dx, dy = x - center[0], y - center[1]
        length = math.hypot(dx, dy) or 1.0
        offset = self._screen_px(8.0)
        return QPointF(
            x - self.balloon.x + dx / length * offset,
            y - self.balloon.y + dy / length * offset,
        )

    def tail_base_handle_rect(self) -> QRectF:
        center = self.tail_base_handle_center()
        size = self._screen_px(6.6)
        return QRectF(center.x() - size, center.y() - size, 2 * size, 2 * size)

    def curve_handle_center(self) -> QPointF:
        """Centro della maniglia di curvatura in coordinate locali."""
        b = self.balloon
        mx, my = R.tail_control_point(b)
        return QPointF(mx - b.x, my - b.y)

    def curve_handle_rect(self) -> QRectF:
        c = self.curve_handle_center()
        s = self._screen_px(6.6)
        return QRectF(c.x() - s, c.y() - s, 2 * s, 2 * s)

    def _screen_px(self, px: float) -> float:
        """Converte pixel dello schermo in unità della scena."""
        zoom = 1.0
        if self.scene() is not None and self.scene().views():
            zoom = max(1e-3, self.scene().views()[0].transform().m11())
        return px / zoom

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
        if self.balloon.kind != "caption":
            tail_handles = (
                ("tail_base", self.tail_base_handle_center(), self.tail_base_handle_rect()),
                ("tail", self.tail_handle_center(), self.tail_handle_rect()),
                ("curve", self.curve_handle_center(), self.curve_handle_rect()),
            )
            best_tail: str | None = None
            best_tail_distance = float("inf")
            for name, center, rect in tail_handles:
                distance = (pos - center).manhattanLength()
                if rect.contains(pos) and distance < best_tail_distance:
                    best_tail, best_tail_distance = name, distance
        # si sceglie la maniglia più vicina: evita ambiguità fra angoli e lati
        best: str | None = None
        best_d = float("inf")
        for name, rect in self._handle_rects().items():
            center = rect.center()
            if rect.contains(pos):
                d = (pos - center).manhattanLength()
                if d < best_d:
                    best, best_d = name, d
        if best_tail is not None and (best is None or best_tail_distance < best_d):
            return best_tail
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
        half = 6.0 * px_to_mm          # metà lato ≈ 6 px
        line = 1.2 * px_to_mm          # spessore ≈ 1,2 px
        tail_r = 7.8 * px_to_mm        # raggio maniglia coda ≈ 7,8 px
        pen = QPen(QColor("#1f6feb"), line)
        brush = QBrush(QColor("#ffffff"))
        r = self._local_rect()
        if not _selection_overlay_active(self):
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
        # Maniglia di attacco sul contorno.
        if b.kind != "caption":
            attach_x, attach_y = R.tail_attachment_point(b)
            attach = QPointF(attach_x - b.x, attach_y - b.y)
            base = self.tail_base_handle_center()
            base_r = 6.6 * px_to_mm
            painter.setPen(QPen(QColor("#7c3aed"), line * 1.4))
            painter.setBrush(QColor("#f5f0ff"))
            painter.drawLine(attach, base)
            painter.drawEllipse(base, base_r, base_r)
            painter.drawLine(
                QPointF(base.x() - base_r * 0.6, base.y()),
                QPointF(base.x() + base_r * 0.6, base.y()),
            )
            painter.drawLine(
                QPointF(base.x(), base.y() - base_r * 0.6),
                QPointF(base.x(), base.y() + base_r * 0.6),
            )
        # Maniglia della punta della coda.
        if b.kind != "caption":
            c = self.tail_handle_center()
            painter.setPen(QPen(QColor("#d93a2b"), line * 1.4))
            painter.setBrush(QColor("#fff4f2"))
            painter.drawEllipse(c, tail_r, tail_r)
            painter.drawLine(QPointF(c.x() - tail_r * 0.6, c.y()), QPointF(c.x() + tail_r * 0.6, c.y()))
            painter.drawLine(QPointF(c.x(), c.y() - tail_r * 0.6), QPointF(c.x(), c.y() + tail_r * 0.6))
            # maniglia di curvatura: cerchio verde con punto (solo se il tipo prevede la coda)
            cc = self.curve_handle_center()
            curve_r = 6.6 * px_to_mm
            painter.setPen(QPen(QColor("#2ea043"), line * 1.4))
            painter.setBrush(QColor("#f0fff4"))
            painter.drawEllipse(cc, curve_r, curve_r)
            painter.drawEllipse(cc, curve_r * 0.3, curve_r * 0.3)
        painter.restore()

    # -- interazione ----------------------------------------------------
    def _update_handle_cursor(self, pos: QPointF) -> None:
        handle = self._handle_at(pos) if self.isSelected() else None
        self.setCursor(_hand_cursor() if handle else Qt.ArrowCursor)

    def hoverMoveEvent(self, event) -> None:
        self._update_handle_cursor(event.pos())
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if self.controller is not None and self.controller.layer_locked("balloons"):
            event.ignore()
            return
        if event.button() == Qt.LeftButton and not self.balloon.locked:
            handle = self._handle_at(event.pos()) if self.isSelected() else None
            if handle == "tail_base":
                self._tail_base_drag = True
                if self.controller is not None:
                    self.controller.begin_drag(self.balloon)
                self.setSelected(True)
                self.setCursor(_hand_cursor(True))
                event.accept()
                return
            if handle == "tail":
                self._tail_drag = True
                if self.controller is not None:
                    self.controller.begin_drag(self.balloon)
                self.setSelected(True)
                self.setCursor(_hand_cursor(True))
                event.accept()
                return
            if handle == "curve":
                self._curve_drag = True
                if self.controller is not None:
                    self.controller.begin_drag(self.balloon)
                self.setSelected(True)
                self.setCursor(_hand_cursor(True))
                event.accept()
                return
            if handle is not None:
                self._resize_handle = handle
                self._resize_start = _scene_pos(event)
                b = self.balloon
                self._resize_bounds = (b.x, b.y, b.w, b.h)
                self._resize_rotation = b.rotation_deg
                _, _, w, h = self._resize_bounds
                anchor_x = w if "w" in handle else 0.0 if "e" in handle else w / 2.0
                anchor_y = h if "n" in handle else 0.0 if "s" in handle else h / 2.0
                center = QPointF(w / 2.0, h / 2.0)
                rotation = QTransform()
                rotation.rotate(self._resize_rotation)
                anchor_offset = center + rotation.map(QPointF(anchor_x, anchor_y) - center)
                self._resize_anchor = QPointF(b.x, b.y) + anchor_offset
                if self.controller is not None:
                    self.controller.begin_drag(self.balloon, resize_handle=handle)
                self.setSelected(True)
                self.setCursor(_hand_cursor(True))
                event.accept()
                return
        if self.controller is not None and not self.balloon.locked:
            self.controller.begin_drag(self.balloon)
        self._snap_dragging = not self.balloon.locked
        super().mousePressEvent(event)
        if not self.balloon.locked and self.scene() is not None:
            self.scene().begin_snap_drag(self)

    def mouseMoveEvent(self, event) -> None:
        if self._tail_base_drag:
            sp = _scene_pos(event)
            if abs(self.balloon.rotation_deg) > 0.01:
                c = self.balloon.bounds().center
                t = QTransform()
                t.translate(c[0], c[1])
                t.rotate(-self.balloon.rotation_deg)
                t.translate(-c[0], -c[1])
                sp = t.map(sp)
            self.balloon.tail_base_t = R.tail_attachment_parameter(self.balloon, (sp.x(), sp.y()))
            self.prepareGeometryChange()
            self.update()
            event.accept()
            return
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
        if self._curve_drag:
            sp = _scene_pos(event)
            if abs(self.balloon.rotation_deg) > 0.01:
                c = self.balloon.bounds().center
                t = QTransform()
                t.translate(c[0], c[1])
                t.rotate(-self.balloon.rotation_deg)
                t.translate(-c[0], -c[1])
                sp = t.map(sp)
            b = self.balloon
            bx, by = R.tail_attachment_point(b)
            tx, ty = b.tail_x, b.tail_y
            dx, dy = tx - bx, ty - by
            length = math.hypot(dx, dy)
            if length > 1e-9:
                nx, ny = -dy / length, dx / length
                relative_x, relative_y = sp.x() - bx, sp.y() - by
                b.tail_curve_t = min(1.0, max(0.0, (relative_x * dx + relative_y * dy) / (length * length)))
                lateral = relative_x * nx + relative_y * ny
                b.tail_curve = lateral / (length * 0.175)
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
        """Ridimensiona mantenendo fermo il lato opposto e seguendo il mouse."""
        h = self._resize_handle
        if h is None:
            return
        x0, y0, w0, h0 = self._resize_bounds
        scene_delta = scene_pos - self._resize_start
        inverse_rotation = QTransform()
        inverse_rotation.rotate(-self._resize_rotation)
        local_delta = inverse_rotation.map(scene_delta)
        dx, dy = local_delta.x(), local_delta.y()
        min_w, min_h = 8.0, 6.0
        w, hh = w0, h0
        if "w" in h:
            w = max(min_w, w0 - dx)
        if "e" in h:
            w = max(min_w, w0 + dx)
        if "n" in h:
            hh = max(min_h, h0 - dy)
        if "s" in h:
            hh = max(min_h, h0 + dy)
        b = self.balloon
        self.prepareGeometryChange()
        center = QPointF(w / 2.0, hh / 2.0)
        anchor_x = w if "w" in h else 0.0 if "e" in h else w / 2.0
        anchor_y = hh if "n" in h else 0.0 if "s" in h else hh / 2.0
        rotation = QTransform()
        rotation.rotate(self._resize_rotation)
        anchor_offset = center + rotation.map(QPointF(anchor_x, anchor_y) - center)
        x = self._resize_anchor.x() - anchor_offset.x()
        y = self._resize_anchor.y() - anchor_offset.y()
        b.x, b.y, b.w, b.h = x, y, w, hh
        self.setPos(b.x, b.y)
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        if self.controller is not None and not self.controller.layer_locked("balloons"):
            self.controller.edit_text(self.balloon)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        was_tail = self._tail_drag
        was_tail_base = self._tail_base_drag
        was_curve = self._curve_drag
        was_resize = self._resize_handle is not None
        self._tail_drag = False
        self._tail_base_drag = False
        self._curve_drag = False
        self._resize_handle = None
        if not (was_tail or was_tail_base or was_curve or was_resize):
            try:
                super().mouseReleaseEvent(event)
            except TypeError:
                pass
            self._snap_dragging = False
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
        if was_tail or was_tail_base or was_curve or was_resize:
            self._update_handle_cursor(event.pos())
        if self.controller is not None:
            # in tutti i casi (spostamento, coda, curvatura, ridimensionamento) il comando
            # di undo confronta lo stato salvato in ``begin_drag`` con quello attuale
            self.controller.end_drag(self.balloon)
        if self.scene() is not None:
            self.scene().end_snap_drag()

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        if change == QGraphicsItem.ItemPositionChange and self._snap_dragging and self.scene() is not None:
            value = self.scene().snap_item_position(self, value)
        result = super().itemChange(change, value)
        if change == QGraphicsItem.ItemPositionHasChanged and self.controller is not None:
            self.controller.sync_group_drag_member(self.balloon, value)
        _sync_selection_overlay(self, change)
        return result


# ---------------------------------------------------------------------------
# Testo libero
# ---------------------------------------------------------------------------


class TextBoxItem(QGraphicsObject):
    """Casella di testo libera (onomatopee, note)."""

    def __init__(self, box: TextBox, controller=None) -> None:
        super().__init__()
        self.box = box
        self.controller = controller
        self._snap_dragging = False
        self.setFlags(
            QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.sync_from_model()

    def sync_from_model(self) -> None:
        b = self.box
        self.prepareGeometryChange()
        self.setPos(b.x, b.y)
        self.setVisible(b.visible and (self.controller is None or self.controller.layer_visible("text")))
        self.setZValue(self.controller.page.element_z(b) if self.controller else b.z)
        layer_locked = self.controller is not None and self.controller.layer_locked("text")
        flags = QGraphicsItem.ItemSendsGeometryChanges
        if not layer_locked:
            flags |= QGraphicsItem.ItemIsSelectable
        if (
            not b.locked
            and not layer_locked
            and (self.controller is None or self.controller.can_move_element(b))
        ):
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        self.setTransform(QTransform())
        self.update()

    def boundingRect(self) -> QRectF:
        b = self.box
        pad = 2.0
        bounds = R.textbox_text_bounds(b)
        rect = QRectF(bounds.x - b.x, bounds.y - b.y, bounds.w, bounds.h)
        if b.locked:
            rect = rect.united(QRectF(0.0, 0.0, b.w, b.h))
        return rect.adjusted(-pad, -pad, pad, pad)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.translate(-self.pos())
        R.draw_textbox(painter, self.box)
        painter.restore()
        if self.isSelected() and not _selection_overlay_active(self):
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            pen = QPen(QColor("#1688ff"))
            pen.setWidthF(0.35)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            bounds = R.textbox_text_bounds(self.box)
            painter.drawRect(
                QRectF(
                    bounds.x - self.pos().x(),
                    bounds.y - self.pos().y(),
                    bounds.w,
                    bounds.h,
                )
            )
            painter.restore()
        if self.box.locked:
            _paint_lock_indicator(painter, self.box.w, self.box.h, self.scene())

    def mousePressEvent(self, event) -> None:
        if self.controller is not None and self.controller.layer_locked("text"):
            event.ignore()
            return
        if self.controller is not None and not self.box.locked:
            self.controller.begin_drag(self.box)
        self._snap_dragging = not self.box.locked
        super().mousePressEvent(event)
        if not self.box.locked and self.scene() is not None:
            self.scene().begin_snap_drag(self)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.controller is not None and not self.controller.layer_locked("text"):
            self.controller.edit_text(self.box)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self._snap_dragging = False
        b = self.box
        b.x, b.y = self.pos().x(), self.pos().y()
        self.update()
        if self.controller is not None:
            self.controller.end_drag(b)
        if self.scene() is not None:
            self.scene().end_snap_drag()

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        if change == QGraphicsItem.ItemPositionChange and self._snap_dragging and self.scene() is not None:
            return self.scene().snap_item_position(self, value)
        result = super().itemChange(change, value)
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.box.x, self.box.y = self.pos().x(), self.pos().y()
            self.update()
        _sync_selection_overlay(self, change)
        return result


class StickerItem(QGraphicsObject):
    """Sticker PNG selezionabile e trascinabile sulla pagina."""

    def __init__(self, sticker: Sticker, controller=None) -> None:
        super().__init__()
        self.sticker = sticker
        self.controller = controller
        self._snap_dragging = False
        self.setAcceptHoverEvents(True)
        self.sync_from_model()

    def sync_from_model(self) -> None:
        sticker = self.sticker
        self.prepareGeometryChange()
        self.setPos(sticker.x, sticker.y)
        self.setTransform(QTransform())
        if abs(sticker.rotation_deg) > 0.01:
            transform = QTransform()
            transform.translate(sticker.w / 2.0, sticker.h / 2.0)
            transform.rotate(sticker.rotation_deg)
            transform.translate(-sticker.w / 2.0, -sticker.h / 2.0)
            self.setTransform(transform)
        self.setVisible(
            sticker.visible and (self.controller is None or self.controller.layer_visible("stickers"))
        )
        self.setZValue(self.controller.page.element_z(sticker) if self.controller else sticker.z)
        layer_locked = self.controller is not None and self.controller.layer_locked("stickers")
        flags = QGraphicsItem.ItemSendsGeometryChanges
        if not layer_locked:
            flags |= QGraphicsItem.ItemIsSelectable
        if (
            not sticker.locked
            and not layer_locked
            and (self.controller is None or self.controller.can_move_element(sticker))
        ):
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(0.0, 0.0, self.sticker.w, self.sticker.h)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        from core.stickers import load_sticker_image

        painter.save()
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        image = load_sticker_image(
            self.sticker.image_path,
            self.sticker.color_mode,
            self.sticker.contrast,
            self.sticker.brightness,
        )
        painter.drawImage(QRectF(0.0, 0.0, self.sticker.w, self.sticker.h), image)
        painter.restore()
        if self.sticker.locked:
            _paint_lock_indicator(painter, self.sticker.w, self.sticker.h, self.scene())

    def mousePressEvent(self, event) -> None:
        if self.controller is not None and self.controller.layer_locked("stickers"):
            event.ignore()
            return
        if self.controller is not None and not self.sticker.locked:
            self.controller.begin_drag(self.sticker)
        self._snap_dragging = not self.sticker.locked
        super().mousePressEvent(event)
        if not self.sticker.locked and self.scene() is not None:
            self.scene().begin_snap_drag(self)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self._snap_dragging = False
        self.sticker.x, self.sticker.y = self.pos().x(), self.pos().y()
        if self.controller is not None:
            self.controller.end_drag(self.sticker)
        if self.scene() is not None:
            self.scene().end_snap_drag()

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        if change == QGraphicsItem.ItemPositionChange and self._snap_dragging and self.scene() is not None:
            return self.scene().snap_item_position(self, value)
        result = super().itemChange(change, value)
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.sticker.x, self.sticker.y = self.pos().x(), self.pos().y()
            self.update()
        _sync_selection_overlay(self, change)
        return result


# ---------------------------------------------------------------------------
# Titolo
# ---------------------------------------------------------------------------


class TitleItem(QGraphicsObject):
    """Titolo / testata (banner opzionale) della pagina."""

    def __init__(self, title: TitleStyle, controller=None) -> None:
        super().__init__()
        self.title = title
        self.controller = controller
        self._snap_dragging = False
        self.setFlags(
            QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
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
        self.setZValue(self.controller.page.element_z(t) if self.controller else t.z)
        layer_locked = self.controller is not None and self.controller.layer_locked("title")
        flags = QGraphicsItem.ItemSendsGeometryChanges
        if not layer_locked:
            flags |= QGraphicsItem.ItemIsSelectable
        if not t.locked and not layer_locked and (
            self.controller is None or self.controller.can_move_element(t)
        ):
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        self.update()

    def boundingRect(self) -> QRectF:
        t = self.title
        visual = QRectF(t.x, t.y, t.w, t.h)
        if t.banner:
            visual = visual.united(R.title_banner_path(t).boundingRect())
            visual = visual.adjusted(
                -pt_to_mm(t.banner_border_pt) / 2.0,
                -pt_to_mm(t.banner_border_pt) / 2.0,
                pt_to_mm(t.banner_border_pt) / 2.0,
                pt_to_mm(t.banner_border_pt) / 2.0,
            )
        text_pad = pt_to_mm(t.outline_pt) / 2.0
        if t.shadow and t.text.strip():
            text_pad += abs(t.shadow_offset_mm)
        visual = visual.adjusted(-text_pad, -text_pad, text_pad, text_pad)
        if abs(t.rotation_deg) > 0.01:
            center = QPointF(t.x + t.w / 2.0, t.y + t.h / 2.0)
            rotation = QTransform()
            rotation.translate(center.x(), center.y())
            rotation.rotate(t.rotation_deg)
            rotation.translate(-center.x(), -center.y())
            visual = rotation.mapRect(visual)
        visual = visual.adjusted(-3.0, -3.0, 3.0, 3.0)
        return visual.translated(-self.pos())

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.translate(-self.pos())
        # Pass preview DPI so banner image effects work correctly in preview
        from ui.photo_pipeline import PREVIEW_DPI
        R.draw_title(painter, self.title, float(PREVIEW_DPI))
        painter.restore()
        if self.isSelected() and not _selection_overlay_active(self):
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            pen = QPen(QColor("#1688ff"))
            pen.setWidthF(0.35)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(QRectF(0.0, 0.0, self.title.w, self.title.h))
            painter.restore()
        if self.title.locked:
            _paint_lock_indicator(
                painter,
                self.title.w,
                self.title.h,
                self.scene(),
                self.title.rotation_deg,
            )

    def mousePressEvent(self, event) -> None:
        if self.controller is not None and self.controller.layer_locked("title"):
            event.ignore()
            return
        if self.controller is not None and not self.title.locked:
            self.controller.begin_drag(self.title)
        self._snap_dragging = not self.title.locked
        super().mousePressEvent(event)
        if not self.title.locked and self.scene() is not None:
            self.scene().begin_snap_drag(self)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.controller is not None and not self.controller.layer_locked("title"):
            self.controller.edit_text(self.title)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self._snap_dragging = False
        t = self.title
        t.x, t.y = self.pos().x(), self.pos().y()
        self.update()
        if self.controller is not None:
            self.controller.end_drag(t)
        if self.scene() is not None:
            self.scene().end_snap_drag()

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        if change == QGraphicsItem.ItemPositionChange and self._snap_dragging and self.scene() is not None:
            return self.scene().snap_item_position(self, value)
        result = super().itemChange(change, value)
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.title.x, self.title.y = self.pos().x(), self.pos().y()
            self.update()
        _sync_selection_overlay(self, change)
        return result
