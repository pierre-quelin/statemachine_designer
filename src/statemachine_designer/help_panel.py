"""Help panel and schema-based contextual help for the design editor."""

import html
import json
import re
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal, QEvent
from PySide6.QtGui import QDesktopServices, QGuiApplication, QTextCursor
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QSplitter, QTextBrowser, QTextEdit, QToolButton, QVBoxLayout, QWidget)

from .resources import resource_path
from .smd_parser import _SCHEMA_FILE
from .theme import Help as HelpColors

HELP_FILE = resource_path('help', 'help.html')

# The schema is owned by Foundation and must not be edited here: descriptions
# of the keys it leaves undocumented live in this table instead.
EXTRA_DESCRIPTIONS = {
    'genopt': 'Code generation options',
    'timeRequests': 'Timers that states can arm and cancel',
    'depth': 'Nesting depth (informative)',
    'initial': 'Name of the initial state in this group',
    'comment': 'Free text, shown as the state tooltip',
    'transitions': 'Outgoing and internal transitions of the state',
    'event': 'Triggering event',
    'to': 'Target state (local name)',
    'handler': 'Has a handler (name deduced)',
    'binding': 'Handler binding',
    'check': 'Post the check pseudo-event',
}

# Help section (anchor in the help file) of the keys found inside a container
SECTION_OF_CONTAINER = (
    ('timeRequests', 'timers'),
    ('entry', 'entry-exit'),
    ('exit', 'entry-exit'),
    ('transitions', 'transitions'),
    ('events', 'transitions'),
)
SECTION_OF_KEY = {
    '$schema': 'root', 'machine': 'root', 'genopt': 'root', 'namespace': 'root',
    'generator': 'root', 'trace': 'root', 'stateSignal': 'root',
    'name': 'state', 'initial': 'state', 'states': 'state', 'comment': 'state', 'depth': 'state',
    'entry': 'entry-exit', 'exit': 'entry-exit',
    'transitions': 'transitions', 'events': 'transitions',
    'arm': 'timers', 'cancel': 'timers', 'timeRequests': 'timers',
}

_KEY_RE = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:')


def key_at(block_text, column):
    """JSON key whose quoted text contains column, as (key, start column), or None."""
    for m in _KEY_RE.finditer(block_text):
        if m.start() <= column < m.end(1) + 1:
            return m.group(1), m.start()
    return None


def json_path_at(text, position):
    """Keys of the containers enclosing position. Tolerates invalid JSON after it."""
    stack = []
    pending_key = None
    last_string = None
    i = 0
    while i < position:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < len(text) and text[j] != '"':
                j += 2 if text[j] == '\\' else 1
            last_string = text[i + 1:j]
            i = j
        elif c == ':':
            pending_key = last_string
        elif c in '{[':
            stack.append(pending_key)
            pending_key = None
        elif c in '}]':
            if stack:
                stack.pop()
            pending_key = None
        elif c == ',':
            pending_key = None
        i += 1
    return [key for key in stack if key]


def help_section(path):
    """Help anchor for the last key of path."""
    for container, section in SECTION_OF_CONTAINER:
        if container in path[:-1]:
            return section
    if path == ['initial']:
        return 'root'
    return SECTION_OF_KEY.get(path[-1] if path else '', 'root')


class SchemaHelp:
    """Key descriptions read from the foundation-smd-4 JSON schema."""

    def __init__(self, schema_file=_SCHEMA_FILE):
        try:
            with open(schema_file, encoding='utf-8') as f:
                self._schema = json.load(f)
        except (OSError, ValueError):
            self._schema = {}

    def _deref(self, node):
        while isinstance(node, dict) and '$ref' in node:
            node = self._schema.get('$defs', {}).get(node['$ref'].rsplit('/', 1)[-1], {})
        return node

    def _properties(self, node):
        """Properties of an object node, including those of its oneOf object variant."""
        node = self._deref(node)
        while node.get('type') == 'array':
            node = self._deref(node.get('items', {}))
        props = dict(node.get('properties', {}))
        required = set(node.get('required', ()))
        for variant in node.get('oneOf', ()):
            variant = self._deref(variant)
            props.update(variant.get('properties', {}))
            required.update(variant.get('required', ()))
        return props, required

    def describe(self, path):
        """(description, type text, values, required) of the key at path, or None if unknown."""
        node = self._schema
        required = set()
        for key in path:
            props, required = self._properties(node)
            if key not in props:
                return None
            node = props[key]
        key = path[-1]
        description = node.get('description') or self._deref(node).get('description') or \
                      EXTRA_DESCRIPTIONS.get(key, '')
        target = self._deref(node)
        variants = [self._deref(v) for v in target.get('oneOf', ())] or [target]
        types = []
        values = []
        for variant in variants:
            kind = variant.get('type')
            if kind == 'array':
                item = self._deref(variant.get('items', {}))
                values += item.get('enum', [])
                kind = 'array of %s' % item.get('type', 'object')
            if kind and kind not in types:
                types.append(kind)
            values += variant.get('enum', [])
            if 'const' in variant:
                values.append(variant['const'])
        return description, ' | '.join(types), values, key in required

    def keys(self):
        """Every key of the schema with its description, sorted."""
        found = {}
        def walk(node, seen):
            props, _ = self._properties(node)
            for key, child in props.items():
                if key not in found:
                    found[key] = child.get('description') or self._deref(child).get('description') or \
                                 EXTRA_DESCRIPTIONS.get(key, '')
                ref = child.get('$ref') or self._deref(child).get('items', {}).get('$ref')
                if ref not in seen:
                    walk(child, seen | {ref})
        walk(self._schema, frozenset())
        return sorted(found.items())

    def tooltip(self, path):
        """Rich text tooltip of the key at path, or '' if unknown."""
        info = self.describe(path)
        if info is None:
            return ''
        description, types, values, required = info
        lines = ['<b>%s</b>%s%s' % (html.escape(path[-1]),
                                    ' &nbsp;<i>%s</i>' % html.escape(types) if types else '',
                                    ' &nbsp;(required)' if required else '')]
        if description:
            lines.append(html.escape(description))
        if values:
            lines.append('Values: %s' % ', '.join(
                '<code>%s</code>' % html.escape(json.dumps(v)) for v in values))
        lines.append('<small>F1: open help</small>')
        return '<br>'.join(lines)


def help_style_sheet():
    return """
        body {{ color: {text}; }}
        h1 {{ color: {heading}; font-size: large; margin-top: 18px; margin-bottom: 6px; }}
        a {{ color: {link}; }}
        table {{ border-collapse: collapse; border-width: 1px; border-style: solid;
                 border-color: {border}; margin-bottom: 8px; }}
        th {{ background-color: {header}; text-align: left; }}
        th, td {{ border-width: 1px; border-style: solid; border-color: {border}; padding: 4px; }}
        code {{ font-family: Consolas, monospace; color: {code}; }}
        pre {{ font-family: Consolas, monospace; background-color: {code_bg}; white-space: pre-wrap; }}
        p.copy {{ margin-top: 6px; margin-bottom: 0px; font-size: small; }}
        """.format(text=HelpColors.TEXT.name(), heading=HelpColors.HEADING.name(),
                   link=HelpColors.LINK.name(), border=HelpColors.TABLE_BORDER.name(),
                   header=HelpColors.TABLE_HEADER_BACKGROUND.name(),
                   code=HelpColors.CODE_TEXT.name(), code_bg=HelpColors.CODE_BACKGROUND.name())


class HelpPanel(QWidget):
    """Searchable help with a table of contents and copyable examples."""
    message = Signal(str)

    def __init__(self, parent=None):
        super(HelpPanel, self).__init__(parent)
        self._examples = []
        self._matches = []
        self._current_match = -1

        self._search_edit = QLineEdit(placeholderText='Search help', clearButtonEnabled=True)
        self._search_edit.installEventFilter(self)
        self._search_edit.textChanged.connect(self._on_search_changed)
        self._prev_button = QToolButton(arrowType=Qt.UpArrow, autoRaise=True,
                                        toolTip='Previous match (Shift+Enter)')
        self._prev_button.clicked.connect(lambda: self._step_match(-1))
        self._next_button = QToolButton(arrowType=Qt.DownArrow, autoRaise=True,
                                        toolTip='Next match (Enter)')
        self._next_button.clicked.connect(lambda: self._step_match(1))
        self._count_label = QLabel()

        search_ly = QHBoxLayout()
        search_ly.setContentsMargins(4, 4, 4, 4)
        search_ly.addWidget(self._search_edit)
        search_ly.addWidget(self._prev_button)
        search_ly.addWidget(self._next_button)
        search_ly.addWidget(self._count_label)

        self._toc = QListWidget()
        self._toc.itemClicked.connect(self._on_toc_clicked)

        self._browser = QTextBrowser()
        self._browser.setOpenLinks(False)
        self._browser.anchorClicked.connect(self._on_anchor_clicked)
        self._browser.document().setDefaultStyleSheet(help_style_sheet())
        self._browser.verticalScrollBar().valueChanged.connect(self._sync_toc)

        splitter = QSplitter(Qt.Vertical)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._toc)
        splitter.addWidget(self._browser)
        splitter.setStretchFactor(1, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(search_ly)
        layout.addWidget(splitter)

        self._load()
        splitter.setSizes([self._toc.sizeHintForRow(0) * (self._toc.count() + 1), 1000])
        self._update_count()

    def sizeHint(self):
        return QSize(460, 600)

    def _load(self):
        try:
            text = HELP_FILE.read_text(encoding='utf-8')
        except OSError:
            text = '<p>Help file not found: %s</p>' % html.escape(str(HELP_FILE))

        def add_copy_link(m):
            self._examples.append(html.unescape(m.group(1)))
            return '<p class="copy" align="right"><a href="copy:%d">Copy</a></p>%s' % (
                len(self._examples) - 1, m.group(0))
        text = re.sub(r'<pre>(.*?)</pre>', add_copy_link, text, flags=re.DOTALL)
        self._browser.setHtml(text)

        self._headings = []
        block = self._browser.document().begin()
        while block.isValid():
            if block.blockFormat().headingLevel() == 1:
                self._headings.append(block)
                self._toc.addItem(QListWidgetItem(block.text().strip()))
            block = block.next()

    def show_section(self, anchor):
        self._browser.scrollToAnchor(anchor)

    def focus_search(self):
        self._search_edit.setFocus(Qt.ShortcutFocusReason)
        self._search_edit.selectAll()

    def _on_toc_clicked(self, item):
        block = self._headings[self._toc.row(item)]
        layout = self._browser.document().documentLayout()
        self._browser.verticalScrollBar().setValue(int(layout.blockBoundingRect(block).top()))

    def _sync_toc(self):
        top = self._browser.cursorForPosition(self._browser.viewport().rect().topLeft()).position()
        row = 0
        for i, block in enumerate(self._headings):
            if block.position() <= top + 1:
                row = i
        self._toc.blockSignals(True)
        self._toc.setCurrentRow(row)
        self._toc.blockSignals(False)

    def _on_anchor_clicked(self, url):
        target = url.toString()
        if target.startswith('copy:'):
            QGuiApplication.clipboard().setText(self._examples[int(target[5:])])
            self.message.emit('Example copied to the clipboard')
        elif target.startswith('#'):
            self._browser.scrollToAnchor(target[1:])
        else:
            QDesktopServices.openUrl(QUrl(target))

    def eventFilter(self, obj, event):
        if obj is self._search_edit and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self._step_match(-1 if event.modifiers() & Qt.ShiftModifier else 1)
                return True
            if event.key() == Qt.Key_Escape:
                self._search_edit.clear()
                return True
        return super(HelpPanel, self).eventFilter(obj, event)

    def _on_search_changed(self, text):
        self._matches = []
        document = self._browser.document()
        if text:
            cursor = document.find(text)
            while not cursor.isNull():
                self._matches.append(cursor)
                cursor = document.find(text, cursor)
        self._current_match = 0 if self._matches else -1
        self._show_matches()

    def _step_match(self, step):
        if self._matches:
            self._current_match = (self._current_match + step) % len(self._matches)
            self._show_matches()

    def _show_matches(self):
        selections = []
        for i, cursor in enumerate(self._matches):
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format.setBackground(HelpColors.SEARCH_CURRENT if i == self._current_match
                                           else HelpColors.SEARCH_MATCH)
            selections.append(selection)
        self._browser.setExtraSelections(selections)
        if self._current_match >= 0:
            cursor = QTextCursor(self._matches[self._current_match])
            cursor.clearSelection()
            self._browser.setTextCursor(cursor)
            self._browser.ensureCursorVisible()
        self._update_count()

    def _update_count(self):
        text = self._search_edit.text()
        if not text:
            self._count_label.setText('')
        elif self._matches:
            self._count_label.setText('%d/%d' % (self._current_match + 1, len(self._matches)))
        else:
            self._count_label.setText('No match')
        self._prev_button.setEnabled(len(self._matches) > 1)
        self._next_button.setEnabled(len(self._matches) > 1)
