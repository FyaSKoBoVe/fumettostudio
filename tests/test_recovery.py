from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from models.document import ComicDocument
from ui.recovery import RecoveryError, clear_recovery, load_recovery, save_recovery


class TestDocumentRecovery(unittest.TestCase):
    def test_round_trip_preserves_document_and_original_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            recovery_path = Path(temp_dir) / "data" / "recovery.json"
            doc = ComicDocument(title="Tavola recuperata", author="Massimo")
            doc.path = str(Path(temp_dir) / "original.fum")

            save_recovery(doc, recovery_path)
            restored = load_recovery(recovery_path)

            self.assertEqual(restored.title, doc.title)
            self.assertEqual(restored.author, doc.author)
            self.assertEqual(restored.path, doc.path)
            self.assertEqual(doc.path, str(Path(temp_dir) / "original.fum"))

    def test_corrupt_file_raises_recovery_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            recovery_path = Path(temp_dir) / "recovery.json"
            recovery_path.write_text("{", encoding="utf-8")

            with self.assertRaises(RecoveryError):
                load_recovery(recovery_path)

    def test_clear_removes_file_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            recovery_path = Path(temp_dir) / "recovery.json"
            save_recovery(ComicDocument(), recovery_path)

            clear_recovery(recovery_path)
            clear_recovery(recovery_path)

            self.assertFalse(recovery_path.exists())


if __name__ == "__main__":
    unittest.main()
