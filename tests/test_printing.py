from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtGui import QPageLayout
from PySide6.QtPrintSupport import QPrinter

from export.pdf_export import PdfOptions
from models.document import ComicDocument, Page
from ui import printing


class _FakePrinter:
    HighResolution = QPrinter.HighResolution
    PageRange = QPrinter.PageRange
    CurrentPage = QPrinter.CurrentPage
    AllPages = QPrinter.AllPages
    FirstPageFirst = QPrinter.FirstPageFirst
    LastPageFirst = QPrinter.LastPageFirst

    def __init__(self, _mode) -> None:
        self.layout = None
        self.accept_layout = True
        self.range = QPrinter.AllPages
        self.first = 1
        self.last = 0
        self.order = QPrinter.FirstPageFirst
        self.new_pages = 0

    def setResolution(self, _dpi) -> None:
        pass

    def setDocName(self, _name) -> None:
        pass

    def setPageLayout(self, layout) -> bool:
        self.layout = layout
        return self.accept_layout

    def pageLayout(self):
        """Return a mock page layout with default margins."""
        from PySide6.QtCore import QMarginsF
        from PySide6.QtGui import QPageSize, QPageLayout

        class _MockLayout:
            def __init__(self):
                self._margins = QMarginsF(14, 14, 14, 14)

            def margins(self):
                return self._margins

            def fullRect(self, unit):
                from PySide6.QtCore import QRectF
                return QRectF(0, 0, 210, 297)

        return _MockLayout()

    def printRange(self):
        return self.range

    def fromPage(self):
        return self.first

    def toPage(self):
        return self.last

    def pageOrder(self):
        return self.order

    def paperRect(self, _unit):
        from PySide6.QtCore import QRectF

        return QRectF(0, 0, 100, 100)

    def newPage(self) -> bool:
        self.new_pages += 1
        return True


class _FakeDialog:
    Accepted = 1
    Rejected = 0
    result = Accepted

    def __init__(self, printer, _parent) -> None:
        self.printer = printer

    def setWindowTitle(self, _title) -> None:
        pass

    def setMinMax(self, _minimum, _maximum) -> None:
        pass

    def setFromTo(self, first, last) -> None:
        self.printer.first = first
        self.printer.last = last
        self.printer.range = QPrinter.PageRange

    def setPrintRange(self, value) -> None:
        self.printer.range = value

    def exec(self):
        return self.result


class _FakePainter:
    def begin(self, _printer) -> bool:
        return True

    def drawImage(self, *_args) -> None:
        pass

    def end(self) -> None:
        pass


class TestPrinting(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def _mock_printer(self, dialog_result=_FakeDialog.Accepted):
        printer = _FakePrinter(QPrinter.HighResolution)
        _FakeDialog.result = dialog_result
        return printer

    def test_landscape_layout_keeps_page_dimensions(self) -> None:
        printer = self._mock_printer()
        page = Page()
        page.settings.orientation = "landscape"

        printing._configure_page(printer, page, PdfOptions(include_bleed=False, crop_marks=False))

        size = printer.layout.fullRect(QPageLayout.Millimeter).size()
        self.assertGreater(size.width(), size.height())

    def test_print_dialog_cancel_does_not_render(self) -> None:
        doc = ComicDocument()
        printer = self._mock_printer(_FakeDialog.Rejected)
        with (
            patch.object(printing, "QPrinter", return_value=printer),
            patch.object(printing, "QPrintDialog", _FakeDialog),
            patch.object(printing, "render_page") as render,
        ):
            self.assertFalse(printing.print_document(doc))
        render.assert_not_called()

    def test_rejected_page_format_is_reported(self) -> None:
        doc = ComicDocument()
        printer = self._mock_printer()
        printer.accept_layout = False
        with (
            patch.object(printing, "QPrinter", return_value=printer),
            patch.object(printing, "QPrintDialog", _FakeDialog),
            patch.object(printing, "QPainter", _FakePainter),
        ):
            with self.assertRaisesRegex(RuntimeError, "non accetta il formato"):
                printing.print_document(doc)

    def test_prints_all_pages_and_creates_new_page(self) -> None:
        doc = ComicDocument()
        doc.pages.append(Page(name="Pagina 2"))
        printer = self._mock_printer()
        rendered = type("Rendered", (), {"image": object()})()
        with (
            patch.object(printing, "QPrinter", return_value=printer),
            patch.object(printing, "QPrintDialog", _FakeDialog),
            patch.object(printing, "QPainter", _FakePainter),
            patch.object(printing, "render_page", return_value=rendered) as render,
            patch.object(printing, "_draw_page") as draw,
        ):
            self.assertTrue(printing.print_document(doc, PdfOptions(include_bleed=False, crop_marks=False)))

        self.assertEqual(render.call_count, 2)
        self.assertEqual(draw.call_count, 2)
        self.assertEqual(printer.new_pages, 1)

    def test_page_range_filters_to_requested_document_pages(self) -> None:
        printer = self._mock_printer()
        printer.range = QPrinter.PageRange
        printer.first = 3
        printer.last = 3

        self.assertEqual(printing._requested_indices(printer, [0, 1, 2, 3]), [2])


if __name__ == "__main__":
    unittest.main()
