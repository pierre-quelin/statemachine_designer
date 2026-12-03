"""Dynamic simulator for Foundation state machine designs (foundation-smd-5)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import smd_parser
from .smd_parser import Document, State, Transition, TransitionKind


class SimulationError(Exception):
    """Raised when simulation encounters an invalid state or guard cycle."""


_TOKEN_RE = re.compile(r'\s*(&&|\|\||!|\(|\)|[A-Za-z_][A-Za-z0-9_]*)\s*')


def eval_guard(expr: str, guards: dict[str, bool]) -> bool:
    """Safely evaluate a boolean guard expression (!, &&, ||, parentheses)."""
    if not expr or not expr.strip():
        return True
    tokens = _TOKEN_RE.findall(expr)
    pos = 0

    def parse_or() -> bool:
        val = parse_and()
        while pos < len(tokens) and tokens[pos] == '||':
            _advance()
            rhs = parse_and()
            val = val or rhs
        return val

    def parse_and() -> bool:
        val = parse_not()
        while pos < len(tokens) and tokens[pos] == '&&':
            _advance()
            rhs = parse_not()
            val = val and rhs
        return val

    def parse_not() -> bool:
        if pos < len(tokens) and tokens[pos] == '!':
            _advance()
            return not parse_not()
        return parse_atom()

    def parse_atom() -> bool:
        if pos >= len(tokens):
            raise SimulationError(f"Unexpected end of guard expression: '{expr}'")
        tok = tokens[pos]
        if tok == '(':
            _advance()
            val = parse_or()
            if pos >= len(tokens) or tokens[pos] != ')':
                raise SimulationError(f"Missing ')' in guard expression: '{expr}'")
            _advance()
            return val
        _advance()
        return bool(guards.get(tok, False))

    def _advance() -> None:
        nonlocal pos
        pos += 1

    return parse_or()


@dataclass
class StepResult:
    from_state: str
    event: str
    to_state: str
    actions: list[str] = field(default_factory=list)


class SmdSimulator:
    """Step-by-step simulator for a parsed SMD Document."""

    def __init__(self, doc: Document):
        self.doc = doc
        self._states_by_q: dict[str, State] = {
            s.name: s for s in list(doc.states) + list(doc.composites)
        }
        self.current_state: str = self._resolve_initial(doc.initial)
        self.history: list[StepResult] = []

    def _resolve_initial(self, qualified: str) -> str:
        return self.doc.composite_initial_leaf.get(qualified, qualified)

    def _ancestors_and_self(self, qualified: str) -> list[str]:
        parts = qualified.split('::')
        return ['::'.join(parts[:i]) for i in range(len(parts), 0, -1)]

    def available_events(self) -> list[str]:
        scope = set(self._ancestors_and_self(self.current_state))
        seen = []
        for tr in self.doc.transitions:
            if tr.from_ in scope and tr.on and tr.on != smd_parser.CHECK_EVENT:
                if tr.on not in seen:
                    seen.append(tr.on)
        return seen

    def _find_event_transition(
        self, event: str, guards: dict[str, bool]
    ) -> Optional[Transition]:
        for state_q in self._ancestors_and_self(self.current_state):
            for tr in self.doc.transitions:
                if tr.from_ != state_q or tr.on != event:
                    continue
                if tr.kind == TransitionKind.OnCheck:
                    continue
                if tr.guard:
                    cond = eval_guard(tr.guard, guards)
                    if tr.guard_negated:
                        cond = not cond
                    if tr.guard_negated:
                        cond = not cond
                    if not cond:
                        continue
                return tr
        return None

    def _run_check_chain(
        self, guards: dict[str, bool], actions: list[str]
    ) -> None:
        visited = {self.current_state}
        while True:
            moved = False
            for state_q in self._ancestors_and_self(self.current_state):
                for tr in self.doc.transitions:
                    if tr.from_ != state_q or tr.kind != TransitionKind.OnCheck:
                        continue
                    cond = eval_guard(tr.guard, guards)
                    if tr.guard_negated:
                        cond = not cond
                    target = tr.to if cond else tr.else_to
                    if not target:
                        continue
                    target_leaf = self._resolve_initial(target)
                    if target_leaf in visited:
                        raise SimulationError(
                            f"Guard cycle detected at '{target_leaf}'"
                        )
                    visited.add(target_leaf)
                    self._record_exit(self.current_state, actions)
                    if cond and tr.has_action:
                        actions.append(tr.action_handler or '^handler')
                    self.current_state = target_leaf
                    self._record_entry(self.current_state, actions)
                    st = self._states_by_q.get(self.current_state)
                    if not (st and st.entry_check):
                        return
                    moved = True
                    break
                if moved:
                    break
            if not moved:
                break

    def _record_exit(self, state_q: str, actions: list[str]) -> None:
        st = self._states_by_q.get(state_q)
        if st:
            if st.has_exit:
                actions.append(smd_parser.exit_handler_name(st.local_name))
            for t in st.cancel:
                actions.append(f'^cancel({t})')

    def _record_entry(self, state_q: str, actions: list[str]) -> None:
        st = self._states_by_q.get(state_q)
        if st:
            if st.has_entry:
                actions.append(smd_parser.entry_handler_name(st.local_name))
            for t in st.arm:
                actions.append(f'^arm({t})')

    def step(
        self, event: str, guards: Optional[dict[str, bool]] = None
    ) -> StepResult:
        guards = guards or {}
        start = self.current_state
        actions: list[str] = []

        if event == smd_parser.CHECK_EVENT:
            self._run_check_chain(guards, actions)
            res = StepResult(start, event, self.current_state, actions)
            self.history.append(res)
            return res

        tr = self._find_event_transition(event, guards)
        if tr is None:
            res = StepResult(start, event, start, [])
            self.history.append(res)
            return res

        if tr.kind == TransitionKind.Internal:
            if tr.has_action:
                actions.append(tr.action_handler or f'{tr.from_local}:{event}')
            res = StepResult(start, event, start, actions)
            self.history.append(res)
            return res

        if tr.kind == TransitionKind.TriggerCheck:
            if tr.has_action:
                actions.append(tr.action_handler or f'{tr.from_local}:{event}')
            self._run_check_chain(guards, actions)
            res = StepResult(start, event, self.current_state, actions)
            self.history.append(res)
            return res

        # Direct transition
        target_leaf = self._resolve_initial(tr.to)
        self._record_exit(start, actions)
        if tr.has_action:
            actions.append(tr.action_handler or '^handler')
        self.current_state = target_leaf
        self._record_entry(self.current_state, actions)
        res = StepResult(start, event, self.current_state, actions)
        self.history.append(res)
        return res
