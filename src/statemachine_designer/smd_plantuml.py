"""
PlantUML export/import for Foundation state machine designs (foundation-smd-4).

Export mirrors Foundation StateMachinePlantUmlExporter (logical / expanded).
Import parses the PlantUML dialect emitted by that exporter into .smd JSON.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from .smd_parser import (
    SCHEMA,
    Document,
    State,
    Transition,
    TransitionKind,
    build_from_string,
)


class PlantUmlDiagramMode(Enum):
    Logical = 'logical'
    Expanded = 'expanded'


@dataclass
class PlantUmlEmitOptions:
    mode: PlantUmlDiagramMode = PlantUmlDiagramMode.Logical


# ---------------------------------------------------------------------------
# Export (port of StateMachinePlantUmlExporter.cpp)
# ---------------------------------------------------------------------------


def _local_name_from_qualified(qualified: str) -> str:
    pos = qualified.rfind('_')
    return qualified if pos < 0 else qualified[pos + 1:]


def _parent_qualified_from(qualified: str) -> str:
    pos = qualified.rfind('_')
    return '' if pos < 0 else qualified[:pos]


def _find_leaf(doc: Document, qualified: str) -> Optional[State]:
    for state in doc.states:
        if state.name == qualified:
            return state
    return None


def _find_composite(doc: Document, qualified: str) -> Optional[State]:
    for composite in doc.composites:
        if composite.name == qualified:
            return composite
    return None


def _leaves_under(doc: Document, composite_qualified: str) -> list:
    return [leaf.name for leaf in doc.states if leaf.parent_qualified == composite_qualified]


def _is_composite_qualified(doc: Document, qualified: str) -> bool:
    return _find_composite(doc, qualified) is not None


def _transitions_match(a: Transition, b: Transition) -> bool:
    return (
        a.kind == b.kind
        and a.on == b.on
        and a.guard == b.guard
        and a.guard_negated == b.guard_negated
        and a.to == b.to
        and a.else_to == b.else_to
        and a.trigger_event == b.trigger_event
        and a.has_action == b.has_action
        and a.action_handler == b.action_handler
    )


def _is_duplicate_on_all_leaves(doc: Document, composite_qualified: str, tr: Transition) -> bool:
    leaves = _leaves_under(doc, composite_qualified)
    if len(leaves) <= 1:
        return False
    for leaf in leaves:
        found = any(
            candidate.from_ == leaf and _transitions_match(candidate, tr)
            for candidate in doc.transitions
        )
        if not found:
            return False
    return True


def _transitions_for_mode(doc: Document, mode: PlantUmlDiagramMode) -> list:
    if mode == PlantUmlDiagramMode.Expanded:
        return list(doc.transitions)

    out = []
    emitted_border = set()
    for tr in doc.transitions:
        from_leaf = _find_leaf(doc, tr.from_)
        if from_leaf is None or not from_leaf.parent_qualified:
            out.append(tr)
            continue
        parent = from_leaf.parent_qualified
        if not _is_duplicate_on_all_leaves(doc, parent, tr):
            out.append(tr)
            continue
        key = '|'.join([
            parent,
            str(tr.kind),
            tr.on,
            tr.guard,
            str(tr.guard_negated),
            tr.to,
            tr.else_to,
            tr.trigger_event,
            str(tr.has_action),
            tr.action_handler,
        ])
        if key in emitted_border:
            continue
        emitted_border.add(key)
        collapsed = Transition(
            kind=tr.kind,
            from_=parent,
            from_local=(
                _find_composite(doc, parent).local_name
                if _find_composite(doc, parent) and _find_composite(doc, parent).local_name
                else _local_name_from_qualified(parent)
            ),
            on=tr.on,
            trigger_event=tr.trigger_event,
            to=tr.to,
            to_diagram=tr.to_diagram,
            guard=tr.guard,
            guard_negated=tr.guard_negated,
            else_to=tr.else_to,
            else_to_diagram=tr.else_to_diagram,
            has_action=tr.has_action,
            action_handler=tr.action_handler,
            action_binding=tr.action_binding,
        )
        out.append(collapsed)
    return out


def _is_descendant_of_leaf(leaf_qualified: str, composite_qualified: str) -> bool:
    parent = _parent_qualified_from(leaf_qualified)
    while parent:
        if parent == composite_qualified:
            return True
        parent = _parent_qualified_from(parent)
    return leaf_qualified == composite_qualified


def _leaf_parent_qualified(doc: Document, qualified: str) -> str:
    leaf = _find_leaf(doc, qualified)
    if leaf is not None:
        return leaf.parent_qualified
    if _is_composite_qualified(doc, qualified):
        composite = _find_composite(doc, qualified)
        return composite.parent_qualified if composite else ''
    return ''


def _display_name(doc: Document, qualified: str) -> str:
    leaf = _find_leaf(doc, qualified)
    if leaf is not None:
        return leaf.local_name or _local_name_from_qualified(qualified)
    composite = _find_composite(doc, qualified)
    if composite is not None:
        return composite.local_name or _local_name_from_qualified(qualified)
    return _local_name_from_qualified(qualified)


def _logical_target_name(doc: Document, tr: Transition, mode: PlantUmlDiagramMode) -> str:
    if mode == PlantUmlDiagramMode.Expanded:
        return _display_name(doc, tr.to)
    to_leaf = _find_leaf(doc, tr.to)
    if to_leaf is not None and to_leaf.parent_qualified:
        composite = to_leaf.parent_qualified
        from_inside = _is_descendant_of_leaf(tr.from_, composite) or tr.from_ == composite
        if not from_inside:
            return _display_name(doc, composite)
    return _display_name(doc, tr.to)


def _indent_line(text: str, level: int) -> str:
    return ('  ' * level) + text


def _guard_text(guard: str, qualifier: str, negated: bool) -> str:
    """UML guard: label is 'event [guard] / action'."""
    if not guard:
        return ''
    return '[%s%s%s()]' % (qualifier, '!' if negated else '', guard)


def _transition_label(tr: Transition) -> str:
    parts = []
    if tr.kind == TransitionKind.OnCheck:
        if tr.trigger_event:
            parts.append(tr.trigger_event)
            if tr.guard:
                parts.append(_guard_text(tr.guard, '', tr.guard_negated))
        elif tr.guard:
            parts.append(_guard_text(tr.guard, '', tr.guard_negated))
        if tr.has_action and tr.action_handler:
            parts.append('/ ' + tr.action_handler)
    elif tr.kind == TransitionKind.Direct:
        parts.append(tr.on)
        if tr.guard:
            parts.append(_guard_text(tr.guard, '', tr.guard_negated))
        if tr.has_action and tr.action_handler:
            parts.append('/ ' + tr.action_handler)
    return ' '.join(p for p in parts if p)


def _else_transition_label(tr: Transition) -> str:
    parts = []
    if tr.kind == TransitionKind.OnCheck:
        if tr.trigger_event:
            parts.append(tr.trigger_event)
        parts.append(_guard_text(tr.guard, 'else ', tr.guard_negated))
    else:
        parts.append(tr.on)
        parts.append(_guard_text(tr.guard, 'else ', tr.guard_negated))
    if tr.has_action and tr.action_handler:
        parts.append('/ ' + tr.action_handler)
    return ' '.join(p for p in parts if p)


def _append_state_activities(lines: list, state: State, display: str) -> None:
    if state.entry_check:
        lines.append('%s : entry / ^check' % display)
    for handler in state.on_entry:
        lines.append('%s : entry / %s' % (display, handler.handler))
    for handler in state.on_exit:
        lines.append('%s : exit / %s' % (display, handler.handler))
    if state.arm or state.cancel:
        lines.append('note right of %s' % display)
        for timer in state.arm:
            lines.append('  arm %s' % timer)
        if state.cancel:
            lines.append('  cancel on exit')
        lines.append('end note')


def _is_internal_transition(doc: Document, tr: Transition) -> bool:
    if tr.kind in (TransitionKind.Internal, TransitionKind.TriggerCheck):
        return bool(_leaf_parent_qualified(doc, tr.from_))
    from_parent = _leaf_parent_qualified(doc, tr.from_)
    to_parent = _leaf_parent_qualified(doc, tr.to)
    return bool(from_parent) and from_parent == to_parent


def _emit_internal_reaction(lines: list, tr: Transition, prefix: str = '') -> None:
    text = '%s : %s' % (tr.from_local, tr.on)
    if tr.has_action and tr.action_handler:
        text += ' / ' + tr.action_handler
    lines.append(prefix + text)


def _emit_trigger_check_reaction(lines: list, tr: Transition, prefix: str = '') -> None:
    text = '%s : %s / ' % (tr.from_local, tr.on)
    if tr.has_action and tr.action_handler:
        text += tr.action_handler + '^check'
    else:
        text += '^check'
    lines.append(prefix + text)


def _emit_transition_arrow(
    lines: list,
    doc: Document,
    tr: Transition,
    mode: PlantUmlDiagramMode,
    indent: int = 0,
) -> None:
    prefix = _indent_line('', indent) if indent else ''
    if tr.kind == TransitionKind.Internal:
        _emit_internal_reaction(lines, tr, prefix)
        return
    if tr.kind == TransitionKind.TriggerCheck:
        _emit_trigger_check_reaction(lines, tr, prefix)
        return
    from_name = _display_name(doc, tr.from_)
    to_name = _logical_target_name(doc, tr, mode)
    lines.append('%s%s --> %s : %s' % (prefix, from_name, to_name, _transition_label(tr)))
    if tr.else_to:
        else_tr = Transition(
            kind=tr.kind,
            from_=tr.from_,
            from_local=tr.from_local,
            on=tr.on,
            trigger_event=tr.trigger_event,
            to=tr.else_to,
            guard=tr.guard,
            guard_negated=tr.guard_negated,
            has_action=tr.has_action,
            action_handler=tr.action_handler,
        )
        else_target = _logical_target_name(doc, else_tr, mode)
        lines.append(
            '%s%s --> %s : %s' % (prefix, from_name, else_target, _else_transition_label(tr))
        )


def _emit_transitions_inside_composite(
    lines: list,
    doc: Document,
    composite_qualified: str,
    transitions: list,
    mode: PlantUmlDiagramMode,
) -> None:
    for tr in transitions:
        if not _is_internal_transition(doc, tr):
            continue
        parent = _leaf_parent_qualified(doc, tr.from_)
        if parent != composite_qualified:
            continue
        _emit_transition_arrow(lines, doc, tr, mode, indent=2)


def _emit_composite_block(
    lines: list,
    doc: Document,
    composite: State,
    transitions: list,
    mode: PlantUmlDiagramMode,
    indent: int,
) -> None:
    lines.append(_indent_line('state %s {' % composite.local_name, indent))
    leaves = _leaves_under(doc, composite.name)
    for leaf_name in leaves:
        leaf = _find_leaf(doc, leaf_name)
        if leaf:
            lines.append(_indent_line('state %s' % leaf.local_name, indent + 1))
    initial_leaf_q = doc.composite_initial_leaf.get(composite.name)
    if initial_leaf_q:
        initial_leaf = _find_leaf(doc, initial_leaf_q)
        if initial_leaf:
            lines.append(_indent_line('[*] --> %s' % initial_leaf.local_name, indent + 1))
    for leaf_name in leaves:
        leaf = _find_leaf(doc, leaf_name)
        if not leaf:
            continue
        activity_lines = []
        _append_state_activities(activity_lines, leaf, leaf.local_name)
        prefix = _indent_line('', indent + 1)
        for line in activity_lines:
            lines.append(prefix + line)
    _emit_transitions_inside_composite(lines, doc, composite.name, transitions, mode)
    lines.append(_indent_line('}', indent))


def emit_plantuml(doc: Document, options: Optional[PlantUmlEmitOptions] = None) -> str:
    """Emit PlantUML text for a finalized Foundation Document."""
    options = options or PlantUmlEmitOptions()
    lines = [
        '@startuml %s' % doc.machine,
        'title %s (%s)' % (doc.machine, doc.schema),
        '',
    ]
    transitions = _transitions_for_mode(doc, options.mode)

    if doc.initial:
        lines.append('[*] --> %s' % _display_name(doc, doc.initial))

    for leaf in doc.states:
        if leaf.parent_qualified:
            continue
        lines.append('state %s' % leaf.local_name)
        _append_state_activities(lines, leaf, leaf.local_name)

    for composite in doc.composites:
        if composite.parent_qualified:
            continue
        _emit_composite_block(lines, doc, composite, transitions, options.mode, 0)
        _append_state_activities(lines, composite, composite.local_name)
        lines.append('')

    for tr in transitions:
        if _is_internal_transition(doc, tr):
            parent = _leaf_parent_qualified(doc, tr.from_)
            if parent:
                continue
        _emit_transition_arrow(lines, doc, tr, options.mode, 0)

    lines.append('@enduml')
    lines.append('')
    return '\n'.join(lines)


def emit_plantuml_from_smd_text(
    smd_text: str,
    mode: PlantUmlDiagramMode = PlantUmlDiagramMode.Logical,
) -> str:
    result = build_from_string(smd_text)
    if not result.ok or result.document is None:
        raise ValueError(
            result.errors[0][2] if result.errors else 'invalid state machine design'
        )
    return emit_plantuml(result.document, PlantUmlEmitOptions(mode=mode))


# ---------------------------------------------------------------------------
# Import (PlantUML → foundation-smd-4 JSON)
# ---------------------------------------------------------------------------


@dataclass
class _ImpState:
    name: str
    parent: str = ''
    initial: bool = False
    entry_check: bool = False
    entry_handler: bool = False
    exit_handler: bool = False
    arm: list = field(default_factory=list)
    cancel: list = field(default_factory=list)
    children: list = field(default_factory=list)
    transitions: list = field(default_factory=list)


_RE_START = re.compile(r'^@startuml(?:\s+(\S+))?\s*$', re.I)
_RE_TITLE = re.compile(r'^title\s+(.+)$', re.I)
_RE_STATE_OPEN = re.compile(r'^state\s+(\w+)\s*\{\s*$')
_RE_STATE = re.compile(r'^state\s+(\w+)\s*$')
_RE_INITIAL = re.compile(r'^\[\*\]\s*-->\s*(\w+)\s*$')
_RE_ACTIVITY = re.compile(r'^(\w+)\s*:\s*(.+)$')
_RE_ARROW = re.compile(r'^(\w+)\s*-->\s*(\w+)\s*(?::\s*(.*))?$')
_RE_NOTE_START = re.compile(r'^note\s+right\s+of\s+(\w+)\s*$', re.I)
_RE_ARM = re.compile(r'^arm\s+(\w+)\s*$', re.I)
_RE_GUARD = re.compile(
    r'(?:/\s*)?\[\s*(else\s+)?(!)?(\w+)\(\)\s*\]',
    re.I,
)


def _strip_indent(line: str) -> str:
    return line.rstrip('\n').strip()


def _parse_activity_body(body: str, state: _ImpState) -> None:
    body = body.strip()
    if body.startswith('entry /'):
        rest = body[len('entry /'):].strip()
        if rest == '^check':
            state.entry_check = True
        else:
            state.entry_handler = True
            if '^check' in rest:
                state.entry_check = True
        return
    if body.startswith('exit /'):
        state.exit_handler = True
        return
    # Internal / trigger-check: "event / action" or "event / ^check"
    if '/' in body:
        event, action = body.split('/', 1)
        event = event.strip()
        action = action.strip()
        if not event:
            return
        if action == '^check' or action.endswith('^check'):
            row = {'event': event, 'action': '^check'}
            if action not in ('^check',) and action.endswith('^check'):
                prefix = action[:-6]
                if prefix:
                    row['action'] = 'handler^check'
            state.transitions.append(row)
        else:
            state.transitions.append({'event': event, 'action': 'handler'})
    else:
        # bare event as trigger-check pending? treat as internal without action
        event = body.strip()
        if event:
            state.transitions.append({'event': event, 'action': 'handler'})


def _parse_arrow_label(label: str) -> dict:
    """Parse PlantUML transition label into an SMD transition row fragment."""
    label = (label or '').replace('\\n', ' ').strip()
    row = {}
    if not label:
        return row

    else_guard = None
    guard = None
    guard_negated = False
    m = _RE_GUARD.search(label)
    if m:
        is_else = bool(m.group(1))
        guard_negated = bool(m.group(2))
        gname = m.group(3)
        if is_else:
            else_guard = gname
        else:
            guard = gname
        label = (label[: m.start()] + label[m.end():]).strip()

    action = None
    if ' / ' in label:
        left, right = label.rsplit(' / ', 1)
        label = left.strip()
        action = right.strip()
    elif label.startswith('/ '):
        action = label[2:].strip()
        label = ''

    event = label.strip()
    if event:
        row['event'] = event
    if guard:
        row['guard'] = ('!' + guard) if guard_negated else guard
    if else_guard:
        # else branch carries the same guard name; caller sets else target
        row['_else_guard'] = else_guard
        if 'guard' not in row:
            row['guard'] = else_guard
    if action and action != '^check':
        row['action'] = '^handler'
    return row


def import_plantuml_to_smd_dict(text: str, namespace: str = 'imported') -> dict:
    """Parse PlantUML state diagram text into a foundation-smd-4 dict."""
    machine = 'Imported'
    states: dict = {}  # name -> _ImpState
    root_order: list = []
    stack: list = ['']  # composite nesting by local name
    note_for: Optional[str] = None
    pending_initial: dict = {}  # parent -> child name

    raw_lines = text.splitlines()
    i = 0
    while i < len(raw_lines):
        line = _strip_indent(raw_lines[i])
        i += 1
        if not line or line.startswith("'"):
            continue

        m = _RE_START.match(line)
        if m:
            if m.group(1):
                machine = m.group(1)
            continue

        m = _RE_TITLE.match(line)
        if m:
            title = m.group(1).strip()
            # "MyDevice (foundation-smd-4)" → MyDevice
            title = re.sub(r'\s*\(.*\)\s*$', '', title).strip()
            if title:
                machine = title.split()[0]
            continue

        if line.lower() == '@enduml':
            break

        if note_for is not None:
            if line.lower() == 'end note':
                note_for = None
                continue
            am = _RE_ARM.match(line)
            if am and note_for in states:
                states[note_for].arm.append(am.group(1))
            elif line.lower().startswith('cancel') and note_for in states:
                # cancel on exit → cancel same timers as arm (or all armed)
                st = states[note_for]
                st.cancel = list(st.arm) if st.arm else st.cancel
            continue

        m = _RE_NOTE_START.match(line)
        if m:
            note_for = m.group(1)
            if note_for not in states:
                parent = stack[-1]
                states[note_for] = _ImpState(name=note_for, parent=parent)
                if parent:
                    states[parent].children.append(note_for)
                else:
                    root_order.append(note_for)
            continue

        if line == '}':
            if len(stack) > 1:
                stack.pop()
            continue

        m = _RE_STATE_OPEN.match(line)
        if m:
            name = m.group(1)
            parent = stack[-1]
            if name not in states:
                states[name] = _ImpState(name=name, parent=parent)
                if parent:
                    states[parent].children.append(name)
                else:
                    root_order.append(name)
            stack.append(name)
            continue

        m = _RE_STATE.match(line)
        if m:
            name = m.group(1)
            parent = stack[-1]
            if name not in states:
                states[name] = _ImpState(name=name, parent=parent)
                if parent:
                    states[parent].children.append(name)
                else:
                    root_order.append(name)
            continue

        m = _RE_INITIAL.match(line)
        if m:
            target = m.group(1)
            parent = stack[-1]
            pending_initial[parent] = target
            if target not in states:
                states[target] = _ImpState(name=target, parent=parent)
                if parent:
                    states[parent].children.append(target)
                else:
                    root_order.append(target)
            continue

        m = _RE_ACTIVITY.match(line)
        if m:
            name, body = m.group(1), m.group(2)
            parent = stack[-1]
            if name not in states:
                states[name] = _ImpState(name=name, parent=parent)
                if parent:
                    states[parent].children.append(name)
                else:
                    root_order.append(name)
            _parse_activity_body(body, states[name])
            continue

        m = _RE_ARROW.match(line)
        if m:
            src, dst, label = m.group(1), m.group(2), m.group(3) or ''
            parent = stack[-1]
            for name in (src, dst):
                if name not in states:
                    # place under current composite if nested, else root
                    states[name] = _ImpState(name=name, parent=parent)
                    if parent:
                        if name not in states[parent].children:
                            states[parent].children.append(name)
                    elif name not in root_order:
                        root_order.append(name)
            row = _parse_arrow_label(label)
            row['to'] = dst
            if row.pop('_else_guard', None):
                # else branch: convert to else on a prior matching transition if possible
                # Store as standalone with guard else semantics via "else" key when paired
                # For simplicity: event + guard(else) → use else field by finding sibling later
                row['else'] = dst
                # Keep event/guard; importer will merge else onto matching transition
                states[src].transitions.append(row)
            else:
                states[src].transitions.append(row)
            continue

    for parent, child in pending_initial.items():
        if child in states:
            states[child].initial = True

    # Ensure at least one root initial
    root_states = [states[n] for n in root_order if n in states and not states[n].parent]
    if root_states and not any(s.initial for s in root_states):
        # Prefer pending_initial['']
        if '' in pending_initial and pending_initial[''] in states:
            states[pending_initial['']].initial = True
        else:
            root_states[0].initial = True

    time_requests = []
    seen_timers = set()
    for st in states.values():
        for t in st.arm:
            if t not in seen_timers:
                seen_timers.add(t)
                time_requests.append({'name': t, 'fires': t})
        if st.arm and not st.cancel:
            st.cancel = list(st.arm)

    def build_node(name: str) -> dict:
        st = states[name]
        node = {'name': st.name}
        if st.entry_check and st.entry_handler:
            node['entry'] = ['handler', 'check']
        elif st.entry_check:
            node['entry'] = 'check'
        elif st.entry_handler:
            node['entry'] = 'handler'
        if st.exit_handler:
            node['exit'] = 'handler'
        if st.arm:
            node['arm'] = list(st.arm)
        if st.cancel:
            node['cancel'] = list(st.cancel)

        # Merge else arrows onto preceding guarded transitions
        merged = []
        for row in st.transitions:
            if 'else' in row and 'to' in row and row.get('else') == row.get('to'):
                # Pure else branch row: attach to previous with same event/guard
                else_target = row['to']
                event = row.get('event')
                guard = row.get('guard')
                attached = False
                for prev in reversed(merged):
                    if prev.get('guard') == guard and (
                        not event or prev.get('event') == event or 'event' not in prev
                    ):
                        prev['else'] = else_target
                        attached = True
                        break
                if not attached:
                    # Standalone OnCheck-style: keep as guard+to without else self
                    clean = {k: v for k, v in row.items() if k != 'else'}
                    merged.append(clean)
            else:
                clean = {k: v for k, v in row.items() if not k.startswith('_')}
                # Drop empty event key
                if clean.get('event') == '':
                    clean.pop('event', None)
                merged.append(clean)

        # Deduce action flags: if handler names match deduced, keep "handler"
        for row in merged:
            if row.get('action') == 'handler':
                pass  # already OK

        events_list = []
        if node.pop('entry', None):
            events_list.append({'event': '^entry', 'action': '^handler'})
        if node.pop('exit', None):
            events_list.append({'event': '^exit', 'action': '^handler'})
        if merged:
            events_list.extend(r for r in merged if 'event' in r)
            guards_list = [r for r in merged if 'event' not in r]
            if guards_list:
                node['guards'] = guards_list
        if events_list:
            node['events'] = events_list

        child_names = [c for c in st.children if c in states and states[c].parent == name]
        # unique preserve order
        seen = set()
        ordered_children = []
        for c in child_names:
            if c not in seen:
                seen.add(c)
                ordered_children.append(c)
        if ordered_children:
            # The composite declares its initial child by name.
            initial_child = next((c for c in ordered_children if states[c].initial), None)
            if initial_child is None:
                initial_child = (
                    pending_initial[name]
                    if name in pending_initial and pending_initial[name] in ordered_children
                    else ordered_children[0]
                )
            node['initial'] = states[initial_child].name
            node['states'] = [build_node(c) for c in ordered_children]
        return node

    root_names = []
    seen_root = set()
    for n in root_order:
        if n in states and not states[n].parent and n not in seen_root:
            seen_root.add(n)
            root_names.append(n)
    # orphans marked root
    for n, st in states.items():
        if not st.parent and n not in seen_root:
            seen_root.add(n)
            root_names.append(n)

    initial_state = next((n for n in root_names if states[n].initial), root_names[0] if root_names else '')
    doc = {
        '$schema': SCHEMA,
        'machine': machine,
        'genopt': {
            'namespace': namespace,
            'generator': 'statemachine-cpp',
        },
        'initial': states[initial_state].name,
        'states': [build_node(n) for n in root_names],
    }
    if time_requests:
        doc['timeRequests'] = time_requests
    return doc


def import_plantuml_to_smd_text(text: str, namespace: str = 'imported') -> str:
    """Parse PlantUML and return pretty-printed foundation-smd-4 JSON."""
    data = import_plantuml_to_smd_dict(text, namespace=namespace)
    return json.dumps(data, indent=2, ensure_ascii=False) + '\n'
