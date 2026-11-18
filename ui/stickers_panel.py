"""Galleria degli sticker inclusi nell'applicazione."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QComboBox, QListView, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from core.stickers import STICKER_SHEETS, load_sticker_image, sticker_paths
from models.document import Sticker


class StickersPanel(QWidget):
    """Selezione del foglio sticker e inserimento con doppio clic."""

    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.sheet_combo = QComboBox(self)
        self.sheet_combo.setObjectName("sticker_sheet_combo")
        for sheet_name in STICKER_SHEETS:
            self.sheet_combo.addItem(sheet_name, sheet_name)
        self.sheet_combo.currentIndexChanged.connect(self._load_sheet)
        layout.addWidget(self.sheet_combo)

        self.sticker_list = QListWidget(self)
        self.sticker_list.setObjectName("sticker_preview_list")
        self.sticker_list.setViewMode(QListView.IconMode)
        self.sticker_list.setResizeMode(QListView.Adjust)
        self.sticker_list.setMovement(QListView.Static)
        self.sticker_list.setIconSize(QSize(88, 68))
        self.sticker_list.setGridSize(QSize(112, 96))
        self.sticker_list.itemDoubleClicked.connect(self._insert_sticker)
        layout.addWidget(self.sticker_list, 1)

        self._load_sheet(0)

    def _load_sheet(self, _index: int) -> None:
        sheet_name = self.sheet_combo.currentData()
        self.sticker_list.clear()
        for index, image_path in enumerate(sticker_paths(sheet_name), start=1):
            image = load_sticker_image(image_path)
            pixmap = QPixmap.fromImage(image).scaled(
                self.sticker_list.iconSize(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            item = QListWidgetItem(QIcon(pixmap), f"{index:02d}")
            item.setData(Qt.UserRole, image_path)
            item.setToolTip(f"{sheet_name} — sticker {index}")
            self.sticker_list.addItem(item)

    def _insert_sticker(self, item: QListWidgetItem) -> None:
        image_path = item.data(Qt.UserRole)
        image = load_sticker_image(image_path)
        content = self.controller.page.settings.content_rect()
        width = min(45.0, content.w)
        height = width * image.height() / image.width()
        if height > 45.0:
            width *= 45.0 / height
            height = 45.0
        sticker = Sticker(
            image_path=image_path,
            x=content.center[0] - width / 2.0,
            y=content.center[1] - height / 2.0,
            w=width,
            h=height,
            z=self.controller.page.next_z(self.controller.page.stickers),
        )
        self.controller.add_element(sticker, "Inserisci sticker", select=True)
