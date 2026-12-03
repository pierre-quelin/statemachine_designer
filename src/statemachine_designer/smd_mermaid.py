"""Mermaid stateDiagram-v2 exporter for Foundation state machine designs."""

from __future__ import annotations

from . import smd_parser
from .uml2_state_machine import PseudoStateKind, Region, State, TransitionKind


def _emit_region(region: Region, indent: int, lines: list[str]) -> None:
    pad = '    ' * indent
    for vertex in region.subVertex:
        if isinstance(vertex, State):
            if vertex.isComposite():
                lines.append(f'{pad}state {vertex.name} {{')
                for sub_region in vertex.region:
                    _emit_region(sub_region, indent + 1, lines)
                lines.append(f'{pad}}}')
            else:
                lines.append(f'{pad}state "{vertex.name}" as {vertex.name}')
            if vertex.entry:
                lines.append(f'{pad}{vertex.name} : entry / {vertex.entry}')
            if vertex.exit:
                lines.append(f'{pad}{vertex.name} : exit / {vertex.exit}')

    for tr in region.transition:
        src = '[*]' if getattr(tr.source, 'kind', None) == PseudoStateKind.initial else tr.source.name
        tgt = tr.target.name
        parts = []
        if tr.trigger and getattr(tr.trigger, 'event', None):
            trig = str(tr.trigger.event)
            if trig:
                parts.append(trig)
        if tr.guard and tr.guard.specification:
            parts.append(f'[{tr.guard.specification}]')
        if tr.effect:
            parts.append(f'/ {tr.effect}')
        label = ' '.join(parts)
        if getattr(tr, 'kind', None) == TransitionKind.internal:
            if label:
                lines.append(f'{pad}{src} : {label}')
            continue
        if label:
            lines.append(f'{pad}{src} --> {tgt} : {label}')
        else:
            lines.append(f'{pad}{src} --> {tgt}')


def emit_mermaid_from_smd_text(text: str) -> str:
    """Parse SMD JSON text and emit a Mermaid stateDiagram-v2 diagram."""
    try:
        doc = smd_parser.parse(text)
    except Exception as exc:
        raise ValueError(str(exc)) from exc
    sm = smd_parser.document_to_uml(doc, logical=True)
    lines = ['stateDiagram-v2']
    for region in sm.region:
        _emit_region(region, 1, lines)
    return '\n'.join(lines) + '\n'
