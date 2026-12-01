"""Pannello "Effetti" con anteprima live e preset, separato dalle proprietà generali.

Contiene: scelta dell'effetto (con descrizione), modalità colore, intensità,
parametri avanzati raggruppati e preset rapidi ("Comic classico", "Inchiostro",
"Manga B/N", "Sin City", "Acquerello", "Pop art").
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.effect_presets import EffectPresetLibrary
from effects.engine import list_effects
from models.document import Balloon, EffectParams, Page, Panel, TitleStyle
from ui.widgets import SliderRow, section_label, separator, set_slider_row_enabled

PRESETS: dict[str, dict[str, object]] = {
    "Comic classico": {"effect_id": "cartoon", "colors": 8, "mono": "color", "intensity": 0.75, "edge_px": 2.5},
    "Cartoon adattivo": {
        "effect_id": "cartoon_adaptive",
        "colors": 8,
        "mono": "color",
        "intensity": 0.7,
        "edge_px": 2.0,
        "threshold": 0.45,
    },
    "Colori piatti": {"effect_id": "flat_comic", "colors": 6, "mono": "color", "intensity": 0.65, "edge_px": 2.0},
    "Inchiostro": {"effect_id": "ink", "mono": "bw", "intensity": 0.8, "edge_px": 2.0, "threshold": 0.5},
    "Manga B/N": {"effect_id": "screentone", "mono": "bw", "hatch_px": 0.6, "halftone_angle": 45.0},
    "Sin City": {"effect_id": "noir", "mono": "bw", "threshold": 0.5, "edge_px": 2.0},
    "Acquerello": {"effect_id": "watercolor", "colors": 12, "mono": "color", "blur_px": 2.5},
    "Schizzo a matita": {"effect_id": "pencil", "mono": "bw", "intensity": 0.8},
    "Matita colorata": {"effect_id": "color_pencil", "mono": "color", "intensity": 0.7, "saturation": 10},
    "Retino CMYK": {
        "effect_id": "color_halftone",
        "mono": "color",
        "halftone_lpi": 55,
        "halftone_angle": 15,
    },
    "Mezzatinta": {"effect_id": "mezzotint", "mono": "bw", "colors": 5, "halftone_lpi": 65},
    "Stampa vintage": {
        "effect_id": "vintage_print",
        "mono": "color",
        "colors": 10,
        "halftone_lpi": 50,
        "halftone_angle": 45,
    },
    "Matita": {"effect_id": "pencil", "mono": "bw", "intensity": 0.8},
    "Olio": {"effect_id": "oil", "mono": "color", "colors": 14, "blur_px": 3.0},
    "Ink Brush": {"effect_id": "ink", "mono": "bw", "intensity": 0.7, "edge_px": 1.5},
    "Cross‑Hatch": {"effect_id": "hatching", "mono": "bw", "hatch_px": 0.5, "intensity": 0.5},
}

_EFFECT_CONTROLS: dict[str, set[str]] = {
    "none": {"brightness", "contrast", "saturation"},
    "cartoon": {"intensity", "edge_px", "colors", "brightness", "contrast", "saturation"},
    "cartoon_adaptive": {
        "intensity",
        "edge_px",
        "colors",
        "threshold",
        "brightness",
        "contrast",
        "saturation",
    },
    "flat_comic": {
        "intensity",
        "edge_px",
        "colors",
        "threshold",
        "brightness",
        "contrast",
        "saturation",
    },
    "pencil": {"intensity", "brightness", "contrast"},
    "color_pencil": {"intensity", "brightness", "contrast", "saturation"},
    "ink": {"intensity", "edge_px", "colors", "blur_px", "brightness", "contrast", "saturation"},
    "watercolor": {"colors", "blur_px", "brightness", "contrast", "saturation"},
    "oil": {"colors", "blur_px", "brightness", "contrast", "saturation"},
    "halftone": {"colors", "brightness", "contrast", "saturation", "halftone_lpi", "halftone_angle"},
    "color_halftone": {"brightness", "contrast", "saturation", "halftone_lpi", "halftone_angle"},
    "mezzotint": {"colors", "brightness", "contrast", "halftone_lpi", "halftone_angle"},
    "vintage_print": {
        "colors",
        "brightness",
        "contrast",
        "saturation",
        "halftone_lpi",
        "halftone_angle",
    },
    "screentone": {"brightness", "contrast", "halftone_angle", "hatch_px"},
    "posterize": {"edge_px", "colors", "brightness", "contrast", "saturation"},
    "hatching": {"intensity", "brightness", "contrast", "halftone_angle", "hatch_px"},
    "noir": {"edge_px", "threshold", "blur_px", "brightness", "contrast"},
}



class EffectsPanel(QWidget):
    """Controlli degli effetti per l'immagine selezionata."""

    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.panel: Panel | None = None
        self.effect_owner = None
        self.effect_attr = ""
        self.effect_params: EffectParams | None = None
        self._building = False
        self.custom_presets: QComboBox | None = None
        self._effect_controls: dict[str, SliderRow] = {}
        self._mono_control: QComboBox | None = None
        try:
            self.preset_library: EffectPresetLibrary | None = EffectPresetLibrary()
        except (OSError, ValueError) as exc:
            self.preset_library = None
            QMessageBox.warning(
                self,
                "Configurazioni effetti",
                f"Impossibile leggere le configurazioni personalizzate:\n{exc}",
            )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        self.title = QLabel("Effetti")
        f = self.title.font()
        f.setBold(True)
        f.setPointSize(f.pointSize() + 1)
        self.title.setFont(f)
        lay.addWidget(self.title)
        self.hint = QLabel("Seleziona un'immagine per applicare un effetto.")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body_widget = QWidget()
        self.body = QVBoxLayout(self.body_widget)
        self.body.setSpacing(4)
        self.scroll_area.setWidget(self.body_widget)
        lay.addWidget(self.scroll_area, 1)
        self._rows: list[SliderRow] = []
        self._build_empty()
        controller.selection_changed.connect(self.show_element)
        controller.page_changed.connect(lambda _i: self.show_element(controller.selection))

    # ------------------------------------------------------------------
    def _clear(self) -> None:
        self._rows.clear()
        self._effect_controls.clear()
        self._mono_control = None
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
                EffectsPanel._clear_layout(item.layout())

    def _build_empty(self) -> None:
        self._building = True
        self._clear()
        self.body.addWidget(QLabel("Nessuna immagine selezionata."))
        self._building = False

    # ------------------------------------------------------------------
    def show_element(self, element) -> None:
        """Mostra i controlli dell'effetto per l'immagine selezionata."""
        self._building = True
        self._clear()
        self.panel = element if isinstance(element, Panel) else None
        self.effect_owner = None
        self.effect_attr = ""
        self.effect_params = None

        target_label = ""
        if isinstance(element, Panel):
            if element.photo is None:
                self.hint.setText("Questa vignetta non ha una foto: inseriscine una per usare gli effetti.")
                btn = QPushButton("Scegli foto…")
                btn.clicked.connect(lambda: self.controller.choose_photo_for(element))
                self.body.addWidget(btn)
                self._building = False
                return
            effect = element.photo.effect
            target_label = "Effetti foto vignetta"
        elif isinstance(element, Balloon) and element.image_path:
            self.effect_owner = element
            self.effect_attr = "image_effect"
            effect = element.image_effect
            target_label = "Effetti immagine fumetto"
        elif isinstance(element, TitleStyle) and element.banner_image_path:
            self.effect_owner = element
            self.effect_attr = "banner_image_effect"
            effect = element.banner_image_effect
            target_label = "Effetti immagine banner"
        elif element is None or isinstance(element, Page):
            settings = self.controller.page.settings
            if not settings.background_image_path:
                self.hint.setText("Inserisci o seleziona un'immagine per applicare un effetto.")
                self.body.addWidget(QLabel("La pagina non ha un'immagine di sfondo."))
                self._building = False
                return
            self.effect_owner = settings
            self.effect_attr = "background_image_effect"
            effect = settings.background_image_effect
            target_label = "Effetti immagine sfondo pagina"
        else:
            self.hint.setText("Seleziona una vignetta con foto, un fumetto con immagine o un banner.")
            self.body.addWidget(QLabel("L'elemento selezionato non contiene un'immagine modificabile."))
            self._building = False
            return

        self.effect_params = effect
        if self.panel is not None:
            self.hint.setText("L'anteprima si aggiorna in tempo reale; l'export ricompone la foto all'originale.")
        else:
            self.hint.setText("L'anteprima e l'esportazione vengono aggiornate con l'effetto scelto.")
        target = QLabel(target_label)
        target.setObjectName("effectTargetLabel")
        self.body.addWidget(target)

        # --- scelta effetto
        combo = QComboBox()
        combo.setObjectName("effectSelection")
        combo.setProperty("i18nTranslateItems", True)
        for eff in list_effects():
            combo.addItem(eff.label, eff.id)
        combo.setCurrentIndex(max(0, combo.findData(effect.effect_id)))
        combo.currentIndexChanged.connect(self._on_effect_changed)
        self.body.addWidget(QLabel("Effetto"))
        self.body.addWidget(combo)
        self.desc = QLabel(next((e.description for e in list_effects() if e.id == effect.effect_id), ""))
        self.desc.setWordWrap(True)
        self.desc.setStyleSheet("color: #777; font-size: 11px;")
        self.body.addWidget(self.desc)

        # --- modalità colore
        mono = QComboBox()
        mono.setObjectName("effectColorMode")
        mono.setProperty("i18nTranslateItems", True)
        for key, lab in (("color", "A colori"), ("bw", "Bianco e nero"), ("sepia", "Seppia")):
            mono.addItem(lab, key)
        mono.setCurrentIndex(max(0, mono.findData(effect.mono)))
        mono.currentIndexChanged.connect(lambda i: self._set(mono=mono.itemData(i)))
        self._mono_control = mono
        self.body.addWidget(QLabel("Modalità colore"))
        self.body.addWidget(mono)

        # --- preset
        self.body.addWidget(section_label("Preset"))
        presets = QWidget()
        pl = QHBoxLayout(presets)
        pl.setContentsMargins(0, 0, 0, 0)
        for name in ("Comic classico", "Inchiostro", "Sin City"):
            b = QPushButton(name)
            b.clicked.connect(lambda _c=False, n=name: self._apply_preset(n))
            pl.addWidget(b)
        self.body.addWidget(presets)
        presets2 = QWidget()
        pl2 = QHBoxLayout(presets2)
        pl2.setContentsMargins(0, 0, 0, 0)
        for name in ("Manga B/N", "Acquerello", "Schizzo a matita"):
            b = QPushButton(name)
            b.clicked.connect(lambda _c=False, n=name: self._apply_preset(n))
            pl2.addWidget(b)
        self.body.addWidget(presets2)
        presets3 = QWidget()
        pl3 = QHBoxLayout(presets3)
        pl3.setContentsMargins(0, 0, 0, 0)
        for name in ("Ink Brush", "Cross‑Hatch"):
            b = QPushButton(name)
            b.clicked.connect(lambda _c=False, n=name: self._apply_preset(n))
            pl3.addWidget(b)
        self.body.addWidget(presets3)
        presets4 = QWidget()
        pl4 = QHBoxLayout(presets4)
        pl4.setContentsMargins(0, 0, 0, 0)
        for name in ("Cartoon adattivo", "Colori piatti", "Retino CMYK"):
            b = QPushButton(name)
            b.clicked.connect(lambda _c=False, n=name: self._apply_preset(n))
            pl4.addWidget(b)
        self.body.addWidget(presets4)
        presets5 = QWidget()
        pl5 = QHBoxLayout(presets5)
        pl5.setContentsMargins(0, 0, 0, 0)
        for name in ("Matita colorata", "Mezzatinta", "Stampa vintage"):
            b = QPushButton(name)
            b.clicked.connect(lambda _c=False, n=name: self._apply_preset(n))
            pl5.addWidget(b)
        self.body.addWidget(presets5)

        self.body.addWidget(section_label("Le mie configurazioni"))
        custom_row = QWidget()
        custom_layout = QHBoxLayout(custom_row)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        self.custom_presets = QComboBox()
        if self.preset_library is not None:
            self.custom_presets.addItems(self.preset_library.names())
        custom_layout.addWidget(self.custom_presets, 1)
        apply_custom = QPushButton("Applica")
        apply_custom.clicked.connect(self._apply_custom_preset)
        custom_layout.addWidget(apply_custom)
        delete_custom = QPushButton("Elimina")
        delete_custom.clicked.connect(self._delete_custom_preset)
        custom_layout.addWidget(delete_custom)
        self.body.addWidget(custom_row)
        save_custom = QPushButton("Salva configurazione corrente…")
        save_custom.clicked.connect(self._save_custom_preset)
        self.body.addWidget(save_custom)
        if self.preset_library is None:
            self.custom_presets.setEnabled(False)
            apply_custom.setEnabled(False)
            delete_custom.setEnabled(False)
            save_custom.setEnabled(False)

        # --- parametri principali
        self.body.addWidget(separator())
        self._effect_controls["intensity"] = self._slider("Intensità", "intensity", 0.0, 1.0, 0.02, 2, effect)
        self._effect_controls["edge_px"] = self._slider(
            "Spessore bordi", "edge_px", 0.1, 12.0, 0.1, 1, effect, suffix=" px"
        )
        self._effect_controls["colors"] = self._slider("Numero colori", "colors", 2, 32, 1, 0, effect)
        self._effect_controls["threshold"] = self._slider(
            "Soglia", "threshold", 0.1, 1.0, 0.01, 2, effect
        )

        # --- parametri avanzati
        box = QGroupBox("Avanzati")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(6, 12, 6, 6)
        self.body.addWidget(box)
        self._effect_controls["contrast"] = self._slider(
            "Contrasto", "contrast", -100, 100, 1, 0, effect, layout=bl, suffix=""
        )
        self._effect_controls["brightness"] = self._slider(
            "Luminosità", "brightness", -100, 100, 1, 0, effect, layout=bl
        )
        self._effect_controls["saturation"] = self._slider(
            "Saturazione", "saturation", -100, 100, 1, 0, effect, layout=bl
        )
        self._effect_controls["halftone_lpi"] = self._slider(
            "Retino (LPI)", "halftone_lpi", 10, 100, 1, 0, effect, layout=bl
        )
        self._effect_controls["halftone_angle"] = self._slider(
            "Angolo retino", "halftone_angle", 0, 90, 1, 0, effect, layout=bl, suffix="°"
        )
        self._effect_controls["hatch_px"] = self._slider(
            "Passo tratteggio", "hatch_px", 0.5, 4.0, 0.1, 2, effect, layout=bl, suffix=" px"
        )
        self._effect_controls["blur_px"] = self._slider(
            "Raggio sfocature", "blur_px", 0.5, 8.0, 0.5, 1, effect, layout=bl, suffix=" px"
        )

        reset = QPushButton("Ripristina parametri")
        reset.clicked.connect(self._reset)
        self.body.addWidget(reset)
        self._building = False
        self._update_control_states()

    # ------------------------------------------------------------------
    def _slider(
        self,
        label: str,
        attr: str,
        lo: float,
        hi: float,
        step: float,
        decimals: int,
        effect: EffectParams,
        layout=None,
        suffix: str = "",
    ) -> SliderRow:
        row = SliderRow(label, lo, hi, float(getattr(effect, attr)), step, decimals, suffix)
        row.value_changed.connect(lambda v, a=attr: self._set(**{a: v}))
        (layout or self.body).addWidget(row)
        self._rows.append(row)
        return row

    def _set(self, **kwargs) -> None:
        if self._building or self.effect_params is None:
            return
        self._update_effect(**kwargs)
        # aggiorna la descrizione se cambia l'effetto
        if "effect_id" in kwargs:
            self.desc.setText(next((e.description for e in list_effects() if e.id == kwargs["effect_id"]), ""))
        if "effect_id" in kwargs or "mono" in kwargs:
            self._update_control_states()

    def _update_effect(self, **kwargs) -> None:
        if self.panel is not None:
            self.controller.update_effect(self.panel, **kwargs)
        elif self.effect_owner is not None:
            self.controller.update_image_effect(self.effect_owner, self.effect_attr, **kwargs)

    def _update_control_states(self) -> None:
        if self.effect_params is None:
            return
        effect = self.effect_params
        enabled = _EFFECT_CONTROLS.get(effect.effect_id, set(self._effect_controls))
        if effect.effect_id == "ink" and effect.mono != "color":
            enabled = enabled - {"colors", "brightness", "contrast", "saturation"}
        elif effect.effect_id == "halftone" and effect.mono != "color":
            enabled = enabled - {"colors", "saturation"}
        for attr, row in self._effect_controls.items():
            is_enabled = attr in enabled
            set_slider_row_enabled(row, is_enabled)
        if self._mono_control is not None:
            self._mono_control.setEnabled(effect.effect_id not in ("none", "noir"))

    def _on_effect_changed(self, index: int) -> None:
        combo = self.sender()
        if combo is None:
            return
        self._set(effect_id=combo.itemData(index))

    def _apply_preset(self, name: str) -> None:
        preset = PRESETS.get(name)
        if preset is None or self.effect_params is None:
            return
        self._update_effect(**preset)
        self.show_element(self.controller.selection)

    def apply_preset(self, name: str) -> bool:
        """Applica dal menu un preset all'immagine attualmente selezionata."""
        if name not in PRESETS or self.effect_params is None:
            return False
        self._apply_preset(name)
        return True

    def _save_custom_preset(self) -> None:
        if self.effect_params is None or self.preset_library is None:
            return
        name, accepted = QInputDialog.getText(self, "Salva configurazione effetto", "Nome:")
        if not accepted:
            return
        clean_name = name.strip()
        if not clean_name:
            QMessageBox.warning(self, "Nome mancante", "Inserisci un nome per la configurazione.")
            return
        existing = self.preset_library.get(clean_name) is not None
        overwrite = False
        if existing:
            answer = QMessageBox.question(
                self,
                "Sostituisci configurazione",
                f"Esiste già «{clean_name}». Vuoi aggiornarla con i parametri correnti?",
            )
            if answer != QMessageBox.Yes:
                return
            overwrite = True
        try:
            self.preset_library.save(clean_name, self.effect_params.to_dict(), overwrite=overwrite)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Salvataggio non riuscito", str(exc))
            return
        self._refresh_custom_presets(clean_name)

    def _apply_custom_preset(self) -> None:
        if self.effect_params is None or self.preset_library is None or self.custom_presets is None:
            return
        name = self.custom_presets.currentText()
        params = self.preset_library.get(name)
        if params is None:
            QMessageBox.information(self, "Configurazione effetti", "Seleziona una configurazione da applicare.")
            return
        effect_id = params.get("effect_id")
        if not any(effect.id == effect_id for effect in list_effects()):
            QMessageBox.warning(
                self,
                "Effetto non disponibile",
                f"L'effetto salvato in «{name}» non è disponibile in questa versione.",
            )
            return
        self._update_effect(**params)
        self.show_element(self.controller.selection)

    def _delete_custom_preset(self) -> None:
        if self.preset_library is None or self.custom_presets is None:
            return
        name = self.custom_presets.currentText()
        if not name:
            return
        answer = QMessageBox.question(self, "Elimina configurazione", f"Eliminare «{name}»?")
        if answer != QMessageBox.Yes:
            return
        try:
            self.preset_library.remove(name)
        except (OSError, KeyError) as exc:
            QMessageBox.warning(self, "Eliminazione non riuscita", str(exc))
            return
        self._refresh_custom_presets()

    def _refresh_custom_presets(self, selected: str = "") -> None:
        if self.custom_presets is None or self.preset_library is None:
            return
        self.custom_presets.blockSignals(True)
        self.custom_presets.clear()
        self.custom_presets.addItems(self.preset_library.names())
        if selected:
            self.custom_presets.setCurrentText(selected)
        self.custom_presets.blockSignals(False)

    def _reset(self) -> None:
        if self.effect_params is None:
            return
        self._update_effect(
            intensity=0.75,
            edge_px=2.0,
            colors=8,
            contrast=0.0,
            brightness=0.0,
            saturation=0.0,
            threshold=0.5,
            halftone_lpi=45.0,
            halftone_angle=45.0,
            hatch_px=0.6,
            blur_px=1.5,
        )
        self.show_element(self.controller.selection)
