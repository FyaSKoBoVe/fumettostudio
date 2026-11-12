from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QSettings

from ui.export_dialogs import export_dialog_path, remember_export_path


class TestExportDialogPaths(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.settings = QSettings(
            str(Path(self.temp_dir.name) / "settings.ini"),
            QSettings.Format.IniFormat,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_usa_e_persisti_l_ultima_cartella_di_esportazione(self) -> None:
        output_dir = Path(self.temp_dir.name) / "output"
        output_dir.mkdir()
        destination = output_dir / "pagina.png"

        remember_export_path(str(destination), self.settings)

        self.assertEqual(export_dialog_path("fumetto.pdf", self.settings), str(output_dir / "fumetto.pdf"))
        self.settings.sync()
        reloaded = QSettings(self.settings.fileName(), QSettings.Format.IniFormat)
        self.assertEqual(export_dialog_path("pagina.png", reloaded), str(destination))

    def test_cartella_non_disponibile_ricade_su_home(self) -> None:
        self.settings.setValue("export/last_directory", str(Path(self.temp_dir.name) / "rimossa"))

        self.assertEqual(export_dialog_path("pagina.png", self.settings), str(Path.home() / "pagina.png"))


if __name__ == "__main__":
    unittest.main()
