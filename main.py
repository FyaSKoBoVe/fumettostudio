"""Punto di ingresso dell'applicazione Fumetto Studio.

Uso::

    python main.py                     # nuovo fumetto
    python main.py progetto.fum        # apre un progetto
    python main.py --rendering-test    # test headless (senza schermo)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _app_root() -> Path:
    """Cartella dell'applicazione (funziona anche dentro l'eseguibile PyInstaller).

    * in sviluppo: la cartella che contiene ``main.py``;
    * nel bundle ``--onefile``: la cartella temporanea ``_MEIPASS``;
    * nell'eseguibile ``onedir``: la cartella dell'eseguibile.
    """
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


ROOT = _app_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# La GUI deve poter partire anche su macchine senza accelerazione GPU.
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")


def main(argv: list[str] | None = None) -> int:
    """Avvia l'applicazione."""
    argv = list(sys.argv if argv is None else argv)
    if "--rendering-test" in argv:
        from tools.rendering_test import run

        return run()

    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication, QMessageBox

    from core.fonts import apply_ui_font, missing_font_files, register_qt_fonts
    from models.document import ComicDocument
    from ui.main_window import MainWindow
    from ui.recovery import RecoveryError, clear_recovery, load_recovery

    app = QApplication(argv)
    app.setApplicationName("Fumetto Studio")
    app.setOrganizationName("FumettoStudio")
    app.setStyle("Fusion")

    from ui.i18n import setup_language

    setup_language(app)

    # Icona principale dell'app, derivata dall'immagine fornita.
    icon_path = ROOT / "assets" / "icon.png"
    if icon_path.exists():
        from PySide6.QtGui import QIcon

        app.setWindowIcon(QIcon(str(icon_path)))

    # Registra i font inclusi e usa Noto Sans per tutta l'interfaccia.
    register_qt_fonts()
    if not apply_ui_font(app):
        print("[font] Noto Sans non disponibile: verrà usato il font di sistema")
    missing = missing_font_files()
    if missing:
        print(
            f"[font] mancanti in assets/fonts: {', '.join(missing[:6])}"
            f"{'…' if len(missing) > 6 else ''} — esegui tools/download_fonts.py"
        )

    files = [a for a in argv[1:] if not a.startswith("-")]
    doc = None
    if files:
        try:
            from export.project_io import load_project

            doc = load_project(files[0])
        except Exception as exc:  # pragma: no cover
            print(f"[progetto] impossibile aprire {files[0]}: {exc}")

    recovery_path = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    recovery_path /= "recovery.json"
    recovered = False
    if doc is None and not files and recovery_path.exists():
        reply = QMessageBox.question(
            None,
            "Recupero lavoro",
            "È stato trovato un lavoro non salvato dalla sessione precedente. Vuoi recuperarlo?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if reply == QMessageBox.Yes:
            try:
                doc = load_recovery(recovery_path)
                recovered = True
            except RecoveryError as exc:
                QMessageBox.warning(
                    None,
                    "Recupero non riuscito",
                    f"Il lavoro di recupero non può essere aperto:\n{exc}",
                )
        else:
            try:
                clear_recovery(recovery_path)
            except OSError as exc:
                print(f"[recupero] impossibile eliminare la copia precedente: {exc}")

    window = MainWindow(doc or ComicDocument(), recovery_path=recovery_path, recovered=recovered)
    if doc is not None:
        window.controller.load_page(0)
        window.pages_panel.refresh()
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
