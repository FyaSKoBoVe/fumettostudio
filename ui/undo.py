"""Comandi annullabili (QUndoStack) per l'editor del fumetto.

Ogni modifica del documento passa da un ``QUndoCommand``: spostamenti,
ridimensionamenti, modifiche di proprietà, inserimenti ed eliminazioni. Il
comando tiene una copia dello stato precedente/successivo dell'elemento e al
``redo``/``undo`` lo riapplica al modello e rigenera l'elemento nella scena.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from PySide6.QtGui import QUndoCommand

RESETTABLE_ATTRS = (
    "x",
    "y",
    "w",
    "h",
    "rotation_deg",
    "text",
    "title_text",
    "border_pt",
    "border_color",
    "border_style",
    "corner_radius_mm",
    "skew_top_mm",
    "skew_bottom_mm",
    "shape",
    "polygon",
    "fill",
    "opacity",
    "font_family",
    "font_size_pt",
    "color",
    "bold",
    "italic",
    "align",
    "line_spacing",
    "outline_pt",
    "outline_color",
    "shadow",
    "shadow_color",
    "shadow_offset_mm",
    "uppercase",
    "curvature",
    "tail_x",
    "tail_y",
    "tail_curve",
    "tail_curve_t",
    "tail_base_mm",
    "tail_base_t",
    "tail_dots",
    "offset_x_mm",
    "offset_y_mm",
    "zoom",
    "crop",
    "fit",
    "flip_h",
    "padding_mm",
    "kind",
    "banner",
    "banner_color",
    "banner_border_color",
    "banner_border_pt",
    "banner_border_style",
    "banner_image_path",
    "banner_image_rel_path",
    "enabled",
    "visible",
    "locked",
    "z",
    "auto_height",
    "height_mm",
    "bg_color",
    "border_color",
    "font_size_pt",
    "auto_size",
    "text_color",
    "kinetic_lines",
)


class EditorCommand(QUndoCommand):
    """Comando generico: applica ``apply(new_state)`` e ripristina ``old_state``."""

    def __init__(
        self,
        text: str,
        apply_fn: Callable[[dict], None],
        old_state: dict,
        new_state: dict,
        merge_key: str | None = None,
    ) -> None:
        super().__init__(text)
        self._apply = apply_fn
        self._old = copy.deepcopy(old_state)
        self._new = copy.deepcopy(new_state)
        self._merge_key = merge_key
        self._first_run = True

    def id(self) -> int:
        return 1 if self._merge_key else -1

    def mergeWith(self, other: QUndoCommand) -> bool:
        if not isinstance(other, EditorCommand) or not self._merge_key:
            return False
        if other._merge_key != self._merge_key:
            return False
        self._new = other._new
        return True

    def redo(self) -> None:
        if self._first_run:
            self._first_run = False  # lo stato è già quello nuovo
        self._apply(self._new)

    def undo(self) -> None:
        self._apply(self._old)


class AddElementCommand(QUndoCommand):
    """Aggiunge un elemento: ``redo`` reinserisce, ``undo`` toglie.

    Con ``skip_first_redo=True`` il primo ``redo`` viene ignorato perché
    l'elemento è già stato inserito dal controller prima del comando.
    """

    def __init__(
        self,
        text: str,
        add_fn: Callable[[Any], None],
        remove_fn: Callable[[Any], None],
        element: Any,
        skip_first_redo: bool = False,
    ) -> None:
        super().__init__(text)
        self._add = add_fn
        self._remove = remove_fn
        self._element = element
        self._skip_first = skip_first_redo

    def redo(self) -> None:
        if self._skip_first:
            self._skip_first = False
            return
        self._add(self._element)

    def undo(self) -> None:
        self._remove(self._element)


class RemoveElementCommand(QUndoCommand):
    """Elimina un elemento (``redo`` rimuove, ``undo`` ripristina).

    Il controller inserisce l'elemento *prima* di creare il comando e lo stack
    considera già eseguito il ``redo``: il primo annullamento lo rimuove.
    """

    def __init__(
        self, text: str, add_fn: Callable[[Any], None], remove_fn: Callable[[Any], None], element: Any
    ) -> None:
        super().__init__(text)
        self._add = add_fn
        self._remove = remove_fn
        self._element = element
        self._first = True

    def redo(self) -> None:
        if self._first:
            # il primo "redo" è la rimozione già eseguita dal controller
            self._first = False
            return
        self._remove(self._element)

    def undo(self) -> None:
        self._add(self._element)


class GeometryCommand(EditorCommand):
    """Spostamento/ridimensionamento di una vignetta (con snap)."""


def snapshot(obj: Any, attrs=RESETTABLE_ATTRS) -> dict[str, Any]:
    """Copia lo stato di un elemento per un comando annullabile."""
    state: dict[str, Any] = {}
    for attr in attrs:
        if hasattr(obj, attr):
            state[attr] = copy.deepcopy(getattr(obj, attr))
    return state


def restore(obj: Any, state: dict[str, Any]) -> None:
    """Riapplica uno stato salvato con ``snapshot``."""
    for attr, value in state.items():
        try:
            setattr(obj, attr, copy.deepcopy(value))
        except (AttributeError, TypeError):
            continue
