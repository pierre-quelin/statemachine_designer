"""Placement strategies for vertices and transitions of a state diagram."""

import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QFontMetrics

from .graphics_items import *
from .uml2_state_machine import *


class DefaultPlacer(object):
    """Standard Placer

    This class assigns positions to orphans vertices and transitions, i.e.
    items which have been described in the design editor but not yet placed
    manually by the user
    """

    def place_vertices(self, scene, orphan_vertices):
        if not orphan_vertices: # don't waste our time if there's nothing to do
            return
        self._scene = scene
        # Match by name: model object identity can break after recompile
        self._orphan_names = set()
        for v in orphan_vertices:
            if isinstance(v, str):
                self._orphan_names.add(v)
            else:
                self._orphan_names.add(v.name)
        self.layout_region(scene.get_sm().region[0], QPointF(0, 0))

    def _is_orphan(self, vertex):
        return vertex.name in self._orphan_names

    def layout_region(self, region, from_point):
        """Resize/Move all orphan vertices from a region. from_point is the suggested location
           the vertices will be placed
        """
        vertices = region.subVertex

        # layout each vertex first
        for vertex in vertices:
            self.layout_vertex(vertex)

        # if this region contains already-placed & visible vertices, orphans are placed
        # to the right of the bounding rectangle containing these vertices
        brect = QRectF()
        orphans = [v for v in vertices if self._is_orphan(v)]
        for vertex in vertices:
            if not self._is_orphan(vertex):
                vertex_gi = self._scene.get_vertex_gi(vertex.name)
                if vertex_gi and vertex_gi.isVisible():
                    rect = vertex_gi.mapToParent(vertex_gi.boundingRect()).boundingRect()
                    brect |= rect
        if not brect.isNull():
            from_point = brect.topRight() + QPointF(20, 0)

        # place orphan vertices in a matrix starting from from_point
        nb_orphans = len(orphans)
        if nb_orphans:
            nb_col = max(1, int(math.floor(math.sqrt(nb_orphans))))
            nb_row = int(math.ceil(nb_orphans / float(nb_col)))
            from_top = from_point.y()
            y = 0
            max_width = 0
            for vertex in orphans:
                vertex_gi = self._scene.get_vertex_gi(vertex.name)
                if not vertex_gi:
                    continue
                cur_tl = vertex_gi.mapToParent(vertex_gi._rect.topLeft())
                dx = from_point.x() - cur_tl.x()
                dy = from_point.y() - cur_tl.y()
                vertex_gi.setPos(vertex_gi.x() + dx, vertex_gi.y() + dy)
                vertex_gi.update()

                max_width = max(max_width, vertex_gi._rect.width())
                y += 1
                if y < nb_row:
                    from_point += QPointF(0, vertex_gi._rect.height() + 30)
                else:
                    y = 0
                    from_point = QPointF(from_point.x() + max_width + 30, from_top)

    def layout_vertex(self, vertex):
        """Place the sub-vertices of this vertex and resize the vertex to fit
           if this was an orphan vertex
        """
        vertex_gi = self._scene.get_vertex_gi(vertex.name)
        if not vertex_gi:
            return
        if isinstance(vertex, State) and vertex.isComposite():
            if self._is_orphan(vertex):
                # no fancy placement, the vertex will be resized to fit anyway
                from_point = QPointF(0, 0)
            else:
                # ask the vertex where the sub-vertices should be placed
                from_point = vertex_gi.hint_place_sub_vertices()
            self.layout_region(vertex.region[0], from_point)

        if self._is_orphan(vertex):
            vertex_gi.automatic_resize()

    def place_transition(self, trans_gi):
        if trans_gi.is_transition_to_self():
            # transition to self: 3 segments
            trans_gi._source_point = QPointF(0.25, 0.5)
            middle_point = QPointF(0.5, 1.5)
            trans_gi._target_point = QPointF(0.75, 0.5)
            abs_source = trans_gi.rel_to_abs_point(trans_gi._source_gi, trans_gi._source_point)
            abs_middle = trans_gi.rel_to_abs_point(trans_gi._source_gi, middle_point)
            abs_target = trans_gi.rel_to_abs_point(trans_gi._target_gi, trans_gi._target_point)
            trans_gi._rules = \
              [TransitionGItem.SegRule(TransitionGItem.VertSeg, abs_source),
               TransitionGItem.SegRule(TransitionGItem.HorizSeg, abs_middle),
               TransitionGItem.SegRule(TransitionGItem.VertSeg, abs_target)]
        elif trans_gi.is_local_transition():
            # local transition: from source border to target center
            trans_gi._source_point = QPointF(0, 0)
            trans_gi._target_point = QPointF(0.5, 0.5)
            abs_source = trans_gi.rel_to_abs_point(trans_gi._source_gi, trans_gi._source_point)
            abs_target = trans_gi.rel_to_abs_point(trans_gi._target_gi, trans_gi._target_point)
            trans_gi._rules = [TransitionGItem.SegRule(TransitionGItem.HorizSeg, abs_source)]
        else:
            # regular transition: from source center to target center
            trans_gi._source_point = QPointF(0.5, 0.5)
            trans_gi._target_point = QPointF(0.5, 0.5)
            abs_source = trans_gi.rel_to_abs_point(trans_gi._source_gi, trans_gi._source_point)
            abs_target = trans_gi.rel_to_abs_point(trans_gi._target_gi, trans_gi._target_point)
            trans_gi._rules = [TransitionGItem.SegRule(TransitionGItem.HorizSeg, abs_source)]
        trans_gi.rebuild_path()
        trans_gi.rebuild_rules()


class HierarchicalLayoutPlacer(DefaultPlacer):
    """Sugiyama-style hierarchical layout (PlantUML/dot-equivalent, no Graphviz).

    Per region (recursively for composites):
      1. Size leaves / nest composites
      2. Layer nodes from the initial pseudostate via transition edges
      3. Order within layers (barycentre sweeps) to reduce crossings
      4. Pack top→bottom, centering each layer
    Transitions attach on facing borders.
    """

    H_GAP = 72
    V_GAP = 72
    PAD = 32
    BARY_SWEEPS = 4

    def layout_all(self, scene):
        sm = scene.get_sm()
        if not sm or not sm.region:
            return
        self._scene = scene
        self._orphan_names = set(sm.get_all_vertices().keys())

        for vertex_gi in scene._vertices_gi.values():
            if isinstance(vertex_gi, StateGItem):
                vertex_gi._rect = QRectF(0, 0, MIN_STATE_WIDTH, MIN_STATE_HEIGHT)
                vertex_gi.setPos(0, 0)
            elif isinstance(vertex_gi, PseudoStateGItem):
                vertex_gi._rect = QRectF(0, 0, MIN_PSEUDO_STATE_WIDTH, MIN_PSEUDO_STATE_HEIGHT)
                vertex_gi.setPos(0, 0)

        self._layout_region(sm.region[0], QPointF(self.PAD, self.PAD))
        self._refit_composites(sm.region[0])

        transitions = [
            tg for tg in scene._transitions_gi.values() if tg._model is not None
        ]
        for trans_gi in transitions:
            if trans_gi._text_gi:
                trans_gi._text_gi.auto_resize_to_text()
            self.place_transition(trans_gi)

    def _layout_region(self, region, origin):
        items = []
        for vertex in region.subVertex:
            gi = self._scene.get_vertex_gi(vertex.name)
            if not gi:
                continue
            if isinstance(vertex, State) and vertex.isComposite():
                gi.build_actions_text()
                header = self._header_height(gi)
                self._layout_region(
                    vertex.region[0],
                    QPointF(self.PAD, header + self.PAD),
                )
                self._fit_composite(gi)
            else:
                if isinstance(gi, StateGItem):
                    gi.build_actions_text()
                gi.automatic_resize()
                tl = gi._rect.topLeft()
                if tl.x() or tl.y():
                    gi._rect.translate(-tl.x(), -tl.y())
            items.append((vertex, gi))

        if not items:
            return

        layers = self._sugiyama_layers(region, items)
        by_name = {v.name: gi for v, gi in items}

        layer_widths = []
        for names in layers:
            w = sum(by_name[n]._rect.width() for n in names)
            w += self.H_GAP * max(0, len(names) - 1)
            layer_widths.append(w)
        max_w = max(layer_widths) if layer_widths else 0.0

        y = origin.y()
        for names, layer_w in zip(layers, layer_widths):
            row_h = max(by_name[n]._rect.height() for n in names)
            x = origin.x() + (max_w - layer_w) / 2.0
            for n in names:
                gi = by_name[n]
                gy = y + (row_h - gi._rect.height()) / 2.0
                gi.setPos(x, gy)
                gi.update()
                x += gi._rect.width() + self.H_GAP
            y += row_h + self.V_GAP

    def _sugiyama_layers(self, region, items):
        """Return list of layers (each a list of vertex names), top to bottom."""
        by_name = {v.name: v for v, _ in items}
        names = [v.name for v, _ in items]
        name_set = set(names)
        succ = {n: [] for n in names}
        pred = {n: [] for n in names}

        for tr in getattr(region, 'transition', []) or []:
            if not tr.source or not tr.target:
                continue
            if tr.kind == TransitionKind.internal:
                continue
            s, t = tr.source.name, tr.target.name
            if s in name_set and t in name_set and s != t:
                if t not in succ[s]:
                    succ[s].append(t)
                if s not in pred[t]:
                    pred[t].append(s)

        starts = [
            n for n, v in by_name.items()
            if isinstance(v, PseudoState) and v.kind == PseudoStateKind.initial
        ]
        if not starts:
            starts = [n for n in names if not pred[n]]
        if not starts:
            starts = list(names)

        # Longest-path layering from starts (cycle-tolerant: iterate to fixpoint)
        layer = {n: -1 for n in names}
        for s in starts:
            layer[s] = 0
        changed = True
        guard = 0
        limit = max(1, len(names) * len(names))
        while changed and guard < limit:
            changed = False
            guard += 1
            for u in names:
                if layer[u] < 0:
                    continue
                for v in succ[u]:
                    nl = layer[u] + 1
                    if nl > layer[v]:
                        layer[v] = nl
                        changed = True

        # Unreachable nodes: append below
        max_l = max((layer[n] for n in names if layer[n] >= 0), default=0)
        for n in sorted(names):
            if layer[n] < 0:
                max_l += 1
                layer[n] = max_l

        layers = [[] for _ in range(max(layer.values()) + 1)]
        start_set = set(starts)
        for n in names:
            layers[layer[n]].append(n)
        for L in layers:
            L.sort(key=lambda n: (0 if n in start_set else 1, n))

        # Barycentre crossing reduction (snapshot positions before each sort)
        for _ in range(self.BARY_SWEEPS):
            for i in range(1, len(layers)):
                prev_order = {n: k for k, n in enumerate(layers[i - 1])}
                cur_order = {n: k for k, n in enumerate(layers[i])}

                def bary_down(n, _prev=prev_order, _pred=pred, _cur=cur_order):
                    ps = [_prev[p] for p in _pred[n] if p in _prev]
                    if ps:
                        return sum(ps) / float(len(ps))
                    return float(_cur.get(n, 0))

                layers[i] = sorted(layers[i], key=lambda n: (bary_down(n), n))

            for i in range(len(layers) - 2, -1, -1):
                next_order = {n: k for k, n in enumerate(layers[i + 1])}
                cur_order = {n: k for k, n in enumerate(layers[i])}

                def bary_up(n, _next=next_order, _succ=succ, _cur=cur_order):
                    ss = [_next[s] for s in _succ[n] if s in _next]
                    if ss:
                        return sum(ss) / float(len(ss))
                    return float(_cur.get(n, 0))

                layers[i] = sorted(layers[i], key=lambda n: (bary_up(n), n))

        return [L for L in layers if L]

    def _refit_composites(self, region):
        for vertex in region.subVertex:
            if isinstance(vertex, State) and vertex.isComposite():
                self._refit_composites(vertex.region[0])
                gi = self._scene.get_vertex_gi(vertex.name)
                if gi:
                    self._fit_composite(gi)

    def _fit_composite(self, state_gi):
        """Expand composite rect so all child vertices + header fit with padding."""
        state_gi.build_actions_text()
        header = self._header_height(state_gi)
        cr = QRectF()
        for c in state_gi.childItems():
            if isinstance(c, VertexGItem) and c.isVisible():
                cr |= QRectF(c.pos().x() + c._rect.x(),
                             c.pos().y() + c._rect.y(),
                             c._rect.width(),
                             c._rect.height())
        if cr.isNull():
            state_gi.automatic_resize()
            return

        left = min(cr.left(), self.PAD) - self.PAD
        top = min(cr.top(), header + self.PAD) - header - self.PAD
        content_w = max(
            cr.right() + self.PAD - left,
            state_gi.get_action_text_size().width() + 2 * STATE_TEXT_MARGIN_H,
            QFontMetrics(state_gi._name_font).horizontalAdvance(
                state_gi._model.name if state_gi._model else ''
            ) + 2 * STATE_TEXT_MARGIN_H + 8,
            MIN_STATE_WIDTH,
        )
        right = left + content_w
        bottom = cr.bottom() + self.PAD
        new_rect = QRectF(left, top, right - left, bottom - top)

        tl = new_rect.topLeft()
        new_rect.translate(-tl.x(), -tl.y())
        if tl.x() or tl.y():
            for c in state_gi.childItems():
                if isinstance(c, VertexGItem):
                    c.setPos(c.x() - tl.x(), c.y() - tl.y())
            state_gi.setPos(state_gi.x() + tl.x(), state_gi.y() + tl.y())

        state_gi.prepareGeometryChange()
        state_gi._rect = new_rect
        state_gi._resizer.adjust()
        state_gi.update()

    @staticmethod
    def _header_height(state_gi):
        nmet = QFontMetrics(state_gi._name_font)
        nh = nmet.height() + STATE_TEXT_MARGIN_V
        asz = state_gi.get_action_text_size()
        return nh + asz.height() + STATE_TEXT_MARGIN_V

    def place_transition(self, trans_gi):
        """Attach on facing borders (favours TB hierarchical flow)."""
        if trans_gi.is_transition_to_self() or trans_gi.is_local_transition():
            super(HierarchicalLayoutPlacer, self).place_transition(trans_gi)
            return
        src, tgt = trans_gi._source_gi, trans_gi._target_gi
        if not src or not tgt:
            super(HierarchicalLayoutPlacer, self).place_transition(trans_gi)
            return
        sc = src.mapToScene(src._rect.center())
        tc = tgt.mapToScene(tgt._rect.center())
        dx, dy = tc.x() - sc.x(), tc.y() - sc.y()
        if abs(dy) >= abs(dx):
            if dy >= 0:
                trans_gi._source_point = QPointF(0.5, 1.0)
                trans_gi._target_point = QPointF(0.5, 0.0)
            else:
                trans_gi._source_point = QPointF(0.5, 0.0)
                trans_gi._target_point = QPointF(0.5, 1.0)
            orient = TransitionGItem.VertSeg
        else:
            if dx >= 0:
                trans_gi._source_point = QPointF(1.0, 0.5)
                trans_gi._target_point = QPointF(0.0, 0.5)
            else:
                trans_gi._source_point = QPointF(0.0, 0.5)
                trans_gi._target_point = QPointF(1.0, 0.5)
            orient = TransitionGItem.HorizSeg
        abs_source = trans_gi.rel_to_abs_point(src, trans_gi._source_point)
        trans_gi._rules = [TransitionGItem.SegRule(orient, abs_source)]
        trans_gi.rebuild_path()
        trans_gi.rebuild_rules()


# Auto layout entry point (name kept for call sites)
ForceLayoutPlacer = HierarchicalLayoutPlacer
