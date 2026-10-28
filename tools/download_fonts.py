"""Script di supporto: scarica i font OFL usati dai fumetti in ``assets/fonts``.

Uso::

    python tools/download_fonts.py            # scarica i font mancanti
    python tools/download_fonts.py --list     # elenca i file previsti

I font di Google Fonts sono rilasciati con licenza OFL/Apache e possono essere
inclusi e incorporati nel PDF. Komika e Anime Ace (Blambot) non sono scaricabili
automaticamente: vanno copiati a mano nella cartella se si possiedono i diritti.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.fonts import FONTS_DIR, download_manifest


def download_missing(force: bool = False) -> int:
    """Scarica i font mancanti; restituisce il numero di file scaricati."""
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    manifest = download_manifest()
    count = 0
    for name, url in manifest.items():
        target = FONTS_DIR / name
        if target.exists() and not force:
            print(f"= {name} (già presente)")
            continue
        try:
            print(f"↓ {name}")
            with urllib.request.urlopen(url, timeout=30) as resp:
                data = resp.read()
            target.write_bytes(data)
            count += 1
        except Exception as exc:  # pragma: no cover - dipende dalla rete
            print(f"! {name}: {exc}")
    # Manifest locale per il controllo in fase di avvio.
    (FONTS_DIR / "fonts.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n{count} file scaricati in {FONTS_DIR}")
    return count


def main(argv: list[str]) -> int:
    if "--list" in argv:
        for name, url in download_manifest().items():
            print(f"{name:36s} {url}")
        return 0
    download_missing(force="--force" in argv)
    print("Riavvia l'applicazione per registrare i nuovi font.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
