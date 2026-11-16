"""Libreria dei template di pagina, compresi quelli **personalizzati** dall'utente.

Un template è una descrizione *relativa* alla pagina (frazioni 0..1 del formato
rifilato), quindi lo stesso layout si adatta a A4, comic USA, manga… senza
perdere le proporzioni.

Esempio di file::

    {
      "version": 1,
      "templates": [
        {
          "id": "usr_ab12cd34",
          "name": "Tre strisce con splash",
          "builtin": false,
          "title": {"enabled": true, "banner": true, "h": 0.11},
          "panels": [
            {"x": 0.05, "y": 0.15, "w": 0.9, "h": 0.2, "skew": 0.0, "border_pt": 2.0, "radius": 0.0},
            ...
          ]
        }
      ]
    }

La libreria utente vive in ``~/.config/FumettoStudio/templates.json``
(rispettando ``$XDG_CONFIG_HOME``) e viene creata al primo avvio.
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.geometry import RectMM, rect_to_polygon, shear_polygon
from models.document import Page, PageSettings, Panel, new_id

TEMPLATE_VERSION = 1


def template_sort_key(template: PageTemplate) -> tuple[tuple[int, int | str], ...]:
    """Chiave di ordinamento naturale per nomi di template con numeri."""
    return tuple(
        (1, int(part)) if part.isdigit() else (0, part)
        for part in re.split(r"(\d+)", template.name.casefold())
    )


def _as_list(value: Any) -> list[dict[str, Any]]:
    """Elenco di dizionari da un valore JSON (vuoto se non è una lista)."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _f(value: Any, default: float) -> float:
    """Converte in float un valore letto da JSON (con ripiego sul default)."""
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def config_dir() -> Path:
    """Cartella di configurazione dell'utente (XDG su Linux, AppData su Windows)."""
    if os.name == "nt":  # pragma: no cover - dipende dal sistema
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "FumettoStudio"
    if sys.platform == "darwin":  # pragma: no cover
        return Path.home() / "Library" / "Application Support" / "FumettoStudio"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "FumettoStudio"


DEFAULT_LIBRARY_PATH = config_dir() / "templates.json"


# ---------------------------------------------------------------------------
# Strutture dati
# ---------------------------------------------------------------------------


@dataclass
class PanelSpec:
    """Una vignetta del template, in frazioni della pagina (0..1)."""

    x: float
    y: float
    w: float
    h: float
    skew: float = 0.0  # inclinazione (frazione della larghezza, 0 = rettangolo)
    border_pt: float = 2.0
    radius: float = 0.0  # raggio angoli in frazione della larghezza
    skew_top: float | None = None
    skew_bottom: float | None = None
    polygon: list[tuple[float, float]] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> PanelSpec:
        polygon = d.get("polygon")
        return PanelSpec(
            x=_f(d.get("x"), 0.0),
            y=_f(d.get("y"), 0.0),
            w=_f(d.get("w"), 1.0),
            h=_f(d.get("h"), 1.0),
            skew=_f(d.get("skew"), 0.0),
            border_pt=_f(d.get("border_pt"), 2.0),
            radius=_f(d.get("radius"), 0.0),
            skew_top=_f(d.get("skew_top"), 0.0) if d.get("skew_top") is not None else None,
            skew_bottom=_f(d.get("skew_bottom"), 0.0) if d.get("skew_bottom") is not None else None,
            polygon=[
                (_f(point[0], 0.0), _f(point[1], 0.0))
                for point in polygon
                if isinstance(point, (list, tuple)) and len(point) >= 2
            ]
            if isinstance(polygon, list)
            else None,
        )


@dataclass
class TitleSpec:
    """Titolo/banner del template (posizione relativa)."""

    enabled: bool = False
    banner: bool = False
    x: float = 0.05
    y: float = 0.03
    w: float = 0.9
    h: float = 0.1

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> TitleSpec:
        return TitleSpec(
            enabled=bool(d.get("enabled", False)),
            banner=bool(d.get("banner", False)),
            x=_f(d.get("x"), 0.05),
            y=_f(d.get("y"), 0.03),
            w=_f(d.get("w"), 0.9),
            h=_f(d.get("h"), 0.1),
        )


@dataclass
class PageTemplate:
    """Template di pagina: vignette + eventuale titolo."""

    id: str
    name: str
    panels: list[PanelSpec] = field(default_factory=list)
    title: TitleSpec = field(default_factory=TitleSpec)
    builtin: bool = False
    description: str = ""
    apply_gutter: bool = True

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "builtin": self.builtin,
            "description": self.description,
            "title": self.title.to_dict(),
            "panels": [p.to_dict() for p in self.panels],
            "apply_gutter": self.apply_gutter,
        }

    @staticmethod
    def from_dict(d: dict[str, object]) -> PageTemplate:
        return PageTemplate(
            id=str(d.get("id") or f"usr_{uuid.uuid4().hex[:8]}"),
            name=str(d.get("name", "Template")),
            panels=[PanelSpec.from_dict(p) for p in _as_list(d.get("panels"))],
            title=TitleSpec.from_dict(d.get("title", {})),  # type: ignore[arg-type]
            builtin=bool(d.get("builtin", False)),
            description=str(d.get("description", "")),
            apply_gutter=bool(d.get("apply_gutter", d.get("builtin", False))),
        )


# ---------------------------------------------------------------------------
# Template predefiniti (stesse geometrie dei layout rapidi)
# ---------------------------------------------------------------------------


def _grid(cols: int, rows: int) -> list[PanelSpec]:
    out: list[PanelSpec] = []
    for r in range(rows):
        for c in range(cols):
            out.append(PanelSpec(c / cols, r / rows, 1 / cols, 1 / rows))
    return out


BUILTIN_TEMPLATES: list[PageTemplate] = [
    PageTemplate(
        "builtin_2x2",
        "2 × 2 (quattro vignette)",
        _grid(2, 2),
        builtin=True,
        description="Griglia classica a quattro riquadri.",
    ),
    PageTemplate("builtin_2x3", "2 × 3 (sei vignette)", _grid(2, 3), builtin=True),
    PageTemplate(
        "builtin_3x3",
        "3 × 3 (nove vignette)",
        _grid(3, 3),
        builtin=True,
        description="Pagina fitta, ideale per le tavole manga.",
    ),
    PageTemplate(
        "builtin_big_small",
        "Una grande + due piccole",
        [PanelSpec(0, 0, 1, 0.62), PanelSpec(0, 0.62, 0.5, 0.38), PanelSpec(0.5, 0.62, 0.5, 0.38)],
        title=TitleSpec(enabled=True, banner=True, h=0.09),
        builtin=True,
        description="Vignetta principale con testata e due riquadri sotto.",
    ),
    PageTemplate(
        "builtin_splash",
        "Pagina intera (splash)",
        [PanelSpec(0, 0, 1, 1)],
        builtin=True,
        description="Una sola vignetta a pagina piena.",
    ),
]

_BUILTIN_TEMPLATE_DATA = json.loads(Path(__file__).with_name("builtin_templates.json").read_text(encoding="utf-8"))
_PROMOTED_USER_TEMPLATE_IDS = {
    item["id"] for item in _as_list(_BUILTIN_TEMPLATE_DATA.get("templates")) if isinstance(item.get("id"), str)
}
for _item in _as_list(_BUILTIN_TEMPLATE_DATA.get("templates")):
    _template = PageTemplate.from_dict(_item)
    _template.builtin = True
    BUILTIN_TEMPLATES.append(_template)

BUILTIN_BY_ID: dict[str, PageTemplate] = {t.id: t for t in BUILTIN_TEMPLATES}


# ---------------------------------------------------------------------------
# Applicazione alla pagina
# ---------------------------------------------------------------------------


def apply_template_to_page(
    page: Page, template: PageTemplate, replace: bool = True, title_from_document: str = ""
) -> list[Panel]:
    """Applica ``template`` alla pagina (in mm, con gutter fra le vignette).

    Args:
        page: pagina da modificare.
        template: template (relativo) da applicare.
        replace: se vero elimina le vignette esistenti.
        title_from_document: testo del titolo se il template ne prevede uno.

    Returns:
        Le vignette create.
    """
    s: PageSettings = page.settings
    content = s.content_rect()
    gutter = s.gutter_mm if template.apply_gutter else 0.0
    if replace:
        page.panels.clear()
    created: list[Panel] = []
    for index, spec in enumerate(template.panels):
        x0 = content.x + spec.x * content.w
        y0 = content.y + spec.y * content.h
        x1 = content.x + (spec.x + spec.w) * content.w
        y1 = content.y + (spec.y + spec.h) * content.h
        # gutter applicato solo sui lati interni (non sul bordo pagina)
        left = x0 + (gutter / 2 if spec.x > 0.001 else 0.0)
        right = x1 - (gutter / 2 if spec.x + spec.w < 0.999 else 0.0)
        top = y0 + (gutter / 2 if spec.y > 0.001 else 0.0)
        bottom = y1 - (gutter / 2 if spec.y + spec.h < 0.999 else 0.0)
        pw, ph = max(5.0, right - left), max(5.0, bottom - top)
        panel = Panel(
            id=new_id("pnl"),
            name=f"Vignetta {index + 1}",
            x=left,
            y=top,
            w=pw,
            h=ph,
            skew_top_mm=(spec.skew_top or 0.0) * pw,
            skew_bottom_mm=(spec.skew_bottom or 0.0) * pw,
            border_pt=spec.border_pt,
            corner_radius_mm=spec.radius * pw,
            z=float(len(created)),
            locked=True,
        )
        if spec.polygon:
            panel.set_outline(
                [(left + x * pw, top + y * ph) for x, y in spec.polygon]
            )
        elif spec.skew_top is None and spec.skew_bottom is None and abs(spec.skew) > 1e-4:
            shift = spec.skew * pw
            panel.set_outline(shear_polygon(rect_to_polygon(RectMM(left, top, pw, ph)), shift, -shift))
        created.append(panel)
        page.panels.append(panel)
    if template.title.enabled:
        t = page.title
        t.enabled = True
        t.banner = template.title.banner
        t.x = content.x + template.title.x * content.w
        t.y = content.y + template.title.y * content.h
        t.w = template.title.w * content.w
        t.h = template.title.h * content.h
        t.font_size_pt = max(18.0, t.h * 1.35)
        if title_from_document and not t.text.strip():
            t.text = title_from_document.upper()
    return created


# ---------------------------------------------------------------------------
# Creazione di un template dalla pagina
# ---------------------------------------------------------------------------


def template_from_page(page: Page, name: str, include_title: bool = True) -> PageTemplate:
    """Converte le vignette (e il titolo) di una pagina in un template relativo.

    Le posizioni sono normalizzate sull'area utile della pagina, così il layout
    si adatta a qualsiasi formato.
    """
    content = page.settings.content_rect()
    w = max(1.0, content.w)
    h = max(1.0, content.h)
    specs: list[PanelSpec] = []
    for panel in page.panels:
        is_polygon = panel.shape == "polygon" and len(panel.polygon) >= 3
        b = panel.bounds() if is_polygon else RectMM(panel.x, panel.y, panel.w, panel.h)
        polygon = (
            [((x - b.x) / b.w, (y - b.y) / b.h) for x, y in panel.polygon]
            if is_polygon and b.w > 0 and b.h > 0
            else None
        )
        specs.append(
            PanelSpec(
                x=(b.x - content.x) / w,
                y=(b.y - content.y) / h,
                w=b.w / w,
                h=b.h / h,
                border_pt=panel.border_pt,
                radius=(panel.corner_radius_mm / b.w) if b.w > 0 else 0.0,
                skew_top=panel.skew_top_mm / panel.w if not is_polygon and panel.w else 0.0,
                skew_bottom=panel.skew_bottom_mm / panel.w if not is_polygon and panel.w else 0.0,
                polygon=polygon,
            )
        )
    title_spec = TitleSpec()
    if include_title and page.title.enabled:
        t = page.title
        title_spec = TitleSpec(
            enabled=True,
            banner=t.banner,
            x=(t.x - content.x) / w,
            y=(t.y - content.y) / h,
            w=t.w / w,
            h=t.h / h,
        )
    return PageTemplate(
        id=f"usr_{uuid.uuid4().hex[:8]}",
        name=name.strip() or "Template senza nome",
        panels=specs,
        title=title_spec,
        builtin=False,
        apply_gutter=False,
    )


# ---------------------------------------------------------------------------
# Libreria
# ---------------------------------------------------------------------------


class TemplateLibrary:
    """Template predefiniti + template utente, con salvataggio su JSON."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_LIBRARY_PATH
        self._user: list[PageTemplate] = []
        self.load()

    # -- lettura -------------------------------------------------------
    def load(self) -> None:
        """Carica i template utente dal file JSON (se esiste)."""
        self._user = []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for item in data.get("templates", []):
                if item.get("id") in _PROMOTED_USER_TEMPLATE_IDS:
                    continue
                tpl = PageTemplate.from_dict(item)
                tpl.builtin = False
                self._user.append(tpl)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            print(f"[template] libreria non leggibile ({exc}): si riparte vuota")

    def save(self) -> None:
        """Scrive la libreria utente su disco (creando le cartelle necessarie)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": TEMPLATE_VERSION,
            "templates": [t.to_dict() for t in self._user],
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    # -- accesso -------------------------------------------------------
    def all(self) -> list[PageTemplate]:
        """Predefiniti seguiti dai personalizzati."""
        return list(BUILTIN_TEMPLATES) + list(self._user)

    def user_templates(self) -> list[PageTemplate]:
        return list(self._user)

    def get(self, template_id: str) -> PageTemplate | None:
        for t in self.all():
            if t.id == template_id:
                return t
        return None

    def find_by_name(self, name: str) -> PageTemplate | None:
        for t in self.all():
            if t.name.strip().lower() == name.strip().lower():
                return t
        return None

    # -- scrittura -----------------------------------------------------
    def add(self, template: PageTemplate, overwrite: bool = False) -> PageTemplate:
        """Aggiunge un template utente (o sostituisce quello con lo stesso nome)."""
        existing = self.find_by_name(template.name)
        if existing is not None and not existing.builtin:
            if not overwrite:
                raise ValueError(f"Esiste già un template chiamato «{template.name}».")
            self._user = [t for t in self._user if t.id != existing.id]
        template.builtin = False
        self._user.append(template)
        self.save()
        return template

    def rename(self, template_id: str, new_name: str) -> None:
        for t in self._user:
            if t.id == template_id:
                t.name = new_name.strip() or t.name
                self.save()
                return
        raise ValueError("Solo i template personalizzati possono essere rinominati.")

    def remove(self, template_id: str) -> None:
        before = len(self._user)
        self._user = [t for t in self._user if t.id != template_id]
        if len(self._user) != before:
            self.save()

    def duplicate(self, template_id: str) -> PageTemplate:
        tpl = self.get(template_id)
        if tpl is None:
            raise ValueError("Template non trovato.")
        clone = PageTemplate.from_dict(copy.deepcopy(tpl.to_dict()))
        clone.id = f"usr_{uuid.uuid4().hex[:8]}"
        clone.builtin = False
        clone.name = f"{tpl.name} (copia)"
        self._user.append(clone)
        self.save()
        return clone

    # -- import/export -------------------------------------------------
    def export_file(self, template_id: str, path: str) -> str:
        """Esporta un singolo template in un file JSON scambiabile."""
        tpl = self.get(template_id)
        if tpl is None:
            raise ValueError("Template non trovato.")
        data = {"version": TEMPLATE_VERSION, "templates": [tpl.to_dict()]}
        Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    def import_file(self, path: str, overwrite: bool = False) -> list[PageTemplate]:
        """Importa uno o più template da un file JSON."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        items = data.get("templates", []) if isinstance(data, dict) else data
        imported: list[PageTemplate] = []
        for item in items:
            tpl = PageTemplate.from_dict(item)
            tpl.builtin = False
            tpl.id = f"usr_{uuid.uuid4().hex[:8]}"
            if self.find_by_name(tpl.name) is not None and not overwrite:
                tpl.name = f"{tpl.name} (importato)"
            self._user.append(tpl)
            imported.append(tpl)
        self.save()
        return imported


_LIBRARY: TemplateLibrary | None = None


def library(path: Path | None = None) -> TemplateLibrary:
    """Istanza condivisa della libreria (singleton)."""
    global _LIBRARY
    if _LIBRARY is None or (path is not None and Path(path) != _LIBRARY.path):
        _LIBRARY = TemplateLibrary(path)
    return _LIBRARY
