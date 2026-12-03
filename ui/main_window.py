"""Finestra principale: barre, dock (strumenti, pagine/livelli, proprietà), canvas.

Layout
------
* sinistra: *Strumenti* (selezione/vignette/fumetti/testo + template + evidenzia)
  e sotto *Pagine / Livelli*
* centro: canvas in millimetri
* destra: schede *Proprietà*, *Effetti* e *Linee cinetiche*
* alto: barra dei menu e barra strumenti (file, undo/redo, pagine, zoom, export)

Tema chiaro/scuro commutabile (``Visualizza → Tema``), scorciatoie in italiano.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import shiboken6
from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal, QSettings
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QGuiApplication, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QListWidget,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from export.project_io import PROJECT_SUFFIX, ProjectError, default_project_path, load_project, save_project
from models.document import Balloon, ComicDocument, Panel, TextBox, new_id
from ui.canvas import EditorView
from ui.controller import EditorController
from ui.i18n import current_language, localize_widget_tree, set_language, set_localized_value, translate
from ui.panels import LayersPanel, PagesPanel
from ui.project_dialogs import project_dialog_directory, remember_project_path
from ui.properties import PropertiesPanel
from ui.recovery import clear_recovery, save_recovery
from ui.template_dialogs import SaveTemplateDialog, TemplateManagerDialog
from ui.widgets import NumericSpinBox, section_label

if TYPE_CHECKING:
    from ui.effects_panel import EffectsPanel

DARK_STYLE = """
QMainWindow, QWidget { background: #20242c; color: #e8edf5; }
QMainWindow::separator { background: #343d4a; width: 1px; height: 1px; }
QDockWidget::title {
    background: #252b35;
    color: #cbd5e1;
    border-bottom: 1px solid #343d4a;
    padding: 8px 10px;
    font-weight: 600;
}
QGroupBox {
    border: 1px solid #394352;
    border-radius: 8px;
    margin-top: 12px;
    padding: 8px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: #aeb9c8;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QPlainTextEdit, QTextEdit {
    background: #171b22;
    color: #e8edf5;
    border: 1px solid #394352;
    border-radius: 7px;
    padding: 6px 8px;
    selection-background-color: #147d78;
    selection-color: #f4fffe;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QListWidget:hover, QPlainTextEdit:hover, QTextEdit:hover { border-color: #566477; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QListWidget:focus, QPlainTextEdit:focus, QTextEdit:focus { border: 1px solid #2dd4bf; }
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox QAbstractItemView {
    background: #20242c;
    color: #e8edf5;
    border: 1px solid #394352;
    selection-background-color: #147d78;
}
QPushButton, QToolButton {
    background: #2a313c;
    color: #e8edf5;
    border: 1px solid #3b4655;
    border-radius: 7px;
    padding: 6px 10px;
}
QPushButton:hover, QToolButton:hover { background: #343d49; border-color: #566477; }
QPushButton:pressed, QToolButton:pressed { background: #1b222b; }
QPushButton:checked, QToolButton:checked {
    background: #164b49;
    color: #d7fffa;
    border: 1px solid #2dd4bf;
}
QPushButton:disabled, QToolButton:disabled {
    background: #252a32;
    color: #737e8d;
    border-color: #303844;
}
QToolButton#guideToggle:checked {
    background: #164b49;
    color: #d7fffa;
    border: 1px solid #2dd4bf;
    font-weight: 600;
}
QToolBar {
    background: #1b2028;
    border: 0;
    border-bottom: 1px solid #343d4a;
    spacing: 5px;
    padding: 4px;
}
QToolBar::separator { background: #394352; width: 1px; margin: 5px 4px; }
QTabWidget::pane { background: #20242c; border: 1px solid #343d4a; border-radius: 7px; top: -1px; }
QTabBar::tab {
    background: #252b35;
    color: #aeb9c8;
    border: 1px solid #343d4a;
    border-bottom: 2px solid transparent;
    padding: 8px 12px;
    margin-right: 3px;
}
QTabBar::tab:hover { color: #e8edf5; background: #2c3440; }
QTabBar::tab:selected {
    color: #e8edf5;
    background: #20242c;
    border-bottom-color: #2dd4bf;
}
QMenu {
    background: #252b35;
    color: #e8edf5;
    border: 1px solid #394352;
    padding: 5px;
}
QMenu::item { padding: 6px 28px 6px 10px; border-radius: 4px; }
QMenu::item:selected { background: #343d49; color: #ffffff; }
QMenu::separator { background: #394352; height: 1px; margin: 5px 8px; }
QStatusBar { background: #1b2028; color: #aeb9c8; border-top: 1px solid #343d4a; }
QStatusBar::item { border: 0; }
QAbstractItemView::item { padding: 5px; border-radius: 4px; }
QAbstractItemView::item:selected { background: #164b49; color: #eafffd; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #566477;
    border-radius: 4px;
    background: #171b22;
}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background: #2dd4bf;
    border-color: #2dd4bf;
}
QSlider::groove:horizontal { height: 4px; background: #394352; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #2dd4bf; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #e8edf5;
    border: 2px solid #2dd4bf;
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 8px;
}
QScrollBar:vertical, QScrollBar:horizontal { background: transparent; border: 0; margin: 2px; }
QScrollBar:vertical { width: 10px; }
QScrollBar:horizontal { height: 10px; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #465262;
    border-radius: 4px;
    min-width: 24px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background: #5b6b7f; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QLabel { background: transparent; }
QLabel#sectionLabel, QLabel#fontLabel { color: #aeb9c8; margin-top: 6px; }
"""

LIGHT_STYLE = """
QMainWindow, QWidget { background: #f4f6f9; color: #202938; }
QMainWindow::separator { background: #dce2ea; width: 1px; height: 1px; }
QDockWidget::title {
    background: #edf1f6;
    color: #354154;
    border-bottom: 1px solid #dce2ea;
    padding: 8px 10px;
    font-weight: 600;
}
QGroupBox {
    border: 1px solid #dce2ea;
    border-radius: 8px;
    margin-top: 12px;
    padding: 8px;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #586579; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QPlainTextEdit, QTextEdit {
    background: #ffffff;
    color: #202938;
    border: 1px solid #cbd4df;
    border-radius: 7px;
    padding: 6px 8px;
    selection-background-color: #18877f;
    selection-color: #ffffff;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QListWidget:hover, QPlainTextEdit:hover, QTextEdit:hover { border-color: #9aa9bb; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QListWidget:focus, QPlainTextEdit:focus, QTextEdit:focus { border: 1px solid #13877e; }
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox QAbstractItemView {
    background: #ffffff;
    color: #202938;
    border: 1px solid #cbd4df;
    selection-background-color: #c8f4ec;
    selection-color: #164a45;
}
QCheckBox::indicator:checked {
    background-color: #13877e;
    image: url("__CHECKMARK_IMAGE__");
}
QPushButton, QToolButton {
    background: #ffffff;
    color: #263347;
    border: 1px solid #d4dce6;
    border-radius: 7px;
    padding: 6px 10px;
}
QPushButton:hover, QToolButton:hover { background: #edf3f8; border-color: #aab8c9; }
QPushButton:pressed, QToolButton:pressed { background: #e1e8f0; }
QPushButton:checked, QToolButton:checked {
    background: #c8f4ec;
    color: #164a45;
    border: 1px solid #18877f;
}
QPushButton:disabled, QToolButton:disabled {
    background: #edf0f4;
    color: #9aa5b3;
    border-color: #e1e6ed;
}
QToolButton#guideToggle:checked {
    background: #c8f4ec;
    color: #164a45;
    border: 1px solid #18877f;
    font-weight: 600;
}
QToolButton#guideToggle:checked:hover { background: #b7eee4; }
QToolBar {
    background: #edf1f6;
    border: 0;
    border-bottom: 1px solid #dce2ea;
    spacing: 5px;
    padding: 4px;
}
QToolBar::separator { background: #d3dbe5; width: 1px; margin: 5px 4px; }
QTabWidget::pane { background: #f4f6f9; border: 1px solid #dce2ea; border-radius: 7px; top: -1px; }
QTabBar::tab {
    background: #edf1f6;
    color: #59677a;
    border: 1px solid #dce2ea;
    border-bottom: 2px solid transparent;
    padding: 8px 12px;
    margin-right: 3px;
}
QTabBar::tab:hover { color: #263347; background: #e4eaf2; }
QTabBar::tab:selected {
    color: #164a45;
    background: #f4f6f9;
    border-bottom-color: #13877e;
}
QMenu { background: #ffffff; color: #263347; border: 1px solid #d4dce6; padding: 5px; }
QMenu::item { padding: 6px 28px 6px 10px; border-radius: 4px; }
QMenu::item:selected { background: #e7f0f6; color: #164a45; }
QMenu::separator { background: #e1e6ed; height: 1px; margin: 5px 8px; }
QStatusBar { background: #edf1f6; color: #59677a; border-top: 1px solid #dce2ea; }
QStatusBar::item { border: 0; }
QAbstractItemView::item { padding: 5px; border-radius: 4px; }
QAbstractItemView::item:selected { background: #c8f4ec; color: #164a45; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #aab6c5;
    border-radius: 4px;
    background: #ffffff;
}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background: #13877e;
    border-color: #13877e;
}
QSlider::groove:horizontal { height: 4px; background: #d5dde7; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #13877e; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #ffffff;
    border: 2px solid #13877e;
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 8px;
}
QScrollBar:vertical, QScrollBar:horizontal { background: transparent; border: 0; margin: 2px; }
QScrollBar:vertical { width: 10px; }
QScrollBar:horizontal { height: 10px; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #c2ccd8;
    border-radius: 4px;
    min-width: 24px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background: #9eacbd; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QLabel { background: transparent; }
QLabel#sectionLabel, QLabel#fontLabel { color: #59677a; margin-top: 6px; }
"""


def _assets_dir() -> Path:
    """Cartella ``assets`` (anche dentro il bundle PyInstaller)."""
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled) / "assets"
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "assets"
    return Path(__file__).resolve().parent.parent / "assets"


def _icon(glyph: str, color: str = "#333333") -> QIcon:
    """Icona semplice disegnata da un carattere (nessuna dipendenza da file)."""
    pix = QPixmap(24, 24)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    f = QFont()
    f.setPointSize(14)
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(pix.rect(), Qt.AlignCenter, glyph)
    p.end()
    return QIcon(pix)


ALIGNMENT_COMMANDS = (
    ("left", "Allinea a sinistra", "⇤"),
    ("center_h", "Centra orizzontalmente", "↔"),
    ("right", "Allinea a destra", "⇥"),
    ("top", "Allinea in alto", "⇡"),
    ("center_v", "Centra verticalmente", "↕"),
    ("bottom", "Allinea in basso", "⇣"),
    ("distribute_h", "Distribuisci orizzontalmente", "⇔"),
    ("distribute_v", "Distribuisci verticalmente", "⇕"),
)

ANCHOR_ALIGNMENT_COMMANDS = (
    ("first_left", "Allinea a sinistra della prima selezionata", "⇤1"),
    ("first_center_h", "Centra orizzontalmente sulla prima selezionata", "↔1"),
    ("first_right", "Allinea a destra della prima selezionata", "⇥1"),
    ("first_top", "Allinea in alto alla prima selezionata", "⇡1"),
    ("first_center_v", "Centra verticalmente sulla prima selezionata", "↕1"),
    ("first_bottom", "Allinea in basso alla prima selezionata", "⇣1"),
)

SPACING_COMMANDS = (
    ("x", "Imposta distanza orizzontale tra vignette", "↔·"),
    ("y", "Imposta distanza verticale tra vignette", "↕·"),
)


class ToolsPanel(QWidget):
    """Pannello strumenti (sinistra): inserimento elementi, template, evidenzia."""

    def reload_templates(self, select_id: str | None = None) -> None:
        """Ricarica l'elenco dei template (predefiniti + personalizzati)."""
        from core.templates import template_sort_key

        combo = getattr(self, "templates", None)
        if combo is None:
            return
        current = select_id or combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        lib = self.controller.templates()
        for tpl in sorted(lib.all(), key=template_sort_key):
            label = tpl.name if tpl.builtin else f"★ {tpl.name}"
            combo.addItem(label, tpl.id)
        idx = combo.findData(current)
        combo.setCurrentIndex(max(0, idx))
        combo.blockSignals(False)

    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window = window
        self.controller = window.controller
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        lay.addWidget(section_label("Inserisci", theme_aware=True))
        for label, glyph, slot in (
            ("Vignetta", "▭", self.window.add_panel),
            ("Fumetto", "💬", self.window.add_balloon),
            ("Testo libero", "T", self.window.add_text),
            ("Foto nella vignetta…", "🖼", self.window.choose_photo),
        ):
            b = QPushButton(f"{glyph}  {label}")
            b.setStyleSheet("text-align: left;")
            b.clicked.connect(slot)
            lay.addWidget(b)

        lay.addWidget(section_label("Template di pagina", theme_aware=True))
        self.templates = TemplateComboBox()
        self.templates.setObjectName("pageTemplateSelector")
        self.templates.template_hovered.connect(self._show_template_preview)
        self.templates.popup_hidden.connect(self._hide_template_preview)
        self.templates.activated.connect(lambda _index: self._hide_template_preview())
        self._template_preview = QFrame(self.window, Qt.ToolTip)
        self._template_preview.setObjectName("pageTemplatePreview")
        preview_layout = QVBoxLayout(self._template_preview)
        preview_layout.setContentsMargins(6, 6, 6, 6)
        self._template_preview_name = QLabel()
        self._template_preview_name.setProperty("i18nPreserveText", True)
        self._template_preview_name.setAlignment(Qt.AlignCenter)
        self._template_preview_image = QLabel()
        self._template_preview_image.setAlignment(Qt.AlignCenter)
        preview_layout.addWidget(self._template_preview_name)
        preview_layout.addWidget(self._template_preview_image)
        self._template_preview.hide()
        lay.addWidget(self.templates)
        row_tpl = QHBoxLayout()
        b = QPushButton("Applica")
        b.clicked.connect(lambda: self.controller.apply_template(self.templates.currentData()))
        b_save = QPushButton("Salva layout…")
        b_save.setToolTip("Salva le vignette di questa pagina come template con nome (Ctrl+Shift+T)")
        b_save.clicked.connect(lambda: window.save_layout_template())
        b_manage = QPushButton("Gestisci…")
        b_manage.setToolTip("Rinomina, duplica, elimina, importa/esporta template")
        b_manage.clicked.connect(lambda: window.manage_templates())
        row_tpl.addWidget(b, 2)
        row_tpl.addWidget(b_save, 2)
        row_tpl.addWidget(b_manage, 1)
        lay.addLayout(row_tpl)
        self.reload_templates()

        lay.addWidget(section_label("Inserto fumetto", theme_aware=True))
        self.balloon_kind = QComboBox()
        self.balloon_kind.setProperty("i18nTranslateItems", True)
        from models.document import BALLOON_KINDS

        for key, label in BALLOON_KINDS.items():
            self.balloon_kind.addItem(label, key)
        lay.addWidget(self.balloon_kind)
        b = QPushButton("Aggiungi fumetto (tipo scelto)")
        b.clicked.connect(lambda: self.window.add_balloon(self.balloon_kind.currentData()))
        lay.addWidget(b)

        lay.addWidget(section_label("Evidenzia", theme_aware=True))
        row = QHBoxLayout()
        self.guide_buttons: dict[str, QToolButton] = {}
        for text, attr in (
            ("Bleed", "show_bleed"),
            ("Safe", "show_safe"),
            ("Margini", "show_margins"),
            ("Griglia", "show_grid"),
        ):
            tb = QToolButton()
            tb.setObjectName("guideToggle")
            tb.setText(text)
            tb.setCheckable(True)
            tb.setChecked(bool(getattr(self.controller.scene, attr)))
            tb.toggled.connect(lambda v, a=attr: self.window.toggle_guide(a, v))
            row.addWidget(tb)
            self.guide_buttons[attr] = tb
        lay.addLayout(row)
        self.snap_button = QToolButton()
        self.snap_button.setObjectName("guideToggle")
        self.snap_button.setText("Snap")
        self.snap_button.setToolTip("Attiva o disattiva lo snap a guide, margini, oggetti e griglia visibile")
        self.snap_button.setCheckable(True)
        self.snap_button.setChecked(self.controller.scene.snap_enabled)
        self.snap_button.toggled.connect(lambda v: setattr(self.controller.scene, "snap_enabled", v))
        lay.addWidget(self.snap_button)
        lay.addStretch(1)

    def _show_template_preview(self, row: int) -> None:
        template_id = self.templates.itemData(row)
        template = self.controller.templates().get(template_id) if template_id else None
        if template is None:
            self._hide_template_preview()
            return

        from ui.template_dialogs import template_thumbnail

        self._template_preview_name.setText(template.name)
        self._template_preview_image.setPixmap(template_thumbnail(template, 110))
        self._template_preview.adjustSize()
        position = self.templates.mapToGlobal(self.templates.rect().topRight()) + QPoint(8, 0)
        screen = QGuiApplication.screenAt(position)
        if screen is not None:
            available = screen.availableGeometry()
            if position.x() + self._template_preview.width() > available.right():
                position.setX(
                    self.templates.mapToGlobal(self.templates.rect().topLeft()).x()
                    - self._template_preview.width()
                    - 8
                )
            if position.y() + self._template_preview.height() > available.bottom():
                position.setY(available.bottom() - self._template_preview.height())
        self._template_preview.move(position)
        self._template_preview.show()
        self._template_preview.raise_()

    def _hide_template_preview(self) -> None:
        self._template_preview.hide()


class TemplateComboBox(QComboBox):
    """Selettore template che espone gli eventi di anteprima al passaggio."""

    template_hovered = Signal(int)
    popup_hidden = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.view().setMouseTracking(True)
        self.view().entered.connect(self._on_item_entered)

    def _on_item_entered(self, index) -> None:
        if index.isValid():
            self.template_hovered.emit(index.row())

    def hidePopup(self) -> None:
        super().hidePopup()
        self.popup_hidden.emit()


class MainWindow(QMainWindow):
    """Finestra principale dell'applicazione."""

    def __init__(
        self,
        doc: ComicDocument | None = None,
        recovery_path: str | Path | None = None,
        recovered: bool = False,
    ) -> None:
        super().__init__()
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.doc = doc or ComicDocument()
        self._recovery_path = Path(recovery_path) if recovery_path is not None else None
        self._recovery_timer = QTimer(self)
        self._recovery_timer.setSingleShot(True)
        self._recovery_timer.setInterval(1500)
        self._recovery_timer.timeout.connect(self._save_recovery)
        self.controller = EditorController(self.doc)
        settings = QSettings()
        grid_mm = settings.value("editor/grid_mm", 5.0, type=float)
        self.controller.scene.grid_mm = grid_mm if grid_mm in (1, 2, 2.5, 4, 5, 8, 10, 20) else 5.0
        icon_file = _assets_dir() / "icon.png"
        if icon_file.exists():
            self.setWindowIcon(QIcon(str(icon_file)))
        self.setWindowTitle("Fumetto Studio — nuovo fumetto")
        self.resize(1500, 940)
        self.setMinimumSize(720, 600)
        self.setDockOptions(QMainWindow.AnimatedDocks | QMainWindow.AllowTabbedDocks)

        self.view = EditorView(self.controller.scene, self.controller, self)
        self.controller.attach_view(self.view)
        self.setCentralWidget(self.view)
        self.view.scene().selectionChanged.connect(self._update_actions)

        self._updating_font_toolbar = False
        self._build_docks()
        self._build_actions()
        self._build_toolbars()
        self._build_menus()
        self._build_statusbar()
        self.apply_theme("light")
        self._update_font_toolbar()

        self.controller.selection_changed.connect(self._on_selection)
        self.controller.status_message.connect(self._status)
        self.controller.document_changed.connect(self._mark_dirty)
        self.controller.templates_changed.connect(self._rebuild_template_menu)
        self.controller.page_changed.connect(lambda i: self.pages_panel.refresh(i))
        self.controller.page_changed.connect(self._update_title)
        self._clean_document_state = None if recovered else self.doc.to_dict()
        self._dirty = recovered
        self._update_title()
        localize_widget_tree(self)

    # ------------------------------------------------------------------ dock
    def _build_docks(self) -> None:
        tools = ToolsPanel(self)
        self.tools_panel = tools
        self.pages_panel = PagesPanel(self.controller)
        self.layers_panel = LayersPanel(self.controller)
        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self.pages_panel, 3)
        bl.addWidget(self.layers_panel, 2)
        self.left_panel_tabs = QTabWidget()
        self.left_panel_tabs.setObjectName("left_panel_tabs")
        self.left_panel_tabs.addTab(tools, "Strumenti")
        self.left_panel_tabs.addTab(bottom, "Pagine e livelli")
        self.left_panel_dock = QDockWidget("Pannello sinistro", self)
        self.left_panel_dock.setObjectName("dock_tools")
        self.left_panel_dock.setWidget(self.left_panel_tabs)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.left_panel_dock)
        self.pages_panel.refresh()

        # A destra: un unico pannello con schede sempre visibili in alto.
        self.properties = PropertiesPanel(self.controller)
        from ui.kinetic_panel import KineticLinesPanel
        from ui.stickers_panel import StickersPanel

        self._effects_panel: EffectsPanel | None = None
        self._effects_placeholder = QWidget()
        self.kinetic_lines = KineticLinesPanel(self.controller)
        self.stickers = StickersPanel(self.controller)
        self.right_panel_tabs = QTabWidget()
        self.right_panel_tabs.setObjectName("right_panel_tabs")
        self.right_panel_tabs.addTab(self.properties, "Proprietà")
        self.right_panel_tabs.addTab(self._effects_placeholder, "Effetti")
        self.right_panel_tabs.addTab(self.kinetic_lines, "Linee cinetiche")
        self.right_panel_tabs.addTab(self.stickers, "Stickers")
        self.right_panel_tabs.currentChanged.connect(self._on_inspector_tab_changed)
        self.kinetic_lines.focus_effect_changed.connect(self.controller.scene.set_active_kinetic_effect)
        self.right_panel_dock = QDockWidget("Pannello", self)
        self.right_panel_dock.setObjectName("dock_inspector")
        self.right_panel_dock.setWidget(self.right_panel_tabs)
        self.right_panel_dock.setMinimumWidth(360)
        self.addDockWidget(Qt.RightDockWidgetArea, self.right_panel_dock)
        self.resizeDocks([self.right_panel_dock], [360], Qt.Horizontal)

    # ------------------------------------------------------------------ azioni
    def _act(self, text: str, slot, shortcut=None, icon: str | None = None, checkable=False, tip: str = "") -> QAction:
        a = QAction(text, self)
        if icon:
            a.setIcon(_icon(icon))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setCheckable(checkable)
        a.setToolTip(tip or text)
        a.triggered.connect(slot)
        self.addAction(a)
        return a

    def _build_actions(self) -> None:
        self.act_new = self._act("Nuovo fumetto", self.new_document, "Ctrl+N")
        self.act_open = self._act("Apri progetto…", self.open_project, "Ctrl+O")
        self.act_save = self._act("Salva progetto", self.save_project, "Ctrl+S")
        self.act_save_as = self._act("Salva con nome…", self.save_project_as, "Ctrl+Shift+S")
        self.act_close_project = self._act("Chiudi progetto", self.close_project, "Ctrl+W")
        self.act_import = self._act("Importa foto…", self.choose_photo, "Ctrl+I")
        self.act_export_page = self._act("Esporta pagina…", self.export_page, "Ctrl+Shift+E")
        self.act_print = self._act("Stampa…", self.print_document, "Ctrl+Shift+P", "🖨")
        self.act_print_preview = self._act("Anteprima/Esporta…", self.print_preview, "Ctrl+P")
        self.act_quit = self._act("Esci", self.close, "Ctrl+Q")
        self.act_undo = self._act("Annulla", self.controller.undo.undo, "Ctrl+Z", "↶")
        self.act_redo = self._act("Ripeti", self.controller.undo.redo, "Ctrl+Y", "↷")
        self.align_actions = {}
        for mode, label, glyph in ALIGNMENT_COMMANDS:
            action = QAction(_icon(glyph), label, self)
            action.setToolTip("Allinea o distribuisce le vignette rispetto all'area utile della pagina.")
            action.triggered.connect(lambda _checked=False, value=mode: self.controller.align_panels(value))
            self.align_actions[mode] = action
        self.anchor_align_actions = {}
        for mode, label, glyph in ANCHOR_ALIGNMENT_COMMANDS:
            action = QAction(_icon(glyph), label, self)
            action.setToolTip("Allinea le vignette selezionate alla prima vignetta selezionata.")
            action.triggered.connect(lambda _checked=False, value=mode: self.controller.align_panels(value))
            self.anchor_align_actions[mode] = action
        self.spacing_actions = {}
        for axis, label, glyph in SPACING_COMMANDS:
            action = QAction(_icon(glyph), label, self)
            action.setToolTip("Imposta in millimetri lo spazio libero tra i bordi delle vignette selezionate.")
            action.triggered.connect(lambda _checked=False, value=axis: self.set_selected_panel_spacing(value))
            self.spacing_actions[axis] = action
        self.act_cut = self._act("Elimina", self.controller.delete_selection, "Del")
        self.act_dup = self._act("Duplica", self.controller.duplicate_selection, "Ctrl+D")
        self.act_front = self._act(
            "Primo piano", lambda: self._with_selection(self.controller.bring_to_front), "Ctrl+Shift+]"
        )
        self.act_forward = self._act(
            "Sposta in avanti", lambda: self._with_selection(self.controller.move_forward), "Ctrl+]"
        )
        self.act_behind = self._act(
            "Sposta dietro", lambda: self._with_selection(self.controller.move_behind), "Ctrl+["
        )
        self.act_back = self._act(
            "In fondo", lambda: self._with_selection(self.controller.send_to_back), "Ctrl+Shift+["
        )
        self.act_group = self._act("Raggruppa", self.controller.group_selection, "Ctrl+G")
        self.act_ungroup = self._act("Separa gruppo", self.controller.ungroup_selection, "Ctrl+Alt+G")
        self.act_lock = self._act("Blocca/sblocca", lambda _checked=False: self.controller.toggle_lock(), "Ctrl+L")
        self.act_crop = self._act(
            "Ritaglia foto", self.controller.toggle_crop_mode, "R", tip="Maniglie sui bordi e trascinamento della foto"
        )
        self.act_save_template = self._act(
            "Salva layout come template…",
            self.save_layout_template,
            "Ctrl+Shift+T",
            tip="Salva le vignette della pagina corrente come template con nome",
        )
        self.act_manage_templates = self._act("Gestione template…", self.manage_templates, "Ctrl+Alt+T")
        self.act_guide_mode = self._act(
            "Aggiungi guida",
            self.toggle_guide_mode,
            "G",
            checkable=True,
            tip="Clic sul foglio, scegli l'orientamento e trascina per posizionare la guida",
        )
        self.act_clear_guides = self._act("Elimina tutte le guide", self.clear_guides, "Ctrl+Shift+G")
        self.act_select_all = self._act("Seleziona tutto", self.select_all, "Ctrl+A")
        self.act_deselect = self._act("Deseleziona", lambda: self.controller.scene.clearSelection(), "Ctrl+Shift+A")
        self.act_zoom_in = self._act(
            "Zoom +",
            lambda: self.view.set_zoom(self.view.transform().m11() / self.view.BASE_PX_PER_MM * 1.25),
            "Ctrl++",
        )
        self.act_zoom_out = self._act(
            "Zoom −",
            lambda: self.view.set_zoom(self.view.transform().m11() / self.view.BASE_PX_PER_MM / 1.25),
            "Ctrl+-",
        )
        self.act_fit = self._act("Adatta pagina", self.view.fit_page, "Ctrl+0")
        self.act_100 = self._act("1:1", self.view.zoom_100, "Ctrl+1")
        self.act_pages_add = self._act("Aggiungi pagina", self.pages_panel.add_page, "Ctrl+Shift+N")
        self.act_pages_dup = self._act("Duplica pagina", self.pages_panel.duplicate_page, "Ctrl+Shift+D")
        self.act_pages_del = self._act("Elimina pagina", self.pages_panel.delete_page, "Ctrl+Shift+Delete")
        self.act_theme = self._act(
            "Tema scuro", lambda v: self.apply_theme("dark" if v else "light"), "Ctrl+T", checkable=True
        )
        # Azioni font per fumetti e testi
        self.act_font_bigger = self._act(
            "Ingrandisci font",
            lambda: self.font_increase(1.0),
            "Ctrl+Shift+>",
            icon="A⁺",
            tip="Ingrandisci font (+1 pt) [Ctrl+Shift+>]",
        )
        self.act_font_smaller = self._act(
            "Riduci font",
            lambda: self.font_decrease(1.0),
            "Ctrl+Shift+<",
            icon="A⁻",
            tip="Riduci font (-1 pt) [Ctrl+Shift+<]",
        )
        self.act_font_bold = self._act(
            "Grassetto",
            self.font_toggle_bold,
            "Ctrl+Shift+B",
            icon="B",
            checkable=True,
            tip="Attiva/disattiva grassetto [Ctrl+Shift+B]",
        )
        self.act_font_italic = self._act(
            "Corsivo",
            self.font_toggle_italic,
            "Ctrl+Shift+I",
            icon="I",
            checkable=True,
            tip="Attiva/disattiva corsivo [Ctrl+Shift+I]",
        )
        self.act_font_uppercase = self._act(
            "MAIUSCOLO",
            self.font_toggle_uppercase,
            icon="AA",
            checkable=True,
            tip="Converti testo in MAIUSCOLO",
        )
        self.act_docs = self._act(
            "Documentazione ed utilizzo…",
            self.show_documentation,
            "F1",
            tip="Consulta il manuale utente completo di Fumetto Studio [F1]",
        )

    def _with_selection(self, fn) -> None:
        if self.controller.selection is not None:
            fn(self.controller.selection)

    def set_selected_panel_spacing(self, axis: str) -> None:
        from PySide6.QtWidgets import QInputDialog

        direction = "orizzontale" if axis == "x" else "verticale"
        gap, accepted = QInputDialog.getDouble(
            self,
            f"Distanza {direction}",
            "Spazio libero tra i bordi (mm):",
            5.0,
            0.0,
            1000.0,
            2,
        )
        if accepted:
            self.controller.set_panel_spacing(axis, gap)

    # ------------------------------------------------------------------ toolbar
    def _build_toolbars(self) -> None:
        tb = QToolBar("Principale", self)
        tb.setObjectName("toolbar_main")
        tb.setIconSize(QSize(22, 22))
        tb.setMovable(False)
        for a in (self.act_new, self.act_open, self.act_save):
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.act_undo, self.act_redo):
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.act_print, self.act_print_preview):
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.act_zoom_out, self.act_fit, self.act_zoom_in):
            tb.addAction(a)
        tb.addSeparator()
        btn_doc = QToolButton()
        btn_doc.setDefaultAction(self.act_docs)
        btn_doc.setText("📖 Manuale")
        btn_doc.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        tb.addWidget(btn_doc)
        self.addToolBar(tb)
        self.toolbar_main = tb
        self.addToolBarBreak(Qt.TopToolBarArea)
        tb_align = QToolBar("Allineamento vignette", self)
        tb_align.setObjectName("toolbar_alignment")
        tb_align.setIconSize(QSize(20, 20))
        tb_align.setMovable(False)
        for mode, _label, _glyph in ALIGNMENT_COMMANDS:
            if mode == "top":
                tb_align.addSeparator()
            if mode == "distribute_h":
                tb_align.addSeparator()
            tb_align.addAction(self.align_actions[mode])
        tb_align.addSeparator()
        for index, (mode, _label, _glyph) in enumerate(ANCHOR_ALIGNMENT_COMMANDS):
            if index == 3:
                tb_align.addSeparator()
            tb_align.addAction(self.anchor_align_actions[mode])
        tb_align.addSeparator()
        for axis, _label, _glyph in SPACING_COMMANDS:
            tb_align.addAction(self.spacing_actions[axis])
        self.addToolBar(tb_align)
        self.toolbar_align = tb_align
        for action in (self.act_undo, self.act_redo, self.act_print):
            button = tb.widgetForAction(action)
            if isinstance(button, QToolButton):
                button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        for action in self.align_actions.values():
            button = tb_align.widgetForAction(action)
            if isinstance(button, QToolButton):
                button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        for actions in (self.anchor_align_actions, self.spacing_actions):
            for action in actions.values():
                button = tb_align.widgetForAction(action)
                if isinstance(button, QToolButton):
                    button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        # barra inserimento rapido
        tb2 = QToolBar("Inserimento", self)
        tb2.setObjectName("toolbar_insert")
        tb2.addAction(self._act("▭ Vignetta", self.add_panel, "Ctrl+Shift+V"))
        tb2.addAction(self._act("💬 Fumetto", self.add_balloon))
        tb2.addAction(self._act("T Testo", self.add_text, "Ctrl+Shift+T"))
        tb2.addAction(self._act("🖼 Foto", self.choose_photo))
        self.addToolBar(tb2)

        from core.fonts import registry

        self.font_combo = QComboBox()
        self.font_combo.setToolTip("Famiglia font del fumetto o testo selezionato")
        for fam in registry().families():
            self.font_combo.addItem(fam)
        self.font_combo.setMinimumWidth(130)
        self.font_combo.currentTextChanged.connect(self._on_toolbar_font_family_changed)
        lbl_f = QLabel(" 💬 Font: ")
        lbl_f.setObjectName("fontLabel")
        lbl_f.setStyleSheet("font-weight: 600;")
        self.toolbar_main.addSeparator()
        self.toolbar_main.addWidget(lbl_f)
        self.toolbar_main.addWidget(self.font_combo)
        self.toolbar_main.addSeparator()

        self.font_size_spin = NumericSpinBox()
        self.font_size_spin.setToolTip("Dimensione carattere in punti tipografici (pt)")
        self.font_size_spin.setRange(4.0, 120.0)
        self.font_size_spin.setSingleStep(0.5)
        self.font_size_spin.setDecimals(1)
        self.font_size_spin.setSuffix(" pt")
        self.font_size_spin.setValue(11.0)
        self.font_size_spin.setFixedWidth(82)
        self.font_size_spin.valueChanged.connect(self._on_toolbar_font_size_changed)
        font_size_action = self.toolbar_main.addWidget(self.font_size_spin)

        btn_bigger = QToolButton()
        btn_bigger.setDefaultAction(self.act_font_bigger)
        btn_bigger.setToolButtonStyle(Qt.ToolButtonIconOnly)
        bigger_action = self.toolbar_main.addWidget(btn_bigger)

        btn_smaller = QToolButton()
        btn_smaller.setDefaultAction(self.act_font_smaller)
        btn_smaller.setToolButtonStyle(Qt.ToolButtonIconOnly)
        smaller_action = self.toolbar_main.addWidget(btn_smaller)

        btn_bold = QToolButton()
        btn_bold.setDefaultAction(self.act_font_bold)
        btn_bold.setToolButtonStyle(Qt.ToolButtonIconOnly)
        bold_action = self.toolbar_main.addWidget(btn_bold)

        btn_italic = QToolButton()
        btn_italic.setDefaultAction(self.act_font_italic)
        btn_italic.setToolButtonStyle(Qt.ToolButtonIconOnly)
        italic_action = self.toolbar_main.addWidget(btn_italic)

        btn_upper = QToolButton()
        btn_upper.setDefaultAction(self.act_font_uppercase)
        btn_upper.setToolButtonStyle(Qt.ToolButtonIconOnly)
        uppercase_action = self.toolbar_main.addWidget(btn_upper)
        self.font_toolbar_buttons = {
            "bigger": btn_bigger,
            "smaller": btn_smaller,
            "bold": btn_bold,
            "italic": btn_italic,
            "uppercase": btn_upper,
        }
        self.font_toolbar_widget_actions = {
            "size": font_size_action,
            "bigger": bigger_action,
            "smaller": smaller_action,
            "bold": bold_action,
            "italic": italic_action,
            "uppercase": uppercase_action,
        }
        for toolbar in self.findChildren(QToolBar):
            for button in toolbar.findChildren(QToolButton):
                button.setFixedHeight(32)

    def _build_menus(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu("&File")
        for a in (
            self.act_new,
            self.act_open,
            self.act_save,
            self.act_save_as,
            self.act_close_project,
            self.act_import,
            self.act_print,
            self.act_print_preview,
            self.act_export_page,
        ):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.act_quit)
        m = mb.addMenu("&Modifica")
        for a in (
            self.act_undo,
            self.act_redo,
            self.act_dup,
            self.act_cut,
            self.act_front,
            self.act_forward,
            self.act_behind,
            self.act_back,
            self.act_group,
            self.act_ungroup,
            self.act_lock,
        ):
            m.addAction(a)
        m.addSeparator()
        align_menu = m.addMenu("Allinea vignette")
        for mode, _label, _glyph in ALIGNMENT_COMMANDS:
            align_menu.addAction(self.align_actions[mode])
        self.align_menu = align_menu
        anchor_menu = m.addMenu("Allinea alla prima selezionata")
        for mode, _label, _glyph in ANCHOR_ALIGNMENT_COMMANDS:
            anchor_menu.addAction(self.anchor_align_actions[mode])
        spacing_menu = m.addMenu("Distanza tra vignette")
        for axis, _label, _glyph in SPACING_COMMANDS:
            spacing_menu.addAction(self.spacing_actions[axis])
        m.addSeparator()
        m.addAction(self.act_select_all)
        m.addAction(self.act_deselect)
        m.addAction(self.act_crop)
        settings_menu = m.addMenu("Impostazioni")
        grid_menu = settings_menu.addMenu("Dimensione griglia")
        self.grid_size_actions: dict[float, QAction] = {}
        self.grid_size_action_group = QActionGroup(self)
        self.grid_size_action_group.setExclusive(True)
        for size in (1, 2, 2.5, 4, 5, 8, 10, 20):
            action = self._act(
                f"{size:g} mm",
                lambda _checked=False, value=size: self._set_grid_size(value),
                checkable=True,
            )
            action.setChecked(self.controller.scene.grid_mm == size)
            self.grid_size_action_group.addAction(action)
            grid_menu.addAction(action)
            self.grid_size_actions[size] = action
        settings_menu.addAction(self._act("Ordine preset effetti…", self.edit_effect_preset_order))
        m = mb.addMenu("&Inserisci")
        m.addAction(self._act("Vignetta", self.add_panel))
        m.addAction(self._act("Fumetto", self.add_balloon))
        m.addAction(self._act("Testo libero", self.add_text))
        m.addAction(self._act("Foto…", self.choose_photo))
        m.addAction(self._act("Titolo/banner", self.controller.show_title))
        m.addAction(self.act_guide_mode)
        tpl = m.addMenu("Template di pagina")
        self.template_menu = tpl
        self._rebuild_template_menu()
        # Menu Testo
        m_text = mb.addMenu("&Testo")
        m_text.addAction(self.act_font_bigger)
        m_text.addAction(self.act_font_smaller)
        m_text.addSeparator()

        sub_fam = m_text.addMenu("Famiglia font")
        self.font_menu_actions: dict[str, QAction] = {}
        from core.fonts import registry

        for fam in registry().families():
            act = QAction(fam, self)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, f=fam: self._set_font_family(f))
            sub_fam.addAction(act)
            self.font_menu_actions[fam] = act
        self.font_family_menu = sub_fam
        m_text.addAction(self._act("Installa font…", self.install_fonts))

        sub_size = m_text.addMenu("Dimensione font")
        for sz in (6, 8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 64, 72):
            sub_size.addAction(self._act(f"{sz} pt", lambda _c=False, s=sz: self._set_font_size(float(s))))

        m_text.addSeparator()
        m_text.addAction(self.act_font_bold)
        m_text.addAction(self.act_font_italic)
        m_text.addAction(self.act_font_uppercase)
        m_text.addSeparator()
        m_text.addAction(self._act("Modifica testo…", self._edit_selected_text, "F2"))

        m = mb.addMenu("&Pagina")
        m.addAction(self.act_pages_add)
        m.addAction(self.act_pages_dup)
        m.addAction(self.act_pages_del)
        m = mb.addMenu("&Visualizza")
        for a in (self.act_zoom_in, self.act_zoom_out, self.act_fit, self.act_100):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.act_theme)
        m.addAction(self._act("Guide: bleed", lambda v: self.toggle_guide("show_bleed", v), "Ctrl+B"))
        m.addAction(self._act("Guide: safe area", lambda v: self.toggle_guide("show_safe", v), "Ctrl+M"))
        m.addSeparator()
        m.addAction(self.act_clear_guides)
        m.addAction(
            self._act("Mostra guide personalizzate", lambda v: self.toggle_guide("show_guides", v), "Ctrl+Shift+U")
        )
        language_menu = m.addMenu("Lingua")
        self.act_language_it = self._act("Italiano", lambda: self._change_language("it"), checkable=True)
        self.act_language_en = self._act("Inglese", lambda: self._change_language("en"), checkable=True)
        self.act_language_it.setChecked(current_language() == "it")
        self.act_language_en.setChecked(current_language() == "en")
        language_menu.addAction(self.act_language_it)
        language_menu.addAction(self.act_language_en)
        m = mb.addMenu("&Effetti")
        m.addAction(self._act("Pannello effetti", self.show_effects_panel, "Ctrl+Shift+F"))
        m.addSeparator()
        self.effect_menu = m
        self._effect_presets_populated = False
        self.act_show_effects_panel = self._act("Pannello effetti", self.show_effects_panel, "Ctrl+Shift+F")
        self.effect_menu.addAction(self.act_show_effects_panel)
        self.effect_menu.addSeparator()
        m.aboutToShow.connect(self._populate_effect_preset_menu)
        m = mb.addMenu("&Aiuto")
        m.addAction(self.act_docs)
        m.addAction(
            self._act(
                "Apri file manuale",
                self.open_manual_file,
                tip="Apri il manuale utente con l'applicazione di sistema predefinita",
            )
        )
        m.addAction(
            self._act(
                "Apri cartella documentazione…",
                self.open_docs_folder,
                tip="Mostra la cartella docs/ nel file manager del sistema",
            )
        )
        m.addSeparator()
        m.addAction(self._act("Scorciatoie da tastiera…", self.show_shortcuts, tip="Guida rapida ai tasti di scelta rapida"))
        m.addSeparator()
        m.addAction(self._act("Informazioni su Fumetto Studio", self.about))

    def _change_language(self, language: str) -> None:
        set_language(language)
        self.act_language_it.setChecked(language == "it")
        self.act_language_en.setChecked(language == "en")
        self._update_title()
        if hasattr(self, "_last_status_source"):
            self._status(self._last_status_source)

    def _rebuild_template_menu(self) -> None:
        """Ordina alfabeticamente i template nel menu «Template di pagina»."""
        from core.templates import template_sort_key

        menu = getattr(self, "template_menu", None)
        if menu is None:
            return
        menu.clear()
        self._template_actions = []
        templates = sorted(self.controller.templates().all(), key=template_sort_key)
        for tpl in templates:
            label = tpl.name if tpl.builtin else f"★ {tpl.name}"
            act = QAction(label, self)
            act.setProperty("i18nPreserveText", True)
            act.triggered.connect(lambda _checked=False, tid=tpl.id: self.apply_template_by_id(tid))
            menu.addAction(act)
            self._template_actions.append(act)
        if templates:
            menu.addSeparator()
        menu.addAction(self.act_save_template)
        menu.addAction(self.act_manage_templates)

    def apply_template_by_id(self, template_id: str) -> None:
        """Applica un template della libreria alla pagina corrente."""
        self.controller.apply_template(template_id)
        tpl = self.controller.templates().get(template_id)
        if tpl is not None:
            self._status(f"Template applicato: {tpl.name}")

    def toggle_guide_mode(self, active: bool) -> None:
        """Modalità guida: ogni clic chiede l'orientamento da inserire."""
        self.view.set_guide_mode(active)
        self._status(
            "Modalità guida attiva: clic sul foglio e scegli l'orientamento."
            if active
            else "Modalità guida disattivata."
        )

    def _set_grid_size(self, size: float) -> None:
        self.controller.scene.grid_mm = float(size)
        QSettings().setValue("editor/grid_mm", float(size))
        self.view.viewport().update()

    def clear_guides(self) -> None:
        """Rimuove tutte le guide personalizzate."""
        self.controller.scene.clear_guides()
        self._status("Guide personalizzate eliminate.")

    def select_all(self) -> None:
        """Seleziona tutte le vignette, i fumetti e i testi non bloccati."""
        n = self.controller.scene.select_all()
        self._status(f"{n} elementi selezionati")

    def save_layout_template(self) -> None:
        """Dialogo «Salva layout come template» con nome."""
        page = self.controller.page
        if not page.panels:
            self._status("La pagina non ha vignette: crea prima un layout.")
            return
        dlg = SaveTemplateDialog(page, self.controller.templates(), self)
        if dlg.exec() and dlg.template() is not None:
            tpl = dlg.template()
            self._rebuild_template_menu()
            self.tools_panel.reload_templates(tpl.id)
            self._status(f"Template salvato: «{tpl.name}» (menu Inserisci → Template di pagina)")

    def manage_templates(self) -> None:
        """Gestione della libreria (rinomina, duplica, elimina, import/export)."""
        dlg = TemplateManagerDialog(self.controller.templates(), self)
        dlg.exec()
        self._rebuild_template_menu()
        self.tools_panel.reload_templates()

    def effects_dock(self) -> QDockWidget:
        """Dock condiviso dai pannelli di ispezione."""
        return self.right_panel_dock

    @property
    def effects(self) -> EffectsPanel:
        return self._ensure_effects_panel()

    def _ensure_effects_panel(self) -> EffectsPanel:
        if self._effects_panel is not None:
            return self._effects_panel

        from ui.effects_panel import EffectsPanel

        panel = EffectsPanel(self.controller)
        self._effects_panel = panel
        index = self.right_panel_tabs.indexOf(self._effects_placeholder)
        was_current = self.right_panel_tabs.currentWidget() is self._effects_placeholder
        if index >= 0:
            self.right_panel_tabs.removeTab(index)
            self.right_panel_tabs.insertTab(index, panel, "Effetti")
            if was_current:
                self.right_panel_tabs.setCurrentWidget(panel)
        localize_widget_tree(panel)
        panel.show_element(self.controller.selection)
        return panel

    def show_effects_panel(self) -> None:
        """Mostra la scheda Effetti nel pannello destro."""
        self.right_panel_tabs.setCurrentWidget(self._ensure_effects_panel())
        self.right_panel_dock.raise_()

    def _populate_effect_preset_menu(self) -> None:
        if self._effect_presets_populated:
            return
        from ui.effect_preset_order import effect_preset_order
        from ui.effects_panel import PRESETS

        ordered_names = effect_preset_order()
        ordered_names.extend(name for name in PRESETS if name not in ordered_names)
        for name in ordered_names:
            self.effect_menu.addAction(self._act(f"Preset: {name}", lambda _c=False, n=name: self._apply_preset(n)))
        self._effect_presets_populated = True

    def edit_effect_preset_order(self) -> None:
        from ui.effect_preset_order import effect_preset_order, save_effect_preset_order

        dialog = QDialog(self)
        dialog.setWindowTitle("Ordine preset effetti")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Seleziona un preset e usa i pulsanti per cambiare la posizione."))
        preset_list = QListWidget(dialog)
        preset_list.setObjectName("effectPresetOrderList")
        preset_list.addItems(effect_preset_order())
        preset_list.setCurrentRow(0)
        layout.addWidget(preset_list)

        controls = QHBoxLayout()
        move_up = QPushButton("Sposta su", dialog)
        move_up.setObjectName("movePresetUp")
        move_down = QPushButton("Sposta giù", dialog)
        move_down.setObjectName("movePresetDown")
        controls.addWidget(move_up)
        controls.addWidget(move_down)
        layout.addLayout(controls)

        def move_selected(delta: int) -> None:
            row = preset_list.currentRow()
            target = row + delta
            if row < 0 or not 0 <= target < preset_list.count():
                return
            item = preset_list.takeItem(row)
            preset_list.insertItem(target, item)
            preset_list.setCurrentRow(target)

        move_up.clicked.connect(lambda: move_selected(-1))
        move_down.clicked.connect(lambda: move_selected(1))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        localize_widget_tree(dialog)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        order = [preset_list.item(index).text() for index in range(preset_list.count())]
        save_effect_preset_order(order)
        self._effect_presets_populated = False
        self.effect_menu.clear()
        self.effect_menu.addAction(self.act_show_effects_panel)
        self.effect_menu.addSeparator()
        if self._effects_panel is not None:
            self._effects_panel.show_element(self.controller.selection)

    def _on_inspector_tab_changed(self, index: int) -> None:
        widget = self.right_panel_tabs.widget(index)
        if widget is self._effects_placeholder:
            widget = self._ensure_effects_panel()
        self.controller.scene.set_kinetic_editing(widget is self.kinetic_lines)
        if widget is self._effects_panel:
            widget.show_element(self.controller.selection)

    def _apply_preset(self, name: str) -> None:
        """Applica un preset d'effetto all'immagine selezionata."""
        self.effects.show_element(self.controller.selection)
        if not self.effects.apply_preset(name):
            self._status("Seleziona un'immagine per applicare un preset.")
            return
        self.show_effects_panel()
        self._status(f"Preset applicato: {name}")

    def _build_statusbar(self) -> None:
        sb = QStatusBar()
        sb.setSizeGripEnabled(True)
        self.setStatusBar(sb)
        self.lbl_pos = QLabel("0.0, 0.0 mm")
        self.lbl_zoom = QLabel("100%")
        self.lbl_info = QLabel("")
        sb.addWidget(self.lbl_info, 1)
        sb.addPermanentWidget(self.lbl_pos)
        sb.addPermanentWidget(self.lbl_zoom)
        self.view.cursor_mm_changed.connect(lambda x, y: self.lbl_pos.setText(f"{x:.1f}, {y:.1f} mm"))
        self.view.zoom_changed.connect(lambda z: self.lbl_zoom.setText(f"{z:.0f}%"))

    # ------------------------------------------------------------------ tema
    def apply_theme(self, name: str) -> None:
        dark = name == "dark"
        stylesheet = DARK_STYLE if dark else LIGHT_STYLE
        if not dark:
            checkmark_path = (_assets_dir() / "checkbox-check.svg").as_posix()
            stylesheet = stylesheet.replace("__CHECKMARK_IMAGE__", checkmark_path)
        QApplication.instance().setStyleSheet(stylesheet)
        icon_color = "#f0f1f3" if dark else "#333333"
        actions = [
            (self.act_undo, "↶"),
            (self.act_redo, "↷"),
            (self.act_print, "🖨"),
            (self.act_font_bigger, "A⁺"),
            (self.act_font_smaller, "A⁻"),
            (self.act_font_bold, "B"),
            (self.act_font_italic, "I"),
            (self.act_font_uppercase, "AA"),
            *((self.align_actions[mode], icon) for mode, _label, icon in ALIGNMENT_COMMANDS),
            *((self.anchor_align_actions[mode], icon) for mode, _label, icon in ANCHOR_ALIGNMENT_COMMANDS),
            *((self.spacing_actions[axis], icon) for axis, _label, icon in SPACING_COMMANDS),
        ]
        for action, glyph in actions:
            action.setIcon(_icon(glyph, icon_color))
        self.act_theme.setChecked(name == "dark")

    def toggle_guide(self, attr: str, value: bool) -> None:
        """Mostra/nasconde una guida di pagina (bleed, safe area, margini, griglia)."""
        if attr == "show_guides":
            self.controller.scene.set_guides_visible(value)
            return
        setattr(self.controller.scene, attr, value)
        self.controller.scene.update()
        self.view.viewport().update()

    # ------------------------------------------------------------------ titolo
    def _update_title(self, *_args) -> None:
        name = os.path.basename(self.doc.path) if self.doc.path else "nuovo fumetto"
        star = " •" if getattr(self, "_dirty", False) else ""
        set_localized_value(
            self,
            "window_title",
            f"Fumetto Studio — {name} — pagina {self.controller.page_index + 1}/{len(self.doc.pages)}{star}",
            self.setWindowTitle,
        )

    def _mark_dirty(self) -> None:
        self._dirty = (
            self._clean_document_state is None
            or self.doc.to_dict() != self._clean_document_state
        )
        self._update_title()
        self.pages_panel.refresh()
        if self._dirty and self._recovery_path is not None:
            self._recovery_timer.start()

    def _save_recovery(self) -> None:
        if not self._dirty or self._recovery_path is None:
            return
        try:
            save_recovery(self.doc, self._recovery_path)
        except (OSError, TypeError, ValueError):
            logging.exception("Impossibile salvare il file di recupero")
            self._status("Impossibile creare il recupero automatico: controlla lo spazio e i permessi del disco.")

    def _clear_recovery(self) -> None:
        self._recovery_timer.stop()
        if self._recovery_path is None:
            return
        try:
            clear_recovery(self._recovery_path)
        except OSError:
            logging.exception("Impossibile rimuovere il file di recupero")
            self._status("Impossibile rimuovere il file di recupero.")

    def _status(self, message: str) -> None:
        self._last_status_source = message
        set_localized_value(self.lbl_info, "text", message, self.lbl_info.setText)
        self.statusBar().showMessage(translate(message), 6000)

    def _on_selection(self, element) -> None:
        self.properties.show_element(element)
        self._update_actions()
        self._update_font_toolbar()
        if element is not None:
            kind = type(element).__name__
            self._status(f"Selezionato: {kind}")

    def _update_actions(self, *_args) -> None:
        if not shiboken6.isValid(self.controller.scene):
            return
        has_sel = self.controller.selection is not None
        for a in (
            self.act_dup,
            self.act_front,
            self.act_forward,
            self.act_behind,
            self.act_back,
            self.act_lock,
            self.act_cut,
        ):
            a.setEnabled(has_sel)
        self.act_group.setEnabled(self.controller.can_group_selection())
        self.act_ungroup.setEnabled(self.controller.can_ungroup_selection())
        self._update_font_toolbar()

    # ------------------------------------------------------------------ inserimento
    def _content_center(self):
        r = self.doc.pages[self.controller.page_index].settings.content_rect()
        return r.center

    def add_panel(self) -> None:
        cx, cy = self._content_center()
        panel = Panel(
            id=new_id("pnl"),
            name=f"Vignetta {len(self.controller.page.panels) + 1}",
            x=cx - 30,
            y=cy - 40,
            w=60,
            h=80,
            z=self._next_z_panels(),
        )
        self.controller.add_element(panel, "Aggiungi vignetta")

    def _next_z_panels(self) -> float:
        page = self.controller.page
        return max([p.z for p in page.panels] + [0.0]) + 1

    def add_balloon(self, kind: str | None = None) -> None:
        cx, cy = self._content_center()
        b = Balloon(
            id=new_id("bal"),
            kind=kind or "oval",
            x=cx - 22,
            y=cy - 14,
            w=44,
            h=28,
            tail_x=cx,
            tail_y=cy + 34,
            tail_dots=2 if kind == "cloud" else 3,
            z=max([x.z for x in self.controller.page.balloons] + [0.0]) + 1,
        )
        self.controller.add_element(b, "Aggiungi fumetto")
        self.controller.select(b)

    def add_text(self) -> None:
        cx, cy = self._content_center()
        t = TextBox(
            id=new_id("txt"),
            text="BOOM!",
            x=cx - 30,
            y=cy - 10,
            w=60,
            h=20,
            z=max([x.z for x in self.controller.page.texts] + [0.0]) + 1,
        )
        self.controller.add_element(t, "Aggiungi testo")
        self.controller.select(t)
        self.controller.edit_text(t)

    def choose_photo(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        panels = self.controller.page.panels
        if not panels:
            self.controller.apply_template("splash")
            panels = self.controller.page.panels
        labels = [f"Vignetta {i + 1}" for i in range(len(panels))]
        current = 0
        sel = self.controller.selection
        if isinstance(sel, Panel) and sel in panels:
            current = panels.index(sel)
        idx, ok = QInputDialog.getItem(self, "Foto", "Inserisci nella vignetta:", labels, current, False)
        if not ok:
            return
        self.controller.choose_photo_for(panels[labels.index(idx)])

    # ------------------------------------------------------------------ file
    def new_document(self) -> None:
        if not self._confirm_save_changes("creare un nuovo fumetto"):
            return
        self._start_new_document()
        self._status("Nuovo fumetto creato.")

    def close_project(self) -> None:
        """Chiude il progetto corrente e lascia aperto un documento vuoto."""
        if not self._confirm_save_changes("chiudere il progetto"):
            return
        self._start_new_document()
        self._status("Progetto chiuso.")

    def _start_new_document(self) -> None:
        self._clear_recovery()
        self.doc = ComicDocument()
        self.controller.doc = self.doc
        self.controller.undo.clear()
        self.toggle_guide("show_grid", True)
        self.tools_panel.guide_buttons["show_grid"].setChecked(True)
        self.controller.load_page(0)
        self.pages_panel.refresh()
        self._clean_document_state = self.doc.to_dict()
        self._dirty = False
        self._update_title()

    def open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            translate("Apri progetto"),
            project_dialog_directory(),
            translate(f"Progetto Fumetto (*{PROJECT_SUFFIX})"),
        )
        if not path:
            return
        try:
            doc = load_project(path)
        except ProjectError as exc:
            QMessageBox.critical(self, "Apertura non riuscita", str(exc))
            return
        remember_project_path(path)
        if not self._confirm_save_changes("aprire un altro progetto"):
            return
        self._clear_recovery()
        self.doc = doc
        self.controller.doc = doc
        self.controller.undo.clear()
        self.controller.load_page(0)
        self.pages_panel.refresh()
        self._clean_document_state = self.doc.to_dict()
        self._dirty = False
        self._update_title()
        self._status(f"Progetto aperto: {os.path.basename(path)}")

    def _confirm_save_changes(self, action: str) -> bool:
        """Chiede se salvare le modifiche prima di sostituire o chiudere il documento."""
        if not getattr(self, "_dirty", False):
            return True
        message = QMessageBox(self)
        message.setIcon(QMessageBox.Warning)
        message.setWindowTitle("Modifiche non salvate")
        message.setText(f"Vuoi salvare le modifiche prima di {action}?")
        save_button = message.addButton(QMessageBox.Save)
        discard_button = message.addButton(QMessageBox.Discard)
        cancel_button = message.addButton(QMessageBox.Cancel)
        save_button.setText("Salva")
        discard_button.setText("Scarta")
        cancel_button.setText("Annulla")
        message.setDefaultButton(save_button)
        message.exec()
        clicked = message.clickedButton()
        if clicked is None:
            return False
        clicked_standard_button = message.standardButton(clicked)
        if clicked_standard_button == QMessageBox.Save:
            return self.save_project()
        return clicked_standard_button == QMessageBox.Discard

    def save_project(self) -> bool:
        if not self.doc.path:
            return self.save_project_as()
        try:
            save_project(self.doc, self.doc.path)
        except ProjectError as exc:
            QMessageBox.critical(self, "Salvataggio non riuscito", str(exc))
            return False
        self._clear_recovery()
        self._clean_document_state = self.doc.to_dict()
        self._dirty = False
        self._update_title()
        self._status(f"Salvato: {self.doc.path}")
        self._show_save_success()
        return True

    def save_project_as(self) -> bool:
        dialog = QFileDialog(
            self,
            translate("Salva progetto"),
            default_project_path(self.doc.title),
        )
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setNameFilter(translate(f"Progetto Fumetto (*{PROJECT_SUFFIX})"))
        dialog.setDefaultSuffix(PROJECT_SUFFIX.lstrip("."))
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        selected_files = dialog.selectedFiles()
        if not selected_files:
            return False
        path = selected_files[0]
        try:
            save_project(self.doc, path)
        except ProjectError as exc:
            QMessageBox.critical(self, "Salvataggio non riuscito", str(exc))
            return False
        self._clear_recovery()
        self._clean_document_state = self.doc.to_dict()
        self._dirty = False
        self._update_title()
        self._status(f"Salvato: {self.doc.path}")
        self._show_save_success()
        return True

    def _show_save_success(self) -> None:
        message = QMessageBox(
            QMessageBox.Icon.Information,
            "Salvataggio completato",
            "Il progetto è stato salvato correttamente.",
            QMessageBox.StandardButton.NoButton,
            self,
        )
        QTimer.singleShot(2000, message.accept)
        message.exec()

    def print_preview(self) -> None:
        from ui.print_preview import PrintPreviewDialog

        dlg = PrintPreviewDialog(self.doc, self.controller.page_index, self)
        dlg.exec()

    def print_document(self, options=None) -> None:
        from export.pdf_export import PdfOptions
        from ui.printing import print_document

        opts = options or PdfOptions(dpi=300, include_bleed=False, crop_marks=False)
        try:
            if print_document(self.doc, opts, self, lambda _f, message: self._status(message)):
                self._status("Stampa inviata alla stampante.")
        except Exception as exc:
            QMessageBox.critical(self, "Errore di stampa", str(exc))

    def export_page(self) -> None:
        from export.image_export import RenderOptions, export_page_image
        from ui.export_dialogs import export_dialog_path, remember_export_path

        path, _ = QFileDialog.getSaveFileName(
            self,
            translate("Esporta pagina"),
            export_dialog_path(f"pagina_{self.controller.page_index + 1}.png"),
            translate("Immagini (*.png *.jpg *.tif)"),
        )
        if not path:
            return
        remember_export_path(path)
        opts = RenderOptions(dpi=300, include_bleed=True, crop_marks=True, color_mode="rgb")
        try:
            export_page_image(self.controller.page, path, opts, lambda f, m: self._status(m))
        except Exception as exc:  # pragma: no cover
            QMessageBox.critical(self, "Errore", str(exc))
            return
        self._status(f"Pagina esportata: {path}")

    # ------------------------------------------------------------------ font & testo
    def _current_text_target(self) -> Balloon | TextBox | None:
        try:
            sel = self.controller.selection
            if isinstance(sel, (Balloon, TextBox)):
                return sel
        except Exception:
            return None
        try:
            scene = getattr(self.controller, "scene", None)
            if scene is not None:
                for item in scene.selectedItems():
                    el = getattr(item, "balloon", None) or getattr(item, "box", None)
                    if isinstance(el, (Balloon, TextBox)):
                        return el
        except (RuntimeError, Exception):
            pass
        return None

    def _update_font_toolbar(self) -> None:
        target = self._current_text_target()
        has_text = target is not None
        for a in (
            getattr(self, "act_font_bigger", None),
            getattr(self, "act_font_smaller", None),
            getattr(self, "act_font_bold", None),
            getattr(self, "act_font_italic", None),
            getattr(self, "act_font_uppercase", None),
        ):
            if a is not None:
                a.setEnabled(has_text)
        if hasattr(self, "font_combo"):
            self.font_combo.setEnabled(has_text)
        if hasattr(self, "font_size_spin"):
            self.font_size_spin.setEnabled(has_text)

        if not has_text or target is None:
            return

        font_fam = getattr(target, "font_family", "Bubble Sans")
        font_sz = float(getattr(target, "font_size_pt", 11.0))
        bold = bool(getattr(target, "bold", False))
        italic = bool(getattr(target, "italic", False))
        upper = bool(getattr(target, "uppercase", False))

        if hasattr(self, "font_combo"):
            self.font_combo.blockSignals(True)
            idx = self.font_combo.findText(font_fam)
            if idx >= 0:
                self.font_combo.setCurrentIndex(idx)
            self.font_combo.blockSignals(False)

        if hasattr(self, "font_size_spin"):
            self.font_size_spin.blockSignals(True)
            self.font_size_spin.setValue(font_sz)
            self.font_size_spin.blockSignals(False)

        if hasattr(self, "act_font_bold"):
            self.act_font_bold.blockSignals(True)
            self.act_font_bold.setChecked(bold)
            self.act_font_bold.blockSignals(False)

        if hasattr(self, "act_font_italic"):
            self.act_font_italic.blockSignals(True)
            self.act_font_italic.setChecked(italic)
            self.act_font_italic.blockSignals(False)

        if hasattr(self, "act_font_uppercase"):
            self.act_font_uppercase.blockSignals(True)
            self.act_font_uppercase.setChecked(upper)
            self.act_font_uppercase.blockSignals(False)

        if hasattr(self, "font_menu_actions"):
            for fam, act in self.font_menu_actions.items():
                act.blockSignals(True)
                act.setChecked(fam.lower() == font_fam.lower())
                act.blockSignals(False)

    def _on_toolbar_font_family_changed(self, family: str) -> None:
        target = self._current_text_target()
        if target is None:
            return
        if getattr(target, "font_family", "") != family:
            self._set_font_family(family)

    def _on_toolbar_font_size_changed(self, size: float) -> None:
        target = self._current_text_target()
        if target is None:
            return
        if abs(getattr(target, "font_size_pt", 0.0) - size) > 0.01:
            self._set_font_size(size)

    def _set_font_family(self, family: str) -> None:
        target = self._current_text_target()
        if target is None:
            return
        self.controller.set_property(target, "font_family", family, text=f"Font: {family}")
        self.properties.show_element(target)
        self._update_font_toolbar()
        self._mark_dirty()
        self._status(f"Font impostato: {family}")

    def install_fonts(self) -> None:
        """Importa font TTF/OTF nella cartella utente e aggiorna le scelte."""
        from core.fonts import install_font_file

        paths, _ = QFileDialog.getOpenFileNames(
            self,
            translate("Installa font"),
            "",
            translate("Font TrueType/OpenType (*.ttf *.otf)"),
        )
        if not paths:
            return

        installed: list[str] = []
        errors: list[str] = []
        for path in paths:
            try:
                installed.extend(install_font_file(Path(path)))
            except (OSError, ValueError) as exc:
                errors.append(f"{Path(path).name}: {exc}")

        if installed:
            self._refresh_font_choices()
        if errors:
            QMessageBox.warning(self, "Problemi durante l'installazione", "\n".join(errors))
        if installed:
            names = ", ".join(sorted(set(installed)))
            QMessageBox.information(self, "Font installati", f"Disponibili da subito:\n{names}")

    def _refresh_font_choices(self) -> None:
        """Aggiorna toolbar, menu e proprietà dopo l'importazione di font."""
        from core.fonts import registry

        families = registry().families()
        current_family = self.font_combo.currentText()
        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        self.font_combo.addItems(families)
        index = self.font_combo.findText(current_family)
        if index >= 0:
            self.font_combo.setCurrentIndex(index)
        self.font_combo.blockSignals(False)

        for action in self.font_menu_actions.values():
            action.deleteLater()
        self.font_family_menu.clear()
        self.font_menu_actions.clear()
        for family in families:
            action = QAction(family, self)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked=False, name=family: self._set_font_family(name))
            self.font_family_menu.addAction(action)
            self.font_menu_actions[family] = action

        self.properties.show_element(self.controller.selection, preserve_scroll=True)
        self._update_font_toolbar()

    def _set_font_size(self, size: float) -> None:
        target = self._current_text_target()
        if target is None:
            return
        clamped = max(4.0, min(144.0, size))
        self.controller.set_property(target, "font_size_pt", clamped, text=f"Dimensione font: {clamped:.1f} pt")
        self.properties.show_element(target)
        self._update_font_toolbar()
        self._mark_dirty()
        self._status(f"Dimensione font: {clamped:.1f} pt")

    def font_increase(self, step: float = 1.0) -> None:
        target = self._current_text_target()
        if target is None:
            self._status("Seleziona un fumetto o un testo per modificare il font.")
            return
        curr = float(getattr(target, "font_size_pt", 11.0))
        self._set_font_size(curr + step)

    def font_decrease(self, step: float = 1.0) -> None:
        target = self._current_text_target()
        if target is None:
            self._status("Seleziona un fumetto o un testo per modificare il font.")
            return
        curr = float(getattr(target, "font_size_pt", 11.0))
        self._set_font_size(curr - step)

    def font_toggle_bold(self) -> None:
        target = self._current_text_target()
        if target is None:
            return
        new_val = not getattr(target, "bold", False)
        self.controller.set_property(target, "bold", new_val, text="Attiva/disattiva grassetto")
        self.properties.show_element(target)
        self._update_font_toolbar()
        self._mark_dirty()
        self._status(f"Grassetto: {'attivo' if new_val else 'disattivato'}")

    def font_toggle_italic(self) -> None:
        target = self._current_text_target()
        if target is None:
            return
        new_val = not getattr(target, "italic", False)
        self.controller.set_property(target, "italic", new_val, text="Attiva/disattiva corsivo")
        self.properties.show_element(target)
        self._update_font_toolbar()
        self._mark_dirty()
        self._status(f"Corsivo: {'attivo' if new_val else 'disattivato'}")

    def font_toggle_uppercase(self) -> None:
        target = self._current_text_target()
        if target is None:
            return
        new_val = not getattr(target, "uppercase", False)
        self.controller.set_property(target, "uppercase", new_val, text="Attiva/disattiva MAIUSCOLO")
        self.properties.show_element(target)
        self._update_font_toolbar()
        self._mark_dirty()
        self._status(f"MAIUSCOLO: {'attivo' if new_val else 'disattivato'}")

    def _edit_selected_text(self) -> None:
        target = self._current_text_target()
        if target is None:
            self._status("Nessun fumetto o testo selezionato da modificare.")
            return
        self.controller.edit_text(target)

    # ------------------------------------------------------------------ documentazione & aiuto
    def show_documentation(self) -> None:
        from ui.documentation_dialog import DocumentationDialog

        dlg = DocumentationDialog(self)
        dlg.exec()

    def open_manual_file(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from ui.documentation_dialog import manual_path

        path = manual_path()
        if path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            self._status(f"Aperto manuale: {path.name}")
        else:
            QMessageBox.warning(self, "Attenzione", f"File manuale non trovato:\n{path}")

    def open_docs_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from ui.documentation_dialog import manual_path

        docs_dir = manual_path().parent
        if docs_dir.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(docs_dir)))
            self._status(f"Aperta cartella documentazione: {docs_dir}")
        else:
            QMessageBox.warning(self, "Attenzione", f"Cartella documentazione non trovata:\n{docs_dir}")

    def show_shortcuts(self) -> None:
        text = (
            f"<h3>{translate('Scorciatoie principali')}</h3>"
            "<table cellpadding='3'>"
            f"<tr><td><b>F1</b></td><td>{translate('Documentazione ed utilizzo')}</td></tr>"
            f"<tr><td><b>F2</b></td><td>{translate('Modifica testo selezionato')}</td></tr>"
            f"<tr><td><b>Ctrl+Shift+&gt;</b></td><td>{translate('Ingrandisci font (+1 pt)')}</td></tr>"
            f"<tr><td><b>Ctrl+Shift+&lt;</b></td><td>{translate('Riduci font (-1 pt)')}</td></tr>"
            f"<tr><td><b>Ctrl+Shift+B</b></td><td>{translate('Grassetto')}</td></tr>"
            f"<tr><td><b>Ctrl+Shift+I</b></td><td>{translate('Corsivo')}</td></tr>"
            f"<tr><td><b>Ctrl+Z / Ctrl+Y</b></td><td>{translate('Annulla / Ripristina')}</td></tr>"
            f"<tr><td><b>Ctrl+S / Ctrl+Shift+S</b></td><td>{translate('Salva / Salva con nome')}</td></tr>"
            f"<tr><td><b>Ctrl+D</b></td><td>{translate('Duplica elemento')}</td></tr>"
            f"<tr><td><b>Del</b></td><td>{translate('Elimina selezione')}</td></tr>"
            f"<tr><td><b>← ↑ → ↓</b></td><td>{translate('Sposta selezione di 1 mm (Maiusc: 10 mm)')}</td></tr>"
            f"<tr><td><b>Ctrl+Shift+] / [</b></td><td>{translate('Porta avanti / In fondo')}</td></tr>"
            f"<tr><td><b>Ctrl+L</b></td><td>{translate('Blocca / Sblocca elemento')}</td></tr>"
            f"<tr><td><b>Ctrl+P</b></td><td>{translate('Anteprima/Esporta')}</td></tr>"
            f"<tr><td><b>Ctrl+Shift+P</b></td><td>{translate('Stampa')}</td></tr>"
            f"<tr><td><b>Ctrl+T</b></td><td>{translate('Attiva/Disattiva tema scuro')}</td></tr>"
            "</table>"
        )
        QMessageBox.information(self, "Scorciatoie da tastiera", text)

    def _icc_info(self) -> str:
        from core import color

        return color.describe_available()

    def about(self) -> None:
        QMessageBox.about(
            self,
            "Fumetto Studio",
            f"<b>Fumetto Studio</b><br>{translate('Fumetti dalle fotografie, pronti per la stampa.')}<br><br>"
            f"{translate('Anteprima leggera e export nitido a 300/600 DPI.')}<br>"
            f"{translate('Bordi, fumetti e testi vettoriali; font liberi in')} "
            "<code>assets/fonts</code>.<br><br>"
            f"{translate('Scorciatoie: Ctrl+Z / Ctrl+Y, Ctrl+S, Del, Ctrl+D, Ctrl+P.')}<br><br>"
            + f"<small>{self._icc_info()}</small>",
        )

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape) and self.controller.crop_mode:
            self.controller.set_crop_mode(False)
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        if not self._confirm_save_changes("uscire"):
            event.ignore()
            return
        event.accept()
        self._clear_recovery()
