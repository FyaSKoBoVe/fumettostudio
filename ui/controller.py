"""Controller dell'editor: collega documento, scena, canvas, undo e pannelli.

È l'unico punto in cui si modifica il documento: ogni modifica passa da un
comando annullabile (``ui.undo``) e poi da ``refresh()`` che riallinea la scena.
"""

from __future__ import annotations

import copy
import math
import os

from PySide6.QtCore import QObject, QPointF, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMenu, QMessageBox

from core import imageio
from core.templates import apply_template_to_page
from core.templates import library as template_library
from models.document import (
    Balloon,
    ComicDocument,
    ElementGroup,
    Page,
    PageSettings,
    Panel,
    PhotoState,
    Sticker,
    TextBox,
    TitleStyle,
    new_id,
)
from ui import photo_pipeline as pp
from ui.canvas import EditorView, PhotoPreviewManager
from ui.i18n import translate
from ui.items import BalloonItem, PanelItem, StickerItem, TextBoxItem, TitleItem
from ui.scene import PageScene
from ui.undo import AddElementCommand, EditorCommand, restore, snapshot
from ui.workers import EffectRunner


class EditorController(QObject):
    """Logica di editing fra modello e viste."""

    document_changed = Signal()
    layers_changed = Signal()
    selection_changed = Signal(object)
    status_message = Signal(str)
    page_changed = Signal(int)
    busy_changed = Signal(bool)
    templates_changed = Signal()

    def __init__(self, doc: ComicDocument | None = None, parent=None) -> None:
        super().__init__(parent)
        self.doc = doc or ComicDocument()
        self.page_index = 0
        self.undo = QUndoStack(self)
        self.undo.setUndoLimit(0)  # illimitato
        # parent = self: la scena vive finché vive il controller (evita che Qt la
        # distrugga quando la vista viene ricreata)
        self.scene = PageScene(self, self)
        self.view: EditorView | None = None
        self.preview: PhotoPreviewManager | None = None
        self._drag_state: dict | None = None
        self.selection: object | None = None
        self._selection_order: list[str] = []
        self._syncing_group_selection = False
        self._group_resize_state: tuple[list, dict[int, dict]] | None = None
        self.crop_mode = False
        self._crop_before: dict | None = None
        self._crop_group: list[tuple] = []
        self._crop_resize_handle: str | None = None
        self._crop_group_state: tuple[list, dict] | None = None
        self._crop_before_bounds: tuple[float, float, float, float] | None = None
        self._pan_before: dict | None = None
        self.last_photo_dir = os.path.expanduser("~")
        # debounce per l'anteprima della foto (evita una richiesta per ogni pixel)
        from PySide6.QtCore import QTimer

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(90)
        self._debounce_panel: Panel | None = None
        self._debounce.timeout.connect(self._flush_photo_preview)
        self.scene.selectionChanged.connect(self._on_selection_changed)

    # ------------------------------------------------------------ setup
    def attach_view(self, view: EditorView) -> None:
        """Collega il canvas e prepara il gestore delle anteprime."""
        self.view = view
        self.runner = EffectRunner(self._on_effect_done, self)
        self.preview = PhotoPreviewManager(view, self.scene, self.runner)
        view.photo_dropped.connect(self.on_photos_dropped)
        self.load_page(self.page_index)

    def _on_effect_done(self, key: str, result) -> None:
        if self.preview is not None:
            self.preview.on_result(key, result)

    # ------------------------------------------------------------ pagina
    @property
    def page(self) -> Page:
        idx = max(0, min(self.page_index, len(self.doc.pages) - 1))
        self.page_index = idx
        return self.doc.pages[idx]

    def load_page(self, index: int) -> None:
        """Mostra la pagina ``index`` (con reset del canvas e delle selezioni)."""
        if not self.doc.pages:
            self.doc.pages = [Page()]
        self.page_index = max(0, min(index, len(self.doc.pages) - 1))
        page = self.doc.pages[self.page_index]
        self.scene.set_page(self.doc, page)
        self.selection = None
        self._selection_order.clear()
        self.selection_changed.emit(None)
        self.page_changed.emit(self.page_index)
        self.layers_changed.emit()
        if self.view is not None:
            self.view.fit_page()
        self.refresh_photos()

    def refresh(self) -> None:
        """Riallinea la scena al modello (dopo ogni comando annullabile)."""
        self.scene.refresh_from_models()
        self.document_changed.emit()
        self.layers_changed.emit()

    # ------------------------------------------------------------ livelli
    def layer_visible(self, kind: str) -> bool:
        return self.page.layer_visible(kind)

    def layer_locked(self, kind: str) -> bool:
        return self.page.layer_locked(kind)

    def can_move_element(self, element) -> bool:
        """Un gruppo si trascina solo se tutti i suoi membri sono sbloccati."""
        if getattr(element, "locked", False) or self.layer_locked(self._element_layer(element)):
            return False
        group = self._group_for_element(element)
        if group is None:
            return True
        for member_id in group.members:
            member = self._element_by_group_id(member_id)
            if member is not None and (
                getattr(member, "locked", False)
                or self.layer_locked(self._element_layer(member))
            ):
                return False
        return True

    @staticmethod
    def _element_layer(element) -> str:
        if isinstance(element, TitleStyle):
            return "title"
        if isinstance(element, Balloon):
            return "balloons"
        if isinstance(element, Sticker):
            return "stickers"
        if isinstance(element, TextBox):
            return "text"
        return str(getattr(element, "layer", "panels"))

    def layer_z(self, kind: str) -> float:
        """Base z del livello (ordine dei livelli × 1000)."""
        return self.page.layer_index(kind) * 1000.0

    def set_layer_visibility(self, kind: str, visible: bool) -> None:
        self.page.layer(kind).visible = visible
        self.refresh()

    def set_layer_locked(self, kind: str, locked: bool) -> None:
        self.page.layer(kind).locked = locked
        self.refresh()

    def move_layer(self, kind: str, delta: int) -> None:
        """Sposta un livello su/giù nell'ordine di disegno."""
        layers = self.page.layers
        idx = self.page.layer_index(kind)
        new_idx = max(0, min(len(layers) - 1, idx + delta))
        if new_idx == idx:
            return
        lay = layers.pop(idx)
        layers.insert(new_idx, lay)
        self.refresh()

    # ------------------------------------------------------------ selezione
    def _on_selection_changed(self) -> None:
        if self._syncing_group_selection:
            return
        items = self.scene.selectedItems()
        selected = [element for item in items if (element := self._element_for_item(item)) is not None]
        selected_ids = {self._group_member_id(element) for element in selected}
        expanded_ids = set(selected_ids)
        for group in self.page.groups:
            if selected_ids.intersection(group.members):
                expanded_ids.update(group.members)
        if expanded_ids != selected_ids:
            self._syncing_group_selection = True
            try:
                for member_id in expanded_ids:
                    member = self._element_by_group_id(member_id)
                    member_item = self.scene.item_for(member) if member is not None else None
                    if member_item is not None:
                        member_item.setSelected(True)
            finally:
                self._syncing_group_selection = False
            selected = [
                element
                for item in self.scene.selectedItems()
                if (element := self._element_for_item(item)) is not None
            ]
        element = selected[0] if selected else None
        selected_ids = {self._group_member_id(item) for item in selected}
        self._selection_order = [member_id for member_id in self._selection_order if member_id in selected_ids]
        for item in selected:
            member_id = self._group_member_id(item)
            if member_id not in self._selection_order:
                self._selection_order.append(member_id)
        self.selection = element
        if self.crop_mode:
            crop_panel = next(
                (
                    item.panel
                    for item in self.scene.items_by_id.values()
                    if isinstance(item, PanelItem) and item.crop_mode
                ),
                None,
            )
            if element is not crop_panel:
                self.crop_mode = False
                for item in self.scene.items_by_id.values():
                    if isinstance(item, PanelItem):
                        item.set_crop_mode(False)
        self.scene._group_selection_item.sync_bounds()
        self.scene.sync_kinetic_focus()
        self.scene.update()
        self.selection_changed.emit(element)

    def select(self, element) -> None:
        """Seleziona un elemento del modello nella scena."""
        element_ids = {self._group_member_id(element)}
        for group in self.page.groups:
            if element_ids.intersection(group.members):
                element_ids.update(group.members)
        items = [
            item
            for member_id in element_ids
            if (member := self._element_by_group_id(member_id)) is not None
            and (item := self.scene.item_for(member)) is not None
        ]
        if items:
            self.scene.clearSelection()
            for item in items:
                item.setSelected(True)
            self.view and self.view.ensureVisible(item)
            self._on_selection_changed()
            # Forza l'aggiornamento del pannello proprietà
            self.selection_changed.emit(self.selection)

    @staticmethod
    def _element_for_item(item):
        for attr in ("panel", "balloon", "box", "sticker", "title"):
            element = getattr(item, attr, None)
            if element is not None and not callable(element):
                return element
        return None

    @staticmethod
    def _group_member_id(element) -> str:
        return "title" if isinstance(element, TitleStyle) else str(getattr(element, "id", ""))

    def _element_by_group_id(self, member_id: str):
        if member_id == "title":
            return self.page.title
        return self.page.find_element(member_id)

    def selected_elements(self) -> list:
        elements = [
            element
            for item in self.scene.selectedItems()
            if (element := self._element_for_item(item)) is not None
        ]
        unique = []
        seen: set[int] = set()
        for element in elements:
            if id(element) not in seen:
                unique.append(element)
                seen.add(id(element))
        return unique

    def nudge_selection(self, dx: float, dy: float) -> bool:
        """Sposta gli elementi selezionati di una distanza in millimetri."""
        if self.crop_mode:
            return False
        elements = [element for element in self.selected_elements() if not getattr(element, "locked", False)]
        if not elements:
            return False

        old_states = {id(element): _pack_element(element) for element in elements}
        for element in elements:
            self._translate_from_snapshot(element, old_states[id(element)], dx, dy)
        new_states = {id(element): _pack_element(element) for element in elements}
        if all(old_states[id(element)] == new_states[id(element)] for element in elements):
            return False

        direction_key = f"{dx:g}:{dy:g}"
        selection_key = ",".join(sorted(self._group_member_id(element) for element in elements))
        self.scene.refresh_from_models()
        self.undo.push(
            _ObjectStatesCommand(
                self,
                elements,
                old_states,
                new_states,
                text="Sposta selezione",
                merge_key=f"nudge:{selection_key}:{direction_key}",
            )
        )
        self.document_changed.emit()
        return True

    def align_panels(self, mode: str) -> bool:
        """Allinea o distribuisce le vignette selezionate, o quelle della pagina.

        Se non ci sono oggetti selezionati, opera su tutte le vignette sbloccate.
        Selezionando delle vignette, opera solo su quelle. In entrambi i casi
        l'area utile della pagina, delimitata dai margini, è il riferimento.
        """
        align_modes = {
            "left": ("x", "left"),
            "center_h": ("x", "center"),
            "right": ("x", "right"),
            "top": ("y", "top"),
            "center_v": ("y", "center"),
            "bottom": ("y", "bottom"),
        }
        anchor_align_modes = {
            "first_left": ("x", "left"),
            "first_center_h": ("x", "center"),
            "first_right": ("x", "right"),
            "first_top": ("y", "top"),
            "first_center_v": ("y", "center"),
            "first_bottom": ("y", "bottom"),
        }
        selected = self.selected_elements()
        layer_locked = self.page.layer_locked("panels")
        if selected:
            panels = [element for element in selected if isinstance(element, Panel)]
            panels = [panel for panel in panels if not panel.locked and panel.visible and not layer_locked]
        else:
            panels = [
                panel for panel in self.page.panels if not panel.locked and panel.visible and not layer_locked
            ]

        if mode in anchor_align_modes:
            ordered_selected = sorted(
                panels,
                key=lambda panel: (
                    self._selection_order.index(panel.id) if panel.id in self._selection_order else len(panels)
                ),
            )
            if len(ordered_selected) < 2:
                self.status_message.emit("Seleziona almeno due vignette per allinearle tra loro.")
                return False
            anchor = ordered_selected[0].bounds()
            axis, alignment = anchor_align_modes[mode]
            position = getattr(anchor, axis)
            edge = getattr(anchor, "right" if axis == "x" else "bottom")
            target = (
                position
                if alignment in ("left", "top")
                else edge
                if alignment in ("right", "bottom")
                else (position + edge) / 2
            )
            deltas = {}
            for panel in ordered_selected[1:]:
                rect = panel.bounds()
                item_position = getattr(rect, axis)
                item_edge = getattr(rect, "right" if axis == "x" else "bottom")
                delta = (
                    target - item_position
                    if alignment in ("left", "top")
                    else target - item_edge
                    if alignment in ("right", "bottom")
                    else target - (item_position + item_edge) / 2
                )
                deltas[id(panel)] = (delta, 0.0) if axis == "x" else (0.0, delta)
            deltas[id(ordered_selected[0])] = (0.0, 0.0)
            panels = ordered_selected
            command = f"Allinea vignette alla prima: {mode.removeprefix('first_')}"
        elif mode in ("distribute_h", "distribute_v"):
            if len(panels) < 2:
                self.status_message.emit("La distribuzione richiede almeno due vignette sbloccate.")
                return False
            horizontal = mode == "distribute_h"
            axis = "x" if horizontal else "y"
            area = self.page.settings.content_rect()
            bounds = {id(panel): panel.bounds() for panel in panels}
            ordered = sorted(panels, key=lambda panel: getattr(bounds[id(panel)], axis))
            start = area.x if horizontal else area.y
            end = area.right if horizontal else area.bottom
            total_size = sum(getattr(bounds[id(panel)], "w" if horizontal else "h") for panel in ordered)
            gap = (end - start - total_size) / (len(ordered) - 1)
            cursor = start
            targets = {}
            for panel in ordered:
                rect = bounds[id(panel)]
                position = getattr(rect, axis)
                targets[id(panel)] = cursor - position
                cursor += getattr(rect, "w" if horizontal else "h") + gap
            deltas = {
                id(panel): (targets[id(panel)], 0.0) if horizontal else (0.0, targets[id(panel)])
                for panel in ordered
            }
            command = "Distribuisci vignette orizzontalmente" if horizontal else "Distribuisci vignette verticalmente"
        elif mode in align_modes:
            axis, alignment = align_modes[mode]
            area = self.page.settings.content_rect()
            page_targets = {
                "left": area.x,
                "center_h": area.center[0],
                "right": area.right,
                "top": area.y,
                "center_v": area.center[1],
                "bottom": area.bottom,
            }
            target = page_targets[mode]
            deltas = {}
            for panel in panels:
                rect = panel.bounds()
                position = getattr(rect, axis)
                edge = getattr(rect, "right" if axis == "x" else "bottom")
                delta = (
                    target - position
                    if alignment in ("left", "top")
                    else target - edge
                    if alignment in ("right", "bottom")
                    else target - (position + edge) / 2
                )
                deltas[id(panel)] = (delta, 0.0) if axis == "x" else (0.0, delta)
            command = f"Allinea vignette: {mode}"
        else:
            raise ValueError(f"Comando di allineamento non riconosciuto: {mode}")

        if not panels:
            self.status_message.emit("Non ci sono vignette sbloccate da allineare.")
            return False
        return self._apply_panel_layout(panels, deltas, command)

    def set_panel_spacing(self, axis: str, gap_mm: float) -> bool:
        """Imposta il gap tra vignette selezionate, mantenendo ferma la prima selezionata."""
        if axis not in ("x", "y"):
            raise ValueError(f"Asse di spaziatura non riconosciuto: {axis}")
        if gap_mm < 0:
            raise ValueError("La distanza tra le vignette non può essere negativa.")
        selected = self.selected_elements()
        panels = [element for element in selected if isinstance(element, Panel)]
        panels = [panel for panel in panels if not panel.locked and panel.visible and not self.page.layer_locked("panels")]
        if len(panels) < 2:
            self.status_message.emit("Seleziona almeno due vignette per impostare la distanza.")
            return False
        ordered = sorted(
            panels,
            key=lambda panel: getattr(panel.bounds(), axis),
        )
        anchor = min(
            panels,
            key=lambda panel: (
                self._selection_order.index(panel.id) if panel.id in self._selection_order else len(panels)
            ),
        )
        anchor_index = ordered.index(anchor)
        size_key = "w" if axis == "x" else "h"
        origin_key = "x" if axis == "x" else "y"
        bounds = {id(panel): panel.bounds() for panel in ordered}
        targets = {id(anchor): 0.0}
        cursor = getattr(bounds[id(anchor)], origin_key) + getattr(bounds[id(anchor)], size_key) + gap_mm
        for panel in ordered[anchor_index + 1 :]:
            rect = bounds[id(panel)]
            targets[id(panel)] = cursor - getattr(rect, origin_key)
            cursor += getattr(rect, size_key) + gap_mm
        cursor = getattr(bounds[id(anchor)], origin_key) - gap_mm
        for panel in reversed(ordered[:anchor_index]):
            rect = bounds[id(panel)]
            cursor -= getattr(rect, size_key)
            targets[id(panel)] = cursor - getattr(rect, origin_key)
            cursor -= gap_mm
        deltas = {
            id(panel): (targets[id(panel)], 0.0) if axis == "x" else (0.0, targets[id(panel)])
            for panel in ordered
        }
        direction = "orizzontale" if axis == "x" else "verticale"
        return self._apply_panel_layout(ordered, deltas, f"Distanza {direction} {gap_mm:g} mm")

    def _apply_panel_layout(self, panels: list[Panel], deltas: dict[int, tuple[float, float]], command: str) -> bool:
        """Applica spostamenti di layout con snapshot e undo."""
        old_states = {id(panel): _pack_panel(panel) for panel in panels}
        for panel in panels:
            dx, dy = deltas[id(panel)]
            if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                self._translate_from_snapshot(panel, old_states[id(panel)], dx, dy)
        new_states = {id(panel): _pack_panel(panel) for panel in panels}
        if all(old_states[id(panel)] == new_states[id(panel)] for panel in panels):
            return False
        self.scene.refresh_from_models()
        self.undo.push(_ObjectStatesCommand(self, panels, old_states, new_states, command))
        self.document_changed.emit()
        return True

    def can_group_selection(self) -> bool:
        selected = self.selected_elements()
        return len(selected) > 1 and not self.crop_mode

    def can_ungroup_selection(self) -> bool:
        selected_ids = {self._group_member_id(element) for element in self.selected_elements()}
        return any(selected_ids.intersection(group.members) for group in self.page.groups)

    def group_selection(self) -> None:
        selected = self.selected_elements()
        if len(selected) < 2 or self.crop_mode:
            self.status_message.emit("Seleziona almeno due oggetti con Ctrl prima di raggrupparli.")
            return
        member_ids = {self._group_member_id(element) for element in selected}
        groups = []
        for group in self.page.groups:
            if member_ids.intersection(group.members):
                member_ids.update(group.members)
            else:
                groups.append(group)
        groups = [group for group in groups if not member_ids.intersection(group.members)]
        groups.append(ElementGroup(members=sorted(member_ids)))
        old_state = [group.to_dict() for group in self.page.groups]
        new_state = [group.to_dict() for group in groups]
        self._apply_groups(new_state)
        self.undo.push(_PageGroupsCommand(self, old_state, new_state))

    def ungroup_selection(self) -> None:
        selected_ids = {self._group_member_id(element) for element in self.selected_elements()}
        remove = [group for group in self.page.groups if selected_ids.intersection(group.members)]
        if not remove:
            self.status_message.emit("La selezione non contiene gruppi da separare.")
            return
        old_state = [group.to_dict() for group in self.page.groups]
        new_state = [group.to_dict() for group in self.page.groups if group not in remove]
        self._apply_groups(new_state)
        self.undo.push(_PageGroupsCommand(self, old_state, new_state))

    def _apply_groups(self, state: list[dict]) -> None:
        self.page.groups = [ElementGroup.from_dict(group) for group in state]
        self.scene.refresh_from_models()
        self._on_selection_changed()
        self.document_changed.emit()

    # ------------------------------------------------------------ drag (undo)
    def begin_crop(self, panel: Panel, resize_handle: str | None = None) -> None:
        """Registra lo stato prima di un ridimensionamento in modalità ritaglio."""
        self._crop_before = _pack_panel(panel)
        self._crop_resize_handle = resize_handle
        self._crop_group_state = None
        bounds = panel.bounds()
        self._crop_before_bounds = (bounds.x, bounds.y, bounds.w, bounds.h)
        if resize_handle and (group := self._group_for_element(panel)) is not None:
            elements = [
                member
                for member_id in group.members
                if (member := self._element_by_group_id(member_id)) is not None
            ]
            self._crop_group_state = (elements, {id(member): _pack_element(member) for member in elements})

    def begin_photo_pan(self, panel: Panel) -> None:
        """Registra lo stato prima di trascinare la foto."""
        self._pan_before = _pack_panel(panel)

    def begin_drag(self, element, resize_handle: str | None = None) -> None:
        """Registra lo stato prima di un trascinamento."""
        if not self.can_move_element(element):
            return
        elements = self.selected_elements()
        if element not in elements:
            elements.append(element)
        element_id = self._group_member_id(element)
        for group in self.page.groups:
            if element_id in group.members:
                for member_id in group.members:
                    member = self._element_by_group_id(member_id)
                    if member is not None and member not in elements:
                        elements.append(member)
        states = {id(member): _pack_element(member) for member in elements}
        positions = {}
        for member in elements:
            item = self.scene.item_for(member)
            if item is not None:
                positions[id(member)] = (item.pos().x(), item.pos().y())
        self._drag_state = {
            "element": element,
            "elements": elements,
            "states": states,
            "positions": positions,
            "resize_handle": resize_handle,
        }

    def end_drag(self, element) -> None:
        """Crea il comando di spostamento se qualcosa è cambiato."""
        if not self._drag_state or self._drag_state.get("element") is not element:
            self._drag_state = None
            return
        drag_state = self._drag_state
        self._drag_state = None
        elements = drag_state["elements"]
        old_states = drag_state["states"]
        resize_handle = drag_state["resize_handle"]
        initial = old_states[id(element)]
        if (
            resize_handle
            and len(elements) > 1
            and self._group_for_element(element) is not None
            and initial.get("w")
            and initial.get("h")
        ):
            scale_x = element.w / initial["w"] if "w" in resize_handle or "e" in resize_handle else 1.0
            scale_y = element.h / initial["h"] if "n" in resize_handle or "s" in resize_handle else 1.0
            anchor_x = initial["x"] + initial["w"] if "w" in resize_handle else initial["x"]
            anchor_y = initial["y"] + initial["h"] if "n" in resize_handle else initial["y"]
            if not ("w" in resize_handle or "e" in resize_handle):
                anchor_x += initial["w"] / 2.0
            if not ("n" in resize_handle or "s" in resize_handle):
                anchor_y += initial["h"] / 2.0
            new_states = self._scale_group_from_states(
                elements,
                old_states,
                scale_x,
                scale_y,
                anchor_x,
                anchor_y,
                preserve_current=element,
            )
            self._invalidate_group_photos(elements)
            self.scene.refresh_from_models()
            self.undo.push(
                _ObjectStatesCommand(
                    self,
                    elements,
                    old_states,
                    new_states,
                    "Ridimensiona gruppo",
                    refresh_photos=True,
                )
            )
            self.document_changed.emit()
            return
        if len(elements) > 1:
            for member in elements:
                if member is element:
                    continue
                item = self.scene.item_for(member)
                start = drag_state["positions"].get(id(member))
                if item is None or start is None:
                    continue
                dx = item.pos().x() - start[0]
                dy = item.pos().y() - start[1]
                if abs(dx) < 1e-8 and abs(dy) < 1e-8:
                    continue
                self._translate_from_snapshot(member, old_states[id(member)], dx, dy)
            new_states = {id(member): _pack_element(member) for member in elements}
            if any(old_states[id(member)] != new_states[id(member)] for member in elements):
                self.scene.refresh_from_models()
                self.undo.push(_ObjectStatesCommand(self, elements, old_states, new_states))
        else:
            old = old_states[id(element)]
            new = _pack_element(element)
            if old != new:
                self._push_state("Sposta elemento", element, old, new)
        self.document_changed.emit()

    def sync_group_drag_member(self, element, position: QPointF) -> bool:
        """Aggiorna il modello quando Qt sposta un membro selezionato del gruppo."""
        state = self._drag_state
        if (
            state is None
            or state["element"] is element
            or state["resize_handle"] is not None
            or element not in state["elements"]
        ):
            return False
        dx = position.x() - element.x
        dy = position.y() - element.y
        if abs(dx) < 1e-8 and abs(dy) < 1e-8:
            return False
        element.x = position.x()
        element.y = position.y()
        if isinstance(element, Balloon):
            element.tail_x += dx
            element.tail_y += dy
        return True

    @staticmethod
    def _translate_from_snapshot(element, state: dict, dx: float, dy: float) -> None:
        if isinstance(element, Panel):
            if element.shape == "polygon" and state.get("polygon"):
                element.polygon = [(x + dx, y + dy) for x, y in state["polygon"]]
                # Mantieni coerenti anche x/y (e w/h) col bounding box del
                # poligono spostato.
                b = element.bounds()
                element.x = b.x
                element.y = b.y
                element.w = b.w
                element.h = b.h
            else:
                element.x = state["x"] + dx
                element.y = state["y"] + dy
        else:
            element.x = state["x"] + dx
            element.y = state["y"] + dy
            if isinstance(element, Balloon):
                element.tail_x = state["tail_x"] + dx
                element.tail_y = state["tail_y"] + dy

    def on_panel_moved(self, item) -> None:  # compatibilità
        pass

    def on_item_released(self, item) -> None:  # compatibilità
        pass

    # ------------------------------------------------------------ comandi
    def _apply_state(self, element, state: dict) -> None:
        if "photo_data" in state and hasattr(element, "photo"):
            data = state.get("photo_data")
            element.photo = PhotoState.from_dict(data) if data else None
        _unpack_caption(element, state)
        restore(element, state)
        if isinstance(element, PageSettings):
            self.scene.refresh_background_image()
        # aggiorna l'elemento grafico (testo, foto, stile). Per i poligoni la
        # geometria (bounding box) può cambiare: si ricostruisce la scena e si
        # ri-seleziona l'elemento sull'item **nuovo**.
        if isinstance(element, Panel) and element.shape == "polygon":
            self.scene.set_page(self.doc, self.page)
            self.select(element)
            # La scena è stata ricostruita: tutti gli item ripartono da
            # pixmap = None, quindi va richiesto di nuovo l'anteprima di
            # ogni foto, altrimenti tutte le vignette restano grigie.
            if self.preview is not None:
                for panel in self.page.panels:
                    if panel.photo is not None:
                        self.preview.invalidate(panel, immediate=True)
            return
        item = self.scene.item_for(element)
        if item is not None and hasattr(item, "sync_from_model"):
            item.sync_from_model()
        self.refresh()
        if isinstance(element, Panel) and element.photo is not None:
            if self.preview is not None:
                self.preview.invalidate(element)

    def _push_state(self, text: str, element, old: dict, new: dict, merge_key: str | None = None) -> None:
        cmd = EditorCommand(text, lambda state: self._apply_state(element, state), old, new, merge_key)
        self.undo.push(cmd)

    def set_title_banner_image(self, title: TitleStyle, path: str | None) -> None:
        """Imposta o rimuove l'immagine del banner con supporto undo/redo."""
        old = snapshot(title)
        new = dict(old)
        new["banner_image_path"] = path or ""
        new["banner_image_rel_path"] = ""
        if old == new:
            return
        if path:
            self.last_photo_dir = os.path.dirname(os.path.abspath(path))
        self._push_state("Immagine banner", title, old, new)

    def reset_title_banner_image(self, title: TitleStyle) -> None:
        """Ripristina adattamento e trasformazioni dell'immagine nel banner."""
        old = snapshot(title)
        title.banner_image_fit = "cover"
        title.banner_image_zoom = 1.0
        title.banner_image_offset_x_mm = 0.0
        title.banner_image_offset_y_mm = 0.0
        title.banner_image_rotation_deg = 0.0
        title.banner_image_flip_h = False
        new = snapshot(title)
        if old != new:
            self._push_state("Ripristina immagine banner", title, old, new)

    def show_title(self) -> None:
        """Mostra il titolo corrente e lo seleziona per consentirne la modifica."""
        title = self.page.title
        old = snapshot(title)
        title.enabled = True
        title.visible = True
        new = snapshot(title)
        if old != new:
            self._push_state("Mostra titolo", title, old, new)
            self.refresh()
        self.select(title)

    def set_property(self, element, attr: str, value, text: str = "Modifica proprietà", merge: bool = False) -> None:
        """Cambia una proprietà con undo (e merge per gli slider)."""
        if attr in ("w", "h") and (group := self._group_for_element(element)) is not None:
            elements = [
                member
                for member_id in group.members
                if (member := self._element_by_group_id(member_id)) is not None
            ]
            old_states = {id(member): _pack_element(member) for member in elements}
            old = old_states[id(element)]
            current_width = old.get("w", 0.0)
            current_height = old.get("h", 0.0)
            scale_x = float(value) / current_width if attr == "w" and current_width else 1.0
            scale_y = float(value) / current_height if attr == "h" and current_height else 1.0
            anchor_x = old.get("x", 0.0) + current_width / 2.0
            anchor_y = old.get("y", 0.0) + current_height / 2.0
            new_states = self._scale_group_from_states(
                elements,
                old_states,
                scale_x,
                scale_y,
                anchor_x,
                anchor_y,
            )
            self._invalidate_group_photos(elements)
            merge_key = f"{group.id}:size:{attr}" if merge else None
            self.undo.push(
                _ObjectStatesCommand(
                    self,
                    elements,
                    old_states,
                    new_states,
                    text="Ridimensiona gruppo",
                    merge_key=merge_key,
                    refresh_photos=True,
                )
            )
            self.scene.refresh_from_models()
            if not merge:
                self.refresh()
            return

        if isinstance(element, TextBox) and attr in ("w", "h"):
            old = snapshot(element)
            center_x = element.x + element.w / 2.0
            center_y = element.y + element.h / 2.0
            setattr(element, attr, value)
            element.x = center_x - element.w / 2.0
            element.y = center_y - element.h / 2.0
            new = snapshot(element)
            if old == new:
                return
            merge_key = f"{id(element)}:textbox-size:{attr}" if merge else None
            self._push_state(text, element, old, new, merge_key)
            item = self.scene.item_for(element)
            if item is not None and hasattr(item, "sync_from_model"):
                item.sync_from_model()
            if not merge:
                self.refresh()
            return

        if isinstance(element, PhotoState):
            panel = next((p for p in self.page.panels if p.photo is element), None)
            if panel is not None:
                old_value = getattr(element, attr)
                if old_value == value:
                    return

                def apply_photo_property(state: dict) -> None:
                    photo = panel.photo
                    if photo is None:
                        return
                    setattr(photo, attr, state[attr])
                    item = self.scene.item_for(panel)
                    if item is not None:
                        item.update()
                    if self.preview is not None:
                        self.preview.request(panel, immediate=True, defer_effect=True)
                    self.document_changed.emit()

                merge_key = f"{panel.id}:photo:{attr}" if merge else None
                self.undo.push(
                    EditorCommand(
                        text,
                        apply_photo_property,
                        {attr: old_value},
                        {attr: value},
                        merge_key,
                    )
                )
                return

        old = snapshot(element)
        setattr(element, attr, value)
        if isinstance(element, Balloon) and attr == "font_size_pt":
            element.auto_size = False
        if isinstance(element, TitleStyle) and attr == "banner" and value:
            content = self.page.settings.content_rect()
            element.x = content.x
            element.w = content.w
        new = snapshot(element)
        if old == new:
            return
        merge_key = f"{id(element)}:{attr}" if merge else None
        self._push_state(text, element, old, new, merge_key)
        # Non fare refresh durante il merge per non interrompere il trascinamento dello slider.
        # Per immagini del fumetto e del banner il ridisegno deve essere esplicito:
        # il cambio di zoom/offset modifica il paint dell'item ma non la geometria Qt.
        live_image_transform = (isinstance(element, Balloon) and attr in (
            "image_fit",
            "image_zoom",
            "image_offset_x_mm",
            "image_offset_y_mm",
            "image_rotation_deg",
            "image_flip_h",
        )) or (isinstance(element, TitleStyle) and attr in (
            "banner_image_fit",
            "banner_image_zoom",
            "banner_image_offset_x_mm",
            "banner_image_offset_y_mm",
            "banner_image_rotation_deg",
            "banner_image_flip_h",
        ))
        if merge:
            item = self.scene.item_for(element)
            if item is not None:
                if hasattr(item, "sync_from_model"):
                    item.sync_from_model()
                item.update()
            if live_image_transform:
                self.scene.update()
                self.view and self.view.viewport().update()
        else:
            self.refresh()
        if isinstance(element, Panel) and attr == "kinetic_lines":
            item = self.scene.item_for(element)
            if item is not None:
                item.update()
            self.scene.sync_kinetic_focus()
            return
        if isinstance(element, Panel) and attr in (
            "border_pt",
            "border_style",
            "border_color",
            "corner_radius_mm",
            "kinetic_lines",
        ):
            return
        if isinstance(element, Panel) and element.photo is not None and self.preview is not None:
            self.preview.invalidate(element)

    def update_effect(self, panel: Panel, **kwargs) -> None:
        """Aggiorna i parametri dell'effetto di una vignetta (anteprima live)."""
        if panel.photo is None:
            return
        effect = panel.photo.effect
        old = _pack_panel(panel)
        for key, value in kwargs.items():
            if hasattr(effect, key):
                setattr(effect, key, value)
        effect.render_dpi = float(pp.PREVIEW_DPI)  # coerenza dei parametri in px
        new = _pack_panel(panel)
        self._push_state("Modifica effetto", panel, old, new, merge_key=f"{panel.id}:effect")
        if self.preview is not None:
            self.preview.invalidate(panel)
        self.document_changed.emit()

    def update_image_effect(self, owner, effect_attr: str, **kwargs) -> None:
        """Aggiorna l'effetto di un'immagine con undo e refresh dell'anteprima."""
        effect = getattr(owner, effect_attr)
        old = {effect_attr: copy.deepcopy(effect)}
        for key, value in kwargs.items():
            if hasattr(effect, key):
                setattr(effect, key, value)
        effect.render_dpi = float(pp.PREVIEW_DPI)
        new = {effect_attr: copy.deepcopy(effect)}
        if old == new:
            return
        merge_key = f"{id(owner)}:{effect_attr}"
        self._push_state("Modifica effetto immagine", owner, old, new, merge_key)
        if isinstance(owner, PageSettings):
            self.scene.refresh_background_image()
        else:
            item = self.scene.item_for(owner)
            if item is not None:
                item.update()
        self.document_changed.emit()

    # ------------------------------------------------------------ impostazioni pagina
    def undo_push_settings(self, text: str, old: dict, new: dict) -> None:
        """Modifica annullabile delle impostazioni e geometrie della pagina."""
        page = self.page
        old_page_settings = PageSettings.from_dict(old)
        old_width, old_height = old_page_settings.size()
        new_width, new_height = page.settings.size()
        elements = page.panels + page.balloons + page.texts + page.stickers + [page.title]
        old_elements = {id(element): _pack_element(element) for element in elements}
        new_elements = old_elements
        if (old_width, old_height) != (new_width, new_height):
            scale_x = new_width / old_width
            scale_y = new_height / old_height
            new_elements = self._scale_group_from_states(
                elements,
                old_elements,
                scale_x,
                scale_y,
                0.0,
                0.0,
            )

        def apply(state: dict) -> None:
            page.settings = PageSettings.from_dict(state["settings"])
            for element in elements:
                _apply_multi(element, state["elements"][str(id(element))])
            self.page_settings_changed()

        self.undo.push(
            EditorCommand(
                text,
                apply,
                {
                    "settings": old,
                    "elements": {str(key): value for key, value in old_elements.items()},
                },
                {
                    "settings": new,
                    "elements": {str(key): value for key, value in new_elements.items()},
                },
            )
        )
        self.scene.refresh_background_image()
        # il primo redo non serve: lo stato è già applicato dal pannello
        self.document_changed.emit()

    def page_settings_changed(self) -> None:
        """Formato/guide cambiati: ricostruisce la scena (la geometria cambia)."""
        self.scene.set_page(self.doc, self.page)
        if self.view is not None:
            self.view.fit_page()
        self.document_changed.emit()
        self.layers_changed.emit()
        self.selection_changed.emit(self.selection)
        self.refresh_photos()

    # ------------------------------------------------------------ fumetti
    def set_balloon_kind(self, balloon, kind: str) -> None:
        """Cambia il tipo di fumetto adattando la coda (annullabile)."""
        old = snapshot(balloon)
        balloon.kind = kind
        if kind == "caption":
            balloon.corner_radius_mm = 0.0
            balloon.align = "left"
        elif kind in ("oval", "cloud", "dashed"):
            balloon.corner_radius_mm = 3.0
            balloon.align = "center"
            if kind == "cloud":
                balloon.tail_dots = 2
        elif kind == "burst":
            balloon.align = "center"
            balloon.uppercase = True
        if (
            kind in ("rect", "oval", "cloud", "dashed", "radio", "burst")
            and balloon.tail_x == 0
            and balloon.tail_y == 0
        ):
            balloon.tail_x = balloon.x + balloon.w * 0.6
            balloon.tail_y = balloon.y + balloon.h + 8
        new = snapshot(balloon)
        self._push_state("Cambia tipo fumetto", balloon, old, new)
        item = self.scene.item_for(balloon)
        if item is not None:
            item.sync_from_model()
        self.document_changed.emit()

    # ------------------------------------------------------------ fumetti immagine
    def set_balloon_image(self, balloon: Balloon, path: str | None) -> None:
        """Imposta o rimuove l'immagine del fumetto con supporto undo/redo."""
        old = snapshot(balloon)
        new = dict(old)
        new["image_path"] = path or ""
        if old == new:
            return
        if path:
            self.last_photo_dir = os.path.dirname(os.path.abspath(path))
        self._push_state("Immagine fumetto", balloon, old, new)

    def reset_balloon_image(self, balloon: Balloon) -> None:
        """Ripristina adattamento e trasformazioni dell'immagine nel fumetto."""
        old = snapshot(balloon)
        balloon.image_fit = "cover"
        balloon.image_zoom = 1.0
        balloon.image_offset_x_mm = 0.0
        balloon.image_offset_y_mm = 0.0
        balloon.image_rotation_deg = 0.0
        balloon.image_flip_h = False
        new = snapshot(balloon)
        if old != new:
            self._push_state("Ripristina immagine fumetto", balloon, old, new)

    # ------------------------------------------------------------ pagine
    def add_page(self) -> None:
        """Aggiunge una pagina (stesso formato e titolo della corrente)."""

        source_title = self.page.title
        page = Page(
            name=f"Pagina {len(self.doc.pages) + 1}", settings=PageSettings.from_dict(self.page.settings.to_dict())
        )
        page.id = new_id("page")
        page.title = TitleStyle.from_dict(source_title.to_dict())
        if page.title.banner:
            content = page.settings.content_rect()
            page.title.x = content.x
            page.title.w = content.w
        self.doc.pages.append(page)
        self.load_page(len(self.doc.pages) - 1)
        self.document_changed.emit()

    def duplicate_page(self, index: int) -> None:
        """Duplica una pagina (copia profonda con nuovi id)."""
        clone = self.doc.pages[index].copy()
        clone.name = f"{self.doc.pages[index].name} (copia)"
        self.doc.pages.insert(index + 1, clone)
        self.load_page(index + 1)
        self.document_changed.emit()

    def delete_page(self, index: int) -> None:
        """Elimina una pagina (non l'ultima)."""
        if len(self.doc.pages) <= 1:
            self.status_message.emit("Deve restare almeno una pagina.")
            return
        self.doc.pages.pop(index)
        self.load_page(min(index, len(self.doc.pages) - 1))
        self.document_changed.emit()

    def pages_reordered(self) -> None:
        """Le pagine sono state riordinate via drag&drop."""
        self.load_page(self.page_index)
        self.document_changed.emit()

    # ------------------------------------------------------------ template
    def templates(self):
        """Libreria dei template (predefiniti + personalizzati)."""
        return template_library()

    def apply_template(self, name_or_id: str) -> None:
        """Sostituisce le vignette con un template della libreria (annullabile).

        Accetta l'id del template oppure uno dei nomi rapidi storici
        (``2x2``, ``big_small``…), per compatibilità con i menu.
        """
        from ui.canvas import apply_template as build_template

        lib = self.templates()
        tpl = lib.get(name_or_id)
        page = self.page
        old_panels = [p.to_dict() for p in page.panels]
        old_title = page.title.to_dict()
        if tpl is None:
            build_template(page, name_or_id)  # layout rapidi senza titolo
        else:
            apply_template_to_page(page, tpl, title_from_document=self.doc.title)
        new_panels = [p.to_dict() for p in page.panels]
        new_title = page.title.to_dict()
        self.undo.push(
            _PanelsCommand(
                self, f"Template: {tpl.name if tpl else name_or_id}", old_panels, new_panels, old_title, new_title
            )
        )

    def save_current_layout_as_template(self, name: str, include_title: bool = True, overwrite: bool = False):
        """Salva il layout della pagina corrente nella libreria (con nome)."""
        from core.templates import template_from_page

        tpl = template_from_page(self.page, name, include_title=include_title)
        saved = self.templates().add(tpl, overwrite=overwrite)
        self.status_message.emit(f"Template salvato: «{saved.name}»")
        self.templates_changed.emit()
        return saved

    def delete_template(self, template_id: str) -> None:
        self.templates().remove(template_id)
        self.templates_changed.emit()

    def replace_panels_snapshot(self, snapshot_list: list[dict], title_snapshot: dict | None = None) -> None:
        self.page.panels = [Panel.from_dict(d) for d in snapshot_list]
        if title_snapshot:
            self.page.title = TitleStyle.from_dict(title_snapshot)
        self.scene.set_page(self.doc, self.page)
        if self.view is not None:
            self.view.fit_page()
        self.document_changed.emit()

    def panels_snapshot(self) -> list[dict]:
        return [p.to_dict() for p in self.page.panels]

    # ------------------------------------------------------------ elementi
    def _add_element(self, element) -> None:
        """Inserisce l'elemento nel modello e nella scena (usato anche da undo/redo)."""
        page = self.page
        from models.document import Balloon, Sticker, TextBox, TitleStyle

        if isinstance(element, Panel):
            page.panels.append(element)
            self.scene.add_panel_item(element)
        elif isinstance(element, Balloon):
            page.balloons.append(element)
            self.scene.add_balloon_item(element)
        elif isinstance(element, TextBox):
            page.texts.append(element)
            self.scene.add_textbox_item(element)
        elif isinstance(element, Sticker):
            page.stickers.append(element)
            self.scene.add_sticker_item(element)
        elif isinstance(element, TitleStyle):
            page.title = element
            self.scene.add_title_item(element)
        self.refresh()
        self.select(element)
        if isinstance(element, Panel) and element.photo is not None and self.preview:
            self.preview.request(element)

    def _remove_element(self, element) -> None:
        page = self.page
        from models.document import Balloon, Sticker, TextBox

        if isinstance(element, Panel):
            if element in page.panels:
                page.panels.remove(element)
        elif isinstance(element, Balloon):
            if element in page.balloons:
                page.balloons.remove(element)
        elif isinstance(element, TextBox):
            if element in page.texts:
                page.texts.remove(element)
        elif isinstance(element, Sticker):
            if element in page.stickers:
                page.stickers.remove(element)
        self.scene.remove_element(element)
        self.refresh()

    def add_element(self, element, text: str = "Aggiungi elemento", select: bool = False) -> None:
        """Aggiunge un elemento con undo.

        Il comando «rimuovi» è quello giusto: l'elemento è già stato inserito da
        ``_add_element``, quindi la cronologia parte con lo stato "presente" e
        il primo annullamento lo toglie.
        """
        self._add_element(element)
        # L'elemento è già nella scena: il primo redo va saltato, così il primo
        # "Annulla" lo rimuove e il "Ripeti" lo rimette.
        self.undo.push(AddElementCommand(text, self._add_element, self._remove_element, element, skip_first_redo=True))
        self.document_changed.emit()
        self.layers_changed.emit()
        if select:
            self.select(element)
            # Forza l'aggiornamento del pannello proprietà
            self.selection_changed.emit(element)

    def delete_selection(self) -> None:
        """Cancella la selezione, trattando ogni gruppo come un unico oggetto."""
        elements = self.selected_elements()
        if not elements:
            return
        if any(isinstance(element, TitleStyle) for element in elements):
            self.status_message.emit("Il titolo non si elimina: si può disattivare.")
            return
        if self.crop_mode:
            self.set_crop_mode(False)
        old_groups = [group.to_dict() for group in self.page.groups]
        self.scene.clearSelection()
        for element in elements:
            self._remove_element(element)
        deleted_ids = {self._group_member_id(element) for element in elements}
        new_groups = [
            ElementGroup(group.id, [member for member in group.members if member not in deleted_ids])
            for group in self.page.groups
            if len([member for member in group.members if member not in deleted_ids]) > 1
        ]
        self.page.groups = new_groups
        self.selection = None
        self.selection_changed.emit(None)
        self.undo.push(
            _DeleteObjectsCommand(
                self,
                elements,
                old_groups,
                [group.to_dict() for group in new_groups],
            )
        )

    def duplicate_selection(self) -> None:
        """Duplica l'elemento selezionato con un piccolo scostamento."""
        el = self.selection
        if el is None or not hasattr(el, "copy"):
            return
        clone = el.copy()
        clone.x = getattr(el, "x", 0) + 4
        clone.y = getattr(el, "y", 0) + 4
        clone.z = getattr(el, "z", 0) + 1
        self.add_element(clone, "Duplica elemento")

    def bring_to_front(self, element) -> None:
        """Porta l'elemento in primo piano fra i suoi elementi sovrapposti."""
        targets = self._depth_targets(element)
        candidates = self._depth_candidates(targets)
        if not candidates:
            return
        delta = max(self._element_scene_z(candidate) for candidate in candidates) + 1.0
        delta -= min(self._element_scene_z(target) for target in targets)
        self._shift_depth_targets(targets, delta, "Porta in primo piano")

    def move_forward(self, element) -> None:
        """Sposta l'elemento/gruppo sopra il successivo nella pila."""
        targets = self._depth_targets(element)
        ordered = self._ordered_depth_items(targets)
        target_ids = {id(target) for target in targets}
        target_indexes = [i for i, candidate in enumerate(ordered) if id(candidate) in target_ids]
        if not target_indexes:
            return
        next_item = next(
            (candidate for candidate in ordered[max(target_indexes) + 1 :] if id(candidate) not in target_ids),
            None,
        )
        if next_item is None:
            return
        target_z = [self._element_scene_z(target) for target in targets]
        delta = self._element_scene_z(next_item) - min(target_z) + 1e-3
        self._shift_depth_targets(targets, delta, "Sposta in avanti")

    def send_to_back(self, element) -> None:
        targets = self._depth_targets(element)
        candidates = self._depth_candidates(targets)
        if not candidates:
            return
        delta = min(self._element_scene_z(candidate) for candidate in candidates) - 1.0
        delta -= max(self._element_scene_z(target) for target in targets)
        self._shift_depth_targets(targets, delta, "Manda in fondo")

    def move_behind(self, element) -> None:
        """Sposta l'elemento/gruppo dietro il precedente nella pila."""
        targets = self._depth_targets(element)
        ordered = self._ordered_depth_items(targets)
        target_ids = {id(target) for target in targets}
        target_indexes = [i for i, candidate in enumerate(ordered) if id(candidate) in target_ids]
        if not target_indexes:
            return
        previous_item = next(
            (candidate for candidate in reversed(ordered[: min(target_indexes)]) if id(candidate) not in target_ids),
            None,
        )
        if previous_item is None:
            return
        target_z = [self._element_scene_z(target) for target in targets]
        delta = self._element_scene_z(previous_item) - max(target_z) - 1e-3
        self._shift_depth_targets(targets, delta, "Sposta dietro")

    def _depth_targets(self, element) -> list:
        group = self._group_for_element(element)
        if group is None:
            return [element]
        return [
            member
            for member_id in group.members
            if (member := self._element_by_group_id(member_id)) is not None
        ]

    def _group_for_element(self, element) -> ElementGroup | None:
        member_id = self._group_member_id(element)
        return next((group for group in self.page.groups if member_id in group.members), None)

    def _scale_group_from_states(
        self,
        elements: list,
        old_states: dict[int, dict],
        scale_x: float,
        scale_y: float,
        anchor_x: float,
        anchor_y: float,
        preserve_current=None,
    ) -> dict[int, dict]:
        new_states = {}
        for element in elements:
            if element is preserve_current:
                new_states[id(element)] = _pack_element(element)
                continue
            scaled = _scale_element_state(
                element,
                old_states[id(element)],
                scale_x,
                scale_y,
                anchor_x,
                anchor_y,
            )
            _apply_multi(element, scaled)
            new_states[id(element)] = scaled
        return new_states

    def begin_group_resize(self, elements: list) -> None:
        """Memorizza lo stato iniziale prima di ridimensionare un gruppo."""
        self._group_resize_state = (list(elements), {id(element): _pack_element(element) for element in elements})

    def update_group_resize(self, scale_x: float, scale_y: float, anchor_x: float, anchor_y: float) -> None:
        """Applica una scala di gruppo rispetto all'angolo opposto alle maniglie."""
        if self._group_resize_state is None:
            return
        elements, old_states = self._group_resize_state
        self._scale_group_from_states(elements, old_states, scale_x, scale_y, anchor_x, anchor_y)
        self.scene.refresh_from_models()

    def finish_group_resize(self) -> None:
        """Conferma il ridimensionamento del gruppo come singola operazione annullabile."""
        if self._group_resize_state is None:
            return
        elements, old_states = self._group_resize_state
        self._group_resize_state = None
        new_states = {id(element): _pack_element(element) for element in elements}
        if all(old_states[id(element)] == new_states[id(element)] for element in elements):
            return
        self._invalidate_group_photos(elements)
        self.undo.push(
            _ObjectStatesCommand(
                self,
                elements,
                old_states,
                new_states,
                "Ridimensiona gruppo",
                refresh_photos=True,
            )
        )
        self.document_changed.emit()

    def _invalidate_group_photos(self, elements: list) -> None:
        if self.preview is None:
            return
        for element in elements:
            if isinstance(element, Panel) and element.photo is not None:
                self.preview.invalidate(element)

    def _depth_candidates(self, targets: list) -> list:
        candidates = []
        seen: set[int] = set()
        target_ids = {id(target) for target in targets}
        for target in targets:
            for candidate in self._collection_for(target):
                if id(candidate) not in seen and id(candidate) not in target_ids:
                    candidates.append(candidate)
                    seen.add(id(candidate))
        return candidates

    def _ordered_depth_items(self, targets: list) -> list:
        items = self.page.panels + self.page.balloons + self.page.texts + self.page.stickers + [self.page.title]
        for target in targets:
            if all(target is not item for item in items):
                items.append(target)
        return sorted(items, key=self._element_scene_z)

    def _shift_depth_targets(self, targets: list, delta: float, command_text: str) -> None:
        if abs(delta) < 1e-9:
            return
        old_states = {id(target): _pack_element(target) for target in targets}
        for target in targets:
            target.z += delta
        new_states = {id(target): _pack_element(target) for target in targets}
        self.undo.push(_ObjectStatesCommand(self, targets, old_states, new_states, command_text))
        self.refresh()

    def set_lock_state(self, element, locked: bool) -> None:
        """Imposta il blocco sugli elementi selezionati, o sul solo elemento."""
        selected = self.selected_elements()
        elements = selected if element in selected else [element]
        self._set_elements_lock_state(elements, locked)

    def _set_elements_lock_state(self, elements: list, locked: bool) -> None:
        if not elements:
            return
        if all(getattr(item, "locked", False) == locked for item in elements):
            return
        old_states = {id(item): _pack_element(item) for item in elements}
        for item in elements:
            item.locked = locked
        new_states = {id(item): _pack_element(item) for item in elements}
        self.scene.refresh_from_models()
        self.undo.push(
            _ObjectStatesCommand(
                self,
                elements,
                old_states,
                new_states,
                "Blocca posizione" if locked else "Sblocca posizione",
            )
        )
        self.document_changed.emit()
        self.layers_changed.emit()

    def toggle_lock(self, element=None) -> None:
        """Inverte il blocco della selezione, o del singolo elemento indicato."""
        selected = self.selected_elements()
        elements = selected if element is None or element in selected else [element]
        if not elements:
            return
        self._set_elements_lock_state(elements, not all(getattr(item, "locked", False) for item in elements))

    def toggle_visibility(self, element) -> None:
        old = snapshot(element)
        element.visible = not getattr(element, "visible", True)
        self._push_state("Mostra/nascondi elemento", element, old, snapshot(element))
        self.refresh()

    def _collection_for(self, element) -> list:
        page = self.page
        items = page.panels + page.balloons + page.texts + page.stickers + [page.title]
        if element is page.title or any(candidate is element for candidate in items):
            return items
        return []

    def _set_deleted_objects(self, elements: list, groups: list[dict], deleted: bool) -> None:
        """Ripristina gli oggetti eliminati e i gruppi per undo/redo."""
        for element in elements:
            if isinstance(element, Panel):
                collection = self.page.panels
            elif isinstance(element, Balloon):
                collection = self.page.balloons
            elif isinstance(element, TextBox):
                collection = self.page.texts
            elif isinstance(element, Sticker):
                collection = self.page.stickers
            else:
                continue
            if deleted:
                if element in collection:
                    collection.remove(element)
            elif element not in collection:
                if isinstance(element, Panel):
                    self.page.panels.append(element)
                elif isinstance(element, Balloon):
                    self.page.balloons.append(element)
                elif isinstance(element, TextBox):
                    self.page.texts.append(element)
                elif isinstance(element, Sticker):
                    self.page.stickers.append(element)
        self.page.groups = [ElementGroup.from_dict(group) for group in groups]
        self.scene.set_page(self.doc, self.page)
        self.selection = None
        if not deleted:
            self._syncing_group_selection = True
            try:
                for element in elements:
                    item = self.scene.item_for(element)
                    if item is not None:
                        item.setSelected(True)
            finally:
                self._syncing_group_selection = False
            self._on_selection_changed()
        else:
            self.scene.clearSelection()
            self.selection_changed.emit(None)
        self.document_changed.emit()
        self.layers_changed.emit()
        self.refresh_photos()

    def _element_scene_z(self, element) -> float:
        return self.page.element_z(element)

    def set_page_background_image(self, path: str | None) -> None:
        """Imposta o rimuove l'immagine di sfondo della pagina corrente."""
        if path:
            try:
                imageio.image_size(path)
            except imageio.ImageLoadError as exc:
                QMessageBox.warning(None, "Immagine di sfondo non valida", str(exc))
                return
            image_path = os.path.abspath(path)
            self.last_photo_dir = os.path.dirname(image_path)
        else:
            image_path = ""
        old = self.page.settings.to_dict()
        self.page.settings.background_image_path = image_path
        self.page.settings.background_image_rel_path = ""
        new = self.page.settings.to_dict()
        if old != new:
            self.undo_push_settings("Cambia immagine di sfondo", old, new)

    # ------------------------------------------------------------ testo
    def edit_text(self, element) -> None:
        """Doppio click: modifica il testo con un dialogo (annullabile)."""
        current = ""
        if hasattr(element, "text"):
            current = element.text
        elif hasattr(element, "caption"):
            current = element.caption.text
        title = "Modifica testo"
        text, ok = QInputDialog.getMultiLineText(None, title, "Testo (Invio = nuova riga):", current)
        if not ok:
            return
        old = snapshot(element)
        if hasattr(element, "text"):
            element.text = text
        else:
            element.caption.text = text
        new = snapshot(element)
        # il testo nella didascalia non è in RESETTABLE_ATTRS: salvo a parte
        new["caption_text"] = getattr(getattr(element, "caption", None), "text", "")
        self._push_state("Modifica testo", element, old, new)
        self._apply_caption_text(element)
        self.refresh()
        # Emetti selection_changed per aggiornare il pannello proprietà
        self.selection_changed.emit(self.selection)

    def _apply_caption_text(self, element) -> None:
        cap = getattr(element, "caption", None)
        if cap is not None and hasattr(cap, "text"):
            pass  # il testo è già nel modello

    # ------------------------------------------------------------ foto
    def on_photos_dropped(self, paths: list[str], point) -> None:
        """Foto trascinate sul canvas: riempie la vignetta sotto il cursore o ne crea una."""
        page = self.page
        target: Panel | None = None
        from core.geometry import point_in_polygon

        for p in sorted(page.panels, key=lambda x: -x.z):
            poly = p.outline()
            if point_in_polygon((point.x(), point.y()), poly):
                target = p
                break
        if target is None:
            self.assign_photos_to_selection(paths)
            return
        self.set_panel_photo(target, paths[0])

    def assign_photos_to_selection(self, paths: list[str]) -> None:
        """Assegna le foto alle vignette selezionate o alle vignette vuote."""
        panels = [p for p in self.page.panels]
        if not panels:
            self.status_message.emit("Nessuna vignetta: applica prima un template o crea una vignetta.")
            return
        targets = [p for p in panels if p.photo is None] or panels[:1]
        for panel, path in zip(targets, paths, strict=False):
            self.set_panel_photo(panel, path)

    def set_panel_photo(self, panel: Panel, path: str) -> None:
        """Assegna un file immagine a una vignetta (annullabile)."""
        try:
            w, h = imageio.image_size(path)
        except imageio.ImageLoadError as exc:
            QMessageBox.warning(None, "Foto non valida", str(exc))
            return
        old = _pack_panel(panel)
        photo = PhotoState(path=os.path.abspath(path), src_w=w, src_h=h)
        self.last_photo_dir = os.path.dirname(photo.path)
        photo.effect.ref_dpi = pp.PREVIEW_DPI
        panel.photo = photo
        new = _pack_panel(panel)
        self._push_state("Inserisci foto", panel, old, new)
        self._apply_state_photo(panel, photo)
        self.refresh()
        self.select(panel)
        if self.preview is not None:
            self.preview.request(panel)
        dpi_eff, ok = pp.check_photo_resolution(photo, panel, self.doc.export.dpi)
        if not ok:
            self.status_message.emit(
                f"Attenzione: foto a {dpi_eff:.0f} DPI effettivi nella vignetta (richiesti {self.doc.export.dpi})."
            )

    def _apply_state_photo(self, panel: Panel, photo: PhotoState | None) -> None:
        panel.photo = photo
        if self.preview is not None:
            if photo is None:
                self.scene.update_panel_photo(panel, None)
            else:
                self.preview.request(panel)

    # ------------------------------------------------------------ ritaglio
    def set_crop_mode(self, active: bool) -> None:
        """Attiva la modalità ritaglio sulla vignetta selezionata."""
        el = self.selection
        if active and not isinstance(el, Panel):
            self.status_message.emit("Seleziona una vignetta per attivare le maniglie di ridimensionamento.")
            return
        self.crop_mode = bool(active)
        for item in self.scene.items_by_id.values():
            if isinstance(item, PanelItem):
                item.set_crop_mode(self.crop_mode and item.panel is el)
        self.status_message.emit(
            "Ritaglio attivo: trascina i lati per ridimensionare, trascina la foto per spostarla, Invio per uscire."
            if self.crop_mode
            else "Ritaglio disattivato."
        )

    def toggle_crop_mode(self) -> None:
        self.set_crop_mode(not self.crop_mode)

    def polygon_from_rect(self, panel: Panel) -> None:
        """Converte la vignetta in poligono (per poi spostarne i vertici con R)."""
        if panel.shape == "polygon":
            return
        try:
            from core.geometry import rect_to_polygon

            old = _pack_panel(panel)
            panel.set_outline(rect_to_polygon(panel.bounds()))
            self._push_state("Vignetta poligonale", panel, old, _pack_panel(panel))
            self.refresh()
            self.set_crop_mode(True)
        except Exception as e:
            self.status_message.emit(f"Errore nella conversione a poligono: {e}")

    def set_panel_skew(self, panel: Panel, top_mm: float, bottom_mm: float) -> None:
        """Inclina i lati della vignetta (parallelogramma) con undo."""
        old = _pack_panel(panel)
        panel.shape = "rect"
        panel.polygon = []
        panel.skew_top_mm = top_mm
        panel.skew_bottom_mm = bottom_mm
        self._push_state("Inclina vignetta", panel, old, _pack_panel(panel))
        self.refresh()

    def panel_to_rect(self, panel: Panel) -> None:
        """Converte una vignetta poligonale in rettangolo usando il bounding box corrente."""
        if panel.shape != "polygon":
            return
        old = _pack_panel(panel)
        panel.to_rect()
        self._push_state("Vignetta rettangolare", panel, old, _pack_panel(panel))
        self.refresh()
        if self.selection is panel and self.crop_mode:
            self.set_crop_mode(False)

    def add_vertex(self, panel: Panel, x_mm: float, y_mm: float) -> None:
        """Aggiunge un vertice al poligono della vignetta (dopo il più vicino)."""
        if panel.shape != "polygon" or len(panel.polygon) < 3:
            return
        old = _pack_panel(panel)
        pts = list(panel.polygon)
        # inserisce fra i due vertici il cui punto medio è più vicino al clic
        best_i, best_d = 0, float("inf")
        for i in range(len(pts)):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % len(pts)]
            mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            d = (mx - x_mm) ** 2 + (my - y_mm) ** 2
            if d < best_d:
                best_i, best_d = i, d
        pts.insert(best_i + 1, (float(x_mm), float(y_mm)))
        panel.polygon = pts
        self._push_state("Aggiungi vertice", panel, old, _pack_panel(panel))
        self.refresh()

    def remove_vertex(self, panel: Panel, index: int) -> None:
        """Toglie un vertice dal poligono (minimo 3 vertici)."""
        if panel.shape != "polygon" or len(panel.polygon) <= 3:
            self.status_message.emit("Una vignetta poligonale deve avere almeno 3 vertici.")
            return
        old = _pack_panel(panel)
        pts = list(panel.polygon)
        if 0 <= index < len(pts):
            pts.pop(index)
        panel.polygon = pts
        self._push_state("Rimuovi vertice", panel, old, _pack_panel(panel))
        self.refresh()

    def refresh_photo_preview(self, panel: Panel, debounce: bool = False) -> None:
        """Aggiorna l'anteprima della foto (eventualmente con debounce)."""
        if self.preview is None:
            return
        self._debounce_panel = panel
        if debounce:
            self._debounce.start()
        else:
            self._debounce.stop()
            self.preview.request(panel)

    def _flush_photo_preview(self) -> None:
        if self._debounce_panel is not None and self.preview is not None:
            self.preview.request(self._debounce_panel)

    def _push_crop_command(self, text: str, panel: Panel, old: dict) -> None:
        new = _pack_panel(panel)
        if old != new:
            self._push_state(text, panel, old, new)
        self.document_changed.emit()

    def commit_crop(self, panel: Panel, group: list[tuple] | None = None) -> None:
        """Fine del ridimensionamento in modalità ritaglio (comando annullabile).

        ``group`` contiene eventuali altre vignette coinvolte (ridimensionamento
        di gruppo): le modifiche finiscono in un unico comando.
        """
        old = self._crop_before
        self._crop_before = None
        resize_handle = self._crop_resize_handle
        self._crop_resize_handle = None
        old_bounds = self._crop_before_bounds
        self._crop_before_bounds = None
        group_state = self._crop_group_state
        self._crop_group_state = None
        group = group if group is not None else list(self._crop_group)
        self._crop_group = []
        if old is None and not group:
            return
        if old is not None and resize_handle and group_state is not None:
            elements, old_states = group_state
            bounds = panel.bounds()
            old_x, old_y, old_w, old_h = old_bounds or (old["x"], old["y"], old["w"], old["h"])
            scale_x = bounds.w / old_w if resize_handle in ("left", "right") else 1.0
            scale_y = bounds.h / old_h if resize_handle in ("top", "bottom") else 1.0
            anchor_x = old_x + old_w if resize_handle == "left" else old_x
            anchor_y = old_y + old_h if resize_handle == "top" else old_y
            if resize_handle in ("top", "bottom"):
                anchor_x += old_w / 2.0
            if resize_handle in ("left", "right"):
                anchor_y += old_h / 2.0
            new_states = self._scale_group_from_states(
                elements,
                old_states,
                scale_x,
                scale_y,
                anchor_x,
                anchor_y,
                preserve_current=panel,
            )
            self._invalidate_group_photos(elements)
            self.scene.refresh_from_models()
            self.undo.push(
                _ObjectStatesCommand(
                    self,
                    elements,
                    old_states,
                    new_states,
                    "Ridimensiona gruppo",
                    refresh_photos=True,
                )
            )
            self.document_changed.emit()
            return
        states = [(panel, old)] if old is not None else []
        states.extend(group)
        self.undo.push(_MultiStateCommand("Ridimensiona vignette (ritaglio)", states))
        self.document_changed.emit()

    def commit_photo_pan(self, panel: Panel) -> None:
        """Fine del trascinamento della foto (comando annullabile)."""
        old = self._pan_before
        self._pan_before = None
        if old is not None:
            self._push_crop_command("Sposta foto nella vignetta", panel, old)
        if self.preview is not None:
            self.preview.request(panel)

    def reset_photo(self, panel: Panel) -> None:
        """Riporta la foto alla posizione originale (zoom 1, nessun offset/rotazione)."""
        if panel.photo is None:
            return
        old = _pack_panel(panel)
        panel.photo.offset_x_mm = 0.0
        panel.photo.offset_y_mm = 0.0
        panel.photo.zoom = 1.0
        panel.photo.rotation_deg = 0.0
        panel.photo.crop = (0.0, 0.0, 1.0, 1.0)
        self._push_state("Ripristina foto", panel, old, _pack_panel(panel))
        if self.preview is not None:
            self.preview.request(panel)

    def refresh_photos(self) -> None:
        """Ricalcola tutte le anteprime delle foto della pagina corrente."""
        if self.preview is None:
            return
        for panel in self.page.panels:
            if panel.photo is not None:
                self.preview.request(panel)

    def remove_photo(self, panel: Panel) -> None:
        if panel.photo is None:
            return
        old = _pack_panel(panel)
        panel.photo = None
        new = _pack_panel(panel)
        self._push_state("Rimuovi foto", panel, old, new)
        self._apply_state_photo(panel, None)
        self.refresh()

    def choose_photo_for(self, panel: Panel) -> None:
        """Dialogo di scelta file per la vignetta."""
        path, _ = QFileDialog.getOpenFileName(
            None,
            translate("Scegli una foto"),
            self.last_photo_dir,
            translate("Immagini (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.webp)"),
        )
        if path:
            self.last_photo_dir = os.path.dirname(os.path.abspath(path))
            self.set_panel_photo(panel, path)

    # ------------------------------------------------------------ menu
    def populate_context_menu(self, menu: QMenu, item) -> None:
        """Voci del menu contestuale del canvas."""
        if item is not None:
            if isinstance(item, PanelItem):
                element = item.panel
            elif isinstance(item, BalloonItem):
                element = item.balloon
            elif isinstance(item, TextBoxItem):
                element = item.box
            elif isinstance(item, StickerItem):
                element = item.sticker
            elif isinstance(item, TitleItem):
                element = item.title
            else:
                element = None
            if element is not None:
                if not item.isSelected():
                    self.select(element)
            if isinstance(item, PanelItem) and element is not None:
                menu.addAction("Scegli foto…", lambda: self.choose_photo_for(item.panel))
                if item.panel.photo is not None:
                    menu.addAction("Rimuovi foto", lambda: self.remove_photo(item.panel))
                menu.addSeparator()
            if element is not None:
                menu.addAction("Duplica", self.duplicate_selection)
                if self._collection_for(element):
                    menu.addAction("Porta in primo piano", lambda: self.bring_to_front(element))
                    menu.addAction("Sposta in avanti", lambda: self.move_forward(element))
                    menu.addAction("Sposta dietro", lambda: self.move_behind(element))
                    menu.addAction("Sposta sul fondo", lambda: self.send_to_back(element))
                can_group = self.can_group_selection()
                can_ungroup = self.can_ungroup_selection()
                if can_group or can_ungroup:
                    menu.addSeparator()
                    if can_group:
                        menu.addAction("Raggruppa selezione", self.group_selection)
                    if can_ungroup:
                        menu.addAction("Separa gruppo", self.ungroup_selection)
                    menu.addSeparator()
                selected = self.selected_elements()
                lock_elements = selected if element in selected else [element]
                all_locked = all(getattr(target, "locked", False) for target in lock_elements)
                lock_text = "Sblocca posizione" if all_locked else "Blocca in posizione"
                menu.addAction(
                    lock_text,
                    lambda _checked=False, targets=tuple(lock_elements), locked=not all_locked: (
                        self._set_elements_lock_state(list(targets), locked)
                    ),
                )
                if not hasattr(element, "caption") and not hasattr(element, "enabled"):
                    menu.addAction("Elimina", self.delete_selection)
                menu.addSeparator()
        menu.addAction("Applica template 2×2", lambda: self.apply_template("2x2"))
        menu.addAction("Applica template splash", lambda: self.apply_template("splash"))


class _PanelsCommand(QUndoCommand):
    """Comando per sostituire l'elenco vignette (e il titolo) di un template."""

    def __init__(
        self,
        controller: EditorController,
        text: str,
        old: list[dict],
        new: list[dict],
        old_title: dict | None = None,
        new_title: dict | None = None,
    ) -> None:
        super().__init__(text)
        self._controller = controller
        self._old = old
        self._new = new
        self._old_title = old_title
        self._new_title = new_title

    def redo(self) -> None:
        self._controller.replace_panels_snapshot(self._new, self._new_title)

    def undo(self) -> None:
        self._controller.replace_panels_snapshot(self._old, self._old_title)


class _PageGroupsCommand(QUndoCommand):
    """Comando annullabile per la composizione dei gruppi della pagina."""

    def __init__(self, controller: EditorController, old: list[dict], new: list[dict]) -> None:
        super().__init__("Raggruppa/separa oggetti")
        self._controller = controller
        self._old = old
        self._new = new
        self._skip_first_redo = True

    def redo(self) -> None:
        if self._skip_first_redo:
            self._skip_first_redo = False
            return
        self._controller._apply_groups(self._new)

    def undo(self) -> None:
        self._controller._apply_groups(self._old)


class _ObjectStatesCommand(QUndoCommand):
    """Comando annullabile per modifiche simultanee a più elementi."""

    def __init__(
        self,
        controller: EditorController,
        elements: list,
        old_states: dict[int, dict],
        new_states: dict[int, dict],
        text: str = "Sposta oggetti",
        merge_key: str | None = None,
        refresh_photos: bool = False,
    ) -> None:
        super().__init__(text)
        self._controller = controller
        self._old = [(element, old_states[id(element)]) for element in elements]
        self._new = [(element, new_states[id(element)]) for element in elements]
        self._merge_key = merge_key
        self._refresh_photos = refresh_photos
        self._skip_first_redo = True

    def id(self) -> int:
        return 2 if self._merge_key else -1

    def mergeWith(self, other: QUndoCommand) -> bool:
        if not isinstance(other, _ObjectStatesCommand) or not self._merge_key:
            return False
        if self._merge_key != other._merge_key:
            return False
        if [id(element) for element, _ in self._new] != [id(element) for element, _ in other._new]:
            return False
        self._new = [(element, copy.deepcopy(state)) for element, state in other._new]
        return True

    def _apply(self, states: list[tuple]) -> None:
        for element, state in states:
            _apply_multi(element, state)
        self._controller.scene.refresh_from_models()
        if self._refresh_photos and self._controller.preview is not None:
            for element, _state in states:
                if isinstance(element, Panel) and element.photo is not None:
                    self._controller.preview.invalidate(element)
        self._controller.document_changed.emit()
        self._controller.layers_changed.emit()

    def redo(self) -> None:
        if self._skip_first_redo:
            self._skip_first_redo = False
            return
        self._apply(self._new)

    def undo(self) -> None:
        self._apply(self._old)


class _DeleteObjectsCommand(QUndoCommand):
    """Undo/redo della cancellazione di uno o più elementi e dei relativi gruppi."""

    def __init__(
        self,
        controller: EditorController,
        elements: list,
        old_groups: list[dict],
        new_groups: list[dict],
    ) -> None:
        super().__init__("Elimina oggetti")
        self._controller = controller
        self._elements = elements
        self._old_groups = old_groups
        self._new_groups = new_groups
        self._skip_first_redo = True

    def redo(self) -> None:
        if self._skip_first_redo:
            self._skip_first_redo = False
            return
        self._controller._set_deleted_objects(self._elements, self._new_groups, True)

    def undo(self) -> None:
        self._controller._set_deleted_objects(self._elements, self._old_groups, False)


class _MultiStateCommand(QUndoCommand):
    """Comando che salva/ripristina lo stato di più elementi insieme.

    Usato dal ridimensionamento di gruppo: un solo "Annulla" riporta tutte le
    vignette coinvolte alla geometria precedente.
    """

    def __init__(self, text: str, states: list[tuple]) -> None:
        super().__init__(text)
        self._olds = [(el, snap) for el, snap in states]
        self._news = [(el, _pack_panel(el) if isinstance(el, Panel) else _pack_element(el)) for el, _ in states]

    def redo(self) -> None:
        for element, state in self._news:
            _apply_multi(element, state)

    def undo(self) -> None:
        for element, state in self._olds:
            _apply_multi(element, state)


# --- snapshot completi (foto e didascalie non sono in RESETTABLE_ATTRS) ------


def _pack_element(element) -> dict:
    """Stato completo di vignetta/fumetto/testo (incluso testo e foto)."""
    state = snapshot(element)
    if hasattr(element, "text"):
        state["text"] = element.text
    if hasattr(element, "photo"):
        state["photo_data"] = element.photo.to_dict() if element.photo else None
    if hasattr(element, "caption"):
        state["caption_text"] = element.caption.text
        state["caption_data"] = element.caption.to_dict()
    return state


def _scale_element_state(
    element,
    state: dict,
    scale_x: float,
    scale_y: float,
    anchor_x: float,
    anchor_y: float,
) -> dict:
    """Scala geometria e misure tipografiche nel sistema della pagina."""
    scaled = copy.deepcopy(state)
    if "x" in scaled:
        scaled["x"] = anchor_x + (scaled["x"] - anchor_x) * scale_x
    if "y" in scaled:
        scaled["y"] = anchor_y + (scaled["y"] - anchor_y) * scale_y
    if "w" in scaled:
        scaled["w"] *= scale_x
    if "h" in scaled:
        scaled["h"] *= scale_y
    if "polygon" in scaled:
        scaled["polygon"] = [
            (
                anchor_x + (x - anchor_x) * scale_x,
                anchor_y + (y - anchor_y) * scale_y,
            )
            for x, y in scaled["polygon"]
        ]
    for attr in ("skew_top_mm", "skew_bottom_mm"):
        if attr in scaled:
            scaled[attr] *= scale_x
    if "tail_x" in scaled:
        scaled["tail_x"] = anchor_x + (scaled["tail_x"] - anchor_x) * scale_x
        scaled["tail_y"] = anchor_y + (scaled["tail_y"] - anchor_y) * scale_y

    scale_measure = math.sqrt(scale_x * scale_y)
    measure_attrs = (
        "font_size_pt",
        "outline_pt",
        "banner_border_pt",
        "corner_radius_mm",
        "padding_mm",
        "tail_base_mm",
        "shadow_offset_mm",
    )
    if not isinstance(element, Panel):
        measure_attrs += ("border_pt",)
    for attr in measure_attrs:
        if attr in scaled:
            scaled[attr] *= scale_measure
    photo_data = scaled.get("photo_data")
    if photo_data:
        photo_data["offset_x_mm"] *= scale_x
        photo_data["offset_y_mm"] *= scale_y
    caption_data = scaled.get("caption_data")
    if caption_data:
        caption_data["font_size_pt"] *= scale_measure
        caption_data["border_pt"] *= scale_measure
        caption_data["height_mm"] *= scale_y
        caption_data["padding_mm"] *= scale_measure
    return scaled


def _pack_panel(panel: Panel) -> dict:
    state = snapshot(panel)
    state["photo_data"] = panel.photo.to_dict() if panel.photo else None
    state["caption_data"] = panel.caption.to_dict()
    return state


def _pack_caption(panel: Panel) -> dict:
    return {"caption_text": panel.caption.text}


def _apply_multi(element, state: dict) -> None:
    """Ripristina lo stato di un elemento (geometria + foto) per i comandi di gruppo."""
    if "photo_data" in state and hasattr(element, "photo"):
        data = state.get("photo_data")
        element.photo = PhotoState.from_dict(data) if data else None
    if "caption_data" in state and hasattr(element, "caption"):
        from models.document import CaptionStyle

        element.caption = CaptionStyle.from_dict(state["caption_data"])
    _unpack_caption(element, state)
    restore(element, state)


def _unpack_caption(element, state: dict) -> None:
    if "caption_text" in state and hasattr(element, "caption"):
        element.caption.text = state["caption_text"]
