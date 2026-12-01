"""Gestione dei font per fumetti.

Cerca i font in ``assets/fonts`` (file ``.ttf``/``.otf``), li registra in Qt per
l'anteprima e fornisce a reportlab i percorsi per l'**incorporamento** nel PDF.

Se un font non è presente si ripiega su un font di sistema (DejaVu, Liberation,
Arial/Helvetica, Georgia…), e per il PDF si incorpora il TTF di sistema
corrispondente oppure, in ultima istanza, uno dei font standard Type1 di
reportlab (Helvetica, Times, Courier), che ogni stampante conosce.

Per scaricare i font OFL di Google Fonts eseguire ``python -m tools.download_fonts``
(vedi README) oppure copiare i file ``.ttf`` in ``assets/fonts``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication


def _assets_dir() -> Path:
    """Cartella ``assets`` (anche dentro il bundle PyInstaller)."""
    import sys

    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled) / "assets"
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "assets"
    return Path(__file__).resolve().parent.parent / "assets"


ASSETS_DIR = _assets_dir()
FONTS_DIR = ASSETS_DIR / "fonts"
MANIFEST_PATH = FONTS_DIR / "fonts.json"
UI_FONT_FAMILY = "Noto Sans"


def apply_ui_font(application: QApplication) -> bool:
    """Imposta Noto Sans, incluso nell'app, per i controlli dell'interfaccia."""
    from PySide6.QtGui import QFontDatabase

    if not QFontDatabase.hasFamily(UI_FONT_FAMILY):
        return False

    font = application.font()
    font.setFamily(UI_FONT_FAMILY)
    application.setFont(font)
    return True


def user_fonts_dir() -> Path:
    """Cartella scrivibile dell'utente in cui installare i font aggiuntivi."""
    from PySide6.QtCore import QStandardPaths

    location = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    if not location:
        location = str(Path.home() / ".local" / "share" / "FumettoStudio")
    return Path(location) / "fonts"


@dataclass
class FontSpec:
    """Descrizione di una famiglia di font disponibile.

    Attributes:
        family: nome mostrato e usato nel documento.
        files: mappa ``stile -> nome file`` (regular, bold, italic, bolditalic).
        license: licenza (es. "OFL").
        source: URL o nota su come ottenere il font.
        fallback_family: famiglia di sistema da usare se i file mancano.
        fallback_pdf: font base reportlab da usare in ultima istanza.
    """

    family: str
    files: dict[str, str] = field(default_factory=dict)
    license: str = "OFL"
    source: str = ""
    fallback_family: str = "DejaVu Sans"
    fallback_pdf: str = "Helvetica"


# Font "da fumetto" (Google Fonts / licenza OFL). Komika e Anime Ace non sono su
# Google Fonts: i campi ``source`` indicano dove reperirli legalmente.
BUILTIN_FONTS: list[FontSpec] = [
    FontSpec(
        "Bangers",
        {"regular": "Bangers-Regular.ttf"},
        source="https://fonts.google.com/specimen/Bangers",
        fallback_family="Impact",
        fallback_pdf="Helvetica-Bold",
    ),
    FontSpec(
        "Comic Neue",
        {
            "regular": "ComicNeue-Regular.ttf",
            "bold": "ComicNeue-Bold.ttf",
            "italic": "ComicNeue-Italic.ttf",
            "bolditalic": "ComicNeue-BoldItalic.ttf",
        },
        source="https://fonts.google.com/specimen/Comic+Neue",
        fallback_family="Comic Sans MS",
    ),
    FontSpec(
        "Patrick Hand",
        {"regular": "PatrickHand-Regular.ttf"},
        source="https://fonts.google.com/specimen/Patrick+Hand",
        fallback_family="Comic Sans MS",
    ),
    FontSpec(
        "Permanent Marker",
        {"regular": "PermanentMarker-Regular.ttf"},
        source="https://fonts.google.com/specimen/Permanent+Marker",
        fallback_family="Impact",
        fallback_pdf="Helvetica-BoldOblique",
    ),
    FontSpec(
        "Komika",
        {"regular": "KomikaText-Regular.ttf", "bold": "KomikaText-Bold.ttf"},
        license="Freeware (Blambot) - verificare i termini d'uso",
        source="https://www.blambot.com/ (Komika Text, uso non commerciale gratuito)",
        fallback_family="Comic Sans MS",
    ),
    FontSpec(
        "Anime Ace 2.0 BB",
        {"regular": "animeace2_reg.ttf"},
        license="Freeware (Blambot) - verificare i termini d'uso",
        source="https://www.blambot.com/ (Anime Ace 2.0, uso non commerciale gratuito)",
        fallback_family="Comic Sans MS",
    ),
    FontSpec(
        "Bubble Sans",
        {"regular": "BubbleSans-Regular.otf"},
        license="Font fornito dall'utente - verificare i termini d'uso",
        source="File locale fornito dall'utente",
        fallback_family="DejaVu Sans",
    ),
    # Fallback generici sempre presenti sui sistemi con Qt.
    FontSpec("DejaVu Sans", {"regular": "DejaVuSans.ttf", "bold": "DejaVuSans-Bold.ttf"}, license="Free"),
    FontSpec("DejaVu Serif", {"regular": "DejaVuSerif.ttf", "bold": "DejaVuSerif-Bold.ttf"}, license="Free"),
    FontSpec(
        "Liberation Sans", {"regular": "LiberationSans-Regular.ttf", "bold": "LiberationSans-Bold.ttf"}, license="OFL"
    ),
    FontSpec(
        "Liberation Serif",
        {"regular": "LiberationSerif-Regular.ttf", "bold": "LiberationSerif-Bold.ttf"},
        license="OFL",
    ),
]

PDF_BASE_FONTS = {
    "regular": "Helvetica",
    "bold": "Helvetica-Bold",
    "italic": "Helvetica-Oblique",
    "bolditalic": "Helvetica-BoldOblique",
}

# Percorsi tipici dei font di sistema usati come ripiego.
_SYSTEM_FONT_DIRS = [
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
    Path.home() / ".fonts",
    Path.home() / ".local/share/fonts",
    Path("/Library/Fonts"),
    Path("/System/Library/Fonts"),
    Path("C:/Windows/Fonts"),
]

_SYSTEM_ALIASES: dict[str, list[str]] = {
    "impact": ["impact.ttf", "Impact.ttf"],
    "comic sans ms": ["comic.ttf", "ComicSansMS.ttf", "comicbd.ttf"],
    "dejavu sans": ["DejaVuSans.ttf"],
    "liberation sans": ["LiberationSans-Regular.ttf"],
    "arial": ["arial.ttf", "LiberationSans-Regular.ttf"],
    "georgia": ["georgia.ttf", "DejaVuSerif.ttf"],
    "times new roman": ["times.ttf", "LiberationSerif-Regular.ttf"],
    "courier new": ["cour.ttf", "LiberationMono-Regular.ttf"],
    "verdana": ["verdana.ttf", "DejaVuSans.ttf"],
}


def _load_manifest() -> dict[str, str]:
    """Legge ``fonts.json`` (mappa ``nome file -> URL``) se presente."""
    try:
        with open(MANIFEST_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except (OSError, ValueError):
        pass
    return {}


def download_manifest() -> dict[str, str]:
    """URL di download dei font (usato dallo script ``tools/download_fonts.py``)."""
    manifest = _load_manifest()
    if manifest:
        return manifest
    # Manifest minimo integrato: URL diretti dal repository google/fonts (OFL).
    base = "https://raw.githubusercontent.com/google/fonts/main/"
    return {
        "Bangers-Regular.ttf": base + "ofl/bangers/Bangers-Regular.ttf",
        "ComicNeue-Regular.ttf": base + "ofl/comicneue/ComicNeue-Regular.ttf",
        "ComicNeue-Bold.ttf": base + "ofl/comicneue/ComicNeue-Bold.ttf",
        "ComicNeue-Italic.ttf": base + "ofl/comicneue/ComicNeue-Italic.ttf",
        "ComicNeue-BoldItalic.ttf": base + "ofl/comicneue/ComicNeue-BoldItalic.ttf",
        "PatrickHand-Regular.ttf": base + "ofl/patrickhand/PatrickHand-Regular.ttf",
        "PermanentMarker-Regular.ttf": base + "apache/permanentmarker/PermanentMarker-Regular.ttf",
    }


class FontRegistry:
    """Registro dei font disponibili, con risoluzione dei percorsi file."""

    def __init__(self, fonts_dir: Path | None = None) -> None:
        self.fonts_dir = Path(fonts_dir) if fonts_dir else FONTS_DIR
        self.specs: dict[str, FontSpec] = {s.family: s for s in BUILTIN_FONTS}
        self._file_index: dict[str, Path] = {}
        self._scan()
        self._system_cache: dict[str, Path | None] = {}

    def _scan(self) -> None:
        """Scans the font directories (assets and optional override) and builds an index.

        The index maps lowercase filenames to their absolute Path objects for quick lookup
        in `path_for`. It includes both the default assets directory (`self.fonts_dir`) and
        a custom directory defined by the `FUMETTO_FONTS_DIR` environment variable.
        """
        # Clear any existing index (defensive, though __init__ already did).
        self._file_index.clear()
        # Scan default assets fonts directory.
        for p in self.fonts_dir.rglob("*.*"):
            if p.suffix.lower() in {".ttf", ".otf"}:
                self._file_index[p.name.lower()] = p
        for p in user_fonts_dir().rglob("*.*"):
            if p.suffix.lower() in {".ttf", ".otf"}:
                self._file_index[p.name.lower()] = p
        # Scan optional override directory.
        custom_dir = env_font_override()
        if custom_dir and custom_dir.is_dir():
            for p in custom_dir.rglob("*.*"):
                if p.suffix.lower() in {".ttf", ".otf"}:
                    self._file_index[p.name.lower()] = p
    # ------------------------------------------------------------------ scan

    def reload(self) -> None:
        """Riscansiona la cartella dei font (dopo un download)."""
        self._file_index.clear()
        self._scan()

    def add_user_font(self, family: str, path: Path, style: str = "regular") -> None:
        """Aggiunge una famiglia importata al registro e all'indice dei file."""
        self._file_index[path.name.lower()] = path
        existing = self.specs.get(family)
        files = dict(existing.files) if existing is not None else {}
        files[style] = path.name
        self.specs[family] = FontSpec(
            family,
            files,
            license=existing.license if existing is not None else "Font installato dall'utente",
            source=existing.source if existing is not None else str(path),
            fallback_family=existing.fallback_family if existing is not None else family,
            fallback_pdf=existing.fallback_pdf if existing is not None else "Helvetica",
        )

    # -------------------------------------------------------------- families
    def families(self) -> list[str]:
        """Nomi di tutte le famiglie note (con o senza file presenti)."""
        return sorted(self.specs.keys())

    def family_status(self) -> dict[str, bool]:
        """Mappa ``famiglia -> True se almeno il file regular è presente``."""
        return {fam: self.path_for(fam, "regular") is not None for fam in self.families()}

    def path_for(self, family: str, style: str = "regular") -> Path | None:
        """Percorso del file TTF/OTF per famiglia e stile, se esiste.

        Ordine di ricerca: file in ``assets/fonts`` → file di sistema con nome
        noto → ``None`` (il chiamante userà il ripiego).
        """
        spec = self.specs.get(family)
        style = style if style in ("regular", "bold", "italic", "bolditalic") else "regular"
        candidates: list[str] = []
        if spec:
            if style in spec.files:
                candidates.append(spec.files[style])
            if style != "regular" and "regular" in spec.files:
                candidates.append(spec.files["regular"])
        for name in candidates:
            hit = self._file_index.get(name.lower())
            if hit and hit.exists():
                return hit
        # Font di sistema
        sys_name = spec.fallback_family if spec else family
        found = self._system_font(sys_name, bold="bold" in style)
        if found:
            return found
        return None

    def _system_font(self, family: str, bold: bool = False) -> Path | None:
        key = f"{family.lower()}|{bold}"
        if key in self._system_cache:
            return self._system_cache[key]
        names = _SYSTEM_ALIASES.get(family.lower(), [family.replace(" ", "") + ".ttf"])
        result: Path | None = None
        for d in _SYSTEM_FONT_DIRS:
            if not d.exists():
                continue
            for name in names:
                try:
                    for hit in d.rglob(name):
                        if hit.is_file():
                            result = hit
                            break
                except OSError:
                    continue
                if result:
                    break
            if result:
                break
        if result is None and bold:
            result = self._system_font(family, bold=False)
        self._system_cache[key] = result
        return result

    def display_family(self, family: str) -> str:
        """Famiglia Qt da usare nell'anteprima (vera se presente, altrimenti ripiego)."""
        if self.path_for(family) is not None:
            return family
        spec = self.specs.get(family)
        return spec.fallback_family if spec else "Sans Serif"

    def pdf_font(self, family: str, style: str) -> tuple[Path | None, str]:
        """Restituisce ``(percorso_ttf, nome_base_reportlab)`` per l'incorporamento.

        Se il TTF non è disponibile si usa un font base Type1 (Helvetica & co.),
        che non richiede incorporamento perché è uno standard PDF.
        """
        style = style if style in ("regular", "bold", "italic", "bolditalic") else "regular"
        path = self.path_for(family, style)
        if path is not None:
            return path, ""
        spec = self.specs.get(family)
        base = PDF_BASE_FONTS[style]
        if spec and style != "regular" and spec.fallback_pdf:
            base = spec.fallback_pdf
        return None, base


_REGISTRY: FontRegistry | None = None


def registry() -> FontRegistry:
    """Istanza condivisa del registro font (singleton)."""
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = FontRegistry()
    return _REGISTRY


def register_qt_fonts() -> list[str]:
    """Registra in QApplication i font presenti in ``assets/fonts``.

    Returns:
        Elenco delle famiglie registrate con successo.
    """
    from PySide6.QtGui import QFontDatabase  # import locale: evita Qt nei test puri

    reg = registry()
    reg.reload()
    registered: list[str] = []
    # Register fonts from the default assets directory
    for path in FONTS_DIR.rglob("*.*"):
        if path.suffix.lower() in {".ttf", ".otf"}:
            fid = QFontDatabase.addApplicationFont(str(path))
            if fid != -1:
                families = QFontDatabase.applicationFontFamilies(fid)
                registered.extend(families)
    custom_fonts_dir = user_fonts_dir()
    if custom_fonts_dir.is_dir():
        for path in custom_fonts_dir.rglob("*.*"):
            if path.suffix.lower() in {".ttf", ".otf"}:
                fid = QFontDatabase.addApplicationFont(str(path))
                if fid != -1:
                    families = QFontDatabase.applicationFontFamilies(fid)
                    registered.extend(families)
                    for family in families:
                        reg.add_user_font(family, path, _font_style(path))
    # Also register fonts from an optional override directory (environment variable)
    custom_dir = env_font_override()
    if custom_dir and custom_dir.is_dir():
        for path in custom_dir.rglob("*.*"):
            if path.suffix.lower() in {".ttf", ".otf"}:
                fid = QFontDatabase.addApplicationFont(str(path))
                if fid != -1:
                    families = QFontDatabase.applicationFontFamilies(fid)
                    registered.extend(families)
    # Ensure uniqueness and sort for stable UI order
    return sorted(set(registered))


def install_font_file(source: Path, destination_dir: Path | None = None) -> list[str]:
    """Installa un font TTF/OTF per l'utente e lo rende disponibile subito in Qt."""
    from PySide6.QtGui import QFontDatabase

    source = Path(source)
    if not source.is_file() or source.suffix.lower() not in {".ttf", ".otf"}:
        raise ValueError("Seleziona un file font valido in formato TTF o OTF.")

    probe_id = QFontDatabase.addApplicationFont(str(source))
    if probe_id == -1:
        raise ValueError(f"Qt non riesce a leggere il font: {source.name}")
    families = QFontDatabase.applicationFontFamilies(probe_id)
    QFontDatabase.removeApplicationFont(probe_id)
    if not families:
        raise ValueError(f"Il file non contiene una famiglia font utilizzabile: {source.name}")

    target_dir = Path(destination_dir) if destination_dir is not None else user_fonts_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source.name
    if target.exists() and target.read_bytes() != source.read_bytes():
        stem, suffix = source.stem, source.suffix
        index = 2
        while target.exists():
            target = target_dir / f"{stem}-{index}{suffix}"
            index += 1
    copied_new = not target.exists()
    if not target.exists():
        shutil.copy2(source, target)

    font_id = QFontDatabase.addApplicationFont(str(target))
    if font_id == -1:
        if copied_new:
            target.unlink()
        raise ValueError(f"Il font copiato non è stato caricato da Qt: {target.name}")

    if destination_dir is None:
        reg = registry()
        reg.reload()
        for family in QFontDatabase.applicationFontFamilies(font_id):
            reg.add_user_font(family, target, _font_style(target))
    return families


def _font_style(path: Path) -> str:
    """Ricava lo stile dai nomi file convenzionali dei font importati."""
    parts = set(re.findall(r"[a-z]+", path.stem.lower()))
    bold = "bold" in parts
    italic = "italic" in parts or "oblique" in parts
    if bold and italic:
        return "bolditalic"
    if bold:
        return "bold"
    if italic:
        return "italic"
    return "regular"


def ensure_fonts_dir() -> Path:
    """Crea la cartella dei font se non esiste e restituisce il percorso."""
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    return FONTS_DIR


def missing_font_files(fonts_dir: Path | None = None) -> list[str]:
    """Font scaricabili mancanti; esclude i ripieghi di sistema e i font manuali."""
    directory = Path(fonts_dir) if fonts_dir is not None else FONTS_DIR
    return [name for name in download_manifest() if not (directory / name).is_file()]


def env_font_override() -> Path | None:
    """Cartella font alternativa impostabile con ``FUMETTO_FONTS_DIR``."""
    val = os.environ.get("FUMETTO_FONTS_DIR")
    return Path(val) if val else None
