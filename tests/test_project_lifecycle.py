from __future__ import annotations

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from models.document import ComicDocument
from ui.main_window import MainWindow


class _Prompt:
    Warning = QMessageBox.Icon.Warning
    Save = QMessageBox.StandardButton.Save
    Discard = QMessageBox.StandardButton.Discard
    Cancel = QMessageBox.StandardButton.Cancel
    choice = QMessageBox.Discard

    def __init__(self, *_args) -> None:
        self._clicked = None

    def setIcon(self, _icon) -> None:
        pass

    def setWindowTitle(self, _title) -> None:
        pass

    def setText(self, _text) -> None:
        pass

    def addButton(self, button) -> object:
        return button

    def setDefaultButton(self, _button) -> None:
        pass

    def exec(self) -> None:
        self._clicked = self.choice

    def clickedButton(self):
        return self._clicked

    @staticmethod
    def standardButton(button):
        return button


class TestProjectLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.window = MainWindow()

    def tearDown(self) -> None:
        self.window._dirty = False
        self.window.close()

    def test_new_document_cancel_keeps_open_document(self) -> None:
        original = self.window.doc
        self.window._dirty = True
        with patch.object(self.window, "_confirm_save_changes", return_value=False):
            self.window.new_document()
        self.assertIs(self.window.doc, original)
        self.assertTrue(self.window._dirty)

    def test_new_document_requires_successful_save_or_discard(self) -> None:
        original = self.window.doc
        self.window._dirty = True
        _Prompt.choice = QMessageBox.Save
        with (
            patch("ui.main_window.QMessageBox", _Prompt),
            patch.object(self.window, "save_project", return_value=False) as save,
        ):
            self.window.new_document()
        save.assert_called_once_with()
        self.assertIs(self.window.doc, original)
        self.assertTrue(self.window._dirty)

        _Prompt.choice = QMessageBox.Discard
        with patch("ui.main_window.QMessageBox", _Prompt):
            self.window.new_document()
        self.assertIsNot(self.window.doc, original)
        self.assertFalse(self.window._dirty)

    def test_close_project_action_is_in_file_menu_and_clears_document(self) -> None:
        file_menu = self.window.menuBar().actions()[0].menu()
        actions = {action.text(): action for action in file_menu.actions()}
        self.assertIn("Chiudi progetto", actions)
        self.assertIs(actions["Chiudi progetto"], self.window.act_close_project)

        original = self.window.doc
        self.window._dirty = True
        _Prompt.choice = QMessageBox.Discard
        with patch("ui.main_window.QMessageBox", _Prompt):
            self.window.close_project()
        self.assertIsNot(self.window.doc, original)
        self.assertFalse(self.window._dirty)


if __name__ == "__main__":
    unittest.main()
