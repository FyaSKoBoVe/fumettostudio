"""Persistent display order for the built-in effect preset buttons."""

from __future__ import annotations

from PySide6.QtCore import QSettings

PANEL_PRESET_ORDER = (
    "Comic classico",
    "Inchiostro",
    "Sin City",
    "Manga B/N",
    "Acquerello",
    "Schizzo a matita",
    "Ink Brush",
    "Cross‑Hatch",
    "Cartoon adattivo",
    "Colori piatti",
    "Retino CMYK",
    "Matita colorata",
    "Mezzatinta",
    "Stampa vintage",
)

_SETTINGS_KEY = "editor/effect_preset_order"


def effect_preset_order(settings: QSettings | None = None) -> list[str]:
    """Return a valid saved order, appending presets added by newer versions."""
    settings = settings or QSettings()
    saved = settings.value(_SETTINGS_KEY, list(PANEL_PRESET_ORDER), type=list)
    if not isinstance(saved, list):
        saved = list(PANEL_PRESET_ORDER)

    order: list[str] = []
    for name in saved:
        if isinstance(name, str) and name in PANEL_PRESET_ORDER and name not in order:
            order.append(name)
    order.extend(name for name in PANEL_PRESET_ORDER if name not in order)
    return order


def save_effect_preset_order(order: list[str], settings: QSettings | None = None) -> None:
    """Persist an exact permutation of the built-in panel presets."""
    if len(order) != len(PANEL_PRESET_ORDER) or set(order) != set(PANEL_PRESET_ORDER):
        raise ValueError("L'ordine deve contenere una sola volta tutti i preset del pannello.")
    settings = settings or QSettings()
    settings.setValue(_SETTINGS_KEY, order)
