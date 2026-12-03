"""Application controller: design model, diagram controllers and file I/O."""

from PySide6.QtCore import QDir, QFile, QIODevice, QObject, Signal

from .design_model import DesignModel
from .diagram_controller import DiagramController
from .smd_plantuml import (
    PlantUmlDiagramMode,
    emit_plantuml_from_smd_text,
    import_plantuml_to_smd_text,
)
from .smv_reader_writer import SmvReader, SmvWriter

DEFAULT_SMD_TEMPLATE = '''\
{
  "$schema": "foundation-smd-5",
  "machine": "NewMachine",
  "genopt": {
    "namespace": "app",
    "generator": "statemachine-cpp"
  },
  "initial": "Idle",
  "states": [
    {
      "name": "Idle"
    }
  ]
}
'''


class DesignController(QObject):
    """Owns the design model and one DiagramController per view.

    I/O methods return None on success or an error message; user dialogs
    stay in the main window.
    """
    diagramAdded = Signal(object)
    diagramsCleared = Signal()
    currentFileChanged = Signal(str)

    def __init__(self, parent=None):
        super(DesignController, self).__init__(parent)
        self._model = DesignModel(self)
        self._diagrams = []
        self._file_base = ''

    def model(self):
        return self._model

    def diagrams(self):
        return list(self._diagrams)

    def file_base(self):
        return self._file_base

    def _set_file_base(self, file_base):
        self._file_base = file_base
        self.currentFileChanged.emit(file_base)

    def _clear_dirty(self):
        self._model.clear_dirty()
        for ctrl in self._diagrams:
            ctrl.scene().clear_dirty()

    def refresh_all(self):
        for ctrl in self._diagrams:
            ctrl.refresh()

    def reset(self, blank_diagram=False):
        self._clear_diagrams()
        self._model.set_text(DEFAULT_SMD_TEMPLATE)
        if blank_diagram:
            self.new_diagram()
            self._model.validate()
            self.refresh_all()
            self._auto_layout_all()
        self._set_file_base('')
        self._clear_dirty()

    def _clear_diagrams(self):
        old = self._diagrams
        self._diagrams = []
        self.diagramsCleared.emit()
        for ctrl in old:
            self._dispose(ctrl)

    @staticmethod
    def _dispose(ctrl):
        ctrl.view().deleteLater()
        ctrl.deleteLater()

    def new_diagram(self, name=''):
        ctrl = DiagramController(self._model, name, self)
        ctrl.dirty.connect(self._model.set_dirty)
        self._diagrams.append(ctrl)
        self.diagramAdded.emit(ctrl)
        self._model.set_dirty()
        return ctrl

    def remove_diagram(self, ctrl):
        self._diagrams.remove(ctrl)
        self._dispose(ctrl)
        self._model.set_dirty()

    def load_files(self, file_base):
        smd_name = file_base + '.smd'
        smv_name = file_base + '.smv'

        smd_file = QFile(smd_name)
        if not smd_file.open(QIODevice.ReadOnly):
            return 'Cannot open design file %s' % QDir.toNativeSeparators(smd_name)

        # the view file is optional
        smv_file = QFile(smv_name)
        has_view = smv_file.open(QIODevice.ReadOnly)

        self._clear_diagrams()

        error = None
        if has_view:
            if not SmvReader(smv_file).read(self.new_diagram):
                error = ('Error while reading view file %s' %
                         QDir.toNativeSeparators(smv_name))

        if error is None:
            self._model.set_text(bytes(smd_file.readAll()).decode('utf-8'))

        smd_file.close()
        if has_view:
            smv_file.close()

        if error is not None:
            self.reset(True)
            return error

        self._set_file_base(file_base)
        without_view = not self._diagrams
        if without_view:
            self.new_diagram()
        self._model.validate()
        self.refresh_all()
        if without_view:
            self._auto_layout_all()
        self._clear_dirty()
        return None

    def _auto_layout_all(self):
        """Initial layout for diagrams that have no saved view (.smv)."""
        for ctrl in self._diagrams:
            ctrl.auto_layout(undoable=False)

    def save_files(self, file_base):
        smd_name = file_base + '.smd'
        smv_name = file_base + '.smv'

        smd_file = QFile(smd_name)
        if not smd_file.open(QIODevice.WriteOnly):
            return 'Cannot save design to %s' % QDir.toNativeSeparators(smd_name)

        smv_file = QFile(smv_name)
        if not smv_file.open(QIODevice.WriteOnly):
            smd_file.close()
            return 'Cannot save view to %s' % QDir.toNativeSeparators(smv_name)

        errors = []
        if not SmvWriter(smv_file).write(self._diagrams):
            errors.append('Failed to save %s' % smv_name)
        if smd_file.write(self._model.text().encode('utf-8')) < 0:
            errors.append('Failed to save %s' % smd_name)

        smd_file.close()
        smv_file.close()

        self._clear_dirty()
        self._set_file_base(file_base)
        return '\n'.join(errors) or None

    def import_plantuml(self, raw):
        try:
            smd_text = import_plantuml_to_smd_text(raw)
        except Exception as exc:
            return 'Import failed:\n%s' % exc
        self.reset(True)
        self._model.set_text(smd_text)
        self._model.set_dirty()
        self._model.validate()
        self.refresh_all()
        self._auto_layout_all()
        return None

    def export_plantuml(self, path):
        try:
            text = emit_plantuml_from_smd_text(
                self._model.text(),
                mode=PlantUmlDiagramMode.Logical,
            )
        except ValueError as exc:
            return 'Cannot export PlantUML:\n%s' % exc
        out = QFile(path)
        if not out.open(QIODevice.WriteOnly):
            return 'Cannot write %s' % QDir.toNativeSeparators(path)
        out.write(text.encode('utf-8'))
        out.close()
        return None

    def export_mermaid(self, path):
        from .smd_mermaid import emit_mermaid_from_smd_text

        try:
            text = emit_mermaid_from_smd_text(self._model.text())
        except ValueError as exc:
            return 'Cannot export Mermaid:\n%s' % exc
        out = QFile(path)
        if not out.open(QIODevice.WriteOnly):
            return 'Cannot write %s' % QDir.toNativeSeparators(path)
        out.write(text.encode('utf-8'))
        out.close()
        return None
