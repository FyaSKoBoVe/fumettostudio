"""Scena dell'editor: pagina in millimetri, guide di stampa, efetti e foto.

La scena ha origine nell'angolo in alto a sinistra del **rifilo** della pagina e
unità = millimetri. Il margine di abbondanza (bleed) vive in coordinate negative;
le guide (bleed, area di sicurezza, margini, griglia) sono disegnate nel
``drawBackground`` e non fanno parte del contenuto esportato.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QGraphicsScene

from core import render as R
from models.document import Balloon, ComicDocument, KineticLines, Page, Panel, Sticker, TextBox
from ui.items import BalloonItem, PanelItem, StickerItem, TextBoxItem, TitleItem, _hand_cursor

TEMPLATE_COLORS = {
    "trim": QColor(0, 0, 0, 90),
    "bleed": QColor(220, 40, 40, 140),
    "safe": QColor(40, 120, 220, 140),
    "margin": QColor(120, 120, 120, 110),
    "grid": QColor(0, 0, 0, 48),
}

PAGE_DIMENSION_GAP_MM = 8.0
PAGE_DIMENSION_LABEL_EXTENT_MM = 8.0
PAGE_DIMENSION_FONT_SIZE_PT = 4.5


class KineticFocusItem(QGraphicsObject):
    """Maniglia temporanea per spostare il fuoco dell'effetto attivo."""

    def __init__(self, scene: PageScene) -> None:
        super().__init__()
        self._scene_ref = scene
        self._panel: Panel | None = None
        self._effect_id: str | None = None
        self._dragging = False
        self.setZValue(100_001.0)
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.setVisible(False)

    def boundingRect(self) -> QRectF:
        return QRectF(-3.0, -3.0, 6.0, 6.0)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(QColor("#ffffff"), 0.45))
        painter.setBrush(QColor("#f04f78"))
        painter.drawEllipse(QRectF(-2.2, -2.2, 4.4, 4.4))
        painter.setPen(QPen(QColor("#20242a"), 0.35))
        painter.drawLine(QPointF(-1.3, 0), QPointF(1.3, 0))
        painter.drawLine(QPointF(0, -1.3), QPointF(0, 1.3))
        painter.restore()

    def sync(self) -> None:
        scene = self._scene_ref
        if scene.controller is None:
            self._panel = None
            self._effect_id = None
            self.setVisible(False)
            return
        panel = scene.controller.selection
        effect = next(
            (item for item in panel.kinetic_lines if item.id == scene.active_kinetic_effect_id),
            None,
        ) if isinstance(panel, Panel) else None
        editable = (
            scene.kinetic_editing
            and effect is not None
            and not panel.locked
            and not scene.controller.layer_locked(panel.layer)
        )
        self._panel = panel if editable else None
        self._effect_id = effect.id if editable else None
        self.setVisible(editable)
        if editable:
            bounds = panel.bounds()
            self.setPos(bounds.x + effect.focus_x * bounds.w, bounds.y + effect.focus_y * bounds.h)
            self.setToolTip("Trascina per spostare il punto focale delle linee")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._panel is not None and self._effect_id:
            self._dragging = True
            event.accept()
            return
        event.ignore()

    def mouseMoveEvent(self, event) -> None:
        if not self._dragging or self._panel is None or self._effect_id is None:
            event.ignore()
            return
        bounds = self._panel.bounds()
        position = event.scenePos()
        focus_x = min(1.0, max(0.0, (position.x() - bounds.x) / max(bounds.w, 1e-9)))
        focus_y = min(1.0, max(0.0, (position.y() - bounds.y) / max(bounds.h, 1e-9)))
        effects = [KineticLines.from_dict(item.to_dict()) for item in self._panel.kinetic_lines]
        for effect in effects:
            if effect.id == self._effect_id:
                effect.focus_x = focus_x
                effect.focus_y = focus_y
                break
        self._scene_ref.controller.set_property(
            self._panel,
            "kinetic_lines",
            effects,
            text="Sposta punto focale",
            merge=True,
        )
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            event.accept()
            return
        event.ignore()


def _page_dimension_label_layout(width: float, height: float) -> tuple[QRectF, QRectF, QPointF]:
    """Rettangoli delle quote e origine della quota verticale in coordinate scena."""
    gap = PAGE_DIMENSION_GAP_MM
    width_rect = QRectF(0, height + gap, width, PAGE_DIMENSION_LABEL_EXTENT_MM)
    height_anchor = QPointF(width + gap, height)
    height_transform = QTransform()
    height_transform.translate(height_anchor.x(), height_anchor.y())
    height_transform.rotate(-90)
    height_rect = height_transform.mapRect(QRectF(0, 0, height, PAGE_DIMENSION_LABEL_EXTENT_MM))
    return width_rect, height_rect, height_anchor


class GuidesItem(QGraphicsItem):
    """Elemento grafico dedicato alle guide personalizzate (sempre ridisegnate).

    Disegnare le guide nel ``drawBackground`` le rendeva invisibili con le
    modalità di aggiornamento della vista che mettono in cache lo sfondo: come
    elemento della scena non hanno questo problema e restano sopra le vignette.
    """

    def __init__(self, scene: PageScene) -> None:
        super().__init__()
        self._scene_ref = scene
        self._bounds = QRectF(-100, -100, 200, 200)
        self.setZValue(50_000.0)
        self.setAcceptedMouseButtons(Qt.NoButton)

    def boundingRect(self) -> QRectF:
        # rettangolo memorizzato: chiedere sceneRect() alla scena farebbe ricadere
        # il calcolo sul boundingRect dell'elemento (ricorsione infinita)
        return self._bounds

    def sync_bounds(self) -> None:
        """Aggiorna l'area dell'elemento (dopo un cambio di formato pagina)."""
        self.prepareGeometryChange()
        self._bounds = QRectF(self._scene_ref.sceneRect())

    def paint(self, painter: QPainter, option, widget=None) -> None:
        sc = self._scene_ref
        if sc.page is None or not sc.show_guides:
            return
        w, h = sc.page.settings.size()
        bleed = sc.page.settings.bleed_mm
        painter.setPen(Qt.NoPen)
        color = QColor(0, 190, 255, 220)
        for gx in sc.guides_x:
            painter.fillRect(QRectF(gx - 0.12, -bleed, 0.24, h + 2 * bleed), color)
        for gy in sc.guides_y:
            painter.fillRect(QRectF(-bleed, gy - 0.12, w + 2 * bleed, 0.24), color)


class GroupSelectionItem(QGraphicsItem):
    """Contorno unico e maniglie di ridimensionamento per un gruppo selezionato."""

    HANDLE_SIZE = 3.2
    HANDLE_HIT_SIZE = 5.0

    def __init__(self, scene: PageScene) -> None:
        super().__init__()
        self._scene_ref = scene
        self._elements: list = []
        self._selection_rect = QRectF()
        self._bounds = QRectF()
        self._active_handle: str | None = None
        self._anchor = QPointF()
        self._initial_width = 0.0
        self._initial_height = 0.0
        self._initial_handle = QPointF()
        self._textbox_resize_size: tuple[float, float] | None = None
        self._can_resize = False
        self.setZValue(100_000.0)
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.setAcceptHoverEvents(True)
        self.setVisible(False)

    def boundingRect(self) -> QRectF:
        return self._bounds

    def _handle_centers(self) -> dict[str, QPointF]:
        rect = self._selection_rect
        return {
            "nw": rect.topLeft(),
            "n": QPointF(rect.center().x(), rect.top()),
            "ne": rect.topRight(),
            "e": QPointF(rect.right(), rect.center().y()),
            "sw": rect.bottomLeft(),
            "s": QPointF(rect.center().x(), rect.bottom()),
            "w": QPointF(rect.left(), rect.center().y()),
            "se": rect.bottomRight(),
        }

    def _handle_rects(self, hit_size: float = HANDLE_SIZE) -> list[QRectF]:
        half = hit_size / 2.0
        return [
            QRectF(center.x() - half, center.y() - half, hit_size, hit_size)
            for center in self._handle_centers().values()
        ]

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        if self.isVisible() and self._can_resize:
            for rect in self._handle_rects(self.HANDLE_HIT_SIZE):
                path.addRect(rect)
        return path

    def sync_bounds(self) -> None:
        """Aggiorna contorno e maniglie in base al gruppo effettivamente selezionato."""
        controller = self._scene_ref.controller
        selected = controller.selected_elements() if controller is not None else []
        elements = selected if controller is not None and not controller.crop_mode else []

        self.prepareGeometryChange()
        self._elements = elements
        self._can_resize = bool(elements) and not any(getattr(element, "locked", False) for element in elements)
        if elements:
            rects: list[tuple[float, float, float, float]] = []
            for element in elements:
                if isinstance(element, TextBox):
                    bounds = R.textbox_text_bounds(element)
                    rects.append((bounds.x, bounds.y, bounds.right, bounds.bottom))
                else:
                    element_bounds = element.bounds()
                    x, y = element_bounds.x, element_bounds.y
                    item = self._scene_ref.item_for(element)
                    if item is not None:
                        x = item.pos().x()
                        y = item.pos().y()
                    rects.append((x, y, x + element_bounds.w, y + element_bounds.h))
            left = min(rect[0] for rect in rects)
            top = min(rect[1] for rect in rects)
            right = max(rect[2] for rect in rects)
            bottom = max(rect[3] for rect in rects)
            self._selection_rect = QRectF(left, top, right - left, bottom - top)
            pad = self.HANDLE_HIT_SIZE / 2.0
            self._bounds = self._selection_rect.adjusted(-pad, -pad, pad, pad)
        else:
            self._selection_rect = QRectF()
            self._bounds = QRectF()
        self.setVisible(bool(elements))
        self.update()

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if not self._elements:
            return
        painter.save()
        pen = QPen(QColor("#168cff"))
        pen.setWidthF(0.35)
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(self._selection_rect)
        if self._can_resize:
            painter.setPen(QPen(QColor("#ffffff"), 0.25))
            painter.setBrush(QColor("#168cff"))
            for rect in self._handle_rects():
                painter.drawRect(rect)
        painter.restore()

    def _handle_at(self, pos: QPointF) -> str | None:
        if not self._can_resize:
            return None
        return next(
            (
                name
                for name, center in self._handle_centers().items()
                if QRectF(
                    center.x() - self.HANDLE_HIT_SIZE / 2.0,
                    center.y() - self.HANDLE_HIT_SIZE / 2.0,
                    self.HANDLE_HIT_SIZE,
                    self.HANDLE_HIT_SIZE,
                ).contains(pos)
            ),
            None,
        )

    def _update_handle_cursor(self, pos: QPointF) -> None:
        self.setCursor(_hand_cursor() if self._handle_at(pos) else Qt.ArrowCursor)

    def hoverMoveEvent(self, event) -> None:
        self._update_handle_cursor(event.pos())
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        if self._active_handle is None:
            self.setCursor(Qt.ArrowCursor)
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton or not self._can_resize:
            event.ignore()
            return
        pos = event.pos()
        self._active_handle = self._handle_at(pos)
        if self._active_handle is None:
            event.ignore()
            return
        opposite = {
            "nw": "se",
            "n": "s",
            "ne": "sw",
            "e": "w",
            "sw": "ne",
            "s": "n",
            "w": "e",
            "se": "nw",
        }[self._active_handle]
        handles = self._handle_centers()
        self._initial_handle = handles[self._active_handle]
        self._anchor = handles[opposite]
        self._initial_width = self._selection_rect.width()
        self._initial_height = self._selection_rect.height()
        self._textbox_resize_size = None
        if len(self._elements) == 1 and isinstance(self._elements[0], TextBox):
            self._textbox_resize_size = (self._elements[0].w, self._elements[0].h)
        self.setCursor(_hand_cursor(True))
        self._scene_ref.controller.begin_group_resize(self._elements)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._active_handle is None or self._initial_width <= 0 or self._initial_height <= 0:
            event.ignore()
            return
        horizontal_sign = -1.0 if self._active_handle in ("nw", "w", "sw") else 1.0
        vertical_sign = -1.0 if self._active_handle in ("nw", "n", "ne") else 1.0
        scale_x = 1.0
        scale_y = 1.0
        position = event.scenePos()
        horizontal = self._active_handle in ("nw", "w", "sw", "ne", "e", "se")
        vertical = self._active_handle in ("nw", "n", "ne", "sw", "s", "se")
        if horizontal or vertical:
            excluded_items = {
                item
                for element in self._elements
                if (item := self._scene_ref.item_for(element)) is not None
            }
            position = self._scene_ref.snap_point(
                position,
                exclude=excluded_items,
                axes=tuple(axis for axis, active in (("x", horizontal), ("y", vertical)) if active),
            )
        if horizontal:
            if self._textbox_resize_size is not None:
                scale_x = max(
                    0.05,
                    1.0
                    + (position.x() - self._initial_handle.x())
                    / (horizontal_sign * max(self._textbox_resize_size[0], 1e-9)),
                )
            else:
                scale_x = max(
                    0.05,
                    (position.x() - self._anchor.x()) / (horizontal_sign * self._initial_width),
                )
        if vertical:
            if self._textbox_resize_size is not None:
                scale_y = max(
                    0.05,
                    1.0
                    + (position.y() - self._initial_handle.y())
                    / (vertical_sign * max(self._textbox_resize_size[1], 1e-9)),
                )
            else:
                scale_y = max(
                    0.05,
                    (position.y() - self._anchor.y()) / (vertical_sign * self._initial_height),
                )
        if (
            self._active_handle in ("nw", "ne", "sw", "se")
            and len(self._elements) == 1
            and isinstance(self._elements[0], Sticker)
        ):
            scale = max((scale_x, scale_y), key=lambda value: abs(value - 1.0))
            scale_x = scale_y = scale
        self._scene_ref.controller.update_group_resize(
            scale_x,
            scale_y,
            self._anchor.x(),
            self._anchor.y(),
        )
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._active_handle is not None:
            self._scene_ref.controller.finish_group_resize()
            self._active_handle = None
            self._textbox_resize_size = None
            self.sync_bounds()
            self._update_handle_cursor(event.pos())
            event.accept()
            return
        event.ignore()


class PageScene(QGraphicsScene):
    """Scena che contiene una sola pagina del documento."""

    selection_details_changed = Signal(object)  # elemento selezionato (o None)

    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.doc: ComicDocument | None = None
        self.page: Page | None = None
        self.items_by_id: dict[str, QGraphicsItem] = {}
        self._snap_drag_state: dict | None = None
        self.show_bleed = True
        self.show_safe = True
        self.show_margins = True
        self.show_grid = True
        # guide personalizzate: posizioni in mm dal rifilo
        self.guides_x: list[float] = []
        self.guides_y: list[float] = []
        self.show_guides = True
        self._drag_guide = None  # ("v" | "o", indice) durante il trascinamento
        self._new_guide_hint = None  # ("v" | "o", valore) mentre si crea una guida
        self._guides_item = GuidesItem(self)
        self._guides_item.sync_bounds()
        self.addItem(self._guides_item)
        self._group_selection_item = GroupSelectionItem(self)
        self.addItem(self._group_selection_item)
        self.kinetic_editing = False
        self.active_kinetic_effect_id: str | None = None
        self._kinetic_focus_item = KineticFocusItem(self)
        self.addItem(self._kinetic_focus_item)
        self._background_image = QImage()
        self._background_source_image = QImage()
        self._background_source_path = ""
        self.grid_mm = 5.0
        self.snap_enabled = True
        self.dark_outside = True
        self.setBackgroundBrush(QBrush(QColor("#2a2d32")))

    # ------------------------------------------------------------------ pagina
    def set_page(self, doc: ComicDocument, page: Page) -> None:
        """Carica una pagina nella scena (creando gli elementi grafici).

        Gli elementi precedenti vengono rimossi uno a uno (``clear``): è
        necessario perché la scena deve restare viva per i segnali di selezione.
        """
        document_changed = self.doc is not doc
        if document_changed:
            self.guides_x.clear()
            self.guides_y.clear()
            self._drag_guide = None
            self._new_guide_hint = None
        self.clearSelection()
        for item in list(self.items()):
            if item in (
                getattr(self, "_guides_item", None),
                getattr(self, "_group_selection_item", None),
                getattr(self, "_kinetic_focus_item", None),
            ):
                continue  # guide e selezione di gruppo restano permanenti nella scena
            self.removeItem(item)
        self.items_by_id.clear()
        self.doc = doc
        self.page = page
        if document_changed:
            self._sync_guides_item()
        self._background_source_path = ""
        self.refresh_background_image()
        w, h = page.settings.size()
        bleed = page.settings.bleed_mm
        # margine attorno al foglio sufficiente per bleed + segni di taglio
        margin = (
            bleed
            + max(PAGE_DIMENSION_GAP_MM + PAGE_DIMENSION_LABEL_EXTENT_MM, page.settings.margin_mm)
            + 2.0
        )
        self.setSceneRect(QRectF(-margin, -margin, w + 2 * margin, h + 2 * margin))
        if hasattr(self, "_guides_item"):
            self._guides_item.sync_bounds()
        if hasattr(self, "_group_selection_item"):
            self._group_selection_item.sync_bounds()
        for panel in page.panels:
            self.add_panel_item(panel)
        for balloon in page.balloons:
            self.add_balloon_item(balloon)
        for box in page.texts:
            self.add_textbox_item(box)
        for sticker in page.stickers:
            self.add_sticker_item(sticker)
        self.add_title_item(page.title)
        self.refresh_from_models()
        self.update()

    def refresh_from_models(self) -> None:
        """Riallinea tutti gli elementi grafici ai modelli (layers, visibilità, z)."""
        for item in self.items():
            if hasattr(item, "sync_from_model"):
                item.sync_from_model()  # type: ignore[attr-defined]
        self._group_selection_item.sync_bounds()
        self._kinetic_focus_item.sync()
        self.update()

    def refresh_background_image(self) -> None:
        """Ricarica l'anteprima dello sfondo applicando i suoi effetti."""
        if self.page is None:
            self._background_image = QImage()
            return
        image_path = self.page.settings.background_image_path
        if image_path != self._background_source_path:
            self._background_source_path = image_path
            self._background_source_image = QImage(image_path) if image_path else QImage()
            if image_path and self._background_source_image.isNull() and self.controller is not None:
                self.controller.status_message.emit(
                    f"Impossibile caricare l'immagine di sfondo: {image_path}"
                )
        image = self._background_source_image
        if not image.isNull():
            from core.render import apply_background_image_effect
            from ui.photo_pipeline import PREVIEW_DPI

            image = apply_background_image_effect(
                image, self.page.settings, float(PREVIEW_DPI)
            )
        self._background_image = image
        self.update()

    def set_kinetic_editing(self, active: bool) -> None:
        self.kinetic_editing = bool(active)
        self.sync_kinetic_focus()

    def set_active_kinetic_effect(self, effect_id: str | None) -> None:
        self.active_kinetic_effect_id = effect_id
        self.sync_kinetic_focus()

    def sync_kinetic_focus(self) -> None:
        self._kinetic_focus_item.sync()

    def _register(self, element_id: str, item: QGraphicsItem) -> None:
        self.items_by_id[element_id] = item
        self.addItem(item)

    def add_panel_item(self, panel: Panel) -> PanelItem:
        item = PanelItem(panel, self.controller)
        self._register(panel.id, item)
        return item

    def add_balloon_item(self, balloon: Balloon) -> BalloonItem:
        item = BalloonItem(balloon, self.controller)
        self._register(balloon.id, item)
        return item

    def add_textbox_item(self, box: TextBox) -> TextBoxItem:
        item = TextBoxItem(box, self.controller)
        self._register(box.id, item)
        return item

    def add_sticker_item(self, sticker: Sticker) -> StickerItem:
        item = StickerItem(sticker, self.controller)
        self._register(sticker.id, item)
        return item

    def add_title_item(self, title) -> TitleItem:
        item = TitleItem(title, self.controller)
        self._register(f"title:{id(title)}", item)
        return item

    def remove_element(self, element) -> None:
        """Toglie un elemento dalla scena (non dal modello)."""
        key = self._key_for(element)
        item = self.items_by_id.pop(key, None)
        if item is not None:
            dirty_rect = item.sceneBoundingRect()
            self.removeItem(item)
            self.invalidate(dirty_rect, QGraphicsScene.AllLayers)
            self.update(dirty_rect)
            view = getattr(self.controller, "view", None)
            if view is not None:
                view.viewport().update()

    def item_for(self, element) -> QGraphicsItem | None:
        return self.items_by_id.get(self._key_for(element))

    def _key_for(self, element) -> str:
        for attr in ("id",):
            val = getattr(element, attr, None)
            if val:
                return val
        return f"title:{id(element)}"

    # ------------------------------------------------------------------ sfondo
    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.fillRect(rect, self.backgroundBrush())
        if self.page is None:
            return
        s = self.page.settings
        w, h = s.size()
        bleed = s.bleed_mm
        painter.setRenderHint(QPainter.Antialiasing, True)

        # foglio con bleed
        paper = QColor("#ffffff") if s.paper != "color" else QColor(s.paper_color)
        if s.paper == "aged":
            paper = QColor("#f3e7c7")
        painter.setPen(Qt.NoPen)
        painter.setBrush(paper)
        painter.drawRect(QRectF(-bleed, -bleed, w + 2 * bleed, h + 2 * bleed))
        if not self._background_image.isNull():
            painter.save()
            painter.setClipRect(QRectF(0, 0, w, h))
            painter.drawImage(QRectF(0, 0, w, h), self._background_image)
            painter.restore()

        # ombra/ritaglio: annerisce fuori dal bleed
        if self.dark_outside:
            outside = QColor(0, 0, 0, 40)
            painter.setBrush(outside)
            frame = QRectF(-bleed, -bleed, w + 2 * bleed, h + 2 * bleed)
            painter.drawRect(QRectF(rect.left(), rect.top(), frame.left() - rect.left(), rect.height()))
            painter.drawRect(QRectF(frame.right(), rect.top(), rect.right() - frame.right(), rect.height()))
            painter.drawRect(QRectF(frame.left(), rect.top(), frame.width(), frame.top() - rect.top()))
            painter.drawRect(QRectF(frame.left(), frame.bottom(), frame.width(), rect.bottom() - frame.bottom()))

        # griglia
        if self.show_grid:
            pen = QPen(TEMPLATE_COLORS["grid"])
            pen.setWidthF(0.1)
            painter.setPen(pen)
            step = self.grid_mm
            x = 0.0
            while x <= w + 1e-6:
                painter.drawLine(QPointF(x, 0), QPointF(x, h))
                x += step
            y = 0.0
            while y <= h + 1e-6:
                painter.drawLine(QPointF(0, y), QPointF(w, y))
                y += step

        # guide
        if self.show_margins:
            pen = QPen(TEMPLATE_COLORS["margin"])
            pen.setWidthF(0.15)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            m = s.margin_mm
            painter.drawRect(QRectF(m, m, w - 2 * m, h - 2 * m))
        if self.show_safe:
            pen = QPen(TEMPLATE_COLORS["safe"])
            pen.setWidthF(0.25)
            pen.setStyle(Qt.DashDotLine)
            painter.setPen(pen)
            safe = s.safe_rect()
            painter.drawRect(QRectF(safe.x, safe.y, safe.w, safe.h))
        if self.show_bleed:
            pen = QPen(TEMPLATE_COLORS["bleed"])
            pen.setWidthF(0.3)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(QRectF(-bleed, -bleed, w + 2 * bleed, h + 2 * bleed))

        if self._new_guide_hint is not None:
            kind, value = self._new_guide_hint
            pen = QPen(QColor(255, 120, 0, 220))
            pen.setWidthF(0.3)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            if kind == "v":
                painter.drawLine(QPointF(value, -bleed), QPointF(value, h + bleed))
            else:
                painter.drawLine(QPointF(-bleed, value), QPointF(w + bleed, value))

        # linee di rifilo
        pen = QPen(QColor(255, 255, 255, 200))
        pen.setWidthF(0.8)
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.drawRect(QRectF(0, 0, w, h))

        # etichette dimensioni pagina sui bordi
        painter.setPen(QColor(180, 180, 180))
        font = QFont()
        font.setPointSizeF(PAGE_DIMENSION_FONT_SIZE_PT)
        font.setBold(True)
        painter.setFont(font)

        # larghezza in basso
        width_text = f"{w:.1f} mm"
        width_rect, _height_rect, height_anchor = _page_dimension_label_layout(w, h)
        painter.drawText(width_rect, Qt.AlignCenter, width_text)

        # altezza a destra
        height_text = f"{h:.1f} mm"
        painter.save()
        painter.translate(height_anchor)
        painter.rotate(-90)
        painter.drawText(QRectF(0, 0, h, PAGE_DIMENSION_LABEL_EXTENT_MM), Qt.AlignCenter, height_text)
        painter.restore()

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        """Evidenzia il foglio quando non è selezionato un elemento."""
        super().drawForeground(painter, rect)
        if self.page is None or self.selectedItems():
            return
        width, height = self.page.settings.size()
        painter.save()
        transform = painter.worldTransform()
        inset_x = 1.0 / abs(transform.m11())
        inset_y = 1.0 / abs(transform.m22())
        pen = QPen(QColor("#168cff"))
        pen.setWidthF(1.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(QRectF(inset_x, inset_y, width - 2 * inset_x, height - 2 * inset_y))
        painter.restore()

    # ------------------------------------------------------------------ guide
    GUIDE_TOL_MM = 1.2

    def _sync_guides_item(self) -> None:
        """Aggiorna l'elemento grafico delle guide (dopo ogni modifica)."""
        self._guides_item.update()

    def set_guides_visible(self, visible: bool) -> None:
        """Mostra/nasconde le guide personalizzate."""
        self.show_guides = bool(visible)
        self._sync_guides_item()

    def guide_at(self, point: QPointF) -> tuple[str, int] | None:
        """Guida personalizzata vicina al punto (``("v", i)`` o ``("o", i)``)."""
        if not self.show_guides:
            return None
        for i, gx in enumerate(self.guides_x):
            if abs(point.x() - gx) <= self.GUIDE_TOL_MM:
                return ("v", i)
        for i, gy in enumerate(self.guides_y):
            if abs(point.y() - gy) <= self.GUIDE_TOL_MM:
                return ("o", i)
        return None

    def _snap_guide_value(self, kind: str, value: float, index: int | None = None) -> float:
        if self.page is None:
            return value
        limit = self.page.settings.size()[0 if kind == "v" else 1]
        value = max(0.0, min(limit, value))
        if not self.snap_enabled:
            return round(value, 2)

        candidates_x, candidates_y = self._snap_candidates(
            exclude_guide=(kind, index) if index is not None else None
        )
        candidates = candidates_x if kind == "v" else candidates_y
        if self.show_grid and self.grid_mm > 0:
            candidates.append(round(value / self.grid_mm) * self.grid_mm)
        nearest = min(candidates, key=lambda candidate: abs(value - candidate), default=value)
        if abs(value - nearest) < 1.6:
            value = nearest
        return round(max(0.0, min(limit, value)), 2)

    def add_guide(self, kind: str, value: float) -> None:
        """Aggiunge una guida verticale (``v``) o orizzontale (``o``) in mm.

        Le guide vivono in un elemento grafico dedicato (``self._guides_item``):
        così il canvas le ridisegna sempre, mentre il ``drawBackground`` può
        essere messo in cache dalla vista (``BoundingRectViewportUpdate``).
        """
        if self.page is None:
            return
        (self.guides_x if kind == "v" else self.guides_y).append(self._snap_guide_value(kind, value))
        self._sync_guides_item()

    def remove_guide(self, kind: str, index: int) -> None:
        """Elimina una guida personalizzata."""
        target = self.guides_x if kind == "v" else self.guides_y
        if 0 <= index < len(target):
            target.pop(index)
            self._sync_guides_item()

    def move_guide(self, kind: str, index: int, value: float) -> None:
        """Sposta una guida (con snap a griglia, guide, bordi e oggetti)."""
        target = self.guides_x if kind == "v" else self.guides_y
        if not 0 <= index < len(target):
            return
        target[index] = self._snap_guide_value(kind, value, index)
        self._sync_guides_item()

    def clear_guides(self) -> None:
        """Toglie tutte le guide personalizzate."""
        self.guides_x.clear()
        self.guides_y.clear()
        self._sync_guides_item()

    # ------------------------------------------------------------------ selezione
    def select_all(self, kinds: tuple[str, ...] = ("panels", "balloons", "text")) -> int:
        """Seleziona tutti gli elementi dei livelli indicati (non bloccati).

        Returns:
            Numero di elementi selezionati.
        """
        if self.page is None:
            return 0
        self.clearSelection()
        count = 0
        page = self.page
        collections = {"panels": page.panels, "balloons": page.balloons, "text": page.texts}
        for kind in kinds:
            if not page.layer_visible(kind) or page.layer_locked(kind):
                continue
            for element in collections.get(kind, []):
                item = self.item_for(element)
                if item is not None and getattr(element, "visible", True) and not getattr(element, "locked", False):
                    item.setSelected(True)
                    count += 1
        return count

    # ------------------------------------------------------------------ snap
    def snap_point(
        self,
        point: QPointF,
        exclude=None,
        axes: tuple[str, ...] = ("x", "y"),
        threshold_mm: float = 1.6,
    ) -> QPointF:
        """Aggancia un punto a guide, bordi, oggetti o griglia più vicini.

        Args:
            point: posizione del cursore in mm.
            exclude: elemento da ignorare (quello in movimento).
            axes: assi da agganciare (es. ``("x",)`` quando si trascina un lato
                orizzontale e la coordinata Y non deve muoversi).
        """
        if not self.snap_enabled or self.page is None:
            return point
        best = QPointF(point)
        candidates_x, candidates_y = self._snap_candidates(exclude)
        if self.show_grid and self.grid_mm > 0:
            candidates_x.append(round(point.x() / self.grid_mm) * self.grid_mm)
            candidates_y.append(round(point.y() / self.grid_mm) * self.grid_mm)
        if "x" in axes:
            nearest_x = min(candidates_x, key=lambda candidate: abs(point.x() - candidate))
            if abs(point.x() - nearest_x) < threshold_mm:
                best.setX(nearest_x)
        if "y" in axes:
            nearest_y = min(candidates_y, key=lambda candidate: abs(point.y() - candidate))
            if abs(point.y() - nearest_y) < threshold_mm:
                best.setY(nearest_y)
        return best

    def snap_item_position(self, item: QGraphicsItem, position: QPointF) -> QPointF:
        """Aggancia spigoli e centro dell'elemento mentre viene trascinato."""
        if not self.snap_enabled or self.page is None:
            return position
        threshold = 1.6
        state = self._snap_drag_state
        if state is not None and id(item) in state["members"]:
            start_positions = state["positions"]
            start_position = start_positions[id(item)]
            delta = position - start_position
            start_rects = state["rects"]
            left = min(rect.left() for rect in start_rects.values())
            top = min(rect.top() for rect in start_rects.values())
            right = max(rect.right() for rect in start_rects.values())
            bottom = max(rect.bottom() for rect in start_rects.values())
            group_rect = QRectF(left + delta.x(), top + delta.y(), right - left, bottom - top)
            anchors_x = (group_rect.left(), group_rect.center().x(), group_rect.right())
            anchors_y = (group_rect.top(), group_rect.center().y(), group_rect.bottom())
            candidates_x, candidates_y = self._snap_candidates(state["items"])
            if self.show_grid and self.grid_mm > 0:
                candidates_x.extend(round(anchor / self.grid_mm) * self.grid_mm for anchor in anchors_x)
                candidates_y.extend(round(anchor / self.grid_mm) * self.grid_mm for anchor in anchors_y)
            correction_x = self._nearest_snap_correction(anchors_x, candidates_x, threshold)
            correction_y = self._nearest_snap_correction(anchors_y, candidates_y, threshold)
            return QPointF(position.x() + correction_x, position.y() + correction_y)

        element = next(
            (getattr(item, name) for name in ("panel", "balloon", "box", "title") if hasattr(item, name)),
            None,
        )
        if isinstance(element, Panel):
            model_bounds = element.bounds()
            width, height = model_bounds.w, model_bounds.h
        else:
            width = float(getattr(element, "w", 0.0))
            height = float(getattr(element, "h", 0.0))
        bounds = item.mapToScene(QRectF(0.0, 0.0, width, height)).boundingRect()
        delta = position - item.pos()
        anchors_x = (bounds.left() + delta.x(), bounds.center().x() + delta.x(), bounds.right() + delta.x())
        anchors_y = (bounds.top() + delta.y(), bounds.center().y() + delta.y(), bounds.bottom() + delta.y())
        candidates_x, candidates_y = self._snap_candidates(item)
        if self.show_grid and self.grid_mm > 0:
            candidates_x.extend(round(anchor / self.grid_mm) * self.grid_mm for anchor in anchors_x)
            candidates_y.extend(round(anchor / self.grid_mm) * self.grid_mm for anchor in anchors_y)
        correction_x = self._nearest_snap_correction(anchors_x, candidates_x, threshold)
        correction_y = self._nearest_snap_correction(anchors_y, candidates_y, threshold)
        return QPointF(position.x() + correction_x, position.y() + correction_y)

    def begin_snap_drag(self, pressed_item: QGraphicsItem) -> None:
        """Memorizza i limiti iniziali dei selezionati per uno snap di gruppo rigido."""
        selected_items = [
            item
            for item in self.selectedItems()
            if item.flags() & QGraphicsItem.ItemIsMovable
            and any(hasattr(item, name) for name in ("panel", "balloon", "box", "title"))
        ]
        if pressed_item not in selected_items:
            selected_items.append(pressed_item)

        positions: dict[int, QPointF] = {}
        rects: dict[int, QRectF] = {}
        for item in selected_items:
            element = next(
                getattr(item, name) for name in ("panel", "balloon", "box", "title") if hasattr(item, name)
            )
            bounds = element.bounds() if isinstance(element, Panel) else element
            width = bounds.w if isinstance(element, Panel) else float(getattr(element, "w", 0.0))
            height = bounds.h if isinstance(element, Panel) else float(getattr(element, "h", 0.0))
            positions[id(item)] = QPointF(item.pos())
            rects[id(item)] = item.mapToScene(QRectF(0.0, 0.0, width, height)).boundingRect()
            if hasattr(item, "_snap_dragging"):
                item._snap_dragging = True

        self._snap_drag_state = {
            "items": set(selected_items),
            "members": set(positions),
            "positions": positions,
            "rects": rects,
        }

    def end_snap_drag(self) -> None:
        """Disattiva lo snap condiviso al rilascio del mouse."""
        state = self._snap_drag_state
        self._snap_drag_state = None
        if state is not None:
            for item in state["items"]:
                if hasattr(item, "_snap_dragging"):
                    item._snap_dragging = False

    @staticmethod
    def _nearest_snap_correction(anchors: tuple[float, ...], candidates: list[float], threshold: float) -> float:
        corrections = (candidate - anchor for anchor in anchors for candidate in candidates)
        nearest = min(corrections, key=abs, default=0.0)
        return nearest if abs(nearest) < threshold else 0.0

    def _snap_candidates(
        self,
        exclude=None,
        exclude_guide: tuple[str, int | None] | None = None,
    ) -> tuple[list[float], list[float]]:
        """Coordinate di guide e bordi che possono ricevere l'aggancio."""
        if self.page is None:
            return [], []
        candidates_x = [0.0, self.page.settings.size()[0]]
        candidates_y = [0.0, self.page.settings.size()[1]]
        content = self.page.settings.content_rect()
        candidates_x += [content.x, content.right]
        candidates_y += [content.y, content.bottom]
        safe = self.page.settings.safe_rect()
        candidates_x += [safe.x, safe.right]
        candidates_y += [safe.y, safe.bottom]
        if self.show_guides:
            candidates_x.extend(
                coordinate
                for index, coordinate in enumerate(self.guides_x)
                if exclude_guide != ("v", index)
            )
            candidates_y.extend(
                coordinate
                for index, coordinate in enumerate(self.guides_y)
                if exclude_guide != ("o", index)
            )
        excluded_items = exclude if isinstance(exclude, set) else {exclude}
        for item in self.items_by_id.values():
            if item in excluded_items or not item.isVisible():
                continue
            r = item.sceneBoundingRect()
            candidates_x += [r.left(), r.right()]
            candidates_y += [r.top(), r.bottom()]
        return candidates_x, candidates_y

    # ------------------------------------------------------------------ foto
    def update_panel_photo(self, panel: Panel, pixmap: QPixmap | None) -> None:
        """Aggiorna la foto visualizzata in una vignetta."""
        item = self.item_for(panel)
        if isinstance(item, PanelItem):
            item.set_photo_pixmap(pixmap)
