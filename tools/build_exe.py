"""Crea l'eseguibile dell'applicazione con PyInstaller (Windows, macOS, Linux).

Uso::

    python tools/build_exe.py                # build "onedir" (consigliata)
    python tools/build_exe.py --onefile      # singolo eseguibile (avvio più lento)
    python tools/build_exe.py --clean        # rimuove build/ e dist/ prima

Prerequisiti::

    pip install pyinstaller

Il risultato finisce in ``dist/FumettoStudio/`` (onedir) oppure
``dist/FumettoStudio.exe`` / ``dist/FumettoStudio`` (onefile), con la cartella
``assets`` (font, ICC, icona) accanto all'eseguibile: l'app cerca ``assets``
sia accanto all'eseguibile sia nel bundle ``_MEIPASS``.

Note:
* Su macOS per un'applicazione doppio-clic usare ``--windowed --name FumettoStudio``
  (PyInstaller crea un ``.app``); lo script lo fa già con ``--onefile`` disattivato.
* Su Windows l'icona dell'eseguibile è ``assets/icon.ico``.
* Su Linux non serve nulla di speciale, ma Qt richiede le librerie xcb del sistema.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "FumettoStudio"
ENTRY = ROOT / "main.py"
ICON_ICO = ROOT / "assets" / "icon.ico"
ICON_PNG = ROOT / "assets" / "icon.png"


def ensure_icon() -> None:
    """Genera l'icona se manca (tools/make_icon.py)."""
    if ICON_PNG.exists() and ICON_ICO.exists():
        return
    print("• icona mancante: la genero con tools/make_icon.py")
    subprocess.run([sys.executable, str(ROOT / "tools" / "make_icon.py")], check=True, cwd=ROOT)


def check_pyinstaller() -> None:
    """Verifica che PyInstaller sia installato, con messaggio chiaro."""
    try:
        import PyInstaller  # noqa: F401
    except ImportError as exc:
        print("PyInstaller non è installato. Esegui:\n\n    pip install pyinstaller\n")
        raise SystemExit(2) from exc


def build(onefile: bool = False, clean: bool = False, console: bool = False) -> Path:
    """Esegue la build e restituisce il percorso dell'eseguibile prodotto."""
    ensure_icon()
    check_pyinstaller()
    if clean:
        for folder in ("build", "dist"):
            target = ROOT / folder
            if target.exists():
                print(f"• rimuovo {folder}/")
                shutil.rmtree(target)

    separator = ";" if os.name == "nt" else ":"
    add_data = [
        f"{ROOT / 'assets' / 'fonts'}{separator}assets/fonts",
        f"{ICON_PNG}{separator}assets",
        f"{ROOT / 'assets' / 'checkbox-check.svg'}{separator}assets",
        f"{ROOT / 'assets' / 'stickers'}{separator}assets/stickers",
        f"{ROOT / 'core' / 'builtin_templates.json'}{separator}core",
        f"{ROOT / 'ui' / 'translations'}{separator}ui/translations",
        f"{ROOT / 'docs' / 'MANUALE.md'}{separator}docs",
        f"{ROOT / 'docs' / 'MANUAL_EN.md'}{separator}docs",
    ]
    icc = ROOT / "assets" / "icc"
    if icc.exists():
        add_data.append(f"{icc}{separator}assets/icc")

    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--name",
        APP_NAME,
        "--clean" if clean else "--log-level=WARN",
        "--windowed" if not console else "--console",
        # moduli che PyInstaller non vede (import dinamici)
        "--hidden-import=effects.engine",
        "--hidden-import=ui.render_worker",
        "--hidden-import=ui.workers",
        "--collect-submodules=PySide6",
        "--exclude-module=tkinter",
        "--exclude-module=matplotlib",
    ]
    for entry in add_data:
        args += ["--add-data", entry]
    icon = ICON_ICO if os.name == "nt" and ICON_ICO.exists() else ICON_PNG
    if icon.exists():
        args += ["--icon", str(icon)]
    if onefile:
        args.append("--onefile")
    args.append(str(ENTRY))

    print("• PyInstaller:", " ".join(args[3:]))
    subprocess.run(args, check=True, cwd=ROOT)

    if onefile:
        exe = ROOT / "dist" / (f"{APP_NAME}.exe" if os.name == "nt" else APP_NAME)
    elif sys.platform == "darwin":
        exe = ROOT / "dist" / f"{APP_NAME}.app"
    else:
        exe = ROOT / "dist" / APP_NAME / (f"{APP_NAME}.exe" if os.name == "nt" else APP_NAME)
    print(f"\n[OK] Build completata: {exe}")
    return exe


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crea l'eseguibile di Fumetto Studio")
    parser.add_argument("--onefile", action="store_true", help="eseguibile singolo (avvio più lento)")
    parser.add_argument("--clean", action="store_true", help="pulisce build/ e dist/ prima")
    parser.add_argument("--console", action="store_true", help="tiene la console visibile (debug)")
    parser.add_argument("--check", action="store_true", help="controlla solo i prerequisiti")
    opts = parser.parse_args(argv)
    if opts.check:
        check_pyinstaller()
        ensure_icon()
        print("[OK] prerequisiti ok")
        return 0
    build(onefile=opts.onefile, clean=opts.clean, console=opts.console)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
