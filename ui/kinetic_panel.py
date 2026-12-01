"""Pannello di gestione delle linee cinetiche delle vignette."""

from __future__ import annotations

import copy

import shiboken6
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from models.document import KineticLines, Panel
from ui.widgets import ColorButton, SliderRow, set_slider_row_enabled

PRESETS = {
    "radial": ("Radiali", 28, 25.0),
    "speed": ("Velocità", 24, 70.0),
    "zoom": ("Zoom verso il centro", 32, 90.0),
    "impact": ("Impatto", 40, 35.0),
}

_CONTROLS = (
    ("direction_deg", "Direzione", -180.0, 180.0, 1.0, 0, "°"),
    ("density", "Densità", 2.0, 80.0, 1.0, 0, ""),
    ("length_mm", "Lunghezza", 5.0, 200.0, 1.0, 0, " mm"),
    ("focal_distance_mm", "Distanza dal punto focale", 0.0, 200.0, 1.0, 0, " mm"),
    ("focal_zigzag_amplitude_mm", "Ampiezza zig-zag", 0.0, 30.0, 0.5, 1, " mm"),
    ("focal_zigzag_points", "Punte zig-zag", 3.0, 32.0, 1.0, 0, ""),
    ("edge_distance_mm", "Distanza dal bordo", 0.0, 200.0, 1.0, 0, " mm"),
    ("speed_area_height_mm", "Altezza area velocità", 1.0, 200.0, 1.0, 0, " mm"),
    ("speed_area_width_mm", "Larghezza area velocità", 1.0, 300.0, 1.0, 0, " mm"),
    ("stroke_mm", "Spessore", 0.1, 3.0, 0.1, 1, " mm"),
    ("stroke_growth_mm", "Incremento spessore", 0.0, 3.0, 0.05, 2, " mm"),
    ("focus_x", "Punto focale X", 0.0, 100.0, 1.0, 0, "%"),
    ("focus_y", "Punto focale Y", 0.0, 100.0, 1.0, 0, "%"),
    ("opacity", "Opacità", 0.0, 1.0, 0.05, 2, ""),
)

_CONTROL_PRESETS = {
    "focal_distance_mm": {"zoom"},
    "focal_zigzag_amplitude_mm": {"zoom"},
    "focal_zigzag_points": {"zoom"},
    "edge_distance_mm": {"radial", "zoom"},
    "speed_area_height_mm": {"speed"},
    "speed_area_width_mm": {"speed"},
    "stroke_growth_mm": {"radial", "zoom"},
}


class KineticLinesPanel(QWidget):
    """Aggiunge, combina e regola i livelli di linee cinetiche della vignetta."""

    focus_effect_changed = Signal(object)

    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.panel: Panel | None = None
        self._building = False
        self.title = QLabel("Linee cinetiche")
        font = self.title.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 1)
        self.title.setFont(font)
        self.hint = QLabel("Seleziona una vignetta e aggiungi uno o più effetti.")
        self.hint.setWordWrap(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(self.title)
        root.addWidget(self.hint)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body_widget = QWidget()
        self.body = QVBoxLayout(self.body_widget)
        self.body.setContentsMargins(2, 2, 2, 2)
        self.body.setSpacing(5)
        self.scroll.setWidget(self.body_widget)
        root.addWidget(self.scroll, 1)
        self.controller.selection_changed.connect(self.show_element)
        self.controller.page_changed.connect(self._on_page_changed)
        self.controller.document_changed.connect(self._on_document_changed)
        self.show_element(None)

    def _on_page_changed(self, index: int) -> None:
        if index == self.controller.page_index:
            self.show_element(self.controller.selection)

    def _on_document_changed(self) -> None:
        if not isinstance(self.controller.selection, Panel):
            return
        if self.panel is not self.controller.selection or not self._effect_combo_is_valid():
            self.show_element(self.controller.selection)
            return

        model_ids = [effect.id for effect in self.panel.kinetic_lines]
        control_ids = [self.effect_combo.itemData(index) for index in range(self.effect_combo.count())]
        if model_ids != control_ids:
            selected_id = self.effect_combo.currentData()
            self.show_element(self.panel, selected_id=selected_id)
            return

        effect = self._selected_effect()
        if effect is None:
            return
        self._building = True
        for attr, row in self._control_rows.items():
            value = float(getattr(effect, attr))
            if attr.startswith("focus_"):
                value *= 100.0
            row.set_value(value)
        self._update_control_enabled_states(effect)
        self.color_button.set_color(effect.color)
        self.dashed_checkbox.blockSignals(True)
        self.dashed_checkbox.setChecked(effect.dashed)
        self.dashed_checkbox.blockSignals(False)
        self._building = False

    def _clear(self) -> None:
        while self.body.count():
            item = self.body.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
            elif item.layout() is not None:
                KineticLinesPanel._clear_layout(item.layout())

    def show_element(self, element, selected_id: str | None = None) -> None:
        if selected_id is None and self.panel is element and self._effect_combo_is_valid():
            selected_id = self.effect_combo.currentData()
        self._building = True
        self._clear()
        self.panel = element if isinstance(element, Panel) else None
        if self.panel is None:
            self.hint.setText("Seleziona una vignetta per aggiungere linee cinetiche.")
            self.body.addWidget(QLabel("Nessuna vignetta selezionata."))
            self.focus_effect_changed.emit(None)
            self._building = False
            return

        self.hint.setText("Le linee sono ritagliate nella vignetta, sopra la foto e sotto fumetti e testi.")
        add_row = QHBoxLayout()
        self.add_preset = QComboBox()
        self.add_preset.setProperty("i18nTranslateItems", True)
        for key, preset_data in PRESETS.items():
            self.add_preset.addItem(preset_data[0], key)
        self.add_button = QPushButton("Aggiungi")
        self.add_button.clicked.connect(self._add_effect)
        add_row.addWidget(self.add_preset, 1)
        add_row.addWidget(self.add_button)
        self.body.addLayout(add_row)

        self.effect_combo = QComboBox()
        self.effect_combo.setObjectName("kineticEffectSelection")
        self._refresh_effect_choices(selected_id=selected_id)
        self.effect_combo.currentIndexChanged.connect(self._selection_changed)
        self.body.addWidget(QLabel("Effetti applicati"))
        self.body.addWidget(self.effect_combo)
        self.remove_button = QPushButton("Rimuovi effetto selezionato")
        self.remove_button.clicked.connect(self._remove_effect)
        self.body.addWidget(self.remove_button)

        effect = self._selected_effect()
        if effect is None:
            self.body.addWidget(QLabel("Aggiungi un preset per iniziare."))
            self.focus_effect_changed.emit(None)
        else:
            self._build_controls(effect)
            self.focus_effect_changed.emit(effect.id)
        self._building = False

    def _refresh_effect_choices(self, selected_id: str | None = None) -> None:
        if self.panel is None or not self._effect_combo_is_valid():
            return
        self.effect_combo.blockSignals(True)
        self.effect_combo.clear()
        for index, effect in enumerate(self.panel.kinetic_lines, start=1):
            label = PRESETS.get(effect.preset, (effect.preset, 0, 0))[0]
            self.effect_combo.addItem(f"{label} {index}", effect.id)
        if selected_id is not None:
            selected_index = self.effect_combo.findData(selected_id)
            if selected_index >= 0:
                self.effect_combo.setCurrentIndex(selected_index)
        self.effect_combo.blockSignals(False)

    def _effect_combo_is_valid(self) -> bool:
        combo = getattr(self, "effect_combo", None)
        return combo is not None and shiboken6.isValid(combo)

    def _selected_effect(self) -> KineticLines | None:
        if self.panel is None or not self._effect_combo_is_valid():
            return None
        effect_id = self.effect_combo.currentData()
        return next((effect for effect in self.panel.kinetic_lines if effect.id == effect_id), None)

    def _selection_changed(self) -> None:
        effect = self._selected_effect()
        self._building = True
        for index in reversed(range(self.body.count())):
            item = self.body.itemAt(index)
            widget = item.widget()
            if widget is not None and widget.property("kineticControl"):
                self.body.takeAt(index)
                widget.deleteLater()
        if effect is not None:
            self._build_controls(effect)
        self.focus_effect_changed.emit(effect.id if effect else None)
        self._building = False

    def _build_controls(self, effect: KineticLines) -> None:
        self._control_rows: dict[str, SliderRow] = {}
        for attr, label, low, high, step, decimals, suffix in _CONTROLS:
            value = float(getattr(effect, attr))
            if attr.startswith("focus_"):
                value *= 100.0
            row = SliderRow(label, low, high, value, step, decimals, suffix)
            row.setProperty("kineticControl", True)
            row.value_changed.connect(lambda number, key=attr: self._update_effect(key, number))
            self._control_rows[attr] = row
            self.body.addWidget(row)
        self._update_control_enabled_states(effect)

        color_row = QWidget()
        color_layout = QHBoxLayout(color_row)
        color_layout.setContentsMargins(0, 0, 0, 0)
        color_layout.addWidget(QLabel("Colore"))
        self.color_button = ColorButton(effect.color)
        color_layout.addWidget(self.color_button)
        color_row.setProperty("kineticControl", True)
        self.color_button.color_selected.connect(lambda c: self._update_effect("color", c))
        self.body.addWidget(color_row)

        self.dashed_checkbox = QCheckBox("Tratto tratteggiato")
        self.dashed_checkbox.setChecked(effect.dashed)
        self.dashed_checkbox.setProperty("kineticControl", True)
        self.dashed_checkbox.toggled.connect(lambda checked: self._update_effect("dashed", checked))
        self.body.addWidget(self.dashed_checkbox)

    def _update_control_enabled_states(self, effect: KineticLines) -> None:
        for attr, row in self._control_rows.items():
            allowed_presets = _CONTROL_PRESETS.get(attr)
            set_slider_row_enabled(row, allowed_presets is None or effect.preset in allowed_presets)

    def _add_effect(self) -> None:
        if self.panel is None:
            return
        preset = self.add_preset.currentData()
        density, length = PRESETS[preset][1:]
        effect = KineticLines(preset=preset, density=density, length_mm=length)
        new_effects = copy.deepcopy(self.panel.kinetic_lines)
        new_effects.append(effect)
        self.controller.set_property(self.panel, "kinetic_lines", new_effects, text="Aggiungi linee cinetiche")
        self.show_element(self.panel)
        self._refresh_effect_choices(effect.id)
        self._selection_changed()

    def _remove_effect(self) -> None:
        effect = self._selected_effect()
        if self.panel is None or effect is None:
            return
        new_effects = [copy.deepcopy(item) for item in self.panel.kinetic_lines if item.id != effect.id]
        self.controller.set_property(self.panel, "kinetic_lines", new_effects, text="Rimuovi linee cinetiche")
        self.show_element(self.panel)

    def _update_effect(self, attr: str, value) -> None:
        effect = self._selected_effect()
        if self._building or self.panel is None or effect is None:
            return
        if attr in ("focus_x", "focus_y"):
            value = float(value) / 100.0
        elif attr in ("density", "focal_zigzag_points"):
            value = int(round(value))
        new_effects = copy.deepcopy(self.panel.kinetic_lines)
        for item in new_effects:
            if item.id == effect.id:
                setattr(item, attr, value)
                break
        self.controller.set_property(
            self.panel,
            "kinetic_lines",
            new_effects,
            text=f"Modifica linee cinetiche: {attr}",
            merge=True,
        )
