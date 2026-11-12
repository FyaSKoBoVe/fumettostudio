"""Libreria globale delle configurazioni personalizzate degli effetti."""

from __future__ import annotations

import json
import math
from dataclasses import asdict
from pathlib import Path
from typing import Any

from core.templates import config_dir
from models.document import EffectParams

PRESET_LIBRARY_PATH = config_dir() / "effect_presets.json"


def _normalize_params(params: dict[str, Any]) -> dict[str, Any]:
    defaults = asdict(EffectParams())
    normalized = {key: params[key] for key in defaults if key in params}
    for key in ("effect_id", "mono"):
        if key in normalized and not isinstance(normalized[key], str):
            raise ValueError(f"Il parametro «{key}» deve essere testo.")
    if normalized.get("mono", "color") not in {"color", "bw", "sepia"}:
        raise ValueError("Modalità colore non valida.")
    if "enabled" in normalized and not isinstance(normalized["enabled"], bool):
        raise ValueError("Il parametro «enabled» deve essere booleano.")
    for key, value in normalized.items():
        if key in {"effect_id", "mono", "enabled"}:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"Il parametro «{key}» deve essere un numero finito.")
    normalized["render_dpi"] = 0.0
    return normalized


class EffectPresetLibrary:
    """Configurazioni utente salvate globalmente in un file JSON."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else PRESET_LIBRARY_PATH
        self._presets: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        """Carica e valida le configurazioni personalizzate."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._presets = {}
            return
        if not isinstance(data, dict) or not isinstance(data.get("presets", []), list):
            raise ValueError("Il file delle configurazioni effetti non ha un formato valido.")

        loaded: dict[str, dict[str, Any]] = {}
        for item in data.get("presets", []):
            if not isinstance(item, dict):
                raise ValueError("Il file contiene una configurazione effetti non valida.")
            name, params = item.get("name"), item.get("params")
            if not isinstance(name, str) or not name.strip() or not isinstance(params, dict):
                raise ValueError("Il file contiene una configurazione senza nome o parametri validi.")
            key = name.strip().casefold()
            if key in loaded:
                raise ValueError(f"Nome configurazione duplicato: «{name.strip()}».")
            loaded[key] = {"name": name.strip(), "params": _normalize_params(params)}
        self._presets = loaded

    def names(self) -> list[str]:
        """Restituisce i nomi personalizzati in ordine alfabetico."""
        return sorted((entry["name"] for entry in self._presets.values()), key=str.casefold)

    def get(self, name: str) -> dict[str, Any] | None:
        """Restituisce una copia dei parametri, se la configurazione esiste."""
        entry = self._presets.get(name.strip().casefold())
        return dict(entry["params"]) if entry is not None else None

    def save(self, name: str, params: dict[str, Any], *, overwrite: bool = False) -> None:
        """Aggiunge o aggiorna una configurazione e persiste atomicamente il file."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Il nome della configurazione non può essere vuoto.")
        key = clean_name.casefold()
        if key in self._presets and not overwrite:
            raise ValueError(f"Esiste già una configurazione chiamata «{clean_name}».")
        self._presets[key] = {"name": clean_name, "params": _normalize_params(params)}
        self._write()

    def remove(self, name: str) -> None:
        """Elimina una configurazione personalizzata."""
        key = name.strip().casefold()
        if key not in self._presets:
            raise KeyError(name)
        del self._presets[key]
        self._write()

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "presets": sorted(self._presets.values(), key=lambda entry: entry["name"].casefold()),
        }
        temporary_path = self.path.with_suffix(".tmp")
        temporary_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary_path.replace(self.path)
