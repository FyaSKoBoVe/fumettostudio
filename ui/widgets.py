"""Widget di supporto: campi colore, cursori numerici, selettore di font con anteprima."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QVBoxLayout,
    QWidget,
)

from ui.i18n import translate

_DISABLED_LABEL_STYLE = "QLabel:disabled { color: #777b80; }"
_DISABLED_SPIN_STYLE = """
QDoubleSpinBox:disabled {
    background-color: #e2e4e7;
    color: #777b80;
    border: 1px solid #c2c5c9;
}
"""
_DISABLED_SLIDER_STYLE = """
QSlider::groove:horizontal:disabled {
    height: 4px;
    background-color: #d7d9dc;
    border-radius: 2px;
}
QSlider::sub-page:horizontal:disabled { background-color: #aeb2b7; }
QSlider::add-page:horizontal:disabled { background-color: #e2e4e7; }
QSlider::handle:horizontal:disabled {
    width: 8px;
    height: 8px;
    margin: -2px 0;
    background-color: #969ba1;
    border: 1px solid #858a90;
    border-radius: 4px;
}
"""


def set_slider_row_enabled(row: SliderRow, enabled: bool) -> None:
    """Imposta lo stato e la resa visiva coerente della riga slider."""
    row.setEnabled(enabled)
    row.label.setStyleSheet("" if enabled else _DISABLED_LABEL_STYLE)
    row.spin.setStyleSheet("" if enabled else _DISABLED_SPIN_STYLE)
    row.slider.setStyleSheet("" if enabled else _DISABLED_SLIDER_STYLE)


class ColorButton(QPushButton):
    """Pulsante che mostra un colore e apre il selettore colori."""

    # Nuovo segnale: emesso solo quando l'utente ACCETTA il dialogo (non per anteprima live)
    color_selected = Signal(str)  # colore esadecimale scelto dall'utente
    dialog_about_to_open = Signal()  # emesso prima di aprire il dialogo nativo
    dialog_closed = Signal()  # emesso dopo la chiusura del dialogo (accettato o annullato)

    def __init__(
        self, color: str = "#000000", parent=None, *, use_native_dialog: bool = True
    ) -> None:
        super().__init__(parent)
        self._color = color
        self.use_native_dialog = use_native_dialog
        self.setFixedHeight(26)
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._pick)
        self._paint_style()

    def _paint_style(self) -> None:
        c = QColor(self._color)
        text = "#ffffff" if c.lightness() < 128 else "#000000"
        self.setStyleSheet(
            f"QPushButton {{ background: {self._color}; color: {text}; border: 1px solid #888; "
            f"border-radius: 3px; font-family: monospace; }}"
        )
        self.setText(self._color.upper())

    def color(self) -> str:
        return self._color

    def set_color(self, value: str, emit: bool = False) -> None:
        if QColor(value).isValid():
            self._color = value
            self._paint_style()
            if emit:
                self.color_selected.emit(value)

    def _pick(self) -> None:
        # Notifica che sta per aprirsi il dialogo
        self.dialog_about_to_open.emit()
        try:
            options = QColorDialog.ShowAlphaChannel
            if not self.use_native_dialog:
                options |= QColorDialog.DontUseNativeDialog
            color = QColorDialog.getColor(
                QColor(self._color),
                self,
                translate("Scegli colore"),
                options,
            )
            if color.isValid():
                self.set_color(color.name(), emit=True)
        finally:
            self.dialog_closed.emit()


class NumericSpinBox(QDoubleSpinBox):
    """Campo decimale che accetta sia il punto sia la virgola come separatore."""

    def _localized_text(self, text: str) -> str:
        decimal_point = self.locale().decimalPoint()
        alternate_point = "," if decimal_point == "." else "."
        return text.replace(alternate_point, decimal_point)

    def validate(self, text: str, position: int):
        return super().validate(self._localized_text(text), position)

    def valueFromText(self, text: str) -> float:
        return super().valueFromText(self._localized_text(text))


class _DraggableSlider(QSlider):
    """Slider che permette di iniziare il trascinamento anche dalla barra."""

    def __init__(self, orientation: Qt.Orientation, parent=None) -> None:
        super().__init__(orientation, parent)
        self._dragging = False
        self._drag_offset = QPoint()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            option = QStyleOptionSlider()
            self.initStyleOption(option)
            hit = self.style().hitTestComplexControl(
                QStyle.CC_Slider,
                option,
                event.position().toPoint(),
                self,
            )
            handle = self.style().subControlRect(
                QStyle.CC_Slider,
                option,
                QStyle.SC_SliderHandle,
                self,
            )
            point = event.position().toPoint()
            self._drag_offset = point - handle.center() if hit == QStyle.SC_SliderHandle else QPoint()
            self._dragging = True
            self.setSliderDown(True)
            self._set_value_from_position(point)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self._set_value_from_position(event.position().toPoint())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._set_value_from_position(event.position().toPoint())
            self._dragging = False
            self.setSliderDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _set_value_from_position(self, point) -> None:
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        point -= self._drag_offset
        groove = self.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderGroove, self)
        handle = self.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, self)
        if self.orientation() == Qt.Horizontal:
            span = groove.width() - handle.width()
            minimum = groove.x() + handle.width() / 2
            coordinate = min(max(point.x(), minimum), minimum + span)
        else:
            span = groove.height() - handle.height()
            minimum = groove.y() + handle.height() / 2
            coordinate = min(max(point.y(), minimum), minimum + span)
        if span <= 0:
            return
        position = coordinate - minimum
        value = QStyle.sliderValueFromPosition(
            self.minimum(),
            self.maximum(),
            round(position),
            span,
            option.upsideDown,
        )
        self.setSliderPosition(value)


class SliderRow(QWidget):
    """Cursore orizzontale con etichetta e valore numerico."""

    value_changed = Signal(float)
    value_committed = Signal(float)

    def __init__(
        self,
        label: str,
        minimum: float,
        maximum: float,
        value: float,
        step: float = 1.0,
        decimals: int = 0,
        suffix: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._scale = 10**decimals
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel(label)
        self.spin = NumericSpinBox()
        self.spin.setDecimals(decimals)
        self.spin.setRange(minimum, maximum)
        self.spin.setSingleStep(step)
        self.spin.setSuffix(suffix)
        self.spin.setValue(value)
        self.spin.setFixedWidth(96)
        head.addWidget(self.label)
        head.addStretch(1)
        head.addWidget(self.spin)
        self.slider = _DraggableSlider(Qt.Horizontal)
        self.slider.setRange(int(minimum * self._scale), int(maximum * self._scale))
        self.slider.setValue(int(value * self._scale))
        lay.addLayout(head)
        lay.addWidget(self.slider)
        self.slider.valueChanged.connect(self._on_slider)
        self.spin.valueChanged.connect(self._on_spin)
        self.slider.sliderReleased.connect(lambda: self.value_committed.emit(self.value()))

    def value(self) -> float:
        return self.spin.value()

    def set_value(self, value: float, block: bool = True) -> None:
        for w in (self.slider, self.spin):
            w.blockSignals(block)
        self.spin.setValue(value)
        self.slider.setValue(int(value * self._scale))
        for w in (self.slider, self.spin):
            w.blockSignals(False)

    def set_range(self, minimum: float, maximum: float) -> None:
        self.spin.setRange(minimum, maximum)
        self.slider.setRange(round(minimum * self._scale), round(maximum * self._scale))

    def _on_slider(self, raw: int) -> None:
        v = raw / self._scale
        self.spin.blockSignals(True)
        self.spin.setValue(v)
        self.spin.blockSignals(False)
        self.value_changed.emit(v)

    def _on_spin(self, v: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(int(v * self._scale))
        self.slider.blockSignals(False)
        self.value_changed.emit(v)


class FontPreviewCombo(QComboBox):
    """Elenco dei font di fumetto con anteprima (nome scritto nel font stesso)."""

    def __init__(self, registry, parent=None) -> None:
        super().__init__(parent)
        self.registry = registry
        self.reload_fonts()
        self.setMaxVisibleItems(14)

    def reload_fonts(self) -> None:
        current_family = self.current_family() if self.count() else ""
        self.clear()
        for family in self.registry.families():
            self.addItem(family)
            idx = self.count() - 1
            disp = self.registry.display_family(family)
            self.setItemData(idx, QFont(disp, 11), Qt.FontRole)
            self.setItemData(idx, disp, Qt.ToolTipRole)
        if current_family:
            self.setCurrentIndex(max(0, self.findText(current_family)))

    def current_family(self) -> str:
        return self.currentText()


def section_label(text: str, theme_aware: bool = False) -> QLabel:
    """Etichetta di sezione in grassetto con margine superiore."""
    lab = QLabel(text)
    font = lab.font()
    font.setBold(True)
    lab.setFont(font)
    if theme_aware:
        lab.setObjectName("sectionLabel")
    else:
        lab.setStyleSheet("margin-top: 6px; color: #4a4a4a;")
    return lab


def separator() -> QWidget:
    """Riga divisoria sottile."""
    line = QWidget()
    line.setFixedHeight(1)
    line.setStyleSheet("background: #c8c8c8; margin: 4px 0;")
    return line
