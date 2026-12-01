from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from models.document import ComicDocument
from ui.i18n import current_language, set_language, set_localized_value, setup_language, translate
from ui.main_window import MainWindow


class _MemorySettings:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def value(self, key: str, default: str, *, type=str) -> str:
        return self.values.get(key, default)

    def setValue(self, key: str, value: str) -> None:
        self.values[key] = value

    def sync(self) -> None:
        pass


class TestInternationalization(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.settings = _MemorySettings()
        self.assertEqual(setup_language(self.app, self.settings), "it")

    def tearDown(self) -> None:
        set_language("it", persist=False)

    def test_language_setting_defaults_to_italian_and_persists(self) -> None:
        self.assertEqual(current_language(), "it")
        set_language("en")
        self.assertEqual(self.settings.values["ui/language"], "en")
        self.assertEqual(setup_language(self.app, self.settings), "en")

    def test_switching_language_translates_ui_but_not_document_content(self) -> None:
        window = QMainWindow()
        body = QWidget(window)
        layout = QVBoxLayout(body)
        heading = QLabel("Proprietà")
        button = QPushButton("Salva progetto")
        content = QLineEdit()
        content.setText("Salva progetto")
        combo = QComboBox()
        combo.setProperty("i18nTranslateItems", True)
        combo.addItem("A colori", "color")
        layout.addWidget(heading)
        layout.addWidget(button)
        layout.addWidget(content)
        layout.addWidget(combo)
        window.setCentralWidget(body)

        set_language("en")
        self.assertEqual(heading.text(), "Properties")
        self.assertEqual(button.text(), "Save project")
        self.assertEqual(content.text(), "Salva progetto")
        self.assertEqual(combo.currentText(), "Color")
        self.assertEqual(combo.currentData(), "color")

        set_language("it")
        self.assertEqual(heading.text(), "Proprietà")
        self.assertEqual(button.text(), "Salva progetto")
        self.assertEqual(content.text(), "Salva progetto")
        self.assertEqual(combo.currentText(), "A colori")
        self.assertEqual(combo.currentData(), "color")
        window.close()

    def test_dynamic_strings_can_be_retranslated_after_a_switch(self) -> None:
        label = QLabel()
        set_localized_value(label, "text", "Pagina 2", label.setText)
        self.assertEqual(label.text(), "Pagina 2")
        set_language("en")
        self.assertEqual(label.text(), "Page 2")
        set_language("it")
        self.assertEqual(label.text(), "Pagina 2")

    def test_unknown_text_is_left_unchanged(self) -> None:
        self.assertEqual(translate("A user's custom comic title", "en"), "A user's custom comic title")

    def test_dialog_messages_and_standard_buttons_follow_selected_language(self) -> None:
        message = QMessageBox(
            QMessageBox.Warning,
            "Immagine non valida",
            "Impossibile caricare l'immagine:\ncover.png",
            QMessageBox.Yes | QMessageBox.No,
        )
        set_language("en")
        message.show()
        self.app.processEvents()
        self.assertEqual(message.windowTitle(), "Invalid image")
        self.assertEqual(message.text(), "Could not load image:\ncover.png")
        self.assertEqual(message.button(QMessageBox.Yes).text(), "Yes")
        self.assertEqual(message.button(QMessageBox.No).text(), "No")
        message.close()

    def test_main_window_localizes_actions_panels_and_status_without_editing_document(self) -> None:
        document = ComicDocument(title="Proprietà")
        window = MainWindow(document)
        try:
            window._status("Stampa inviata alla stampante.")
            set_language("en")
            self.assertEqual(window.act_new.text(), "New comic")
            self.assertEqual(window.right_panel_tabs.tabText(0), "Properties")
            self.assertEqual(window.lbl_info.text(), "Print job sent to the printer.")
            self.assertEqual(document.title, "Proprietà")

            set_language("it")
            self.assertEqual(window.act_new.text(), "Nuovo fumetto")
            self.assertEqual(window.right_panel_tabs.tabText(0), "Proprietà")
            self.assertEqual(window.lbl_info.text(), "Stampa inviata alla stampante.")
            self.assertEqual(document.title, "Proprietà")
        finally:
            window._dirty = False
            window.close()

    def test_documentation_dialog_uses_manual_matching_selected_language(self) -> None:
        from ui.documentation_dialog import DocumentationDialog, manual_path

        set_language("en")
        self.assertEqual(manual_path().name, "MANUAL_EN.md")
        english_dialog = DocumentationDialog()
        english_dialog.show()
        self.app.processEvents()
        self.assertEqual(english_dialog.windowTitle(), "Documentation and usage — Fumetto Studio")
        self.assertEqual(english_dialog.search_edit.placeholderText(), "Search the manual (Enter for next)…")
        self.assertIn("Fumetto Studio User Manual", english_dialog.browser.toPlainText())
        self.assertIn("Quick start", english_dialog.browser.toPlainText())
        english_dialog.close()

        set_language("it")
        self.assertEqual(manual_path().name, "MANUALE.md")
        italian_dialog = DocumentationDialog()
        italian_dialog.show()
        self.app.processEvents()
        self.assertIn("Manuale di Fumetto Studio", italian_dialog.browser.toPlainText())
        italian_dialog.close()


if __name__ == "__main__":
    unittest.main()
