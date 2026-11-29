"""Canvas: QGraphicsView in millimetri con zoom/pan, guide, layout e foto.

Funzioni principali
-------------------
* zoom con rotella (attorno al cursore), pan con tasto centrale/spazio,
  adattamento alla finestra (``Ctrl+0``), zoom 1:1 (``Ctrl+1``)
* anteprima delle foto con proxy a ~110 DPI ed effetti in QThreadPool
* trascinamento di file immagine sul canvas: crea o riempie una vignetta
* template di layout pronti (2×2, 2×3, 3×3, 1 grande + 2, strisce, manga, splash)
* drag&drop file immagine sulla vignetta sotto il cursore
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QGraphicsView, QInputDialog, QMenu

from core import imageio
from core.geometry import RectMM
from models.document import EffectParams, Page, Panel
from ui import photo_pipeline as pp
from ui.items import PanelItem, array_to_pixmap
from ui.scene import PageScene

TEMPLATES: dict[str, str] = {
    "2x2": "2 × 2 (quattro vignette)",
    "2x3": "2 × 3 (sei vignette)",
    "3x3": "3 × 3 (nove vignette)",
    "big_small": "Una grande + due piccole",
    "splash": "Pagina intera (splash)",
}


@dataclass
class TemplateSpec:
    """Una vignetta di un template: geometria normalizzata 0..1 + inclinazione."""

    x0: float
    y0: float
    x1: float
    y1: float
    skew_top: float = 0.0
    skew_bottom: float = 0.0


def template_panels(name: str, content: RectMM, gutter: float) -> list[TemplateSpec]:
    """Geometria delle vignette di un template nell'area utile ``content``."""

    def grid(cols: int, rows: int, shear: float = 0.0) -> list[TemplateSpec]:
        specs: list[TemplateSpec] = []
        for r in range(rows):
            for c in range(cols):
                x0 = c / cols
                x1 = (c + 1) / cols
                y0 = r / rows
                y1 = (r + 1) / rows
                specs.append(TemplateSpec(x0, y0, x1, y1, shear, -shear))
        return specs

    if name == "2x2":
        specs = grid(2, 2)
    elif name == "2x3":
        specs = grid(2, 3)
    elif name == "3x3":
        specs = grid(3, 3)
    elif name == "big_small":
        specs = [TemplateSpec(0, 0, 1, 0.62), TemplateSpec(0, 0.62, 0.5, 1), TemplateSpec(0.5, 0.62, 1, 1)]
    elif name == "strips":
        specs = [
            TemplateSpec(0, 0.0, 1, 0.22),
            TemplateSpec(0, 0.27, 0.5, 0.5),
            TemplateSpec(0.5, 0.27, 1, 0.5),
            TemplateSpec(0, 0.55, 1, 0.78),
            TemplateSpec(0, 0.83, 1, 1.0),
        ]
    elif name == "manga":
        specs = [
            TemplateSpec(0.0, 0.0, 0.48, 0.30, 0.0, 0.06),
            TemplateSpec(0.52, 0.0, 1.0, 0.30, 0.0, -0.05),
            TemplateSpec(0.0, 0.32, 0.62, 0.66, 0.04, 0.0),
            TemplateSpec(0.66, 0.32, 1.0, 0.66),
            TemplateSpec(0.15, 0.68, 1.0, 1.0, -0.05, 0.0),
        ]
    elif name == "splash":
        specs = [TemplateSpec(0.0, 0.0, 1.0, 1.0)]
    else:
        specs = grid(2, 2)

    # Conversione in mm con gutter fra le vignette.
    outer: list[TemplateSpec] = []
    for s in specs:
        outer.append(s)
    w, h = content.w, content.h
    # Il gutter riduce ogni vignetta di metà gutter su ogni lato interno.
    n_cols = len({round(s.x0, 4) for s in specs}) or 1
    n_rows = len({round(s.y0, 4) for s in specs}) or 1
    gx = gutter if n_cols > 1 else 0.0
    gy = gutter if n_rows > 1 else 0.0
    out: list[TemplateSpec] = []
    for s in outer:
        x0 = content.x + s.x0 * w + (gx / 2 if s.x0 > 0 else 0)
        x1 = content.x + s.x1 * w - (gx / 2 if s.x1 < 1 else 0)
        y0 = content.y + s.y0 * h + (gy / 2 if s.y0 > 0 else 0)
        y1 = content.y + s.y1 * h - (gy / 2 if s.y1 < 1 else 0)
        out.append(TemplateSpec(x0 / w, y0 / h, x1 / w, y1 / h, s.skew_top, s.skew_bottom))
    return out


def apply_template(page: Page, name: str) -> None:
    """Sostituisce le vignette della pagina con quelle del template scelto."""
    from models.document import new_id

    s = page.settings
    w, h = s.size()
    content = s.content_rect()
    specs = template_panels(name, content, s.gutter_mm)
    page.panels.clear()
    for i, sp in enumerate(specs):
        x0, y0 = sp.x0 * w, sp.y0 * h
        x1, y1 = sp.x1 * w, sp.y1 * h
        panel = Panel(
            id=new_id("pnl"),
            name=f"Vignetta {i + 1}",
            x=x0,
            y=y0,
            w=x1 - x0,
            h=y1 - y0,
            skew_top_mm=sp.skew_top * (x1 - x0),
            skew_bottom_mm=sp.skew_bottom * (x1 - x0),
            border_pt=2.0,
            z=float(i),
            locked=True,
        )
        if abs(sp.skew_top) > 0 or abs(sp.skew_bottom) > 0:
            # le diagonali sono poligoni inclinati
            from core.geometry import rect_to_polygon, shear_polygon

            panel.set_outline(
                shear_polygon(rect_to_polygon(RectMM(x0, y0, x1 - x0, y1 - y0)), sp.skew_top * 30, sp.skew_bottom * 30)
            )
        page.panels.append(panel)


class EditorView(QGraphicsView):
    """Canvas dell'editor (millimetri)."""

    zoom_changed = Signal(float)  # percentuale di zoom rispetto a 1 mm = 1 px 96 dpi
    cursor_mm_changed = Signal(float, float)
    photo_dropped = Signal(list, QPointF)  # percorsi, punto in mm

    BASE_PX_PER_MM = 96.0 / 25.4  # rifermento "100%" a 96 dpi

    def __init__(self, scene: PageScene, controller=None, parent=None) -> None:
        super().__init__(scene, parent)
        self.controller = controller
        self._panning = False
        self._context_selection_items = ()
        # creazione/trascinamento delle guide personalizzate
        self._dragging_guide = None  # ("v"/"o", indice)
        self._pressing_guide = None
        self._press_pos = QPoint()
        self.guide_mode = False  # "Aggiungi guida" attivo
        self._last_guide_kind = "v"
        self._pan_start = QPoint()
        self._zoom = 1.0
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFrameShape(QGraphicsView.NoFrame)
        # Ritarda fit_page per garantire che la scena sia caricata
        QTimer.singleShot(50, self.fit_page)

    # ------------------------------------------------------------ zoom/pan
    def zoom_percent(self) -> float:
        return self.transform().m11() / self.BASE_PX_PER_MM * 100.0

    def set_zoom(self, factor: float, anchor=None) -> None:
        factor = max(0.02, min(20.0, factor))
        cur = self.transform().m11()
        target = self.BASE_PX_PER_MM * factor
        ratio = target / cur if cur else 1.0
        self.scale(ratio, ratio)
        self.zoom_changed.emit(self.zoom_percent())

    def fit_page(self) -> None:
        """Adatta la pagina (inclusa l'abbondanza) alla finestra."""
        scene = self.scene()
        if scene is None:
            return
        rect = scene.sceneRect().adjusted(1, 1, -1, -1)
        self.fitInView(rect, Qt.KeepAspectRatio)
        self.zoom_changed.emit(self.zoom_percent())

    def zoom_100(self) -> None:
        """1 mm = 1/25.4 pollice a 96 dpi (dimensione reale a schermo)."""
        self.resetTransform()
        self.scale(self.BASE_PX_PER_MM / self.transform().m11(), self.BASE_PX_PER_MM / self.transform().m11())
        self.zoom_changed.emit(self.zoom_percent())

    # ------------------------------------------------------------ eventi
    def set_guide_mode(self, active: bool) -> None:
        """Attiva la modalità "aggiungi guida" (clic sul foglio per crearne una)."""
        self.guide_mode = bool(active)
        self.setCursor(Qt.CrossCursor if self.guide_mode else Qt.ArrowCursor)

    def wheelEvent(self, event) -> None:
        """Rotella = zoom attorno al cursore (Shift+rotella = scorrimento orizzontale)."""
        delta = event.angleDelta().y()
        if delta == 0:
            return
        if event.modifiers() & Qt.ShiftModifier:
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta)
            event.accept()
            return
        factor = 1.15 if delta > 0 else 1 / 1.15
        self.set_zoom(self.transform().m11() / self.BASE_PX_PER_MM * factor)
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self.setDragMode(QGraphicsView.ScrollHandDrag)
            event.accept()
            return
        modifiers = event.modifiers()
        blocked_modifiers = Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier
        if self.controller is not None and not (modifiers & blocked_modifiers):
            distance = 10.0 if modifiers & Qt.ShiftModifier else 1.0
            movement = {
                Qt.Key_Left: (-distance, 0.0),
                Qt.Key_Right: (distance, 0.0),
                Qt.Key_Up: (0.0, -distance),
                Qt.Key_Down: (0.0, distance),
            }.get(event.key())
            if movement is not None and self.controller.nudge_selection(*movement):
                event.accept()
                return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self.setDragMode(QGraphicsView.RubberBandDrag)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.RightButton:
            scene = self.scene()
            self._context_selection_items = tuple(scene.selectedItems()) if scene is not None else ()
        if event.button() == Qt.LeftButton:
            scene = self.scene()
            sp = self.mapToScene(event.pos())
            guide = scene.guide_at(sp) if hasattr(scene, "guide_at") else None
            if self.guide_mode and guide is None:
                kind_label, accepted = QInputDialog.getItem(
                    self,
                    "Inserisci guida",
                    "Orientamento della guida:",
                    ("Verticale", "Orizzontale"),
                    0 if self._last_guide_kind == "v" else 1,
                    False,
                )
                if not accepted:
                    event.accept()
                    return
                kind = "v" if kind_label == "Verticale" else "o"
                self._last_guide_kind = kind
                scene.add_guide(kind, sp.x() if kind == "v" else sp.y())
                guide = (kind, len(scene.guides_x) - 1 if kind == "v" else len(scene.guides_y) - 1)
                self._dragging_guide = guide
                self.setCursor(Qt.SizeHorCursor if kind == "v" else Qt.SizeVerCursor)
                event.accept()
                return
            if guide is not None:
                self._dragging_guide = guide
                self._pressing_guide = guide
                self._press_pos = event.pos()
                self.setCursor(Qt.SizeHorCursor if guide[0] == "v" else Qt.SizeVerCursor)
                event.accept()
                return
        if event.button() == Qt.MiddleButton:
            self._panning = True
            self._pan_start = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        p = self.mapToScene(event.pos())
        self.cursor_mm_changed.emit(p.x(), p.y())
        if self._dragging_guide is not None:
            kind, index = self._dragging_guide
            self.scene().move_guide(kind, index, p.x() if kind == "v" else p.y())
            event.accept()
            return
        if self._panning:
            delta = event.pos() - self._pan_start
            self._pan_start = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging_guide is not None and event.button() == Qt.LeftButton:
            kind, index = self._dragging_guide
            # trascinamento fuori dal foglio = eliminazione della guida
            p = self.mapToScene(event.pos())
            if self.scene().page is not None:
                w, h = self.scene().page.settings.size()
                out = p.x() < -1 or p.x() > w + 1 if kind == "v" else p.y() < -1 or p.y() > h + 1
                if out:
                    self.scene().remove_guide(kind, index)
            self._dragging_guide = None
            self.unsetCursor()
            if self.controller is not None:
                self.controller.status_message.emit("Guida spostata (trascina fuori dal foglio per eliminarla).")
            event.accept()
            return
        if event.button() == Qt.MiddleButton and self._panning:
            self._panning = False
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        scene = self.scene()
        item = self._context_item_at(self.mapToScene(event.pos())) if scene else None
        self._restore_context_selection_for_item(scene, item)
        if self.controller is not None:
            self.controller.populate_context_menu(menu, item)
        menu.exec(event.globalPos())

    def _restore_context_selection_for_item(self, scene, item) -> None:
        selected_before_context = self._context_selection_items
        self._context_selection_items = ()
        if scene is not None and item is not None and item in selected_before_context:
            scene.clearSelection()
            for selected_item in selected_before_context:
                if selected_item.scene() is scene:
                    selected_item.setSelected(True)

    def _context_item_at(self, scene_pos: QPointF):
        """Trova l'elemento contenuto sotto il cursore, ignorando guide e overlay."""
        scene = self.scene()
        if not isinstance(scene, PageScene):
            return None
        content_items = tuple(scene.items_by_id.values())
        candidates = scene.items(scene_pos, Qt.IntersectsItemShape, Qt.DescendingOrder, self.transform())
        for candidate in candidates:
            item = candidate
            while item is not None:
                if any(item is content_item for content_item in content_items):
                    return item
                item = item.parentItem()
        return None

    # ------------------------------------------------------------ drag&drop
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if imageio.is_supported(url.toLocalFile()):
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if imageio.is_supported(u.toLocalFile())]
        if not paths:
            super().dropEvent(event)
            return
        point = self.mapToScene(event.position().toPoint())
        self.photo_dropped.emit(paths, point)
        event.acceptProposedAction()


class PhotoPreviewManager:
    """Gestisce le anteprime delle foto: proxy, effetti in thread, cache.

    Il manager riceve le richieste dal controller (o direttamente dalla scena) e
    quando un effetto è pronto aggiorna la vignetta tramite ``scene``.
    """

    def __init__(self, view: EditorView, scene: PageScene, runner) -> None:
        self.view = view
        self.scene = scene
        self.runner = runner
        self.cache = pp.PhotoCache()
        self._pending: dict[str, str] = {}  # panel_id -> chiave richiesta
        self._raw: dict[str, np.ndarray] = {}
        self._deferred: dict[str, tuple[Panel, str, np.ndarray, EffectParams]] = {}
        self._debounce: QTimer = QTimer()
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._effect_debounce = QTimer()
        self._effect_debounce.setSingleShot(True)
        self._effect_debounce.setInterval(120)
        self._effect_debounce.timeout.connect(self._flush_deferred)

    def request(
        self,
        panel: Panel,
        immediate: bool = False,
        defer_effect: bool = False,
    ) -> None:
        """Chiede l'anteprima della foto di ``panel`` (con effetto).

        L'effetto gira su un proxy leggero (``PREVIEW_DPI``): ``render_dpi`` è
        impostato sui DPI dell'anteprima, così i parametri in pixel restano
        coerenti con l'export a 300/600 DPI. ``defer_effect`` mostra subito
        l'immagine composta e accoda solo l'ultimo effetto dopo una breve pausa.
        """
        if panel.photo is None or not panel.photo.path:
            return
        if not os.path.exists(panel.photo.path):
            item = self.scene.item_for(panel)
            if isinstance(item, PanelItem):
                item.set_error(f"File mancante: {os.path.basename(panel.photo.path)}")
            return
        target = pp.preview_target_px(panel)
        try:
            src = self.cache.get(panel.photo.path, target)
        except imageio.ImageLoadError as exc:
            item = self.scene.item_for(panel)
            if isinstance(item, PanelItem):
                item.set_error(str(exc))
            return
        key = self.cache.key(src.key, (panel.bounds().w, panel.bounds().h), panel.photo.effect, panel.photo)
        self._pending[panel.id] = key
        item = self.scene.item_for(panel)
        if isinstance(item, PanelItem):
            item.set_error(None)
        win_w, win_h = self._window_px(panel, pp.PREVIEW_DPI)
        render_dpi = pp.PREVIEW_DPI
        if defer_effect:
            render_dpi = min(pp.PREVIEW_DPI, 55)
            win_w, win_h = self._window_px(panel, render_dpi)
        composed = pp.render_photo(src.rgb, panel.photo, panel, win_w, win_h, render_dpi)
        self._raw[panel.id] = composed
        if immediate:
            self.scene.update_panel_photo(panel, array_to_pixmap(composed))
        if defer_effect:
            self._deferred[panel.id] = panel
            self._effect_debounce.start()
            return
        effect = EffectParams.from_dict(panel.photo.effect.to_dict())
        effect.render_dpi = float(pp.PREVIEW_DPI)
        self._deferred.pop(panel.id, None)
        if not self._deferred:
            self._effect_debounce.stop()
        self.runner.submit(key, composed, effect)

    def _flush_deferred(self) -> None:
        deferred, self._deferred = self._deferred, {}
        for panel in deferred.values():
            self.request(panel)

    def _window_px(self, panel: Panel, dpi: int) -> tuple[int, int]:
        from core.units import mm_to_px_int

        r = panel.bounds()
        return (max(8, mm_to_px_int(r.w, dpi)), max(8, mm_to_px_int(r.h, dpi)))

    def on_result(self, key: str, result) -> None:
        """Riceve dal thread pool l'immagine con effetto già applicato."""
        page = self.scene.page
        if page is None or result is None:
            return
        for panel_id, pending_key in list(self._pending.items()):
            if pending_key != key:
                continue
            self._pending.pop(panel_id, None)
            panel = next((p for p in page.panels if p.id == panel_id), None)
            if panel is None:
                continue
            pix = array_to_pixmap(result)
            self.scene.update_panel_photo(panel, pix)
            item = self.scene.item_for(panel)
            if isinstance(item, PanelItem):
                item.set_pending(False)

    def invalidate(self, panel: Panel, immediate: bool = False) -> None:
        """Richiede di nuovo l'anteprima (parametri cambiati)."""
        item = self.scene.item_for(panel)
        if isinstance(item, PanelItem):
            item.set_pending(True)
        self.request(panel, immediate=immediate)
