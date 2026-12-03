"""
Parser and validator for Foundation state machine design files (.smd).

Port of Foundation tools::design::statemachine::smd::SmdParser (foundation-smd-4).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from .resources import resource_path
from .sm_types import SmBehavior, SmEvent, SmTimeEvent
from .uml2_state_machine import (
    Constraint,
    PseudoStateKind,
    StateMachine,
    TransitionKind as UmlTransitionKind,
    Trigger,
)

SCHEMA = 'foundation-smd-5'
CHECK_EVENT = 'check'

# Owned by Foundation; Statemachine Designer keeps a copy under schemas/
_SCHEMA_FILE = (
    resource_path('schemas', 'foundation-smd-5.schema.json')
)
_JSON_SCHEMA = None
_JSON_SCHEMA_LOAD_ATTEMPTED = False


def _load_json_schema():
    """Load foundation-smd-4.schema.json (cached). Returns None if unavailable."""
    global _JSON_SCHEMA, _JSON_SCHEMA_LOAD_ATTEMPTED
    if _JSON_SCHEMA_LOAD_ATTEMPTED:
        return _JSON_SCHEMA
    _JSON_SCHEMA_LOAD_ATTEMPTED = True
    try:
        import jsonschema  # noqa: F401
    except ImportError:
        _JSON_SCHEMA = None
        return None
    if not _SCHEMA_FILE.is_file():
        _JSON_SCHEMA = None
        return None
    with open(_SCHEMA_FILE, encoding='utf-8') as f:
        _JSON_SCHEMA = json.load(f)
    return _JSON_SCHEMA


def _validate_json_schema(root: dict, text: str) -> list:
    """Return list of (line, (col0, col1), message) for keyword/structure errors."""
    schema = _load_json_schema()
    if schema is None:
        return []
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        return []

    validator = Draft202012Validator(schema)
    errors = []
    for err in sorted(validator.iter_errors(root), key=lambda e: list(e.path)):
        path = list(err.absolute_path)
        # Prefer locating the last path segment in the source text
        hint = str(path[-1]) if path else ''
        msg = 'Schema: %s' % err.message
        if path:
            msg = 'Schema [%s]: %s' % ('.'.join(str(p) for p in path), err.message)
        if hint:
            located = _locate_error(text, "smd: unknown '%s'" % hint)
            # Reuse line/col from locate when possible; keep schema message
            errors.append((located[0], located[1], msg))
        else:
            errors.append((1, (0, 1), msg))
        # One clear error is enough for the status bar / underline
        break
    return errors


class SmdError(Exception):
    """State-machine description error (level 2)."""

    def __init__(self, message: str, path: str = ''):
        super().__init__(message)
        self.message = message
        self.path = path


class TransitionKind(Enum):
    Direct = 'direct'
    Internal = 'internal'
    TriggerCheck = 'trigger_check'
    OnCheck = 'on_check'


@dataclass
class TimeRequestSpec:
    name: str = ''
    fires: str = ''
    config_key: str = ''


@dataclass
class HandlerRef:
    handler: str = ''
    binding: str = 'async'


@dataclass
class Transition:
    kind: TransitionKind = TransitionKind.Direct
    from_: str = ''
    from_local: str = ''
    on: str = ''
    trigger_event: str = ''
    to: str = ''
    to_diagram: str = ''  # composite or leaf name for diagramming (before leaf resolve)
    guard: str = ''
    guard_negated: bool = False
    else_to: str = ''
    else_to_diagram: str = ''
    has_action: bool = False
    action_handler: str = ''
    action_binding: str = 'async'
    arm: list = field(default_factory=list)
    cancel: list = field(default_factory=list)


@dataclass
class State:
    name: str = ''
    local_name: str = ''
    parent_qualified: str = ''
    depth: int = 0
    initial: bool = False
    is_composite: bool = False
    has_entry: bool = False
    has_exit: bool = False
    entry_check: bool = False
    entry_binding: str = 'async'
    exit_binding: str = 'async'
    on_entry: list = field(default_factory=list)
    on_exit: list = field(default_factory=list)
    arm: list = field(default_factory=list)
    cancel: list = field(default_factory=list)
    comment: str = ''


@dataclass
class Document:
    schema: str = ''
    machine: str = ''
    ns: str = ''
    generator: str = ''
    sm_trace: bool = False
    state_signal: str = 'state'
    initial: str = ''
    events: list = field(default_factory=list)
    time_requests: list = field(default_factory=list)
    states: list = field(default_factory=list)
    composites: list = field(default_factory=list)
    transitions: list = field(default_factory=list)
    composite_chain: dict = field(default_factory=dict)
    composite_initial_leaf: dict = field(default_factory=dict)


@dataclass
class ActionSpec:
    has_handler: bool = False
    arms_check: bool = False
    binding: str = 'async'


@dataclass
class ParseContext:
    composite_initial_leaf: dict = field(default_factory=dict)
    composite_by_qualified: dict = field(default_factory=dict)
    local_to_qualified: dict = field(default_factory=dict)


@dataclass
class BuildResult:
    """Result of compiling .smd text into a UML model."""
    ok: bool = False
    sm: Optional[StateMachine] = None
    document: Optional[Document] = None
    # (line, (col_begin, col_end), description) — same shape as old SMS builder
    errors: list = field(default_factory=list)
    all_states: set = field(default_factory=set)
    all_events: set = field(default_factory=set)
    all_guards: set = field(default_factory=set)
    all_actions: set = field(default_factory=set)
    level: int = 0  # 1 = JSON, 2 = SM description


# --- naming (SmdNaming) -------------------------------------------------


def state_camel(state: str) -> str:
    if not state:
        return ''
    return state[0].lower() + state[1:]


def event_pascal(event: str) -> str:
    if not event:
        return ''
    return event[0].upper() + event[1:]


def entry_handler_name(state: str) -> str:
    return state_camel(state) + 'Entry'


def exit_handler_name(state: str) -> str:
    return state_camel(state) + 'Exit'


def transition_handler_name(from_state: str, event: str) -> str:
    return state_camel(from_state) + 'On' + event_pascal(event)


def time_request_config_key(name: str) -> str:
    return event_pascal(name)


# --- helpers ------------------------------------------------------------


def _require_string(node: dict, key: str, path: str = '') -> str:
    if key not in node or not isinstance(node[key], str):
        raise SmdError("smd: missing or invalid '%s'" % key, path or key)
    return node[key]


def _build_qualified(parent_qualified: str, local_name: str) -> str:
    if not parent_qualified:
        return local_name
    return parent_qualified + '_' + local_name


def _local_name_from_qualified(qualified: str) -> str:
    pos = qualified.rfind('_')
    if pos < 0:
        return qualified
    return qualified[pos + 1:]


def _parent_qualified_from(qualified: str) -> str:
    pos = qualified.rfind('_')
    if pos < 0:
        return ''
    return qualified[:pos]


def _contains_state(doc: Document, name: str) -> bool:
    return any(s.name == name for s in doc.states)


def _contains_event(doc: Document, name: str) -> bool:
    return name in doc.events


def _contains_time_request(doc: Document, name: str) -> bool:
    return any(t.name == name for t in doc.time_requests)


def _register_local_name(ctx: ParseContext, local_name: str, qualified: str) -> None:
    existing = ctx.local_to_qualified.get(local_name)
    if existing is not None and existing != qualified:
        raise SmdError("smd: ambiguous state name '%s'" % local_name)
    ctx.local_to_qualified[local_name] = qualified


def _resolve_composite_target(qualified: str, ctx: ParseContext) -> str:
    return ctx.composite_initial_leaf.get(qualified, qualified)


def _assign_guard(transition: Transition, raw_guard: str, from_qualified: str) -> None:
    if not raw_guard:
        raise SmdError("smd: empty 'guard' in state '%s'" % from_qualified)
    if raw_guard[0] == '!':
        transition.guard = raw_guard[1:]
        transition.guard_negated = True
        if not transition.guard:
            raise SmdError("smd: empty guard name after '!' in state '%s'" % from_qualified)
        return
    transition.guard = raw_guard
    transition.guard_negated = False


def _parse_string_array(node: Any) -> list:
    if not isinstance(node, list):
        raise SmdError('smd: expected string array')
    out = []
    for item in node:
        if not isinstance(item, str):
            raise SmdError('smd: expected string array')
        out.append(item)
    return out


def _parse_entry_exit_flag(field: Any) -> tuple:
    """Return (present, binding)."""
    if isinstance(field, bool):
        return field, 'async'
    if isinstance(field, str):
        if field == 'handler':
            return True, 'async'
        return True, field
    if isinstance(field, dict) and isinstance(field.get('binding'), str):
        return True, field['binding']
    return False, 'async'


def _apply_entry_keyword(keyword: str, has_entry: bool, entry_check: bool) -> tuple:
    if keyword == 'handler':
        return True, entry_check
    if keyword == 'check':
        return has_entry, True
    raise SmdError("smd: entry array supports only 'handler' and 'check'")


def _parse_entry_field(field: Any) -> tuple:
    """Return (has_entry, binding, entry_check)."""
    entry_check = False
    if isinstance(field, bool):
        return field, 'async', False
    if isinstance(field, str):
        if field == 'handler':
            return True, 'async', False
        if field == 'check':
            return False, 'async', True
        return True, field, False
    if isinstance(field, list):
        has_entry = False
        for item in field:
            if not isinstance(item, str):
                raise SmdError('smd: entry array expects strings (handler, check)')
            has_entry, entry_check = _apply_entry_keyword(item, has_entry, entry_check)
        return has_entry, 'async', entry_check
    if isinstance(field, dict):
        has_entry = False
        binding = 'async'
        if field.get('handler') is True:
            has_entry = True
        if isinstance(field.get('binding'), str):
            has_entry = True
            binding = field['binding']
        if isinstance(field.get('check'), bool):
            entry_check = field['check']
        return has_entry, binding, entry_check
    return False, 'async', False


def _parse_action_spec(row: dict) -> ActionSpec:
    spec = ActionSpec()
    if 'action' not in row:
        if isinstance(row.get('binding'), str):
            spec.binding = row['binding']
        return spec

    raw = row['action']
    items = [raw] if isinstance(raw, (str, dict)) else raw if isinstance(raw, list) else None
    if items is None or not items:
        raise SmdError("smd: 'action' expects a string, object, or non-empty array")

    for item in items:
        if isinstance(item, dict):
            for k in item:
                if k not in ('^arm', '^cancel'):
                    raise SmdError("smd: unknown action object key '%s' (expected '^arm' or '^cancel')" % k)
            continue
        if not isinstance(item, str) or not item:
            raise SmdError("smd: 'action' items must be non-empty strings or timer objects")
        if item == '^handler':
            spec.has_handler = True
        elif item == '^check':
            spec.arms_check = True
        elif item.startswith('^'):
            raise SmdError(
                "smd: unknown action keyword '%s' (expected '^handler', '^check', or method name)"
                % item
            )
        else:
            spec.has_handler = True

    if isinstance(row.get('binding'), str):
        spec.binding = row['binding']
    return spec


def _load_state_fields(state_node: dict, state: State) -> None:
    if isinstance(state_node.get('comment'), str):
        state.comment = state_node['comment']
    if 'entry' in state_node:
        state.has_entry, state.entry_binding, state.entry_check = _parse_entry_field(
            state_node['entry']
        )
    if 'exit' in state_node:
        state.has_exit, state.exit_binding = _parse_entry_exit_flag(state_node['exit'])
    if 'arm' in state_node:
        state.arm = _parse_string_array(state_node['arm'])
    if 'cancel' in state_node:
        state.cancel = _parse_string_array(state_node['cancel'])


def _parse_state_events(
    from_qualified: str,
    from_local: str,
    events_node: list,
    doc: Document,
) -> None:
    pending_trigger = ''
    pending_trigger_has_action = False
    pending_trigger_binding = 'async'

    def push_trigger_if_pending():
        nonlocal pending_trigger, pending_trigger_has_action, pending_trigger_binding
        if not pending_trigger:
            return
        trigger = Transition(
            kind=TransitionKind.TriggerCheck,
            from_=from_qualified,
            from_local=from_local,
            on=pending_trigger,
            has_action=pending_trigger_has_action,
            action_binding=pending_trigger_binding,
        )
        doc.transitions.append(trigger)
        pending_trigger = ''
        pending_trigger_has_action = False
        pending_trigger_binding = 'async'

    def push_on_check(row: dict):
        nonlocal pending_trigger
        armed_by = pending_trigger
        push_trigger_if_pending()
        transition = Transition(
            kind=TransitionKind.OnCheck,
            from_=from_qualified,
            from_local=from_local,
            on=CHECK_EVENT,
            trigger_event=armed_by,
        )
        _assign_guard(transition, row['guard'], from_qualified)
        transition.to = row['to']
        if isinstance(row.get('else'), str):
            transition.else_to = row['else']
        action_spec = _parse_action_spec(row)
        transition.has_action = action_spec.has_handler
        transition.action_binding = action_spec.binding
        doc.transitions.append(transition)

    for row in events_node:
        if not isinstance(row, dict):
            raise SmdError("smd: invalid event row in state '%s'" % from_qualified)

        has_event = isinstance(row.get('event'), str)
        has_guard = isinstance(row.get('guard'), str)
        has_to = isinstance(row.get('to'), str)
        has_else = isinstance(row.get('else'), str)
        has_check = row.get('check') is True

        if has_else and not has_guard:
            raise SmdError("smd: 'else' requires 'guard' in state '%s'" % from_qualified)

        if has_event and has_guard and has_check:
            raise SmdError(
                "smd: a row cannot combine 'event' and 'check' with 'guard' in state '%s' "
                "— use event+guard (guard on event) or check+guard (guard on check)"
                % from_qualified
            )

        action_spec = _parse_action_spec(row)
        has_action = action_spec.has_handler

        if has_event and has_to and action_spec.arms_check:
            raise SmdError(
                "smd: 'action' with '^check' cannot be combined with 'to' in state '%s'"
                % from_qualified
            )

        if has_event and has_check and not has_guard and not has_to:
            pending_trigger = row['event']
            pending_trigger_has_action = has_action
            pending_trigger_binding = action_spec.binding
            continue

        if has_event and not has_guard and not has_to:
            event = row['event']
            if action_spec.arms_check:
                pending_trigger = event
                pending_trigger_has_action = action_spec.has_handler
                pending_trigger_binding = action_spec.binding
                continue
            if action_spec.has_handler:
                reaction = Transition(
                    kind=TransitionKind.Internal,
                    from_=from_qualified,
                    from_local=from_local,
                    on=event,
                    to=from_qualified,
                    has_action=True,
                    action_binding=action_spec.binding,
                )
                doc.transitions.append(reaction)
                continue
            pending_trigger = event
            pending_trigger_has_action = False
            pending_trigger_binding = 'async'
            continue

        if has_check and has_guard and has_to:
            push_on_check(row)
            continue

        if not has_event and has_guard and has_to:
            push_on_check(row)
            continue

        if has_event and has_to and not has_guard:
            push_trigger_if_pending()
            transition = Transition(
                kind=TransitionKind.Direct,
                from_=from_qualified,
                from_local=from_local,
                on=row['event'],
                to=row['to'],
                has_action=has_action,
                action_binding=action_spec.binding,
            )
            doc.transitions.append(transition)
            continue

        if has_event and has_guard and has_to:
            push_trigger_if_pending()
            transition = Transition(
                kind=TransitionKind.Direct,
                from_=from_qualified,
                from_local=from_local,
                on=row['event'],
                to=row['to'],
                has_action=has_action,
                action_binding=action_spec.binding,
            )
            _assign_guard(transition, row['guard'], from_qualified)
            if has_else:
                transition.else_to = row['else']
            doc.transitions.append(transition)
            continue

        raise SmdError("smd: invalid event row in state '%s'" % from_qualified)

    if pending_trigger:
        raise SmdError(
            "smd: event '%s' in state '%s' must be followed by a guard row (check phase)"
            % (pending_trigger, from_qualified)
        )


def _parse_state_node(
    state_node: dict,
    parent_qualified: str,
    depth: int,
    doc: Document,
    ctx: ParseContext,
    is_initial: bool = False,
) -> None:
    if not isinstance(state_node, dict):
        raise SmdError('smd: states[] expects objects')
    local_name = _require_string(state_node, 'name')
    qualified = _build_qualified(parent_qualified, local_name)

    state = State(
        local_name=local_name,
        name=qualified,
        parent_qualified=parent_qualified,
        depth=depth,
    )
    if isinstance(state_node.get('depth'), int):
        state.depth = state_node['depth']

    _register_local_name(ctx, local_name, qualified)

    state.initial = is_initial

    _load_state_fields(state_node, state)

    children = state_node.get('states')
    if 'states' in state_node and (
        not isinstance(children, list) or not children
    ):
        raise SmdError("smd: 'states' must be a non-empty array in state '%s'" % qualified)
    has_children = 'states' in state_node
    if not has_children and 'initial' in state_node:
        raise SmdError("smd: leaf state '%s' cannot define 'initial'" % qualified)

    if has_children:
        state.is_composite = True
        doc.composites.append(state)
        ctx.composite_by_qualified[qualified] = True

        initial_child_name = _require_string(state_node, 'initial', qualified + '.initial')
        initial_children = []
        for child_node in children:
            child_local = _require_string(child_node, 'name')
            initial_children.append(child_local == initial_child_name)
        if initial_children.count(True) != 1:
            raise SmdError(
                "smd: initial state '%s' is not a direct substate of '%s'"
                % (initial_child_name, qualified)
            )

        initial_child_qualified = _build_qualified(qualified, initial_child_name)
        for child_node, child_is_initial in zip(children, initial_children):
            _parse_state_node(
                child_node, qualified, depth + 1, doc, ctx, child_is_initial
            )

        ctx.composite_initial_leaf[qualified] = _resolve_composite_target(
            initial_child_qualified, ctx
        )
        doc.composite_initial_leaf[qualified] = ctx.composite_initial_leaf[qualified]

        events_node = state_node.get('events', [])
        guards_node = state_node.get('guards', [])
        filtered_events = []
        for row in events_node:
            if isinstance(row, dict) and row.get('event') == '^entry':
                act = _parse_action_spec(row)
                state.has_entry = act.has_handler or ('action' not in row)
                state.entry_binding = act.binding
                state.entry_check = act.arms_check
                raw_act = row.get('action')
                for item in ([raw_act] if isinstance(raw_act, dict) else raw_act if isinstance(raw_act, list) else []):
                    if isinstance(item, dict):
                        if '^arm' in item:
                            v = item['^arm']
                            state.arm.extend([v] if isinstance(v, str) else v)
                        if '^cancel' in item:
                            v = item['^cancel']
                            state.cancel.extend([v] if isinstance(v, str) else v)
            elif isinstance(row, dict) and row.get('event') == '^exit':
                act = _parse_action_spec(row)
                state.has_exit = act.has_handler or ('action' not in row)
                state.exit_binding = act.binding
                raw_act = row.get('action')
                for item in ([raw_act] if isinstance(raw_act, dict) else raw_act if isinstance(raw_act, list) else []):
                    if isinstance(item, dict) and '^cancel' in item:
                        v = item['^cancel']
                        state.cancel.extend([v] if isinstance(v, str) else v)
            else:
                filtered_events.append(row)
        combined = filtered_events + list(guards_node)
        if combined:
            _parse_state_events(qualified, local_name, combined, doc)
        return

    doc.states.append(state)

    events_node = state_node.get('events', [])
    guards_node = state_node.get('guards', [])
    filtered_events = []
    for row in events_node:
        if isinstance(row, dict) and row.get('event') == '^entry':
            act = _parse_action_spec(row)
            state.has_entry = act.has_handler or ('action' not in row)
            state.entry_binding = act.binding
            state.entry_check = act.arms_check
            raw_act = row.get('action')
            for item in ([raw_act] if isinstance(raw_act, dict) else raw_act if isinstance(raw_act, list) else []):
                if isinstance(item, dict):
                    if '^arm' in item:
                        v = item['^arm']
                        state.arm.extend([v] if isinstance(v, str) else v)
                    if '^cancel' in item:
                        v = item['^cancel']
                        state.cancel.extend([v] if isinstance(v, str) else v)
        elif isinstance(row, dict) and row.get('event') == '^exit':
            act = _parse_action_spec(row)
            state.has_exit = act.has_handler or ('action' not in row)
            state.exit_binding = act.binding
            raw_act = row.get('action')
            for item in ([raw_act] if isinstance(raw_act, dict) else raw_act if isinstance(raw_act, list) else []):
                if isinstance(item, dict) and '^cancel' in item:
                    v = item['^cancel']
                    state.cancel.extend([v] if isinstance(v, str) else v)
        else:
            filtered_events.append(row)
    combined = filtered_events + list(guards_node)
    if combined:
        _parse_state_events(qualified, local_name, combined, doc)


def _parse_time_requests(root: dict, doc: Document) -> None:
    if 'timeRequests' not in root:
        return
    if not isinstance(root['timeRequests'], list):
        raise SmdError("smd: invalid 'timeRequests'")
    seen = set()
    for node in root['timeRequests']:
        if not isinstance(node, dict):
            raise SmdError('smd: timeRequests[] expects objects')
        spec = TimeRequestSpec()
        spec.name = _require_string(node, 'name')
        if spec.name in seen:
            raise SmdError("smd: duplicate timeRequest '%s'" % spec.name)
        seen.add(spec.name)
        if isinstance(node.get('event'), str):
            spec.fires = node['event']
        else:
            spec.fires = spec.name
        if isinstance(node.get('config'), str):
            spec.config_key = node['config']
        else:
            spec.config_key = time_request_config_key(spec.name)
        doc.time_requests.append(spec)


def _parse_states(root: dict, doc: Document) -> None:
    if 'regions' in root:
        raise SmdError("smd: 'regions' is no longer supported; use top-level 'states'")
    states = root.get('states')
    if not isinstance(states, list) or not states:
        raise SmdError("smd: missing or invalid 'states'")
    initial_name = _require_string(root, 'initial')
    initial_children = []
    for state_node in states:
        if not isinstance(state_node, dict):
            raise SmdError('smd: states[] expects objects')
        local_name = _require_string(state_node, 'name')
        initial_children.append(local_name == initial_name)
    if initial_children.count(True) != 1:
        raise SmdError(
            "smd: initial state '%s' is not a top-level state" % initial_name
        )

    ctx = ParseContext()
    initial_qualified = initial_name
    for state_node, is_initial in zip(states, initial_children):
        _parse_state_node(state_node, '', 1, doc, ctx, is_initial)
    doc.initial = _resolve_composite_target(initial_qualified, ctx)


def _parse_root(root: dict) -> Document:
    doc = Document()
    doc.schema = _require_string(root, '$schema')
    if doc.schema != SCHEMA:
        raise SmdError(
            "smd: unsupported $schema '%s' (expected %s)" % (doc.schema, SCHEMA)
        )

    doc.machine = _require_string(root, 'machine')

    genopt = root.get('genopt')
    if not isinstance(genopt, dict):
        raise SmdError("smd: missing or invalid 'genopt'")
    doc.ns = _require_string(genopt, 'namespace', 'genopt.namespace')
    if isinstance(genopt.get('generator'), str):
        doc.generator = genopt['generator']
    if isinstance(genopt.get('stateSignal'), str):
        doc.state_signal = genopt['stateSignal']
    if isinstance(genopt.get('trace'), bool):
        doc.sm_trace = genopt['trace']

    _parse_time_requests(root, doc)
    _parse_states(root, doc)
    return doc


def _resolve_target_in_document(target: str, from_qualified: str, doc: Document) -> tuple:
    """Return (leaf_qualified, diagram_qualified).

    diagram_qualified keeps composites so the UML view can draw arrows to
    the composite border instead of the initial leaf.
    """
    if '.' in target:
        normalized = target.replace('.', '_')
        diagram = doc.composite_initial_leaf.get(normalized, normalized)
        # Prefer composite name when normalized is a composite
        if normalized in doc.composite_initial_leaf:
            return doc.composite_initial_leaf[normalized], normalized
        return normalized, normalized

    parent = _parent_qualified_from(from_qualified)
    sibling = _build_qualified(parent, target)
    if _contains_state(doc, sibling) or sibling in doc.composite_initial_leaf:
        if sibling in doc.composite_initial_leaf:
            return doc.composite_initial_leaf[sibling], sibling
        return sibling, sibling

    if _contains_state(doc, target) or target in doc.composite_initial_leaf:
        if target in doc.composite_initial_leaf:
            return doc.composite_initial_leaf[target], target
        return target, target

    match = ''
    for leaf in doc.states:
        if leaf.local_name == target:
            if match:
                raise SmdError("smd: ambiguous transition target '%s'" % target)
            match = leaf.name
    if match:
        return match, match

    # Also allow unique composite local names
    for composite in doc.composites:
        if composite.local_name == target:
            if match:
                raise SmdError("smd: ambiguous transition target '%s'" % target)
            match = composite.name
    if match:
        return doc.composite_initial_leaf[match], match

    raise SmdError(
        "smd: unknown transition target '%s' from '%s'" % (target, from_qualified)
    )


def _resolve_transition_targets(doc: Document) -> None:
    for tr in doc.transitions:
        if tr.kind in (TransitionKind.TriggerCheck, TransitionKind.Internal):
            continue
        leaf, diagram = _resolve_target_in_document(tr.to, tr.from_, doc)
        tr.to = leaf
        tr.to_diagram = diagram
        if tr.else_to:
            else_leaf, else_diagram = _resolve_target_in_document(tr.else_to, tr.from_, doc)
            tr.else_to = else_leaf
            tr.else_to_diagram = else_diagram


def _expand_composite_border_transitions(doc: Document) -> None:
    composite_names = {c.name for c in doc.composites}

    def leaves_under(composite_qualified: str) -> list:
        return [leaf.name for leaf in doc.states if leaf.parent_qualified == composite_qualified]

    expanded = []
    for tr in doc.transitions:
        if tr.from_ not in composite_names:
            expanded.append(tr)
            continue
        leaves = leaves_under(tr.from_)
        if not leaves:
            raise SmdError("smd: composite '%s' has no leaf states" % tr.from_)
        for leaf in leaves:
            copy = Transition(
                kind=tr.kind,
                from_=leaf,
                from_local=_local_name_from_qualified(leaf),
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
            expanded.append(copy)
    doc.transitions = expanded


def _build_composite_chains(doc: Document) -> None:
    doc.composite_chain = {}
    for leaf in doc.states:
        chain = []
        parent = leaf.parent_qualified
        while parent:
            chain.append(parent)
            parent = _parent_qualified_from(parent)
        chain.reverse()
        doc.composite_chain[leaf.name] = chain


def _validate_bindings(doc: Document) -> None:
    def check_state(state: State) -> None:
        for handler in state.on_entry:
            if handler.binding and handler.binding not in ('bound', 'async'):
                raise SmdError(
                    "smd: invalid entry binding '%s' in state '%s'"
                    % (handler.binding, state.name)
                )
        for handler in state.on_exit:
            if handler.binding and handler.binding not in ('bound', 'async'):
                raise SmdError(
                    "smd: invalid exit binding '%s' in state '%s'"
                    % (handler.binding, state.name)
                )
        if state.entry_binding and state.entry_binding not in ('bound', 'async'):
            raise SmdError(
                "smd: invalid entry binding '%s' in state '%s'"
                % (state.entry_binding, state.name)
            )
        if state.exit_binding and state.exit_binding not in ('bound', 'async'):
            raise SmdError(
                "smd: invalid exit binding '%s' in state '%s'"
                % (state.exit_binding, state.name)
            )

    for state in doc.states:
        check_state(state)
    for composite in doc.composites:
        check_state(composite)


def _validate_time_requests(doc: Document) -> None:
    for spec in doc.time_requests:
        if not _contains_event(doc, spec.fires):
            raise SmdError(
                "smd: timeRequest '%s' fires unknown event '%s'" % (spec.name, spec.fires)
            )

    for state in list(doc.states) + list(doc.composites):
        for timer in state.arm:
            if not _contains_time_request(doc, timer):
                raise SmdError(
                    "smd: state '%s' arms unknown timeRequest '%s'" % (state.name, timer)
                )
        for timer in state.cancel:
            if not _contains_time_request(doc, timer):
                raise SmdError(
                    "smd: state '%s' cancels unknown timeRequest '%s'" % (state.name, timer)
                )


def finalize(doc: Document, expand_borders: bool = True) -> None:
    _resolve_transition_targets(doc)
    if expand_borders:
        _expand_composite_border_transitions(doc)
    _build_composite_chains(doc)

    for leaf in doc.states:
        if not leaf.local_name:
            leaf.local_name = _local_name_from_qualified(leaf.name)

    event_set = set()
    for tr in doc.transitions:
        event_set.add(tr.on)
        if tr.kind in (TransitionKind.TriggerCheck, TransitionKind.OnCheck):
            event_set.add(CHECK_EVENT)
    for timer in doc.time_requests:
        event_set.add(timer.fires)
    doc.events = sorted(event_set)

    for tr in doc.transitions:
        if not tr.from_local:
            tr.from_local = _local_name_from_qualified(tr.from_)
        if not tr.has_action:
            tr.action_handler = ''
            continue
        if tr.kind == TransitionKind.OnCheck:
            tr.action_handler = transition_handler_name(tr.from_local, CHECK_EVENT)
        else:
            tr.action_handler = transition_handler_name(tr.from_local, tr.on)

    for state in list(doc.states) + list(doc.composites):
        if state.has_entry:
            state.on_entry.append(
                HandlerRef(handler=entry_handler_name(state.local_name), binding=state.entry_binding)
            )
        if state.has_exit:
            state.on_exit.append(
                HandlerRef(handler=exit_handler_name(state.local_name), binding=state.exit_binding)
            )


def validate(doc: Document) -> None:
    if doc.schema != SCHEMA:
        raise SmdError("smd: unsupported $schema '%s'" % doc.schema)

    if not doc.machine or not doc.ns:
        raise SmdError('smd: machine and namespace required')

    if not _contains_state(doc, doc.initial):
        raise SmdError("smd: initial state '%s' not in states" % doc.initial)

    if len(set(doc.events)) != len(doc.events):
        raise SmdError('smd: duplicate event name')

    state_set = set()
    for state in doc.states:
        if state.name in state_set:
            raise SmdError("smd: duplicate state '%s'" % state.name)
        state_set.add(state.name)

    for tr in doc.transitions:
        if tr.from_ not in state_set:
            raise SmdError("smd: transition from unknown state '%s'" % tr.from_)
        if tr.kind == TransitionKind.TriggerCheck:
            if not _contains_event(doc, tr.on):
                raise SmdError("smd: transition event '%s' not declared" % tr.on)
            continue
        if tr.to not in state_set:
            raise SmdError("smd: transition to unknown state '%s'" % tr.to)
        if tr.else_to:
            if not tr.guard:
                raise SmdError("smd: 'else' requires 'guard' on transition from '%s'" % tr.from_)
            if tr.else_to == tr.to:
                raise SmdError(
                    "smd: 'else' target must differ from 'to' on transition from '%s'" % tr.from_
                )
            if tr.else_to not in state_set:
                raise SmdError("smd: transition else to unknown state '%s'" % tr.else_to)
        if not _contains_event(doc, tr.on):
            raise SmdError("smd: transition event '%s' not declared" % tr.on)
        if tr.kind == TransitionKind.OnCheck and not tr.guard:
            raise SmdError("smd: check transition requires 'guard' in state '%s'" % tr.from_)

    _validate_bindings(doc)
    _validate_time_requests(doc)


def parse(text: str) -> Document:
    root = json.loads(text)
    if not isinstance(root, dict):
        raise SmdError('smd: root must be a JSON object')
    doc = _parse_root(root)
    finalize(doc, expand_borders=True)
    validate(doc)
    return doc


def _display_name(qualified: str, doc: Document) -> str:
    """Prefer unique local UML names for the diagram."""
    for state in doc.states:
        if state.name == qualified:
            return state.local_name
    for composite in doc.composites:
        if composite.name == qualified:
            return composite.local_name
    return _local_name_from_qualified(qualified)


def _region_name_for(parent_qualified: str, doc: Document) -> str:
    if not parent_qualified:
        return '|'
    return _display_name(parent_qualified, doc) + '|'


def _guard_spec(tr: Transition) -> Optional[str]:
    if not tr.guard:
        return None
    if tr.guard_negated:
        return '!' + tr.guard
    return tr.guard


def _timer_names(doc: Document) -> set:
    return {t.name for t in doc.time_requests} | {t.fires for t in doc.time_requests}


def _make_trigger(event_name: str, doc: Document) -> Optional[Trigger]:
    if not event_name:
        return Trigger(SmEvent(''))
    timers = _timer_names(doc)
    if event_name in timers and event_name != CHECK_EVENT:
        # Prefer time-event display when the event comes from a timer
        for t in doc.time_requests:
            if t.fires == event_name or t.name == event_name:
                return Trigger(SmTimeEvent(t.name))
    return Trigger(SmEvent(event_name))


def _make_effect(tr: Transition) -> Optional[SmBehavior]:
    check = tr.kind == TransitionKind.TriggerCheck
    parts = []
    if tr.has_action and tr.action_handler:
        parts.append(tr.action_handler)
    parts.extend(f'^arm({t})' for t in tr.arm)
    parts.extend(f'^cancel({t})' for t in tr.cancel)
    action = ', '.join(parts)
    if tr.kind == TransitionKind.TriggerCheck and not action:
        return SmBehavior('', check=True)
    if not action and not check:
        return None
    return SmBehavior(action, check=check, binding=tr.action_binding)


def document_to_uml(doc: Document, logical: bool = True) -> StateMachine:
    """
    Build a UML StateMachine for diagramming.

    When logical=True, border transitions stay on composites (better diagram).
    The validated document used for codegen uses expanded leaves.
    """
    # Rebuild a logical view from the validated expanded doc by collapsing
    # identical leaf expansions back onto their declaring composite when possible.
    # Simpler path: re-parse hierarchy from states' parent links.

    sm = StateMachine()

    # Add composites then leaves (parents first by depth)
    composites_by_name = {c.name: c for c in doc.composites}
    ordered_composites = sorted(doc.composites, key=lambda s: s.depth)
    for composite in ordered_composites:
        region = _region_name_for(composite.parent_qualified, doc)
        display = composite.local_name
        state = sm.add_state(display, region)
        state.note = composite.comment
        if composite.has_entry or composite.entry_check or composite.arm:
            parts = [entry_handler_name(composite.local_name)] if composite.has_entry else []
            parts.extend(f'^arm({t})' for t in composite.arm)
            sm.add_entry_action(
                display,
                SmBehavior(
                    ', '.join(parts),
                    check=composite.entry_check,
                    binding=composite.entry_binding,
                ),
            )
        if composite.has_exit or composite.cancel:
            parts = [exit_handler_name(composite.local_name)] if composite.has_exit else []
            parts.extend(f'^cancel({t})' for t in composite.cancel)
            sm.add_exit_action(
                display,
                SmBehavior(
                    ', '.join(parts),
                    binding=composite.exit_binding,
                ),
            )

    for leaf in sorted(doc.states, key=lambda s: s.depth):
        region = _region_name_for(leaf.parent_qualified, doc)
        display = leaf.local_name
        state = sm.add_state(display, region)
        state.note = leaf.comment
        if leaf.has_entry or leaf.entry_check or leaf.arm:
            parts = [entry_handler_name(leaf.local_name)] if leaf.has_entry else []
            parts.extend(f'^arm({t})' for t in leaf.arm)
            sm.add_entry_action(
                display,
                SmBehavior(
                    ', '.join(parts),
                    check=leaf.entry_check,
                    binding=leaf.entry_binding,
                ),
            )
        if leaf.has_exit or leaf.cancel:
            parts = [exit_handler_name(leaf.local_name)] if leaf.has_exit else []
            parts.extend(f'^cancel({t})' for t in leaf.cancel)
            sm.add_exit_action(
                display,
                SmBehavior(
                    ', '.join(parts),
                    binding=leaf.exit_binding,
                ),
            )

    # Initial pseudostates
    # Root initial
    if doc.initial:
        root_initial_leaves = [s for s in doc.states if s.initial and not s.parent_qualified]
        root_initial_composites = [
            c for c in doc.composites if c.initial and not c.parent_qualified
        ]
        # Also handle initial leaf that is under a composite marked initial at root
        if root_initial_composites or root_initial_leaves or doc.initial:
            initial_target_display = _display_name(doc.initial, doc)
            # Find top-level initial state for the $I arrow
            top_initial = None
            for c in doc.composites:
                if c.initial and not c.parent_qualified:
                    top_initial = c.local_name
                    break
            if top_initial is None:
                for s in doc.states:
                    if s.initial and not s.parent_qualified:
                        top_initial = s.local_name
                        break
            if top_initial is None:
                # initial leaf nested: arrow from root $I to outermost ancestor
                chain = doc.composite_chain.get(doc.initial, [])
                top_initial = (
                    _display_name(chain[0], doc) if chain else initial_target_display
                )

            if not sm.has_state('::$I'):
                sm.add_pseudo_state('::$I', PseudoStateKind.initial, '|')
            sm.add_transition('::$I', top_initial, None, None, None)

        # Nested initials
        for composite in doc.composites:
            initial_leaf = doc.composite_initial_leaf.get(composite.name)
            if not initial_leaf:
                continue
            # Direct child that is initial
            for child in list(doc.states) + list(doc.composites):
                if child.parent_qualified == composite.name and child.initial:
                    pseudo = composite.local_name + '::$I'
                    if not sm.has_state(pseudo):
                        sm.add_pseudo_state(
                            pseudo, PseudoStateKind.initial, composite.local_name + '|'
                        )
                    sm.add_transition(pseudo, child.local_name, None, None, None)
                    break

    # Transitions — prefer logical (on composite) when all expansions share same on/to/guard
    if logical:
        _add_logical_transitions(sm, doc)
    else:
        for tr in doc.transitions:
            _add_one_transition(sm, doc, tr)

    return sm


def _add_one_transition(sm: StateMachine, doc: Document, tr: Transition) -> None:
    from_name = _display_name(tr.from_, doc)
    to_qual = tr.to_diagram or tr.to
    to_name = _display_name(to_qual, doc) if to_qual else from_name

    if tr.kind in (TransitionKind.TriggerCheck, TransitionKind.Internal):
        effect = _make_effect(tr)
        trigger = _make_trigger(tr.on, doc)
        uml_tr = sm.add_event(from_name, trigger, None, effect)
        if uml_tr is not None:
            uml_tr.kind = UmlTransitionKind.internal
        return

    if tr.kind == TransitionKind.OnCheck:
        # Check-phase / entry-check: no named trigger on the arrow
        trigger = Trigger(SmEvent(''))
    else:
        trigger = _make_trigger(tr.on, doc)
    guard_text = _guard_spec(tr)
    guard = Constraint(guard_text) if guard_text else None
    effect = _make_effect(tr)

    sm.add_transition(from_name, to_name, trigger, guard, effect)

    if tr.else_to:
        else_qual = tr.else_to_diagram or tr.else_to
        else_name = _display_name(else_qual, doc)
        else_guard = Constraint('else')
        sm.add_transition(from_name, else_name, trigger, else_guard, effect)


def _add_logical_transitions(sm: StateMachine, doc: Document) -> None:
    """Collapse expanded border copies onto the nearest common composite when identical."""
    composite_names = {c.name for c in doc.composites}
    leaf_parent = {s.name: s.parent_qualified for s in doc.states}

    # Group expansions that look like border transitions
    used = set()
    groups = {}  # key -> list of Transition

    for i, tr in enumerate(doc.transitions):
        parent = leaf_parent.get(tr.from_, '')
        if parent and parent in composite_names:
            key = (
                parent,
                tr.kind,
                tr.on,
                tr.to,
                tr.else_to,
                tr.guard,
                tr.guard_negated,
                tr.has_action,
                tr.trigger_event,
            )
            groups.setdefault(key, []).append((i, tr))
        else:
            _add_one_transition(sm, doc, tr)
            used.add(i)

    for key, items in groups.items():
        parent = key[0]
        leaves = [s.name for s in doc.states if s.parent_qualified == parent]
        indices = [i for i, _ in items]
        # If every leaf under the composite has the same transition, draw on composite
        covered = {tr.from_ for _, tr in items}
        if leaves and covered.issuperset(set(leaves)):
            sample = items[0][1]
            logical = Transition(
                kind=sample.kind,
                from_=parent,
                from_local=_display_name(parent, doc),
                on=sample.on,
                trigger_event=sample.trigger_event,
                to=sample.to,
                to_diagram=sample.to_diagram,
                guard=sample.guard,
                guard_negated=sample.guard_negated,
                else_to=sample.else_to,
                else_to_diagram=sample.else_to_diagram,
                has_action=sample.has_action,
                action_handler=sample.action_handler,
                action_binding=sample.action_binding,
            )
            _add_one_transition(sm, doc, logical)
            used.update(indices)
        else:
            for i, tr in items:
                if i not in used:
                    _add_one_transition(sm, doc, tr)
                    used.add(i)


def _locate_error(text: str, message: str) -> tuple:
    """Best-effort (line, (col0, col1), message) for SM errors."""
    # Try to extract a quoted token from the message
    m = re.search(r"'([^']+)'", message)
    if m:
        token = m.group(1)
        # Prefer "name": "token" for states
        patterns = [
            '"name"\\s*:\\s*"%s"' % re.escape(token),
            '"event"\\s*:\\s*"%s"' % re.escape(token),
            '"to"\\s*:\\s*"%s"' % re.escape(token),
            '"guard"\\s*:\\s*"!?%s"' % re.escape(token),
            '"machine"\\s*:\\s*"%s"' % re.escape(token),
            re.escape(token),
        ]
        for pat in patterns:
            rm = re.search(pat, text)
            if rm:
                before = text[: rm.start()]
                line = before.count('\n') + 1
                col = rm.start() - (before.rfind('\n') + 1)
                return (line, (col, col + (rm.end() - rm.start())), message)
    return (1, (0, 1), message)


def build_from_string(text: str) -> BuildResult:
    """
    Compile .smd text.

    Level 1: JSON syntax + JSON Schema keywords.
    Level 2: Foundation SM description (SmdParser rules).
    """
    result = BuildResult()

    # Level 1 — JSON
    try:
        root = json.loads(text)
    except json.JSONDecodeError as exc:
        result.level = 1
        col = max(0, (exc.colno or 1) - 1)
        result.errors = [
            (exc.lineno or 1, (col, col + 1), 'JSON: %s' % exc.msg)
        ]
        return result

    if not isinstance(root, dict):
        result.level = 1
        result.errors = [(1, (0, 1), 'JSON: root must be an object')]
        return result

    # Level 1b — JSON Schema (keywords / structure); Foundation-owned file
    schema_errors = _validate_json_schema(root, text)
    if schema_errors:
        result.level = 1
        result.errors = schema_errors
        return result

    # Level 2 — SM description
    try:
        doc = _parse_root(root)
        finalize(doc, expand_borders=True)
        validate(doc)
    except SmdError as exc:
        result.level = 2
        result.errors = [_locate_error(text, exc.message)]
        return result
    except Exception as exc:
        result.level = 2
        result.errors = [_locate_error(text, 'smd: %s' % exc)]
        return result

    sm = document_to_uml(doc, logical=True)

    result.ok = True
    result.sm = sm
    result.document = doc
    result.level = 2
    result.all_states = {s.local_name for s in doc.states} | {
        c.local_name for c in doc.composites
    }
    result.all_events = set(doc.events)
    result.all_guards = set()
    result.all_actions = set()
    for tr in doc.transitions:
        if tr.guard:
            result.all_guards.add(tr.guard)
        if tr.action_handler:
            result.all_actions.add(tr.action_handler)
    for state in list(doc.states) + list(doc.composites):
        for h in state.on_entry:
            result.all_actions.add(h.handler)
        for h in state.on_exit:
            result.all_actions.add(h.handler)
        if state.entry_check:
            result.all_actions.add('^check')
    return result
