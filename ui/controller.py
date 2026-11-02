"""Controller dell'editor: collega documento, scena, canvas, undo e pannelli.

È l'unico punto in cui si modifica il documento: ogni modifica passa da un
comando annullabile (``ui.undo``) e poi da ``refresh()`` che riallinea la scena.
"""

from __future__ import annotations

import math
import os

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMenu, QMessageBox

from core import imageio
from core.templates import apply_template_to_page
from core.templates import library as template_library
from models.document import (
    Balloon,
    ComicDocument,
    Page,
    PageSettings,
    Panel,
    PhotoState,
    TextBox,
    TitleStyle,
    new_id,
)
from ui import photo_pipeline as pp
from ui.canvas import EditorView, PhotoPreviewManager
from ui.items import BalloonItem, PanelItem, TextBoxItem, TitleItem
from ui.scene import PageScene
from ui.undo import AddElementCommand, EditorCommand, RemoveElementCommand, restore, snapshot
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
        self.crop_mode = False
        self._crop_before: dict | None = None
        self._crop_group: list[tuple] = []
        self._pan_before: dict | None = None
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
        items = self.scene.selectedItems()
        element = None
        if items:
            item = items[0]
            # Usa accesso diretto per evitare di ottenere metodi Qt invece di attributi
            try:
                if hasattr(item, "panel") and not callable(item.panel):
                    element = item.panel
                elif hasattr(item, "balloon") and not callable(item.balloon):
                    element = item.balloon
                elif hasattr(item, "box") and not callable(item.box):
                    element = item.box
                elif hasattr(item, "title") and not callable(item.title):
                    element = item.title
            except Exception:
                element = None
        self.selection = element
        if self.crop_mode:
            for item in self.scene.items_by_id.values():
                if isinstance(item, PanelItem):
                    item.set_crop_mode(item.panel is element)
        self.selection_changed.emit(element)

    def select(self, element) -> None:
        """Seleziona un elemento del modello nella scena."""
        item = self.scene.item_for(element)
        if item is not None:
            self.scene.clearSelection()
            item.setSelected(True)
            self.view and self.view.ensureVisible(item)
            self._on_selection_changed()
            # Forza l'aggiornamento del pannello proprietà
            self.selection_changed.emit(element)

    # ------------------------------------------------------------ drag (undo)
    def begin_crop(self, panel: Panel) -> None:
        """Registra lo stato prima di un ridimensionamento in modalità ritaglio."""
        self._crop_before = _pack_panel(panel)

    def begin_photo_pan(self, panel: Panel) -> None:
        """Registra lo stato prima di trascinare la foto."""
        self._pan_before = _pack_panel(panel)

    def begin_drag(self, element) -> None:
        """Registra lo stato prima di un trascinamento."""
        if getattr(element, "locked", False):
            return
        self._drag_state = {"element": element, "state": snapshot(element)}

    def end_drag(self, element) -> None:
        """Crea il comando di spostamento se qualcosa è cambiato."""
        if not self._drag_state or self._drag_state.get("element") is not element:
            self._drag_state = None
            return
        old = self._drag_state["state"]
        new = snapshot(element)
        self._drag_state = None
        if old != new:
            self._push_state("Sposta elemento", element, old, new)
        self.document_changed.emit()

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
        # aggiorna l'elemento grafico (testo, foto, stile). Per i poligoni la
        # geometria (bounding box) può cambiare: si ricostruisce la scena e si
        # ri-seleziona l'elemento sull'item **nuovo**.
        if isinstance(element, Panel) and element.shape == "polygon":
            self.scene.set_page(self.doc, self.page)
            self.select(element)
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

    def set_property(self, element, attr: str, value, text: str = "Modifica proprietà", merge: bool = False) -> None:
        """Cambia una proprietà con undo (e merge per gli slider)."""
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
                    self.refresh()
                    if self.preview is not None:
                        self.preview.invalidate(panel, immediate=True)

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
        new = snapshot(element)
        if old == new:
            return
        merge_key = f"{id(element)}:{attr}" if merge else None
        self._push_state(text, element, old, new, merge_key)
        # Non fare refresh durante il merge per non interrompere il trascinamento dello slider
        if not merge:
            self.refresh()
        if isinstance(element, Panel) and attr in ("border_pt", "border_style", "border_color", "corner_radius_mm"):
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

    # ------------------------------------------------------------ impostazioni pagina
    def undo_push_settings(self, text: str, old: dict, new: dict) -> None:
        """Modifica annullabile delle impostazioni e del titolo della pagina."""
        page = self.page
        old_title = page.title.to_dict()
        old_page_settings = PageSettings.from_dict(old)
        old_width, old_height = old_page_settings.size()
        new_width, new_height = page.settings.size()
        if (old_width, old_height) != (new_width, new_height):
            scale_x = new_width / old_width
            scale_y = new_height / old_height
            page.title.x *= scale_x
            page.title.y *= scale_y
            page.title.w *= scale_x
            page.title.h *= scale_y
            page.title.font_size_pt *= math.sqrt(scale_x * scale_y)
        new_title = page.title.to_dict()

        def apply(state: dict) -> None:
            page.settings = PageSettings.from_dict(state["settings"])
            restore(page.title, state["title"])
            self.page_settings_changed()

        self.undo.push(
            EditorCommand(
                text,
                apply,
                {"settings": old, "title": old_title},
                {"settings": new, "title": new_title},
            )
        )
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

    # ------------------------------------------------------------ pagine
    def add_page(self) -> None:
        """Aggiunge una pagina (stesso formato della corrente)."""

        page = Page(
            name=f"Pagina {len(self.doc.pages) + 1}", settings=PageSettings.from_dict(self.page.settings.to_dict())
        )
        page.id = new_id("page")
        page.title = TitleStyle.from_dict(self.page.title.to_dict())
        page.title.text = "" if not self.page.title.text else page.title.text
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
        from models.document import Balloon, TextBox, TitleStyle

        if isinstance(element, Panel):
            page.panels.append(element)
            self.scene.add_panel_item(element)
        elif isinstance(element, Balloon):
            page.balloons.append(element)
            self.scene.add_balloon_item(element)
        elif isinstance(element, TextBox):
            page.texts.append(element)
            self.scene.add_textbox_item(element)
        elif isinstance(element, TitleStyle):
            page.title = element
            self.scene.add_title_item(element)
        self.refresh()
        self.select(element)
        if isinstance(element, Panel) and element.photo is not None and self.preview:
            self.preview.request(element)

    def _remove_element(self, element) -> None:
        page = self.page
        from models.document import Balloon, TextBox

        if isinstance(element, Panel):
            if element in page.panels:
                page.panels.remove(element)
        elif isinstance(element, Balloon):
            if element in page.balloons:
                page.balloons.remove(element)
        elif isinstance(element, TextBox):
            if element in page.texts:
                page.texts.remove(element)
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
        """Cancella l'elemento selezionato (non il titolo)."""
        el = self.selection
        if el is None:
            return
        from models.document import TitleStyle

        if isinstance(el, TitleStyle):
            self.status_message.emit("Il titolo non si elimina: si può disattivare.")
            return
        if isinstance(el, Panel) and self.crop_mode:
            self.set_crop_mode(False)
        self.scene.clearSelection()
        self.selection = None
        self._remove_element(el)
        self.selection_changed.emit(None)
        # La rimozione è già stata eseguita; il comando gestisce annulla/ripeti.
        self.undo.push(RemoveElementCommand("Elimina elemento", self._add_element, self._remove_element, el))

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
        coll = self._collection_for(element)
        if not coll:
            return
        old = snapshot(element)
        base_z = self._element_layer_z(element)
        front_z = max(self._element_scene_z(candidate) for candidate in coll) + 1.0
        element.z = front_z - base_z
        new = snapshot(element)
        self._push_state("Porta in primo piano", element, old, new)
        self.refresh()

    def send_to_back(self, element) -> None:
        coll = self._collection_for(element)
        if not coll:
            return
        old = snapshot(element)
        base_z = self._element_layer_z(element)
        back_z = min(self._element_scene_z(candidate) for candidate in coll) - 1.0
        element.z = back_z - base_z
        new = snapshot(element)
        self._push_state("Manda in fondo", element, old, new)
        self.refresh()

    def move_behind(self, element) -> None:
        """Sposta l'elemento dietro quello precedente nel suo livello."""
        coll = self._collection_for(element)
        if not coll:
            return
        ordered = sorted(coll, key=self._element_scene_z)
        index = next((i for i, candidate in enumerate(ordered) if candidate is element), None)
        if index is None or index == 0:
            return

        previous_z = self._element_scene_z(ordered[index - 1])
        lower_z = self._element_scene_z(ordered[index - 2]) if index > 1 else previous_z - 1.0
        new_z = (lower_z + previous_z) / 2.0
        if new_z == previous_z:
            new_z = previous_z - 1e-3

        old = snapshot(element)
        element.z = new_z - self._element_layer_z(element)
        self._push_state("Sposta dietro", element, old, snapshot(element))
        self.refresh()

    def toggle_lock(self, element) -> None:
        old = snapshot(element)
        element.locked = not getattr(element, "locked", False)
        self._push_state("Blocca/sblocca elemento", element, old, snapshot(element))
        self.refresh()

    def toggle_visibility(self, element) -> None:
        old = snapshot(element)
        element.visible = not getattr(element, "visible", True)
        self._push_state("Mostra/nascondi elemento", element, old, snapshot(element))
        self.refresh()

    def _collection_for(self, element) -> list:
        page = self.page
        if any(candidate is element for candidate in page.panels):
            return page.panels + page.balloons
        if any(candidate is element for candidate in page.balloons):
            return page.panels + page.balloons
        for coll in (page.texts,):
            if any(candidate is element for candidate in coll):
                return coll
        return []

    def _element_layer_z(self, element) -> float:
        if isinstance(element, Panel):
            return self.layer_z(element.layer)
        if isinstance(element, Balloon):
            return self.layer_z("balloons")
        if isinstance(element, TextBox):
            return self.layer_z("text")
        return self.layer_z("title") + 10_000.0

    def _element_scene_z(self, element) -> float:
        return self._element_layer_z(element) + getattr(element, "z", 0.0)

    def set_page_background_image(self, path: str | None) -> None:
        """Imposta o rimuove l'immagine di sfondo della pagina corrente."""
        if path:
            try:
                imageio.image_size(path)
            except imageio.ImageLoadError as exc:
                QMessageBox.warning(None, "Immagine di sfondo non valida", str(exc))
                return
            image_path = os.path.abspath(path)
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
        group = group if group is not None else list(self._crop_group)
        self._crop_group = []
        if old is None and not group:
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
            None, "Scegli una foto", "", "Immagini (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.webp)"
        )
        if path:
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
            elif isinstance(item, TitleItem):
                element = item.title
            else:
                element = None
            if element is not None:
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
                    menu.addAction("Sposta dietro", lambda: self.move_behind(element))
                    menu.addAction("Sposta sul fondo", lambda: self.send_to_back(element))
                lock_text = "Sblocca posizione" if getattr(element, "locked", False) else "Blocca in posizione"
                menu.addAction(lock_text, lambda: self.toggle_lock(element))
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
        state["caption"] = {"text": element.caption.text}
    return state


def _pack_panel(panel: Panel) -> dict:
    state = snapshot(panel)
    state["photo_data"] = panel.photo.to_dict() if panel.photo else None
    return state


def _pack_caption(panel: Panel) -> dict:
    return {"caption_text": panel.caption.text}


def _apply_multi(element, state: dict) -> None:
    """Ripristina lo stato di un elemento (geometria + foto) per i comandi di gruppo."""
    if "photo_data" in state and hasattr(element, "photo"):
        data = state.get("photo_data")
        element.photo = PhotoState.from_dict(data) if data else None
    restore(element, state)


def _unpack_caption(element, state: dict) -> None:
    if "caption_text" in state and hasattr(element, "caption"):
        element.caption.text = state["caption_text"]
