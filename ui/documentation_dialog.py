"""Finestra di consultazione della documentazione e del manuale utente.

Carica il file ``docs/MANUALE.md`` e lo mostra formattato con supporto Markdown,
ricerca interattiva nel testo e opzione per aprire il file nel visualizzatore
di sistema.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QKeySequence, QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)


def _app_root() -> Path:
    """Cartella dell'applicazione (anche congelata con PyInstaller)."""
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def manual_path() -> Path:
    """Percorso del file MANUALE.md."""
    root = _app_root()
    p = root / "docs" / "MANUALE.md"
    if p.exists():
        return p
    # Fallback se non trovato nella root
    alt = Path(__file__).resolve().parent.parent / "docs" / "MANUALE.md"
    return alt


class DocumentationDialog(QDialog):
    """Finestra di consultazione della documentazione con ricerca e apertura esterna."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Documentazione ed utilizzo — Fumetto Studio")
        self.resize(1000, 750)
        self.setMinimumSize(650, 450)

        icon_path = _app_root() / "assets" / "icon.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Barra superiore: ricerca e pulsanti azione
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        lbl_search = QLabel("Cerca:")
        font_b = lbl_search.font()
        font_b.setBold(True)
        lbl_search.setFont(font_b)
        top_bar.addWidget(lbl_search)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Cerca termine nel manuale (Invio per successivo)…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.returnPressed.connect(self._find_next)
        self.search_edit.textChanged.connect(self._on_search_text_changed)
        top_bar.addWidget(self.search_edit, 3)

        btn_find_next = QPushButton("Trova successivo")
        btn_find_next.setToolTip("Cerca la prossima occorrenza [F3 / Invio]")
        btn_find_next.clicked.connect(self._find_next)
        top_bar.addWidget(btn_find_next)

        top_bar.addSpacing(16)

        btn_open_ext = QPushButton("Apri file esterno")
        btn_open_ext.setToolTip("Apri MANUALE.md con l'applicazione di sistema predefinita")
        btn_open_ext.clicked.connect(self._open_external)
        top_bar.addWidget(btn_open_ext)

        btn_open_folder = QPushButton("Cartella docs")
        btn_open_folder.setToolTip("Mostra la cartella docs nel gestore file")
        btn_open_folder.clicked.connect(self._open_folder)
        top_bar.addWidget(btn_open_folder)

        layout.addLayout(top_bar)

        # Visualizzatore testo Markdown
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        self.browser.setReadOnly(True)
        f = self.browser.font()
        f.setPointSize(11)
        self.browser.setFont(f)
        layout.addWidget(self.browser, 1)

        # Barra inferiore: percorso file e chiusura
        bottom_bar = QHBoxLayout()
        p = manual_path()
        self.lbl_path = QLabel(f"File manuale: {p.name} ({p.parent})")
        self.lbl_path.setStyleSheet("color: #777; font-size: 11px;")
        bottom_bar.addWidget(self.lbl_path)
        bottom_bar.addStretch(1)

        btn_close = QPushButton("Chiudi")
        btn_close.clicked.connect(self.accept)
        bottom_bar.addWidget(btn_close)

        layout.addLayout(bottom_bar)

        self._load_manual()

    def _load_manual(self) -> None:
        """Carica il file MANUALE.md e lo converte in Markdown formattato."""
        p = manual_path()
        if p.exists():
            try:
                content = p.read_text(encoding="utf-8")
                self.browser.setMarkdown(content)
                self.browser.moveCursor(QTextCursor.Start)
                return
            except Exception as exc:
                self.browser.setPlainText(f"Impossibile leggere il file di documentazione {p}:\n{exc}")
        else:
            self.browser.setPlainText(
                f"File di documentazione non trovato nel percorso previsto:\n{p}\n\n"
                "Verifica la presenza di docs/MANUALE.md."
            )

    def _on_search_text_changed(self, text: str) -> None:
        if not text.strip():
            return
        # Riavvia la ricerca dall'inizio
        self.browser.moveCursor(QTextCursor.Start)
        self._find_next()

    def _find_next(self) -> None:
        term = self.search_edit.text().strip()
        if not term:
            return
        found = self.browser.find(term)
        if not found:
            # Ricomincia dall'inizio
            self.browser.moveCursor(QTextCursor.Start)
            if not self.browser.find(term):
                # Nessun risultato trovato
                pass

    def _open_external(self) -> None:
        p = manual_path()
        if p.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
        else:
            QMessageBox.warning(self, "Documentazione", f"File non trovato: {p}")

    def _open_folder(self) -> None:
        p = manual_path()
        folder = p.parent if p.exists() else _app_root()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
