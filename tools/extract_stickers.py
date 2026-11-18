"""Estrae i singoli sticker dai fogli PNG conservando la trasparenza."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SHEETS = {
    "ModernComics": (5, 13),
    "BronzeAge": (5, 11),
    "SilverAge": (4, 9),
    "SteamPunk": (6, 8),
}


def _runs(mask: list[bool]) -> list[tuple[int, int]]:
    ranges = []
    start = None
    for index, active in enumerate(mask):
        if active and start is None:
            start = index
        elif not active and start is not None:
            ranges.append((start, index - 1))
            start = None
    if start is not None:
        ranges.append((start, len(mask) - 1))
    return ranges


def _crop_bounds(image: Image.Image, bounds: tuple[int, int, int, int], padding: int = 3) -> Image.Image:
    crop = image.crop(bounds)
    alpha_bounds = crop.getchannel("A").getbbox()
    if alpha_bounds is None:
        raise ValueError(f"Nessuno sticker nel riquadro {bounds}")
    left, top, right, bottom = alpha_bounds
    left = max(0, left - padding)
    top = max(0, top - padding)
    right = min(crop.width, right + padding)
    bottom = min(crop.height, bottom + padding)
    return crop.crop((left, top, right, bottom))


def extract_sheet(name: str, columns: int, rows: int) -> int:
    source = ROOT / "assets" / "stickers" / "sheets" / f"{name}.png"
    image = Image.open(source).convert("RGBA")
    width, height = image.size
    output = ROOT / "assets" / "stickers" / name
    output.mkdir(parents=True, exist_ok=True)
    for stale in output.glob("*.png"):
        stale.unlink()

    count = 0
    for column in range(columns):
        x0 = round(column * width / columns)
        x1 = round((column + 1) * width / columns)
        if name == "SteamPunk":
            row_ranges = [
                (round(row * height / rows), round((row + 1) * height / rows) - 1)
                for row in range(rows)
            ]
        else:
            alpha = image.getchannel("A").crop((x0, 0, x1, height))
            alpha_data = alpha.tobytes()
            projection = [
                sum(value > 32 for value in alpha_data[row * (x1 - x0) : (row + 1) * (x1 - x0)])
                for row in range(height)
            ]
            row_ranges = [
                (start, end)
                for start, end in _runs([value > 15 for value in projection])
                if end - start >= 15
            ]
            if len(row_ranges) != rows:
                raise ValueError(
                    f"{name}, colonna {column + 1}: trovate {len(row_ranges)} righe, attese {rows}"
                )

        for row, (y0, y1) in enumerate(row_ranges):
            vertical_padding = 3 if name == "SteamPunk" else 4
            bounds = (
                max(x0 + 2, x0),
                max(0, y0 - vertical_padding),
                min(x1 - 2, width),
                min(height, y1 + vertical_padding + 1),
            )
            sticker = _crop_bounds(image, bounds)
            sticker.save(output / f"{row + 1:02d}-{column + 1:02d}.png")
            count += 1
    return count


def main() -> None:
    total = 0
    for name, (columns, rows) in SHEETS.items():
        count = extract_sheet(name, columns, rows)
        expected = columns * rows
        if count != expected:
            raise RuntimeError(f"{name}: estratti {count} sticker, attesi {expected}")
        print(f"{name}: {count} sticker")
        total += count
    print(f"Totale: {total} sticker")


if __name__ == "__main__":
    main()
