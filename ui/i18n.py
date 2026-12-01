"""Small runtime localization layer for the Italian and English UI."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from string import Formatter
from typing import Any

from PySide6.QtCore import QEvent, QObject, QSettings
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QDialogButtonBox,
    QDockWidget,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QTabWidget,
    QToolBar,
    QWidget,
)

SUPPORTED_LANGUAGES = ("it", "en")
_LANGUAGE = "it"
_SETTINGS: QSettings | None = None
_TRANSLATIONS: dict[str, str] | None = None


def _catalog() -> dict[str, str]:
    global _TRANSLATIONS
    if _TRANSLATIONS is None:
        catalog_path = Path(__file__).resolve().parent / "translations" / "en.json"
        _TRANSLATIONS = json.loads(catalog_path.read_text(encoding="utf-8"))
    return _TRANSLATIONS


@lru_cache(maxsize=512)
def _pattern(source: str) -> tuple[re.Pattern[str], tuple[str, ...]] | None:
    parts = list(Formatter().parse(source))
    if not any(field is not None for _literal, field, _spec, _conversion in parts):
        return None
    expression = ["^"]
    fields = []
    for literal, field, _spec, _conversion in parts:
        expression.append(re.escape(literal))
        if field is not None:
            fields.append(field.split(".")[0].split("[")[0])
            expression.append("(.+?)")
    expression.append("$")
    try:
        return re.compile("".join(expression), re.DOTALL), tuple(fields)
    except re.error:
        return None


def _format_translation(source: str, translated: str, text: str) -> str | None:
    pattern = _pattern(source)
    if pattern is None:
        return None
    match, fields = pattern[0].match(text), pattern[1]
    if match is None or not fields:
        return None
    values = {field: match.group(index) for index, field in enumerate(fields, start=1)}
    try:
        return translated.format_map(values)
    except (KeyError, ValueError, IndexError):
        return None


def _source_from_translation(text: str) -> str | None:
    translations = _catalog()
    reverse = {value: original for original, value in translations.items()}
    if text in reverse:
        return reverse[text]
    for source, translated in translations.items():
        pattern = _pattern(translated)
        if pattern is None:
            continue
        match = pattern[0].match(text)
        if match is not None:
            values = {field: match.group(index) for index, field in enumerate(pattern[1], start=1)}
            try:
                return source.format_map(values)
            except (KeyError, ValueError, IndexError):
                continue
    return None


def translate(text: str, language: str | None = None) -> str:
    """Translate a UI string, leaving unknown text (including user content) untouched."""
    lang = language or _LANGUAGE
    if lang == "it":
        return text
    translations = _catalog()
    exact = translations.get(text)
    if exact is not None:
        return exact
    for source, translated in translations.items():
        result = _format_translation(source, translated, text)
        if result is not None:
            return result
    return text


def _source_text(owner: Any, key: str, current: str) -> str:
    source_key = f"_i18n_source_{key}"
    language_key = f"_i18n_language_{key}"
    source = getattr(owner, source_key, None)
    previous_language = getattr(owner, language_key, None)
    if source is None or (
        current != translate(source, previous_language or _LANGUAGE) and current != translate(source, _LANGUAGE)
    ):
        source = _source_from_translation(current) or current if previous_language == "en" else current
        setattr(owner, source_key, source)
    setattr(owner, language_key, _LANGUAGE)
    return source


def set_localized_value(owner: Any, key: str, source: str, setter) -> None:
    """Set a dynamic UI string while retaining its Italian source for later language switches."""
    setattr(owner, f"_i18n_source_{key}", source)
    setattr(owner, f"_i18n_language_{key}", _LANGUAGE)
    setter(translate(source))


def _localize_value(owner: Any, key: str, current: str, setter) -> None:
    source = _source_text(owner, key, current)
    translated = translate(source)
    if current != translated:
        setter(translated)


def _localize_combo(combo: QComboBox) -> None:
    if not combo.property("i18nTranslateItems"):
        return
    source_items = getattr(combo, "_i18n_item_sources", None)
    if source_items is None or len(source_items) != combo.count():
        source_items = [combo.itemText(index) for index in range(combo.count())]
        combo._i18n_item_sources = source_items
    for index, source in enumerate(source_items):
        translated = translate(source)
        if combo.itemText(index) != translated:
            combo.setItemText(index, translated)


def _localize_widget(widget: QWidget) -> None:
    if isinstance(widget, QMenu):
        _localize_value(widget, "menu_title", widget.title(), widget.setTitle)
    elif isinstance(widget, QDockWidget | QToolBar | QMainWindow) or (widget.isWindow() and widget.windowTitle()):
        _localize_value(widget, "window_title", widget.windowTitle(), widget.setWindowTitle)
    elif isinstance(widget, QGroupBox):
        _localize_value(widget, "group_title", widget.title(), widget.setTitle)
    elif isinstance(widget, QAbstractButton):
        if not widget.property("i18nPreserveText"):
            _localize_value(widget, "text", widget.text(), widget.setText)
        parent = widget.parentWidget()
        while parent is not None and not isinstance(parent, (QMessageBox, QDialogButtonBox)):
            parent = parent.parentWidget()
        standard = None
        if isinstance(parent, (QMessageBox, QDialogButtonBox)):
            standard = parent.standardButton(widget)
        standard_labels = {
            int(QMessageBox.StandardButton.Yes): ("Sì", "Yes"),
            int(QMessageBox.StandardButton.No): ("No", "No"),
            int(QMessageBox.StandardButton.Ok): ("OK", "OK"),
            int(QMessageBox.StandardButton.Cancel): ("Annulla", "Cancel"),
            int(QMessageBox.StandardButton.Save): ("Salva", "Save"),
            int(QMessageBox.StandardButton.Discard): ("Scarta", "Discard"),
            int(QMessageBox.StandardButton.Open): ("Apri", "Open"),
            int(QMessageBox.StandardButton.Close): ("Chiudi", "Close"),
            int(QMessageBox.StandardButton.Apply): ("Applica", "Apply"),
        }
        standard_value = getattr(standard, "value", standard)
        if standard_value is not None and int(standard_value) in standard_labels:
            widget.setText(standard_labels[int(standard_value)][0 if _LANGUAGE == "it" else 1])
    elif isinstance(widget, QLabel):
        if not widget.property("i18nPreserveText"):
            _localize_value(widget, "text", widget.text(), widget.setText)

    for key, getter, setter in (
        ("tooltip", widget.toolTip, widget.setToolTip),
        ("statustip", widget.statusTip, widget.setStatusTip),
        ("whatsthis", widget.whatsThis, widget.setWhatsThis),
    ):
        value = getter()
        if value:
            _localize_value(widget, key, value, setter)

    if isinstance(widget, QLineEdit):
        _localize_value(widget, "placeholder", widget.placeholderText(), widget.setPlaceholderText)
    if isinstance(widget, QComboBox):
        _localize_combo(widget)
    if isinstance(widget, QTabWidget):
        sources = getattr(widget, "_i18n_tab_sources", None)
        if sources is None or len(sources) != widget.count():
            sources = [widget.tabText(index) for index in range(widget.count())]
            widget._i18n_tab_sources = sources
        for index, source in enumerate(sources):
            translated = translate(source)
            if widget.tabText(index) != translated:
                widget.setTabText(index, translated)


def localize_widget_tree(root: QWidget) -> None:
    """Translate visible UI strings in a widget tree, without changing editor content."""
    _localize_widget(root)
    for child in root.findChildren(QWidget):
        _localize_widget(child)
    from PySide6.QtGui import QAction

    for action in root.findChildren(QAction):
        for key, getter, setter in (
            ("text", action.text, action.setText),
            ("tooltip", action.toolTip, action.setToolTip),
            ("statustip", action.statusTip, action.setStatusTip),
            ("whatsthis", action.whatsThis, action.setWhatsThis),
        ):
            if key == "text" and action.property("i18nPreserveText"):
                continue
            value = getter()
            if value:
                _localize_value(action, key, value, setter)


class _LanguageEventFilter(QObject):
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget):
            localize_widget_tree(watched)
        return False


def setup_language(app, settings: QSettings | None = None) -> str:
    """Load the saved language (Italian by default) and install automatic dialog localization."""
    global _LANGUAGE, _SETTINGS
    _SETTINGS = settings or QSettings()
    language = _SETTINGS.value("ui/language", "it", type=str)
    _LANGUAGE = language if language in SUPPORTED_LANGUAGES else "it"
    event_filter = getattr(app, "_fumetto_language_event_filter", None)
    if event_filter is None:
        event_filter = _LanguageEventFilter(app)
        app.installEventFilter(event_filter)
        app._fumetto_language_event_filter = event_filter
    return _LANGUAGE


def current_language() -> str:
    return _LANGUAGE


def set_language(language: str, *, persist: bool = True) -> None:
    """Switch UI language and persist the choice; comic/document values are not modified."""
    global _LANGUAGE
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language: {language}")
    _LANGUAGE = language
    if persist and _SETTINGS is not None:
        _SETTINGS.setValue("ui/language", language)
        _SETTINGS.sync()
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            localize_widget_tree(widget)
