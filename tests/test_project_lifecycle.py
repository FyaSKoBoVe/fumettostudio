from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from export.project_io import load_project, save_project
from models.document import ComicDocument
from ui.main_window import MainWindow


class _PromptButton:
    def __init__(self, standard_button) -> None:
        self.standard_button = standard_button
        self.text = ""

    def setText(self, text) -> None:
        self.text = text


class _Prompt:
    Warning = QMessageBox.Icon.Warning
    Save = QMessageBox.StandardButton.Save
    Discard = QMessageBox.StandardButton.Discard
    Cancel = QMessageBox.StandardButton.Cancel
    choice = QMessageBox.Discard
    last = None

    def __init__(self, *_args) -> None:
        self._clicked = None
        self._buttons = {}
        type(self).last = self

    def setIcon(self, _icon) -> None:
        pass

    def setWindowTitle(self, _title) -> None:
        pass

    def setText(self, _text) -> None:
        pass

    def addButton(self, button) -> object:
        proxy = _PromptButton(button)
        self._buttons[button] = proxy
        return proxy

    def setDefaultButton(self, _button) -> None:
        pass

    def exec(self) -> None:
        self._clicked = self._buttons.get(self.choice, self.choice)

    def clickedButton(self):
        if isinstance(self._clicked, _PromptButton):
            return _PromptButton(self._clicked.standard_button)
        return self._clicked

    @staticmethod
    def standardButton(button):
        return button.standard_button if isinstance(button, _PromptButton) else button


class TestProjectLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.window = MainWindow()

    def tearDown(self) -> None:
        self.window._dirty = False
        self.window.close()

    def test_document_unchanged_after_noop_notification_does_not_prompt(self) -> None:
        self.window.controller.document_changed.emit()
        self.assertFalse(self.window._dirty)

        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "altro-progetto.fum")
            save_project(ComicDocument(), path)
            with (
                patch("ui.main_window.QMessageBox") as message_box,
                patch("ui.main_window.QFileDialog.getOpenFileName", return_value=(path, "")),
            ):
                self.window.new_document()
                self.window.close_project()
                self.window.open_project()
                close_event = QCloseEvent()
                self.window.closeEvent(close_event)
                self.assertTrue(close_event.isAccepted())

        message_box.assert_not_called()
        self.assertFalse(self.window._dirty)

    def test_undoing_back_to_saved_document_clears_dirty_state(self) -> None:
        title = self.window.doc.pages[0].title
        original_text = title.text
        self.window.controller.set_property(title, "text", "Titolo temporaneo")
        self.assertTrue(self.window._dirty)

        self.window.controller.undo.undo()

        self.assertEqual(title.text, original_text)
        self.assertFalse(self.window._dirty)

    def test_unsaved_changes_buttons_are_in_italian(self) -> None:
        self.window._dirty = True
        _Prompt.choice = QMessageBox.Discard
        with patch("ui.main_window.QMessageBox", _Prompt):
            self.window._confirm_save_changes("chiudere il progetto")

        labels = {button.text for button in _Prompt.last._buttons.values()}
        self.assertEqual(labels, {"Salva", "Scarta", "Annulla"})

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

    def test_save_from_unsaved_prompt_opens_widget_save_dialog_for_new_document(self) -> None:
        self.window._dirty = True
        _Prompt.choice = QMessageBox.Save
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "nuovo.fum")
            dialog_instances = []

            def accept_save_dialog(dialog) -> int:
                dialog_instances.append(dialog)
                return QDialog.DialogCode.Accepted

            with (
                patch("ui.main_window.QMessageBox", _Prompt),
                patch(
                    "ui.main_window.QFileDialog.exec",
                    new=accept_save_dialog,
                ),
                patch(
                    "ui.main_window.QFileDialog.selectedFiles",
                    return_value=[path],
                ),
                patch.object(self.window, "_show_save_success") as show_success,
            ):
                saved = self.window._confirm_save_changes("chiudere il progetto")

            self.assertTrue(saved)
            self.assertEqual(self.window.doc.path, path)
            self.assertTrue(Path(path).exists())
            self.assertFalse(self.window._dirty)
            dialog = dialog_instances[0]
            self.assertEqual(dialog.acceptMode(), QFileDialog.AcceptMode.AcceptSave)
            self.assertEqual(dialog.fileMode(), QFileDialog.FileMode.AnyFile)
            self.assertEqual(dialog.defaultSuffix(), "fum")
            self.assertTrue(dialog.testOption(QFileDialog.Option.DontUseNativeDialog))
            show_success.assert_called_once_with()

    def test_new_document_action_saves_current_document_before_starting_new_one(self) -> None:
        original = self.window.doc
        self.window.controller.set_property(
            self.window.doc.pages[0].title,
            "text",
            "Titolo modificato",
        )
        _Prompt.choice = QMessageBox.Save
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "prima-del-nuovo.fum")
            with (
                patch("ui.main_window.QMessageBox", _Prompt),
                patch(
                    "ui.main_window.QFileDialog.exec",
                    return_value=QDialog.DialogCode.Accepted,
                ),
                patch("ui.main_window.QFileDialog.selectedFiles", return_value=[path]),
                patch.object(self.window, "_show_save_success") as show_success,
            ):
                self.window.act_new.trigger()

            self.assertTrue(Path(path).exists())
            self.assertEqual(load_project(path).pages[0].title.text, "Titolo modificato")
            self.assertIsNot(self.window.doc, original)
            self.assertEqual(self.window.doc.path, "")
            self.assertFalse(self.window._dirty)
            show_success.assert_called_once_with()

    def test_new_document_action_overwrites_previously_saved_project(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "gia-salvato.fum")
            save_project(self.window.doc, path)
            self.window.controller.set_property(
                self.window.doc.pages[0].title,
                "text",
                "Modifica da salvare",
            )
            _Prompt.choice = QMessageBox.Save

            with (
                patch("ui.main_window.QMessageBox", _Prompt),
                patch("ui.main_window.QFileDialog.exec") as save_dialog,
                patch.object(self.window, "_show_save_success") as show_success,
            ):
                self.window.act_new.trigger()

            self.assertEqual(
                load_project(path).pages[0].title.text,
                "Modifica da salvare",
            )
            self.assertEqual(self.window.doc.path, "")
            self.assertFalse(self.window._dirty)
            save_dialog.assert_not_called()
            show_success.assert_called_once_with()

    def test_save_from_unsaved_prompt_overwrites_existing_project_without_dialog(self) -> None:
        _Prompt.choice = QMessageBox.Save
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "esistente.fum")
            save_project(self.window.doc, path)
            self.window.doc.title = "Titolo aggiornato"
            self.window._dirty = True

            with (
                patch("ui.main_window.QMessageBox", _Prompt),
                patch("ui.main_window.QFileDialog.getSaveFileName") as save_dialog,
                patch.object(self.window, "_show_save_success") as show_success,
            ):
                saved = self.window._confirm_save_changes("chiudere il progetto")

            self.assertTrue(saved)
            self.assertEqual(self.window.doc.path, path)
            self.assertEqual(load_project(path).title, "Titolo aggiornato")
            self.assertFalse(self.window._dirty)
            save_dialog.assert_not_called()
            show_success.assert_called_once_with()

    def test_save_success_message_is_auto_closed_after_two_seconds(self) -> None:
        scheduled = []
        exec_calls = []

        def capture_single_shot(delay, callback, *args) -> None:
            scheduled.append((delay, callback, args))

        def accept_message(message) -> int:
            exec_calls.append(message)
            return QDialog.DialogCode.Accepted

        with (
            patch("ui.main_window.QTimer.singleShot", side_effect=capture_single_shot),
            patch("ui.main_window.QMessageBox.exec", new=accept_message),
        ):
            self.window._show_save_success()

        self.assertEqual(len(scheduled), 1)
        self.assertEqual(scheduled[0][0], 2000)
        self.assertEqual(len(exec_calls), 1)
        self.assertEqual(exec_calls[0].windowTitle(), "Salvataggio completato")
        scheduled[0][1](*scheduled[0][2])
        self.assertFalse(exec_calls[0].isVisible())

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

    def test_open_project_clears_custom_guides_left_by_previous_document(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "altro-progetto.fum")
            save_project(ComicDocument(), path)
            self.window.controller.scene.add_guide("v", 42)
            self.window.controller.scene.add_guide("o", 88)
            self.assertEqual(self.window.controller.scene.guides_x, [42])
            self.assertEqual(self.window.controller.scene.guides_y, [88])

            with patch(
                "ui.main_window.QFileDialog.getOpenFileName",
                return_value=(path, ""),
            ):
                self.window.open_project()

            self.assertEqual(self.window.controller.scene.guides_x, [])
            self.assertEqual(self.window.controller.scene.guides_y, [])
            self.assertIs(self.window.controller.scene.doc, self.window.doc)


if __name__ == "__main__":
    unittest.main()
