"""Design model: the .smd text and its latest validation result."""

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QPlainTextDocumentLayout

from .smd_parser import build_from_string

VALIDATE_DEBOUNCE_MS = 400


class DesignModel(QObject):
    """Holds the design document and validates it once per change.

    Views and controllers subscribe to `validated` instead of triggering
    their own validation.
    """
    validated = Signal(object)
    dirtyChanged = Signal(bool)

    def __init__(self, parent=None):
        super(DesignModel, self).__init__(parent)
        self._document = QTextDocument(self)
        # Required for the document to be shared with a QPlainTextEdit
        self._document.setDocumentLayout(QPlainTextDocumentLayout(self._document))
        self._result = None
        self._dirty = False
        self._validate_timer = QTimer(self)
        self._validate_timer.setSingleShot(True)
        self._validate_timer.setInterval(VALIDATE_DEBOUNCE_MS)
        self._validate_timer.timeout.connect(self.validate)
        self._document.contentsChanged.connect(self.set_dirty)
        self._document.contentsChanged.connect(self._validate_timer.start)

    def document(self):
        return self._document

    def text(self):
        return self._document.toPlainText()

    def set_text(self, text):
        self._document.setPlainText(text)

    def validate(self):
        """Validate the design text (JSON + SM) and notify subscribers."""
        self._validate_timer.stop()
        self._result = build_from_string(self.text())
        self.validated.emit(self._result)
        return self._result

    def ensure_validated(self):
        """Validate now if the text changed since the last validation."""
        if self._result is None or self._validate_timer.isActive():
            return self.validate()
        return self._result

    def result(self):
        return self._result

    def sm(self):
        if self._result is not None and self._result.ok:
            return self._result.sm
        return None

    def is_dirty(self):
        return self._dirty

    def set_dirty(self):
        if not self._dirty:
            self._dirty = True
            self.dirtyChanged.emit(True)

    def clear_dirty(self):
        if self._dirty:
            self._dirty = False
            self.dirtyChanged.emit(False)
