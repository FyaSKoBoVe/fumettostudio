"""Pannello pagine (miniature, ordine) e pannello livelli (visibilità, blocco, ordine)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from models.document import LAYER_KINDS, LAYER_ORDER, ComicDocument, Page


def page_thumbnail(page: Page, width: int = 120) -> QPixmap:
    """Miniatura schematica della pagina (formato + vignette + titolo)."""
    w_mm, h_mm = page.settings.size()
    h = int(width * h_mm / max(1.0, w_mm))
    img = QImage(width, h, QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    scale = width / w_mm
    p.setPen(QPen(QColor("#9a9a9a"), 1))
    p.drawRect(0, 0, width - 1, h - 1)
    # disegno dei poligoni delle vignette
    for panel in page.panels:
        if not panel.visible:
            continue
        poly = QPolygonF([QPointF(x * scale, y * scale) for x, y in panel.outline()])
        if panel.photo is not None:
            p.setBrush(QColor(200 + (hash(panel.id) % 40), 190, 190))
        else:
            p.setBrush(QColor("#e8e8e8"))
        p.setPen(QPen(QColor("#3c3c3c"), 1))
        p.drawPolygon(poly)
    for balloon in page.balloons:
        if balloon.visible:
            p.setBrush(QColor("#ffffff"))
            p.setPen(QPen(QColor("#666666"), 1))
            p.drawEllipse(
                int(balloon.x * scale),
                int(balloon.y * scale),
                max(3, int(balloon.w * scale)),
                max(3, int(balloon.h * scale)),
            )
    if page.title.enabled:
        p.setBrush(QColor("#ffd400"))
        p.setPen(Qt.NoPen)
        p.drawRect(
            int(page.title.x * scale),
            int(page.title.y * scale),
            int(page.title.w * scale),
            max(2, int(page.title.h * scale)),
        )
    p.end()
    return QPixmap.fromImage(img)


class PagesPanel(QWidget):
    """Elenco delle pagine con miniature e strumenti (aggiungi/duplica/elimina/riordina)."""

    page_selected = Signal(int)
    changed = Signal()

    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        head = QLabel("Pagine")
        f = head.font()
        f.setBold(True)
        head.setFont(f)
        lay.addWidget(head)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(96, 136))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Snap)
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setSpacing(4)
        self.list.currentRowChanged.connect(self._on_row)
        self.list.model().rowsMoved.connect(self._on_moved)
        lay.addWidget(self.list, 1)
        tools = QHBoxLayout()
        for text, tip, slot in (
            ("+", "Aggiungi pagina", self.add_page),
            ("⧉", "Duplica pagina", self.duplicate_page),
            ("−", "Elimina pagina", self.delete_page),
        ):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            tools.addWidget(b)
        tools.addStretch(1)
        lay.addLayout(tools)

    def refresh(self, keep_index: int | None = None) -> None:
        """Ricostruisce l'elenco delle pagine dalle miniature."""
        doc: ComicDocument = self.controller.doc
        idx = keep_index if keep_index is not None else self.controller.page_index
        blocked = self.list.blockSignals(True)
        self.list.clear()
        for i, page in enumerate(doc.pages):
            item = QListWidgetItem(QIcon(page_thumbnail(page)), page.name or f"Pagina {i + 1}")
            item.setData(Qt.UserRole, page.id)
            self.list.addItem(item)
        if doc.pages:
            self.list.setCurrentRow(max(0, min(idx, len(doc.pages) - 1)))
        self.list.blockSignals(blocked)

    def _on_row(self, row: int) -> None:
        if row < 0:
            return
        self.controller.load_page(row)

    def _on_moved(self, *args) -> None:
        """Riordino con drag&drop: riallinea l'ordine delle pagine nel documento."""
        ids = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]
        doc = self.controller.doc
        by_id = {p.id: p for p in doc.pages}
        doc.pages = [by_id[i] for i in ids if i in by_id]
        self.changed.emit()
        self.controller.pages_reordered()

    def add_page(self) -> None:
        self.controller.add_page()
        self.refresh(len(self.controller.doc.pages) - 1)

    def duplicate_page(self) -> None:
        self.controller.duplicate_page(self.controller.page_index)
        self.refresh(self.controller.page_index + 1)

    def delete_page(self) -> None:
        if len(self.controller.doc.pages) <= 1:
            return
        self.controller.delete_page(self.controller.page_index)
        self.refresh(self.controller.page_index)


class LayersPanel(QWidget):
    """Livelli (dal fondo alla superficie) con visibilità e blocco."""

    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._building = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)
        head = QLabel("Livelli")
        f = head.font()
        f.setBold(True)
        head.setFont(f)
        lay.addWidget(head)
        self.rows: dict[str, tuple[QCheckBox, QCheckBox]] = {}
        columns = QWidget()
        columns_layout = QHBoxLayout(columns)
        columns_layout.setContentsMargins(2, 0, 2, 0)
        columns_layout.setSpacing(0)
        for text in ("Visualizza", "Blocca"):
            column_label = QLabel(text)
            column_label.setAlignment(Qt.AlignCenter)
            column_label.setFixedWidth(64)
            font = column_label.font()
            font.setPointSize(max(7, font.pointSize() - 1))
            font.setBold(True)
            column_label.setFont(font)
            columns_layout.addWidget(column_label)
        columns_layout.addWidget(QLabel("Livello"), 1)
        lay.addWidget(columns)
        self.order = QVBoxLayout()
        self.order.setSpacing(1)
        lay.addLayout(self.order)
        tools = QHBoxLayout()
        up = QToolButton()
        up.setText("▲")
        up.setToolTip("Porta il livello della selezione sopra")
        up.clicked.connect(lambda: self._move_selected(1))
        down = QToolButton()
        down.setText("▼")
        down.setToolTip("Porta il livello della selezione sotto")
        down.clicked.connect(lambda: self._move_selected(-1))
        tools.addWidget(up)
        tools.addWidget(down)
        tools.addStretch(1)
        lay.addLayout(tools)
        lay.addStretch(1)
        controller.layers_changed.connect(self.rebuild)
        self.rebuild()

    def rebuild(self) -> None:
        """Ricrea le righe dei livelli nell'ordine corrente della pagina."""
        self._building = True
        while self.order.count():
            item = self.order.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                lay = item.layout()
                while lay.count():
                    it = lay.takeAt(0)
                    if it.widget():
                        it.widget().deleteLater()
        page = self.controller.page
        layers = list(page.layers)
        for layer in reversed(layers):  # superficie in alto
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(2, 1, 2, 1)
            vis = QCheckBox()
            vis.setChecked(layer.visible)
            vis.setAccessibleName(f"Visibilità: {LAYER_KINDS.get(layer.kind, layer.name)}")
            vis.setToolTip(f"Mostra o nasconde il livello «{LAYER_KINDS.get(layer.kind, layer.name)}»")
            vis.toggled.connect(lambda v, k=layer.kind: self.controller.set_layer_visibility(k, v))
            lock = QCheckBox()
            lock.setChecked(layer.locked)
            lock.setAccessibleName(f"Blocco: {LAYER_KINDS.get(layer.kind, layer.name)}")
            lock.setToolTip(f"Blocca o sblocca il livello «{LAYER_KINDS.get(layer.kind, layer.name)}»")
            lock.toggled.connect(lambda v, k=layer.kind: self.controller.set_layer_locked(k, v))
            label = QLabel(LAYER_KINDS.get(layer.kind, layer.name))
            label.setToolTip(layer.kind)

            for checkbox in (vis, lock):
                column = QWidget()
                column.setFixedWidth(64)
                column_layout = QHBoxLayout(column)
                column_layout.setContentsMargins(0, 0, 0, 0)
                column_layout.addWidget(checkbox, 0, Qt.AlignCenter)
                h.addWidget(column)
            h.addWidget(label, 1)
            self.order.addWidget(row)
        self._building = False

    def _move_selected(self, delta: int) -> None:
        el = self.controller.selection
        kind = None
        for k in ("panels", "balloons", "text", "stickers", "title"):
            page = self.controller.page
            coll = {"panels": page.panels, "balloons": page.balloons, "text": page.texts, "stickers": page.stickers}.get(k, [])
            if el is not None and (el in coll or (k == "title" and el is page.title)):
                kind = k
        if kind:
            self.controller.move_layer(kind, delta)
