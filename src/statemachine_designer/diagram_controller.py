"""Controller of one state diagram view."""

import math

from PySide6.QtCore import QMarginsF, QObject, QPointF, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import (QColor, QImage, QPageSize, QPainter, QPdfWriter,
                           QUndoCommand, QUndoStack)
from PySide6.QtSvg import QSvgGenerator

from .graphics_items import *
from .layout_placers import DefaultPlacer, ForceLayoutPlacer
from .state_diagram import StateDiagram
from .theme import Diagram as DiagramColors
from .uml2_state_machine import *

VIEW_UNDO_LIMIT = 50
EXPORT_MARGIN = 10
EXPORT_DPI = 96  # physical size of one scene unit in PDF / SVG / PNG metadata
PNG_SCALE = 2
INVALID_DESIGN_MESSAGE = ('The design description contains some errors '
                          'which must be fixed before the diagram can be displayed')

class ViewSnapshotCommand(QUndoCommand):
    """Restore a full view layout snapshot (vertices + transitions)."""

    def __init__(self, controller, before, after, text='View edit'):
        super(ViewSnapshotCommand, self).__init__(text)
        self._controller = controller
        self._before = before
        self._after = after
        self._virgin = True

    def redo(self):
        if self._virgin:
            # State is already applied when the command is pushed
            self._virgin = False
            return
        self._controller.restore_snapshot(self._after)

    def undo(self):
        self._controller.restore_snapshot(self._before)


class DiagramController(QObject):
    """Keeps one diagram (scene + view) in sync with the design model.

    The controller owns the GraphicsScene (the layout model of this view),
    its undo stack and the passive StateDiagram widget.
    """
    dirty = Signal()

    def __init__(self, model, name='View', parent=None):
        super(DiagramController, self).__init__(parent)
        self._model = model
        self._name = name or 'View'
        # The scene forwards undo gestures to its parent, i.e. this controller
        self._scene = GraphicsScene(self)
        self._scene.dirty.connect(self.dirty)
        self._view = StateDiagram(self._scene)
        self._undo_stack = QUndoStack(self)
        self._undo_stack.setUndoLimit(VIEW_UNDO_LIMIT)
        self._undo_before = None
        self._undo_restoring = False
        self._stale = True
        model.validated.connect(self._on_validated)

    def view(self):
        return self._view

    def scene(self):
        return self._scene

    def undo_stack(self):
        return self._undo_stack

    def name(self):
        return self._name

    def _on_validated(self, result):
        self._stale = True

    def refresh(self, placer=None):
        """Bring the scene up to date with the latest valid design."""
        self._model.ensure_validated()
        if not self._stale:
            return
        self._stale = False
        sm = self._model.sm()
        if sm is None:
            self._view.show_invalid(INVALID_DESIGN_MESSAGE)
            return
        self._sync_scene(sm, placer or DefaultPlacer())
        self._view.show_diagram()
        self._scene.setSceneRect(self._scene.itemsBoundingRect())
        self._undo_stack.clear()
        self._undo_before = None

    # --- undo ---------------------------------------------------------------

    def begin_undo_gesture(self):
        if self._undo_restoring or self._undo_before is not None:
            return
        self._undo_before = self.capture_snapshot()

    def end_undo_gesture(self, text='View edit'):
        if self._undo_restoring or self._undo_before is None:
            return
        after = self.capture_snapshot()
        before = self._undo_before
        self._undo_before = None
        if after != before:
            self._undo_stack.push(ViewSnapshotCommand(self, before, after, text))

    def capture_snapshot(self):
        vertices = {}
        for vid, gi in self._scene._vertices_gi.items():
            data = {
                'pos': (gi.pos().x(), gi.pos().y()),
                'rect': (gi._rect.x(), gi._rect.y(),
                         gi._rect.width(), gi._rect.height()),
                'excluded': bool(gi._excluded),
            }
            if isinstance(gi, StateGItem):
                data['background'] = gi._background_color.name()
                data['show_sub'] = bool(gi._show_sub)
                data['show_actions'] = bool(gi._show_actions)
            vertices[vid] = data

        transitions = {}
        for tid, gi in self._scene._transitions_gi.items():
            rules = [(r._orient, r._anchor.x(), r._anchor.y()) for r in gi._rules]
            tdata = {
                'source_point': (gi._source_point.x(), gi._source_point.y()),
                'target_point': (gi._target_point.x(), gi._target_point.y()),
                'rules': rules,
                'text_pos': (gi._text_pos.x(), gi._text_pos.y()),
            }
            if gi._text_gi:
                tdata['text_item_pos'] = (gi._text_gi.pos().x(), gi._text_gi.pos().y())
                tdata['text_rect'] = (
                    gi._text_gi._rect.x(), gi._text_gi._rect.y(),
                    gi._text_gi._rect.width(), gi._text_gi._rect.height())
            transitions[tid] = tdata
        return {'vertices': vertices, 'transitions': transitions}

    def restore_snapshot(self, snap):
        self._undo_restoring = True
        try:
            for vid, data in snap['vertices'].items():
                gi = self._scene.get_vertex_gi(vid)
                if not gi:
                    continue
                gi.prepareGeometryChange()
                gi._rect = QRectF(*data['rect'])
                gi.setPos(QPointF(*data['pos']))
                gi._excluded = data.get('excluded', False)
                if isinstance(gi, StateGItem):
                    gi._background_color = QColor(
                        data.get('background', DiagramColors.AUTO_COLORIZE_BACKGROUNDS[0])
                    )
                    gi._show_sub = data.get('show_sub', True)
                    gi._show_actions = data.get('show_actions', True)
                    gi._resizer.adjust()
                gi.update_visibility()
                gi.update()

            for tid, data in snap['transitions'].items():
                gi = self._scene.get_transition_gi(tid)
                if not gi:
                    continue
                gi._source_point = QPointF(*data['source_point'])
                gi._target_point = QPointF(*data['target_point'])
                gi._rules = [
                    TransitionGItem.SegRule(orient, QPointF(ax, ay))
                    for orient, ax, ay in data['rules']
                ]
                gi._text_pos = QPointF(*data['text_pos'])
                if gi._text_gi and 'text_item_pos' in data:
                    gi._text_gi.setPos(QPointF(*data['text_item_pos']))
                    if 'text_rect' in data:
                        gi._text_gi._rect = QRectF(*data['text_rect'])
                        gi._text_gi._resizer.adjust()
                gi.rebuild_path()
                gi.update_visibility()
                gi.update()

            self._scene.setSceneRect(
                self._scene.itemsBoundingRect().adjusted(-20, -20, 20, 20))
            self._scene.update()
            self._scene.set_dirty()
            self.dirty.emit()
        finally:
            self._undo_restoring = False

    # --- editing commands ---------------------------------------------------

    def zoom_100(self):
        self._view.zoom_100()

    def zoom_in(self):
        self._view.zoom_in()

    def zoom_out(self):
        self._view.zoom_out()

    def auto_colorize(self):
        sm = self._scene.get_sm()
        if not sm or not sm.region:
            return
        self.begin_undo_gesture()
        backgrounds = DiagramColors.AUTO_COLORIZE_BACKGROUNDS

        def do_region(region, col_index):
            for vertex in region.subVertex:
                vertex_gi = self._scene.get_vertex_gi(vertex.name)
                vertex_gi.background_color = QColor(backgrounds[col_index])
                sub_col = (col_index + 1) % len(backgrounds)
                if isinstance(vertex, State) and vertex.isComposite():
                    do_region(vertex.region[0], sub_col)

        do_region(sm.region[0], 0)
        self.dirty.emit()
        self.end_undo_gesture('Auto colorize')

    def auto_layout(self, undoable=True):
        """Recompute position and size of all vertices, then re-route transitions."""
        sm = self._scene.get_sm()
        if not sm or not sm.region:
            return
        if undoable:
            self.begin_undo_gesture()
        # Ensure action texts are up to date before measuring
        for vertex_gi in self._scene._vertices_gi.values():
            if isinstance(vertex_gi, StateGItem) and vertex_gi._model:
                vertex_gi.build_actions_text()
        ForceLayoutPlacer().layout_all(self._scene)
        self._scene.setSceneRect(self._scene.itemsBoundingRect().adjusted(-20, -20, 20, 20))
        self._scene.update()
        self._scene.set_dirty()
        self.dirty.emit()
        if undoable:
            self.end_undo_gesture('Auto layout')

    # --- export -------------------------------------------------------------

    def _visible_items_rect(self):
        """Scene rect of visible items (excluded states are hidden, not removed)."""
        rect = QRectF()
        for item in self._scene.items():
            if item.isVisible():
                rect |= item.sceneBoundingRect()
        return rect

    def _export_size(self, source):
        return QSize(max(1, math.ceil(source.width()) + 2 * EXPORT_MARGIN),
                     max(1, math.ceil(source.height()) + 2 * EXPORT_MARGIN))

    def render(self, painter, target=QRectF()):
        """Render the visible diagram into target (whole device if null)."""
        source = self._visible_items_rect()
        if source.isNull():
            return False
        selected = self._scene.selectedItems()
        self._scene.clearSelection()
        painter.setRenderHints(QPainter.Antialiasing |
                               QPainter.TextAntialiasing |
                               QPainter.SmoothPixmapTransform)
        self._scene.render(painter, target, source)
        for item in selected:
            item.setSelected(True)
        return True

    def _render_with_margin(self, painter, size):
        target = QRectF(EXPORT_MARGIN, EXPORT_MARGIN,
                        size.width() - 2 * EXPORT_MARGIN,
                        size.height() - 2 * EXPORT_MARGIN)
        return self.render(painter, target)

    def export_pdf(self, path):
        """One page sized to the diagram, 1 scene unit = 1/EXPORT_DPI inch."""
        size = self._export_size(self._visible_items_rect())
        writer = QPdfWriter(path)
        writer.setResolution(EXPORT_DPI)
        writer.setPageSize(QPageSize(
            QSizeF(size.width() * 72.0 / EXPORT_DPI, size.height() * 72.0 / EXPORT_DPI),
            QPageSize.Point, '', QPageSize.ExactMatch))
        writer.setPageMargins(QMarginsF(0, 0, 0, 0))
        painter = QPainter()
        if not painter.begin(writer):
            return False
        ok = self._render_with_margin(painter, QSize(writer.width(), writer.height()))
        painter.end()
        return ok

    def export_svg(self, path, title='', description='State machine view'):
        size = self._export_size(self._visible_items_rect())
        generator = QSvgGenerator()
        generator.setFileName(path)
        generator.setResolution(EXPORT_DPI)
        generator.setSize(size)
        generator.setViewBox(QRectF(0, 0, size.width(), size.height()))
        generator.setTitle(title)
        generator.setDescription(description)
        painter = QPainter()
        if not painter.begin(generator):
            return False
        ok = self._render_with_margin(painter, size)
        painter.end()
        return ok

    def highlight_state(self, state_name):
        self._scene.clearSelection()
        if not state_name:
            return
        gi = self._scene.get_vertex_gi(state_name)
        if gi is None and '_' in state_name:
            gi = self._scene.get_vertex_gi(state_name.split('_')[-1])
        if gi is not None:
            gi.setSelected(True)

    def render_image(self, scale=PNG_SCALE):
        size = self._export_size(self._visible_items_rect())
        image = QImage(size * scale, QImage.Format_ARGB32)
        image.setDotsPerMeterX(round(EXPORT_DPI * scale / 0.0254))
        image.setDotsPerMeterY(round(EXPORT_DPI * scale / 0.0254))
        image.fill(DiagramColors.EXPORT_BACKGROUND)
        painter = QPainter(image)
        painter.scale(scale, scale)
        ok = self._render_with_margin(painter, size)
        painter.end()
        return image if ok else None

    def export_png(self, path, scale=PNG_SCALE):
        image = self.render_image(scale=scale)
        return bool(image is not None and image.save(path, 'PNG'))

    # --- model to scene synchronisation -------------------------------------

    def _sync_scene(self, sm, placer):
        """Create, update or delete scene items so they match the state machine."""
        sm_vertices = {}  # id:vertex
        sm_transitions = {}  # id:transition

        def load_regions(regions):
            for vertex in regions[0].subVertex:
                sm_vertices[vertex.name] = vertex
                if isinstance(vertex, State) and vertex.isComposite():
                    load_regions(vertex.region)

            for transition in regions[0].transition:
                if transition.kind != TransitionKind.internal:
                    sm_transitions[Transition_Id(transition)] = transition

        scene = self._scene
        scene.set_sm(sm)
        if sm.region:
            load_regions(sm.region)

        # Detach their model from all vertices and transitions items and remove them from the scene
        for trans_gi in scene._transitions_gi.values():
            trans_gi.set_model(None, None, None)
            if trans_gi.scene():
                scene.removeItem(trans_gi)
        for vertex_gi in scene._vertices_gi.values():
            vertex_gi.set_model(None)
            if vertex_gi.scene():
                scene.removeItem(vertex_gi)
            elif vertex_gi.parentItem():
                vertex_gi.setParentItem(None)

        # Assign its model to each vertex item
        orphan_vertices = []
        for vertex_id, vertex in sm_vertices.items():
            vertex_gi = scene.get_vertex_gi(vertex.name)
            if vertex_gi:
                vertex_gi.set_model(vertex)
            else:
                orphan_vertices.append((vertex_id, vertex))

        # Create orphan vertices
        for vertex_id, vertex in orphan_vertices:
            if isinstance(vertex, State):
                vertex_gi = StateGItem()
            elif isinstance(vertex, PseudoState):
                vertex_gi = PseudoStateGItem()
            else:
                raise TypeError('Unsupported vertex type: %r' % (vertex,))
            vertex_gi.set_model(vertex)
            scene.add_vertex_gi(vertex_id, vertex_gi)

        # Remove vertices no longer in model
        orphan_vertex_gi_ids = [
            vertex_id
            for vertex_id, vertex_gi in scene._vertices_gi.items()
            if vertex_gi._model is None
        ]
        for vertex_id in orphan_vertex_gi_ids:
            scene.del_vertex_gi(vertex_id)

        # Build vertex items hierarchy according to the model
        for vertex_id, vertex in sm_vertices.items():
            vertex_gi = scene.get_vertex_gi(vertex.name)
            if vertex.container.state:
                parent_state_gi = scene.get_vertex_gi(vertex.container.state.name)
                vertex_gi.setParentItem(parent_state_gi)
            else:
                scene.addItem(vertex_gi)

        # Place orphan vertices
        placer.place_vertices(scene, [vx for vxid, vx in orphan_vertices])

        # Assign its model to each transition
        orphans_transitions = []
        for trans_id, trans in sm_transitions.items():
            trans_gi = scene.get_transition_gi(trans_id)
            if trans_gi:
                src_gi = scene.get_vertex_gi(trans.source.name)
                tgt_gi = scene.get_vertex_gi(trans.target.name)
                trans_gi.set_model(trans, src_gi, tgt_gi)
                self._attach_transition(trans_gi, trans)
                trans_gi.rebuild_path()
                trans_gi.rebuild_rules()
            else:
                orphans_transitions.append((trans_id, trans))

        # Create and place orphan transitions
        for trans_id, trans in orphans_transitions:
            trans_gi = TransitionGItem()
            source_gi = scene.get_vertex_gi(trans.source.name)
            target_gi = scene.get_vertex_gi(trans.target.name)
            trans_gi.set_model(trans, source_gi, target_gi)
            scene.add_transition_gi(trans_id, trans_gi)
            self._attach_transition(trans_gi, trans)
            placer.place_transition(trans_gi)

        # Remove transitions no longer in model
        orphan_trans_gi_ids = [
            trans_id
            for trans_id, trans_gi in scene._transitions_gi.items()
            if trans_gi._model is None
        ]
        for trans_id in orphan_trans_gi_ids:
            scene.del_transition_gi(trans_id)

        # Update visibility
        for vertex in sm_vertices.values():
            scene.get_vertex_gi(vertex.name).update_visibility()
        for trans_id in sm_transitions:
            scene.get_transition_gi(trans_id).update_visibility()

    def _attach_transition(self, trans_gi, trans):
        parent_state = trans.container.state
        if parent_state:
            trans_gi.setParentItem(self._scene.get_vertex_gi(parent_state.name))
        else:
            self._scene.addItem(trans_gi)
