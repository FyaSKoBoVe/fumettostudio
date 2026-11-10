"""Prepara l'icona dell'applicazione dai disegni forniti.

Uso::

    python tools/make_icon.py

Produce ``assets/icon.png`` (512×512) e ``assets/icon.ico`` (16…256 px),
ritagliando i margini trasparenti dall'immagine sorgente centrata.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"


def main() -> int:
    from PIL import Image

    source = ASSETS / "fumettostudio_icona_strumenti_centro.png"
    if not source.is_file():
        raise FileNotFoundError(f"Immagine sorgente non trovata: {source}")
    with Image.open(source) as image:
        image = image.convert("RGBA")
        bounds = image.getbbox()
        if bounds is None:
            raise ValueError(f"L'immagine sorgente è completamente trasparente: {source}")
        icon = image.crop(bounds)
        side = max(icon.size)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.alpha_composite(icon, ((side - icon.width) // 2, (side - icon.height) // 2))
        big = square.resize((512, 512), Image.Resampling.LANCZOS)

    png = ASSETS / "icon.png"
    ico = ASSETS / "icon.ico"
    big.save(png, format="PNG")
    big.save(
        ico,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"scritti {png.name} e {ico.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
