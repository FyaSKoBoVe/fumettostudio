from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings

from models.document import ComicDocument
from ui.main_window import MainWindow
from ui.project_dialogs import project_dialog_directory, remember_project_path


class TestProjectDialogPaths(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.settings = QSettings(
            str(Path(self.temp_dir.name) / "settings.ini"),
            QSettings.Format.IniFormat,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_default_project_directory_is_home(self) -> None:
        self.assertEqual(project_dialog_directory(self.settings), str(Path.home()))

    def test_remembers_and_reuses_last_opened_project_directory(self) -> None:
        project_dir = Path(self.temp_dir.name) / "progetti"
        project_dir.mkdir()
        path = project_dir / "fumetto.fum"

        remember_project_path(str(path), self.settings)

        self.assertEqual(project_dialog_directory(self.settings), str(project_dir))
        self.settings.sync()
        restored_settings = QSettings(
            self.settings.fileName(),
            QSettings.Format.IniFormat,
        )
        self.assertEqual(project_dialog_directory(restored_settings), str(project_dir))

    def test_missing_last_project_directory_falls_back_to_home(self) -> None:
        self.settings.setValue(
            "project/last_directory",
            str(Path(self.temp_dir.name) / "rimossa"),
        )

        self.assertEqual(project_dialog_directory(self.settings), str(Path.home()))


class TestOpenProjectDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_open_project_uses_and_remembers_dialog_directory(self) -> None:
        window = MainWindow()
        selected_path = str(Path.home() / "fumetto.fum")
        try:
            with (
                patch("ui.main_window.project_dialog_directory", return_value="/home/test/progetti"),
                patch(
                    "ui.main_window.QFileDialog.getOpenFileName",
                    return_value=(selected_path, ""),
                ) as choose_path,
                patch("ui.main_window.load_project", return_value=ComicDocument()) as load_project,
                patch("ui.main_window.remember_project_path") as remember_path,
            ):
                window.open_project()

            self.assertEqual(choose_path.call_args.args[2], "/home/test/progetti")
            load_project.assert_called_once_with(selected_path)
            remember_path.assert_called_once_with(selected_path)
        finally:
            window._dirty = False
            window.close()


if __name__ == "__main__":
    unittest.main()
