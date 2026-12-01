"""Pannello proprietà a destra: pagina, elemento selezionato, effetto foto.

Ogni modifica passa dal controller (``set_property`` / ``update_effect``) e quindi
finisce nello stack di undo, tranne l'effetto che usa il merge per non
riempire la cronologia durante il trascinamento degli slider.
"""

from __future__ import annotations

import math
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.fonts import registry
from core.page_formats import PAGE_FORMATS
from models.document import (
    BALLOON_KINDS,
    BANNER_BORDER_STYLES,
    BORDER_STYLES,
    FIT_MODES,
    ORIENTATIONS,
    PAPER_KINDS,
    Balloon,
    Page,
    PageSettings,
    Panel,
    Sticker,
    TextBox,
    TitleStyle,
)
from ui.i18n import translate
from ui.photo_pipeline import photo_offset_limits
from ui.widgets import ColorButton, FontPreviewCombo, NumericSpinBox, SliderRow


class PropertiesPanel(QScrollArea):
    """Pannello a schede che mostra le proprietà di pagina o dell'elemento."""

    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._element = None
        self._panel = None
        self._photo_offset_rows: dict[str, SliderRow] = {}
        self._banner_image_offset_rows: dict[str, SliderRow] = {}
        self._balloon_auto_size_check: QCheckBox | None = None
        self._balloon_font_size_row: SliderRow | None = None
        self._building = False
        self._show_generation = 0
        self.setWidgetResizable(True)
        self.root = QWidget()
        self.layout = QVBoxLayout(self.root)
        self.layout.setContentsMargins(8, 8, 8, 8)
        self.layout.setSpacing(6)
        self.header = QLabel("Nessuna selezione")
        f = self.header.font()
        f.setBold(True)
        f.setPointSize(f.pointSize() + 1)
        self.header.setFont(f)
        self.layout.addWidget(self.header)
        self.body = QVBoxLayout()
        self.body.setSpacing(6)
        self.layout.addLayout(self.body)
        self.layout.addStretch(1)
        self.setWidget(self.root)
        self.controller.selection_changed.connect(self.show_element)
        self.controller.page_changed.connect(lambda _i: self.show_element(self.controller.selection))
        self.controller.document_changed.connect(self._on_document_changed)
        self.show_element(None)

    # ------------------------------------------------------------------
    def _clear(self) -> None:
        while self.body.count():
            item = self.body.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                PropertiesPanel._clear_layout(item.layout())

    def show_element(self, element, preserve_scroll: bool = False) -> None:
        """Ricostruisce il pannello per l'elemento selezionato."""
        scroll_value = self.verticalScrollBar().value() if preserve_scroll else 0
        self._show_generation += 1
        generation = self._show_generation
        self._element = element
        self._photo_offset_rows = {}
        self._banner_image_offset_rows = {}
        self._building = True
        self._clear()
        try:
            if element is None or isinstance(element, Page):
                self.header.setText(f"Pagina {self.controller.page_index + 1}")
                self._build_page()
            elif isinstance(element, Panel):
                self.header.setText("Vignetta")
                self._build_panel(element)
            elif isinstance(element, Balloon):
                self.header.setText("Fumetto")
                self._build_balloon(element)
            elif isinstance(element, TextBox):
                self.header.setText("Testo")
                self._build_textbox(element)
            elif isinstance(element, Sticker):
                self.header.setText("Sticker")
                self._build_sticker(element)
            elif isinstance(element, TitleStyle):
                self.header.setText("Titolo")
                self._build_title(element)
            else:
                # Debug: mostra il tipo dell'elemento non riconosciuto
                type_name = type(element).__name__ if element is not None else "None"
                self.header.setText(f"Elemento ({type_name})")
        finally:
            self._building = False
        self.body.addStretch(1)
        # Forza l'aggiornamento immediato del widget
        self.root.update()
        self.root.repaint()
        if preserve_scroll:
            QTimer.singleShot(
                0,
                lambda: self._restore_scroll_position(generation, scroll_value),
            )
        else:
            self.ensureVisible(0, 0)

    def _restore_scroll_position(self, generation: int, value: int) -> None:
        """Ripristina lo scroll dopo il layout, se nel frattempo non è cambiata selezione."""
        if generation != self._show_generation:
            return
        # Aspetta che il layout sia calcolato e la scrollbar abbia il range corretto
        scrollbar = self.verticalScrollBar()
        max_value = scrollbar.maximum()
        if max_value == 0:
            # Layout non pronto, riprova tra poco
            QTimer.singleShot(0, lambda: self._restore_scroll_position(generation, value))
            return
        # Clampa il valore al range attuale
        clamped_value = min(value, max_value)
        scrollbar.setValue(clamped_value)

    # ------------------------------------------------------------------ utils
    def _add(self, widget: QWidget) -> None:
        self.body.addWidget(widget)

    def _row(self, label: str, *widgets: QWidget) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lab = QLabel(label)
        lab.setMinimumWidth(78)
        lay.addWidget(lab)
        for w in widgets:
            lay.addWidget(w, 1)
        return box

    def _group(self, title: str) -> QVBoxLayout:
        box = QGroupBox(title)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(8, 14, 8, 8)
        lay.setSpacing(4)
        self._add(box)
        return lay

    def _slider(
        self,
        parent_layout,
        label: str,
        obj,
        attr: str,
        lo: float,
        hi: float,
        step: float = 1.0,
        decimals: int = 0,
        suffix: str = "",
        text: str = "Modifica valore",
    ) -> SliderRow:
        row = SliderRow(label, lo, hi, float(getattr(obj, attr)), step, decimals, suffix)
        row.value_changed.connect(lambda v: self._change(obj, attr, v, text, merge=True))
        row.value_committed.connect(lambda v: self._commit())
        parent_layout.addWidget(row)
        return row

    def _unbounded_number(self, parent_layout, label: str, obj, attr, step: float = 0.05) -> NumericSpinBox:
        spin = NumericSpinBox()
        spin.setObjectName("balloonTailCurve")
        spin.setDecimals(2)
        spin.setRange(-sys.float_info.max, sys.float_info.max)
        spin.setSingleStep(step)
        spin.setValue(float(getattr(obj, attr)))
        spin.valueChanged.connect(lambda value: self._change(obj, attr, value, "Curva coda", merge=True))
        parent_layout.addWidget(self._row(label, spin))
        return spin

    def _change(self, obj, attr: str, value, text: str = "Modifica", merge: bool = False) -> None:
        if getattr(obj, attr, None) == value:
            return
        if (
            isinstance(obj, Balloon)
            and attr == "font_size_pt"
            and self._balloon_auto_size_check is not None
            and self._balloon_auto_size_check.isChecked()
        ):
            self._balloon_auto_size_check.blockSignals(True)
            self._balloon_auto_size_check.setChecked(False)
            self._balloon_auto_size_check.blockSignals(False)
        # Durante il merge, non ricostruire il pannello
        if merge:
            self._building = True
        try:
            self.controller.set_property(obj, attr, value, text=text, merge=merge)
        finally:
            if merge:
                self._building = False
    def _commit(self) -> None:
        """Fine trascinamento di un cursore: chiude il merge nello stack."""

    def _combo(
        self, parent_layout, label: str, items: dict[str, str], obj, attr: str, text: str = "Modifica"
    ) -> QComboBox:
        combo = QComboBox()
        combo.setProperty("i18nTranslateItems", True)
        for key, lab in items.items():
            combo.addItem(lab, key)
        current = getattr(obj, attr, None)
        idx = combo.findData(current)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.currentIndexChanged.connect(lambda i: self._change(obj, attr, combo.itemData(i), text))
        parent_layout.addWidget(self._row(label, combo))
        return combo

    def _check(self, parent_layout, label: str, obj, attr: str, text: str = "Attiva/disattiva") -> QCheckBox:
        box = QCheckBox(label)
        box.setChecked(bool(getattr(obj, attr, False)))
        box.toggled.connect(lambda v: self._change(obj, attr, bool(v), text))
        parent_layout.addWidget(box)
        return box

    def _color(
        self, parent_layout, label: str, obj, attr: str, *, use_native_dialog: bool = True
    ) -> ColorButton:
        btn = ColorButton(
            str(getattr(obj, attr, "#000000")),
            use_native_dialog=use_native_dialog,
        )
        # Prevenire il rebuild del pannello durante il dialogo di selezione colore.
        btn.dialog_about_to_open.connect(lambda: setattr(self, "_building", True))
        # Ripristinare lo stato del pannello quando il dialogo si chiude.
        btn.dialog_closed.connect(lambda: setattr(self, "_building", False))
        # Il colore viene applicato prima del segnale di chiusura del dialogo.
        btn.color_selected.connect(lambda c: self._change(obj, attr, c, "Cambia colore"))
        parent_layout.addWidget(self._row(label, btn))
        return btn

    def _font_combo(self, parent_layout, obj) -> FontPreviewCombo:
        combo = FontPreviewCombo(registry())
        idx = combo.findText(getattr(obj, "font_family", ""))
        if idx >= 0:
            combo.setCurrentIndex(idx)

        def change_font(_index: int) -> None:
            was_building = self._building
            self._building = True
            try:
                self._change(obj, "font_family", combo.current_family(), "Cambia font")
            finally:
                self._building = was_building

        combo.currentIndexChanged.connect(change_font)
        parent_layout.addWidget(self._row("Font", combo))
        return combo

    # ------------------------------------------------------------------ pagina
    def _build_page(self) -> None:
        page = self.controller.page
        s: PageSettings = page.settings

        lay = self._group("Formato pagina")
        combo = QComboBox()
        combo.setObjectName("pageFormat")
        combo.setProperty("i18nTranslateItems", True)
        for key, fmt in PAGE_FORMATS.items():
            combo.addItem(fmt.label, key)
        idx = combo.findData(s.format_key)
        combo.setCurrentIndex(max(0, idx))
        combo.currentIndexChanged.connect(
            lambda i: self._change_settings("format_key", combo.itemData(i), "Cambia formato")
        )
        lay.addWidget(self._row("Formato", combo))
        orient = QComboBox()
        orient.setObjectName("pageOrientation")
        orient.setProperty("i18nTranslateItems", True)
        for key, lab in ORIENTATIONS.items():
            orient.addItem(lab, key)
        orient.setCurrentIndex(max(0, orient.findData(s.orientation)))
        orient.currentIndexChanged.connect(
            lambda i: self._change_settings("orientation", orient.itemData(i), "Cambia orientamento")
        )
        lay.addWidget(self._row("Orientamento", orient))
        page_width, page_height = s.size()
        for axis, label, value in (("width", "Largh. mm", page_width), ("height", "Alt. mm", page_height)):
            spin = QSpinBox()
            spin.setObjectName(f"page{axis.title()}Mm")
            spin.setRange(20, 2000)
            spin.setValue(int(round(value)))
            spin.setEnabled(s.format_key == "custom")
            spin.valueChanged.connect(lambda v, a=axis: self._change_custom_dimension(a, float(v)))
            lay.addWidget(self._row(label, spin))

        lay = self._group("Guide e stampa (mm)")
        for attr, label in (
            ("margin_mm", "Margine"),
            ("safe_mm", "Safe area"),
            ("bleed_mm", "Bleed"),
            ("gutter_mm", "Gutter"),
        ):
            spin = QSpinBox()
            spin.setRange(0, 60)
            spin.setValue(int(round(getattr(s, attr))))
            spin.setSuffix(" mm")
            spin.valueChanged.connect(
                lambda v, a=attr: self._change_settings(a, float(v), "Cambia parametri di stampa")
            )
            lay.addWidget(self._row(label, spin))

        lay = self._group("Sfondo")
        paper = QComboBox()
        paper.setProperty("i18nTranslateItems", True)
        for key, lab in PAPER_KINDS.items():
            paper.addItem(lab, key)
        paper.setCurrentIndex(max(0, paper.findData(s.paper)))
        paper.currentIndexChanged.connect(lambda i: self._change_settings("paper", paper.itemData(i), "Cambia sfondo"))
        lay.addWidget(self._row("Carta", paper))
        if s.paper == "color":
            btn = ColorButton(s.paper_color)
            # Prevenire rebuild del pannello durante il dialogo nativo di selezione colore
            btn.dialog_about_to_open.connect(lambda: setattr(self, "_building", True))
            btn.dialog_closed.connect(lambda: setattr(self, "_building", False))
            btn.color_selected.connect(lambda c: self._change_settings("paper_color", c, "Cambia colore sfondo"))
            lay.addWidget(self._row("Colore", btn))
        bg_path = QLabel(s.background_image_path or "Nessuna immagine")
        bg_path.setToolTip(s.background_image_path)
        lay.addWidget(self._row("Immagine", bg_path))
        choose_bg = QPushButton("Scegli immagine...")
        choose_bg.clicked.connect(
            lambda: self._choose_page_background_image(s.background_image_path)
        )
        lay.addWidget(choose_bg)
        if s.background_image_path:
            remove_bg = QPushButton("Rimuovi immagine")
            remove_bg.clicked.connect(lambda: self.controller.set_page_background_image(None))
            lay.addWidget(remove_bg)

        lay = self._group("Guide a schermo")
        scene = self.controller.scene
        for label, attr in (
            ("Bleed", "show_bleed"),
            ("Safe area", "show_safe"),
            ("Margini", "show_margins"),
            ("Griglia", "show_grid"),
            ("Snap", "snap_enabled"),
        ):
            box = QCheckBox(label)
            box.setChecked(bool(getattr(scene, attr)))
            box.toggled.connect(lambda v, a=attr: self._toggle_scene(a, v))
            lay.addWidget(box)

        lay = self._group("Titolo della pagina")
        title = page.title
        self._check(lay, "Titolo visibile", title, "enabled")
        self._check(lay, "Banner stile copertina", title, "banner")
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        b1 = QPushButton("Titolo del fumetto su questa pagina")
        b1.clicked.connect(lambda: self._change(title, "text", self.controller.doc.title.upper(), "Titolo pagina"))
        bl.addWidget(b1)
        lay.addWidget(box)

    def _change_settings(self, attr: str, value, text: str) -> None:
        """Modifica PaginaSettings con undo (snapshot dedicato)."""
        if self._building:
            return
        page = self.controller.page
        import copy

        old = copy.deepcopy(page.settings.to_dict())
        settings = page.settings
        if attr == "format_key" and value == "custom":
            width, height = settings.size()
            if settings.orientation == "landscape":
                settings.custom_w_mm, settings.custom_h_mm = height, width
            else:
                settings.custom_w_mm, settings.custom_h_mm = width, height
        elif attr == "format_key" and value in PAGE_FORMATS:
            page_format = PAGE_FORMATS[value]
            settings.custom_w_mm = page_format.width_mm
            settings.custom_h_mm = page_format.height_mm
        setattr(settings, attr, value)
        new = copy.deepcopy(page.settings.to_dict())
        if old != new:
            self.controller.undo_push_settings(text, old, new)

    def _change_custom_dimension(self, axis: str, value: float) -> None:
        """Aggiorna una dimensione personalizzata espressa nell'orientamento visibile."""
        if self._building:
            return
        landscape = self.controller.page.settings.orientation == "landscape"
        attr = "custom_w_mm" if (axis == "width") != landscape else "custom_h_mm"
        self._change_settings(attr, value, "Cambia formato")

    def _choose_page_background_image(self, current_path: str) -> None:
        # Prevenire rebuild del pannello durante il dialogo nativo
        self._building = True
        try:
            # Usa il metodo statico getOpenFileName() che è bloccante e funziona correttamente
            # con i dialoghi nativi del sistema operativo (incluso xdg-desktop-portal su Linux)
            path, _ = QFileDialog.getOpenFileName(
                self,
                translate("Scegli immagine di sfondo"),
                self.controller.last_photo_dir or current_path,
                translate("Immagini (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.gif)"),
            )
            if path:
                from PySide6.QtGui import QImage
                if QImage(path).isNull():
                    QMessageBox.warning(self, "Immagine non valida", f"Impossibile caricare l'immagine:\n{path}")
                else:
                    # Chiama il controller PRIMA di resettare _building
                    # così il document_changed emesso dal controller trova _building=True
                    self.controller.set_page_background_image(path)
        finally:
            # Resetta _building DOPO che il controller ha finito (anche in caso di errore/annullamento)
            self._building = False

    def _toggle_scene(self, attr: str, value: bool) -> None:
        if self._building:
            return
        setattr(self.controller.scene, attr, value)
        if self.controller.view is not None:
            self.controller.view.viewport().update()
        self.controller.scene.update()

    # ------------------------------------------------------------------ vignetta
    def _build_panel(self, panel: Panel) -> None:
        self._panel = panel
        self._fill_panel_body(panel)

    def _fill_panel_body(self, panel: Panel) -> None:
        lay = self._group("Vignetta")
        name = QLineEdit(panel.name)
        name.setPlaceholderText("Nome della vignetta")
        name.editingFinished.connect(
            lambda: self._change(
                panel,
                "name",
                name.text().strip() or f"Vignetta {self._panel_number(panel)}",
                "Rinomina vignetta",
            )
        )
        lay.addWidget(self._row("Nome", name))
        lock_check = QCheckBox("Vignetta bloccata")
        lock_check.setChecked(panel.locked)
        lock_check.toggled.connect(lambda value: self.controller.set_lock_state(panel, value))
        lay.addWidget(lock_check)

        lay = self._group("Foto")
        if panel.photo is None:
            b = QPushButton("Scegli foto…")
            b.clicked.connect(lambda: self.controller.choose_photo_for(panel))
            lay.addWidget(b)
        else:
            fit_combo = self._combo(lay, "Adatta", FIT_MODES, panel.photo, "fit", "Adatta foto")
            fit_combo.currentIndexChanged.connect(lambda _i: self._update_photo_offset_ranges(panel))
            zoom_row = self._slider(lay, "Zoom", panel.photo, "zoom", 0.1, 20.0, 0.05, 2, "×", "Zoom foto")
            zoom_row.value_changed.connect(lambda _v: self._update_photo_offset_ranges(panel))
            x_limit, y_limit = photo_offset_limits(panel)
            x_limit = max(x_limit, abs(panel.photo.offset_x_mm))
            y_limit = max(y_limit, abs(panel.photo.offset_y_mm))
            self._photo_offset_rows["offset_x_mm"] = self._slider(
                lay, "Offset X", panel.photo, "offset_x_mm", -x_limit, x_limit, 0.5, 1, " mm", "Sposta foto"
            )
            self._photo_offset_rows["offset_y_mm"] = self._slider(
                lay, "Offset Y", panel.photo, "offset_y_mm", -y_limit, y_limit, 0.5, 1, " mm", "Sposta foto"
            )
            rotation_row = self._slider(
                lay, "Rotazione", panel.photo, "rotation_deg", -180, 180, 1, 0, "°", "Ruota foto"
            )
            rotation_row.value_changed.connect(lambda _v: self._update_photo_offset_ranges(panel))
            self._check(lay, "Specchia", panel.photo, "flip_h", "Specchia foto")
            b = QPushButton("✂  Ritaglia / ridimensiona")
            b.setToolTip("Maniglie sui bordi della vignetta e trascinamento della foto (Invio per uscire)")
            b.clicked.connect(self._toggle_crop)
            lay.addWidget(b)
            b2 = QPushButton("Ripristina posizione foto")
            b2.clicked.connect(lambda: self.controller.reset_photo(panel))
            lay.addWidget(b2)
            b = QPushButton("Rimuovi foto")
            b.clicked.connect(lambda: self.controller.remove_photo(panel))
            lay.addWidget(b)

        lay = self._group("Geometria (mm)")
        for attr, label in (("x", "X"), ("y", "Y"), ("w", "Larghezza"), ("h", "Altezza")):
            row = SliderRow(label, -50, 500, float(getattr(panel, attr)), 0.5, 1, " mm")
            row.value_changed.connect(lambda v, a=attr: self._change(panel, a, v, "Sposta/ridimensiona", merge=True))
            if attr in ("w", "h"):
                row.value_changed.connect(lambda _v: self._update_photo_offset_ranges(panel))
            lay.addWidget(row)
        if panel.shape == "polygon":
            info = QLabel(f"Vignetta poligonale: {len(panel.polygon)} vertici (modalità R per spostarli)")
            info.setWordWrap(True)
            lay.addWidget(info)
            btn = QPushButton("Riporta a rettangolo")
            btn.clicked.connect(lambda: self.controller.panel_to_rect(panel))
            lay.addWidget(btn)
        else:
            btn_poly = QPushButton("Rendi poligonale (vertici trascinabili)")
            btn_poly.clicked.connect(lambda: self.controller.polygon_from_rect(panel))
            lay.addWidget(btn_poly)
            row = SliderRow("Inclinazione alto", -30, 30, panel.skew_top_mm, 0.5, 1, " mm")
            row.value_changed.connect(lambda v: self._change(panel, "skew_top_mm", v, "Inclina vignetta", merge=True))
            lay.addWidget(row)
            row = SliderRow("Inclinazione basso", -30, 30, panel.skew_bottom_mm, 0.5, 1, " mm")
            row.value_changed.connect(
                lambda v: self._change(panel, "skew_bottom_mm", v, "Inclina vignetta", merge=True)
            )
            lay.addWidget(row)

        lay = self._group("Bordo")
        self._slider(lay, "Spessore", panel, "border_pt", 0, 20, 0.1, 1, " pt")
        self._combo(lay, "Stile", BORDER_STYLES, panel, "border_style")
        self._color(lay, "Colore", panel, "border_color")
        self._slider(lay, "Angoli", panel, "corner_radius_mm", 0, 20, 0.5, 1, " mm")

        lay = self._group("Didascalia")
        cap = panel.caption
        self._check(lay, "Mostra didascalia", cap, "enabled")
        self._check(lay, "Altezza automatica", cap, "auto_height")
        if not cap.auto_height:
            self._slider(lay, "Altezza", cap, "height_mm", 4, 60, 0.5, 1, " mm")
        self._slider(lay, "Corpo", cap, "font_size_pt", 4, 24, 0.5, 1, " pt")
        self._font_combo(lay, cap)
        self._color(lay, "Testo", cap, "color")
        self._color(lay, "Sfondo", cap, "bg_color")
        self._combo(
            lay,
            "Allineam.",
            {"left": "Sinistra", "center": "Centro", "right": "Destra", "justify": "Giustificato"},
            cap,
            "align",
        )
        self._check(lay, "Grassetto", cap, "bold")
        self._check(lay, "Corsivo", cap, "italic")
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        b = QPushButton("Modifica testo…")
        b.clicked.connect(lambda: self.controller.edit_text(panel))
        rl.addWidget(b)
        lay.addWidget(row)

        if panel.photo is not None:
            self._build_effect(panel)

    def _update_photo_offset_ranges(self, panel: Panel) -> None:
        if panel is not self._panel or panel.photo is None or not self._photo_offset_rows:
            return
        x_limit, y_limit = photo_offset_limits(panel)
        x_limit = max(x_limit, abs(panel.photo.offset_x_mm))
        y_limit = max(y_limit, abs(panel.photo.offset_y_mm))
        self._photo_offset_rows["offset_x_mm"].set_range(-x_limit, x_limit)
        self._photo_offset_rows["offset_y_mm"].set_range(-y_limit, y_limit)

    def _panel_number(self, panel: Panel) -> int:
        try:
            return self.controller.page.panels.index(panel) + 1
        except ValueError:
            return 1

    def _build_effect(self, panel: Panel) -> None:
        """Rimanda al pannello Effetti dedicato (anteprima live e preset)."""
        lay = self._group("Effetto disegno")
        info = QLabel("Effetti, modalità colore e preset sono nel pannello «Effetti».")
        info.setWordWrap(True)
        lay.addWidget(info)
        b = QPushButton("Apri pannello Effetti")
        b.clicked.connect(self._open_effects)
        lay.addWidget(b)

    def _toggle_crop(self) -> None:
        self.controller.toggle_crop_mode()

    def _open_effects(self) -> None:
        win = self.window()
        if hasattr(win, "effects_dock"):
            dock = win.effects_dock()
            if dock is not None:
                dock.raise_()
                win.effects.show_element(self.controller.selection)

    # ------------------------------------------------------------------ fumetto
    def _build_balloon(self, b: Balloon) -> None:
        self._balloon_auto_size_check = None
        self._balloon_font_size_row = None
        self._balloon_image_offset_rows = {}
        lay = self._group("Fumetto")
        kind = QComboBox()
        kind.setProperty("i18nTranslateItems", True)
        for key, lab in BALLOON_KINDS.items():
            kind.addItem(lab, key)
        kind.setCurrentIndex(max(0, kind.findData(b.kind)))
        kind.currentIndexChanged.connect(lambda i: self._change_balloon_kind(b, kind.itemData(i)))
        lay.addWidget(self._row("Tipo", kind))
        tail_dots = QSpinBox()
        tail_dots.setObjectName("balloonTailDots")
        tail_dots.setRange(1, 20)
        tail_dots.setValue(b.tail_dots)
        tail_dots.setToolTip("Numero di pallini della coda")
        tail_dots.valueChanged.connect(lambda value: self._change(b, "tail_dots", value, "Modifica coda"))
        tail_dots_row = self._row("Pallini coda", tail_dots)
        tail_dots_row.setVisible(b.kind in ("cloud", "dashed"))
        kind.currentIndexChanged.connect(
            lambda index: tail_dots_row.setVisible(kind.itemData(index) in ("cloud", "dashed"))
        )
        lay.addWidget(tail_dots_row)
        self._plain_text_button(lay, b)
        self._slider(lay, "Posizione X", b, "x", -50, 500, 0.5, 1, " mm", "Sposta fumetto")
        self._slider(lay, "Posizione Y", b, "y", -50, 500, 0.5, 1, " mm", "Sposta fumetto")
        self._slider(lay, "Larghezza", b, "w", 5, 300, 1, 1, " mm", "Ridimensiona")
        self._slider(lay, "Altezza", b, "h", 5, 300, 1, 1, " mm", "Ridimensiona")
        self._slider(lay, "Coda X", b, "tail_x", -50, 500, 0.5, 1, " mm", "Sposta coda")
        self._slider(lay, "Coda Y", b, "tail_y", -50, 500, 0.5, 1, " mm", "Sposta coda")
        self._slider(lay, "Coda ampiezza", b, "tail_base_mm", 0, 30, 0.5, 1, " mm", "Forma coda")
        self._unbounded_number(lay, "Coda curva", b, "tail_curve")
        self._slider(lay, "Padding", b, "padding_mm", 0, 15, 0.5, 1, " mm")
        self._slider(lay, "Angoli", b, "corner_radius_mm", 0, 30, 0.5, 1, " mm")

        lay = self._group("Testo")
        self._font_combo(lay, b)
        self._balloon_font_size_row = self._slider(lay, "Corpo", b, "font_size_pt", 5, 40, 0.5, 1, " pt")
        self._color(lay, "Colore", b, "text_color")
        self._combo(lay, "Allineam.", {"left": "Sinistra", "center": "Centro", "right": "Destra"}, b, "align")
        self._check(lay, "Grassetto", b, "bold")
        self._check(lay, "Corsivo", b, "italic")
        self._check(lay, "MAIUSCOLO", b, "uppercase")

        lay = self._group("Stile")
        self._color(lay, "Riempimento", b, "fill")
        self._color(lay, "Bordo", b, "border_color")
        self._slider(lay, "Spessore bordo", b, "border_pt", 0, 12, 0.1, 1, " pt")
        self._slider(lay, "Trasparenza", b, "opacity", 0.1, 1, 0.05, 2)
        self._balloon_auto_size_check = self._check(lay, "Adatta al contenitore", b, "auto_size")
        self._slider(lay, "Rotazione", b, "rotation_deg", -45, 45, 1, 0, "°")

        # Immagine di riempimento
        lay = self._group("Immagine")
        image_label = QLabel(b.image_path or "Nessuna immagine")
        image_label.setToolTip(b.image_path)
        lay.addWidget(image_label)
        image_row = QWidget()
        image_layout = QHBoxLayout(image_row)
        image_layout.setContentsMargins(0, 0, 0, 0)
        choose_image = QPushButton("Immagine fumetto…")
        choose_image.clicked.connect(lambda: self._choose_balloon_image(b))
        image_layout.addWidget(choose_image)
        if b.image_path:
            remove_image = QPushButton("Rimuovi")
            remove_image.clicked.connect(lambda: self.controller.set_balloon_image(b, None))
            image_layout.addWidget(remove_image)
        lay.addWidget(image_row)
        if b.image_path:
            fit_combo = self._combo(
                lay, "Adatta immagine", FIT_MODES, b, "image_fit", "Adatta immagine fumetto"
            )
            fit_combo.currentIndexChanged.connect(lambda _i: self._update_balloon_image_offset_ranges(b))
            zoom_row = self._slider(
                lay, "Zoom immagine", b, "image_zoom", 0.1, 20.0, 0.05, 2, "×", "Zoom immagine fumetto"
            )
            zoom_row.value_changed.connect(lambda _v: self._update_balloon_image_offset_ranges(b))
            x_limit, y_limit = self._balloon_image_offset_limits(b)
            self._balloon_image_offset_rows["image_offset_x_mm"] = self._slider(
                lay,
                "Offset X immagine",
                b,
                "image_offset_x_mm",
                -x_limit,
                x_limit,
                0.5,
                1,
                " mm",
                "Sposta immagine fumetto",
            )
            self._balloon_image_offset_rows["image_offset_y_mm"] = self._slider(
                lay,
                "Offset Y immagine",
                b,
                "image_offset_y_mm",
                -y_limit,
                y_limit,
                0.5,
                1,
                " mm",
                "Sposta immagine fumetto",
            )
            rotation_row = self._slider(
                lay,
                "Rotazione immagine",
                b,
                "image_rotation_deg",
                -180,
                180,
                1,
                0,
                "°",
                "Ruota immagine fumetto",
            )
            rotation_row.value_changed.connect(lambda _v: self._update_balloon_image_offset_ranges(b))
            self._check(lay, "Specchia immagine", b, "image_flip_h", "Specchia immagine fumetto")
            reset_image = QPushButton("Ripristina immagine fumetto")
            reset_image.clicked.connect(lambda: self.controller.reset_balloon_image(b))
            lay.addWidget(reset_image)

    def _change_balloon_kind(self, balloon: Balloon, kind: str) -> None:
        """Cambia il tipo di fumetto e adatta la coda (evento unico, annullabile)."""
        if self._building or kind == balloon.kind:
            return
        self.controller.set_balloon_kind(balloon, kind)

    def _plain_text_button(self, lay, element) -> None:
        b = QPushButton("Modifica testo…")
        b.clicked.connect(lambda: self.controller.edit_text(element))
        lay.addWidget(b)

    # ------------------------------------------------------------------ testo
    def _build_sticker(self, sticker: Sticker) -> None:
        layout = self._group("Aspetto")
        self._combo(
            layout,
            "Modalità colore",
            {"color": "A colori", "bw": "Bianco e nero"},
            sticker,
            "color_mode",
            "Cambia modalità colore sticker",
        )
        self._slider(layout, "Contrasto", sticker, "contrast", -100, 100, 1, 0)
        self._slider(layout, "Luminosità", sticker, "brightness", -100, 100, 1, 0)
        layout = self._group("Dimensioni e rotazione")
        self._slider(layout, "Larghezza", sticker, "w", 1.0, 300.0, 1.0, 1, " mm", "Ridimensiona sticker")
        self._slider(layout, "Altezza", sticker, "h", 1.0, 300.0, 1.0, 1, " mm", "Ridimensiona sticker")
        self._slider(
            layout,
            "Rotazione",
            sticker,
            "rotation_deg",
            -180.0,
            180.0,
            1.0,
            0,
            "°",
            "Ruota sticker",
        )

    def _build_textbox(self, t: TextBox) -> None:
        lay = self._group("Testo libero")
        self._plain_text_button(lay, t)
        self._font_combo(lay, t)
        self._slider(lay, "Corpo", t, "font_size_pt", 5, 120, 0.5, 1, " pt")
        self._slider(lay, "Larghezza", t, "w", 5, 400, 1, 1, " mm")
        self._slider(lay, "Altezza", t, "h", 5, 300, 1, 1, " mm")
        self._color(lay, "Colore", t, "color")
        self._check(lay, "Grassetto", t, "bold")
        self._check(lay, "Corsivo", t, "italic")
        self._check(lay, "MAIUSCOLO", t, "uppercase")
        self._slider(lay, "Contorno", t, "outline_pt", 0, 12, 0.1, 1, " pt")
        self._color(lay, "Colore contorno", t, "outline_color")
        shadow_check = self._check(lay, "Ombra", t, "shadow")
        self._color(lay, "Colore ombra", t, "shadow_color")
        shadow_offset = self._slider(lay, "Offset ombra", t, "shadow_offset_mm", 0, 10, 0.2, 1, " mm")
        shadow_offset.setEnabled(t.shadow)
        shadow_check.toggled.connect(shadow_offset.setEnabled)
        self._slider(lay, "Curvatura", t, "curvature", -10, 10, 0.05, 2)
        self._slider(lay, "Spaziatura lettere", t, "letter_spacing_mm", -2, 5, 0.05, 2, " mm")
        self._slider(lay, "Rotazione", t, "rotation_deg", -180, 180, 1, 0, "°")
        self._slider(lay, "Interlinea", t, "line_spacing", 0.8, 2.0, 0.05, 2)
        self._combo(lay, "Allineam.", {"left": "Sinistra", "center": "Centro", "right": "Destra"}, t, "align")

    # ------------------------------------------------------------------ titolo
    def _on_document_changed(self):
        """Refresh properties panel when the document changes (e.g., after undo/redo)."""
        if not self._building:
            self._building = True
            try:
                self.show_element(self._element, preserve_scroll=True)
            finally:
                self._building = False

    def _build_title(self, t: TitleStyle) -> None:
        lay = self._group("Titolo")
        b = QPushButton("Modifica titolo…")
        b.clicked.connect(lambda: self.controller.edit_text(t))
        lay.addWidget(b)
        self._check(lay, "Visibile", t, "enabled")
        self._check(lay, "Banner", t, "banner")
        if t.banner:
            self._color(
                lay,
                "Colore banner",
                t,
                "banner_color",
                use_native_dialog=False,
            )
            self._combo(lay, "Forma bordo", BANNER_BORDER_STYLES, t, "banner_border_style")
            self._slider(lay, "Bordo banner", t, "banner_border_pt", 0, 12, 0.1, 1, " pt")
            self._color(
                lay,
                "Colore bordo banner",
                t,
                "banner_border_color",
                use_native_dialog=False,
            )
        self._slider(lay, "Posizione X", t, "x", -200, 200, 0.5, 1, " mm")
        self._slider(lay, "Posizione Y", t, "y", -200, 200, 0.5, 1, " mm")
        self._font_combo(lay, t)
        self._slider(lay, "Corpo", t, "font_size_pt", 8, 160, 1, 0, " pt")
        self._color(lay, "Colore", t, "color", use_native_dialog=False)
        self._slider(lay, "Contorno", t, "outline_pt", 0, 12, 0.1, 1, " pt")
        self._color(lay, "Colore contorno", t, "outline_color", use_native_dialog=False)
        self._check(lay, "Ombra", t, "shadow")
        width_row = self._slider(lay, "Larghezza", t, "w", 20, 400, 1, 0, " mm")
        height_row = self._slider(lay, "Altezza", t, "h", 5, 120, 1, 0, " mm")
        width_row.value_changed.connect(lambda _v: self._update_banner_image_offset_ranges(t))
        height_row.value_changed.connect(lambda _v: self._update_banner_image_offset_ranges(t))
        self._slider(lay, "Rotazione", t, "rotation_deg", -45, 45, 1, 0, "°")
        self._combo(lay, "Allineam.", {"left": "Sinistra", "center": "Centro", "right": "Destra"}, t, "align")
        if t.banner:
            image_label = QLabel(t.banner_image_path or "Nessuna immagine")
            image_label.setToolTip(t.banner_image_path)
            lay.addWidget(image_label)
            image_row = QWidget()
            image_layout = QHBoxLayout(image_row)
            image_layout.setContentsMargins(0, 0, 0, 0)
            choose_image = QPushButton("Immagine banner…")
            choose_image.clicked.connect(lambda: self._choose_title_banner_image(t))
            image_layout.addWidget(choose_image)
            if t.banner_image_path:
                remove_image = QPushButton("Cancella foto dal banner")
                remove_image.clicked.connect(lambda: self.controller.set_title_banner_image(t, None))
                image_layout.addWidget(remove_image)
            lay.addWidget(image_row)
            if t.banner_image_path:
                fit_combo = self._combo(
                    lay, "Adatta immagine", FIT_MODES, t, "banner_image_fit", "Adatta immagine banner"
                )
                fit_combo.currentIndexChanged.connect(lambda _i: self._update_banner_image_offset_ranges(t))
                zoom_row = self._slider(
                    lay, "Zoom immagine", t, "banner_image_zoom", 0.1, 20.0, 0.05, 2, "×", "Zoom immagine banner"
                )
                zoom_row.value_changed.connect(lambda _v: self._update_banner_image_offset_ranges(t))
                x_limit, y_limit = self._banner_image_offset_limits(t)
                self._banner_image_offset_rows["banner_image_offset_x_mm"] = self._slider(
                    lay,
                    "Offset X immagine",
                    t,
                    "banner_image_offset_x_mm",
                    -x_limit,
                    x_limit,
                    0.5,
                    1,
                    " mm",
                    "Sposta immagine banner",
                )
                self._banner_image_offset_rows["banner_image_offset_y_mm"] = self._slider(
                    lay,
                    "Offset Y immagine",
                    t,
                    "banner_image_offset_y_mm",
                    -y_limit,
                    y_limit,
                    0.5,
                    1,
                    " mm",
                    "Sposta immagine banner",
                )
                rotation_row = self._slider(
                    lay,
                    "Rotazione immagine",
                    t,
                    "banner_image_rotation_deg",
                    -180,
                    180,
                    1,
                    0,
                    "°",
                    "Ruota immagine banner",
                )
                rotation_row.value_changed.connect(lambda _v: self._update_banner_image_offset_ranges(t))
                self._check(lay, "Specchia immagine", t, "banner_image_flip_h", "Specchia immagine banner")
                reset_image = QPushButton("Ripristina immagine banner")
                reset_image.clicked.connect(lambda: self.controller.reset_title_banner_image(t))
                lay.addWidget(reset_image)

    def _banner_image_offset_limits(self, title: TitleStyle) -> tuple[float, float]:
        from PySide6.QtGui import QImage

        image = QImage(title.banner_image_path)
        if image.isNull():
            return max(1.0, title.w), max(1.0, title.h)
        if title.banner_image_fit == "stretch":
            draw_w, draw_h = title.w, title.h
        else:
            scale_x = title.w / image.width()
            scale_y = title.h / image.height()
            scale = (
                max(scale_x, scale_y)
                if title.banner_image_fit == "cover"
                else min(scale_x, scale_y)
            )
            draw_w, draw_h = image.width() * scale, image.height() * scale
        zoom = max(0.01, title.banner_image_zoom)
        draw_w *= zoom
        draw_h *= zoom
        angle = math.radians(title.banner_image_rotation_deg)
        cosine, sine = abs(math.cos(angle)), abs(math.sin(angle))
        x_limit = (cosine * draw_w + sine * draw_h) / 2.0
        y_limit = (sine * draw_w + cosine * draw_h) / 2.0
        return (
            max(1.0, x_limit, abs(title.banner_image_offset_x_mm)),
            max(1.0, y_limit, abs(title.banner_image_offset_y_mm)),
        )

    def _update_banner_image_offset_ranges(self, title: TitleStyle) -> None:
        if title is not self._element or not self._banner_image_offset_rows:
            return
        x_limit, y_limit = self._banner_image_offset_limits(title)
        self._banner_image_offset_rows["banner_image_offset_x_mm"].set_range(-x_limit, x_limit)
        self._banner_image_offset_rows["banner_image_offset_y_mm"].set_range(-y_limit, y_limit)

    def _choose_title_banner_image(self, title: TitleStyle) -> None:
        # Prevenire rebuild del pannello mentre il dialogo è aperto.
        self._building = True
        updated = False
        try:
            dialog = QFileDialog(self, "Scegli immagine per il banner")
            dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
            dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
            dialog.resize(760, 480)
            dialog.setNameFilter(
                "Immagini (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)"
            )
            dialog.setDirectory(self.controller.last_photo_dir)

            preview = QLabel("Seleziona un'immagine")
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview.setMinimumSize(220, 180)
            preview.setMaximumSize(220, 240)
            preview.setStyleSheet("QLabel { border: 1px solid palette(mid); }")

            def update_preview(path: str) -> None:
                preview.clear()
                reader = QImageReader(path)
                reader.setAutoTransform(True)
                image_size = reader.size()
                if image_size.isEmpty():
                    preview.setText("Anteprima non disponibile")
                    return
                reader.setScaledSize(
                    image_size.scaled(
                        preview.size(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                    )
                )
                image = reader.read()
                if image.isNull():
                    preview.setText("Anteprima non disponibile")
                    return
                preview.setPixmap(
                    QPixmap.fromImage(image).scaled(
                        preview.size(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )

            dialog.currentChanged.connect(update_preview)
            layout = dialog.layout()
            if layout is not None:
                layout.addWidget(preview, 1, 3, 3, 1)

            path = ""
            if dialog.exec() == QFileDialog.DialogCode.Accepted:
                selected_files = dialog.selectedFiles()
                if selected_files:
                    path = selected_files[0]
            if path:
                from PySide6.QtGui import QImage

                if QImage(path).isNull():
                    QMessageBox.warning(self, "Immagine non valida", f"Impossibile caricare l'immagine:\n{path}")
                else:
                    self.controller.set_title_banner_image(title, path)
                    updated = True
        finally:
            self._building = False
        if updated:
            QTimer.singleShot(0, lambda: self.show_element(title, preserve_scroll=True))

    # ------------------------------------------------------------------ fumetto immagine
    def _choose_balloon_image(self, balloon: Balloon) -> None:
        """Dialogo di scelta file per l'immagine del fumetto."""
        # Prevenire rebuild del pannello durante il dialogo nativo
        self._building = True
        try:
            # Usa il metodo statico getOpenFileName() che è bloccante e funziona correttamente
            # con i dialoghi nativi del sistema operativo (incluso xdg-desktop-portal su Linux)
            path, _ = QFileDialog.getOpenFileName(
                self,
                translate("Scegli immagine per il fumetto"),
                self.controller.last_photo_dir,
                translate("Immagini (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)"),
            )
            if path:
                from PySide6.QtGui import QImage
                if QImage(path).isNull():
                    QMessageBox.warning(self, "Immagine non valida", f"Impossibile caricare l'immagine:\n{path}")
                else:
                    # Chiama il controller PRIMA di resettare _building
                    # così il document_changed emesso dal controller trova _building=True
                    self.controller.set_balloon_image(balloon, path)
        finally:
            # Resetta _building DOPO che il controller ha finito (anche in caso di errore/annullamento)
            self._building = False

    def _balloon_image_offset_limits(self, balloon: Balloon) -> tuple[float, float]:
        """Calcola i limiti di offset per l'immagine nel fumetto."""
        from PySide6.QtGui import QImage

        image = QImage(balloon.image_path)
        if image.isNull():
            return max(1.0, balloon.w), max(1.0, balloon.h)
        if balloon.image_fit == "stretch":
            draw_w, draw_h = balloon.w, balloon.h
        else:
            scale_x = balloon.w / image.width()
            scale_y = balloon.h / image.height()
            scale = (
                max(scale_x, scale_y)
                if balloon.image_fit == "cover"
                else min(scale_x, scale_y)
            )
            draw_w, draw_h = image.width() * scale, image.height() * scale
        zoom = max(0.01, balloon.image_zoom)
        draw_w *= zoom
        draw_h *= zoom
        angle = math.radians(balloon.image_rotation_deg)
        cosine, sine = abs(math.cos(angle)), abs(math.sin(angle))
        x_limit = (cosine * draw_w + sine * draw_h) / 2.0
        y_limit = (sine * draw_w + cosine * draw_h) / 2.0
        return (
            max(1.0, x_limit, abs(balloon.image_offset_x_mm)),
            max(1.0, y_limit, abs(balloon.image_offset_y_mm)),
        )

    def _update_balloon_image_offset_ranges(self, balloon: Balloon) -> None:
        """Aggiorna i range degli slider di offset quando cambia fit/zoom/rotazione."""
        if balloon is not self._element or not self._balloon_image_offset_rows:
            return
        x_limit, y_limit = self._balloon_image_offset_limits(balloon)
        self._balloon_image_offset_rows["image_offset_x_mm"].set_range(-x_limit, x_limit)
        self._balloon_image_offset_rows["image_offset_y_mm"].set_range(-y_limit, y_limit)

    def _open_effects_dock(self, balloon: Balloon) -> None:
        """Apre il dock degli effetti per l'immagine del fumetto."""
        win = self.window()
        if hasattr(win, "effects_dock"):
            dock = win.effects_dock()
            if dock is not None:
                dock.raise_()
                win.effects.show_element(balloon)
