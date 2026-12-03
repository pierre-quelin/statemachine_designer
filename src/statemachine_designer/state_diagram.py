from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QStackedLayout, QWidget

from .graphics_items import GraphicsView


class StateDiagram(QWidget):
    """State Diagram widget

    Passive view driven by a DiagramController. This is a stacked widget
    that contains two sub-widgets
    - the GraphicView state diagram itself
    - a read-only text widget that displays an error message when the design is wrong
    """

    def __init__(self, scene, parent=None):
        super(StateDiagram, self).__init__(parent)
        self._main_ly = QStackedLayout(self)
        self._info_wg = QLabel(alignment=Qt.AlignCenter, wordWrap=True)
        self._main_ly.addWidget(self._info_wg)
        self._view_wg = GraphicsView()
        self._main_ly.addWidget(self._view_wg)
        self._view_wg.setScene(scene)

    def show_diagram(self):
        self._main_ly.setCurrentWidget(self._view_wg)

    def show_invalid(self, message):
        self._info_wg.setText(message)
        self._main_ly.setCurrentWidget(self._info_wg)

    def zoom_100(self):
        self._view_wg.resetTransform()

    def zoom_in(self):
        self._view_wg.scale(1.25, 1.25)

    def zoom_out(self):
        self._view_wg.scale(0.75, 0.75)
