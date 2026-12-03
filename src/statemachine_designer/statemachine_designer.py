#!/usr/bin/env python3

import functools
from importlib.metadata import version
import math
import os
import re
import sys
import traceback
from io import StringIO
from optparse import OptionParser

from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from PySide6.QtPrintSupport import QPrintPreviewDialog

SOFTWARE_VERSION = version('statemachine-designer')
# SOFTWARE_NAME, ORGANIZATION_NAME and ORGANIZATION_DOMAIN locate the QSettings
# storage (window geometry, recent files, editor font). Changing them loses the
# user's existing settings.
#   Windows: registry HKEY_CURRENT_USER\Software\<ORGANIZATION_NAME>\<SOFTWARE_NAME>
#   macOS:   ~/Library/Preferences/<reversed ORGANIZATION_DOMAIN>.<SOFTWARE_NAME>.plist
#            (the domain is only used on macOS)
SOFTWARE_NAME = 'Statemachine Designer'
ORGANIZATION_NAME = 'Statemachine Designer'
ORGANIZATION_DOMAIN = 'statemachine-designer.local'
MAX_RECENT_FILES = 5
TAB_WIDTH = 2

from .design_controller import DesignController
from .help_panel import HelpPanel, SchemaHelp, help_section, json_path_at, key_at
from .theme import Editor as EditorColors, Window as WindowColors


class JsonHighlighter(QSyntaxHighlighter):
    """Syntax highlighter for Foundation .smd JSON."""

    def __init__(self, parent):
        super(JsonHighlighter, self).__init__(parent)
        self._rebuild_rules()

    def _rebuild_rules(self):
        key_fmt = QTextCharFormat()
        key_fmt.setForeground(EditorColors.JSON_KEY)
        key_fmt.setFontWeight(QFont.Bold)

        string_fmt = QTextCharFormat()
        string_fmt.setForeground(EditorColors.JSON_STRING)

        number_fmt = QTextCharFormat()
        number_fmt.setForeground(EditorColors.JSON_NUMBER)

        bool_fmt = QTextCharFormat()
        bool_fmt.setForeground(EditorColors.JSON_KEYWORD)
        bool_fmt.setFontWeight(QFont.Bold)

        punct_fmt = QTextCharFormat()
        punct_fmt.setForeground(EditorColors.JSON_PUNCTUATION)

        self.fmts = {
            'key': key_fmt,
            'string': string_fmt,
            'number': number_fmt,
            'keyword': bool_fmt,
            'punct': punct_fmt,
        }
        # Strings first, then keys (keys must win over the string match on "name")
        self._string_re = re.compile(r'"([^"\\]|\\.)*"')
        self._key_re = re.compile(r'"([^"\\]|\\.)*"\s*:')
        self._other_rules = [
            (re.compile(r'\b-?\d+(\.\d+)?([eE][+-]?\d+)?\b'), number_fmt),
            (re.compile(r'\b(true|false|null)\b'), bool_fmt),
            (re.compile(r'[{}\[\],:]'), punct_fmt),
        ]

    def highlightBlock(self, text):
        covered = []

        def cover(start, end, fmt):
            self.setFormat(start, end - start, fmt)
            covered.append((start, end))

        def is_covered(pos):
            for s, e in covered:
                if s <= pos < e:
                    return True
            return False

        # 1) all JSON strings (values and keys)
        for m in self._string_re.finditer(text):
            cover(m.start(), m.end(), self.fmts['string'])
        # 2) keys overwrite string color (keep colon in punct/default)
        for m in self._key_re.finditer(text):
            # color only the quoted key, not the colon
            qend = m.start() + text[m.start():m.end()].rfind('"') + 1
            cover(m.start(), qend, self.fmts['key'])
        # 3) numbers / bools / punct outside strings
        for pattern, fmt in self._other_rules:
            for m in pattern.finditer(text):
                if not is_covered(m.start()):
                    self.setFormat(m.start(), m.end() - m.start(), fmt)


class LineNumberArea(QWidget):
    """Gutter showing 1-based line numbers for DesignEdit."""

    def __init__(self, editor):
        super(LineNumberArea, self).__init__(editor)
        self._editor = editor

    def sizeHint(self):
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self._editor.line_number_area_paint_event(event)


class DesignEdit(QPlainTextEdit):
    def __init__(self, document):
        super(DesignEdit, self).__init__()
        self.setDocument(document)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setUndoRedoEnabled(True)
        self.highlighter = JsonHighlighter(self.document())
        self.read_settings()
        # Error marks via ExtraSelections (survive rehighlight; visible underlines)
        self.other_error_fmt = QTextCharFormat()
        self.other_error_fmt.setUnderlineStyle(QTextCharFormat.WaveUnderline)
        self.other_error_fmt.setUnderlineColor(EditorColors.DESIGN_ERROR)
        self.other_error_fmt.setBackground(EditorColors.DESIGN_ERROR_BACKGROUND)
        self.json_error_fmt = QTextCharFormat()
        self.json_error_fmt.setUnderlineStyle(QTextCharFormat.WaveUnderline)
        self.json_error_fmt.setUnderlineColor(EditorColors.JSON_ERROR)
        self.json_error_fmt.setBackground(EditorColors.JSON_ERROR_BACKGROUND)
        self._schema_help = SchemaHelp()
        self._completer = QCompleter(self)
        self._completer.setModelSorting(QCompleter.CaseSensitivelySortedModel)
        self._completer.setCaseSensitivity(Qt.CaseSensitive)
        self._completer.setWrapAround(False)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.PopupCompletion)
        popup = QTreeView()
        popup.setHeaderHidden(True)
        popup.setRootIsDecorated(False)
        popup.setUniformRowHeights(True)
        popup.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._completer.setPopup(popup)
        self._completer.activated[QModelIndex].connect(self.insertCompletion)
        self.set_completion()
        self.highlighter.rehighlight()

        self._line_number_area = LineNumberArea(self)
        self.blockCountChanged.connect(self._update_line_number_area_width)
        self.updateRequest.connect(self._update_line_number_area)
        self._update_line_number_area_width(0)

    def line_number_area_width(self):
        digits = max(1, len(str(max(1, self.blockCount()))))
        return 8 + self.fontMetrics().horizontalAdvance('9') * digits

    def _update_line_number_area_width(self, _):
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_line_number_area(self, rect, dy):
        if dy:
            self._line_number_area.scroll(0, dy)
        else:
            self._line_number_area.update(
                0, rect.y(), self._line_number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_line_number_area_width(0)

    def resizeEvent(self, event):
        super(DesignEdit, self).resizeEvent(event)
        cr = self.contentsRect()
        self._line_number_area.setGeometry(
            QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def line_number_area_paint_event(self, event):
        painter = QPainter(self._line_number_area)
        painter.fillRect(event.rect(), EditorColors.GUTTER_BACKGROUND)
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = int(self.blockBoundingGeometry(block)
                  .translated(self.contentOffset()).top())
        bottom = top + int(self.blockBoundingRect(block).height())
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.setPen(EditorColors.GUTTER_TEXT)
                painter.drawText(
                    0, top,
                    self._line_number_area.width() - 4,
                    self.fontMetrics().height(),
                    Qt.AlignRight,
                    str(block_number + 1))
            block = block.next()
            top = bottom
            bottom = top + int(self.blockBoundingRect(block).height())
            block_number += 1

    def read_settings(self):
        settings = QSettings()
        group = 'DesignEditor'
        if group not in settings.childGroups() and \
           'SemanticsEditor' in settings.childGroups():
            group = 'SemanticsEditor'
        settings.beginGroup(group)
        settings.beginGroup('Font')
        family = settings.value('Family', 'Consolas')
        pointSize = int(settings.value('PointSize', 11))
        font = QFont(str(family), pointSize)
        font.setStyleHint(QFont.Monospace)
        self.document().setDefaultFont(font)
        settings.endGroup()
        settings.endGroup()
        if hasattr(self, '_line_number_area'):
            self._update_line_number_area_width(0)

    def set_completion(self, result=None):
        """Complete schema keys, plus the state and event names of a valid design."""
        entries = {key: description for key, description in self._schema_help.keys()
                   if not key.startswith('$')}
        document = result.document if result is not None else None
        if document is not None:
            for name in sorted(document.events):
                entries[name] = 'Event'
            for state in list(document.states) + list(document.composites):
                entries[state.local_name] = 'State' + (': ' + state.comment if state.comment else '')
        model = QStandardItemModel(self._completer)
        for name in sorted(entries):
            description = QStandardItem(entries[name])
            description.setForeground(EditorColors.COMPLETION_DESCRIPTION)
            model.appendRow([QStandardItem(name), description])
        self._completer.setModel(model)

    def help_path(self):
        """JSON key path at the text cursor, ending with the key under it if any."""
        cursor = self.textCursor()
        block = cursor.block()
        found = key_at(block.text(), cursor.positionInBlock())
        position = block.position() + found[1] if found else cursor.position()
        path = json_path_at(self.toPlainText(), position)
        return path + [found[0]] if found else path

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            cursor = self.cursorForPosition(self.viewport().mapFromGlobal(event.globalPos()))
            block = cursor.block()
            found = key_at(block.text(), cursor.positionInBlock())
            text = ''
            if found:
                path = json_path_at(self.toPlainText(), block.position() + found[1])
                text = self._schema_help.tooltip(path + [found[0]])
            if text:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super(DesignEdit, self).event(event)

    def insertCompletion(self, completion):
        completion = self._completer.completionModel().data(
            completion.siblingAtColumn(0))
        if self._completer.widget() is not self:
             return
        tc = self.textCursor()
        extra = len(completion) - len(self._completer.completionPrefix())
        if extra:
            tc.movePosition(QTextCursor.EndOfWord)
            tc.insertText(completion[-extra:])
            self.setTextCursor(tc)

    def _selected_blocks(self):
        cursor = self.textCursor()
        block = self.document().findBlock(cursor.selectionStart())
        if cursor.hasSelection():
            last_block = self.document().findBlock(cursor.selectionEnd()-1)
        else:
            last_block = block
        cursor.beginEditBlock()
        while True:
            cursor = QTextCursor(block)
            yield(block)
            if block == last_block:
                break
            block = block.next()
        cursor.endEditBlock()

    def keyPressEvent(self, event):
        """Reimplement tab handling, smart indentation on return and completion"""

        if self._completer.popup().isVisible():
            if event.key() == Qt.Key_Enter or \
               event.key() == Qt.Key_Return or \
               event.key() == Qt.Key_Escape or \
               event.key() == Qt.Key_Tab or \
               event.key() == Qt.Key_Backtab:
                event.ignore();
            return

        if event.key() == Qt.Key_Space and \
           event.modifiers() & Qt.ControlModifier:
            tc = self.textCursor()
            tc.select(QTextCursor.WordUnderCursor)
            completionPrefix = tc.selectedText()
            self._completer.setCompletionPrefix(completionPrefix)
            self._completer.popup().setCurrentIndex(
                self._completer.completionModel().index(0, 0))
            popup = self._completer.popup()
            popup.resizeColumnToContents(0)
            popup.resizeColumnToContents(1)
            cr = self.cursorRect()
            cr.setWidth(min(popup.columnWidth(0) + popup.columnWidth(1) +
                            popup.verticalScrollBar().sizeHint().width() + 8, 600))
            self._completer.complete(cr)

        elif event.key() == Qt.Key_Tab:
            # ctrl-tab rejected, reserved for tab change
            if event.modifiers() & Qt.ControlModifier:
                event.setAccepted(False)
                return

            cursor = self.textCursor()

            # Tab without selection: add spaces on the left of the cursor
            # until it is aligned on a tab stop
            if not cursor.hasSelection():
                position = cursor.position()
                pos_in_line = position - cursor.block().position()
                nb_add = TAB_WIDTH - (pos_in_line % TAB_WIDTH)
                cursor.insertText(' ' * nb_add)
                #if event.modifiers() & Qt.ControlModifier:
                #    self.inc_state_nesting()

            # Tab with selection: add tab_width spaces at the beginning of
            # each selected line
            else:
                insert_text = ' ' * TAB_WIDTH
                block = self.document().findBlock(cursor.selectionStart())
                last_block = self.document().findBlock(cursor.selectionEnd()-1)
                cursor.beginEditBlock()
                while True:
                    cursor = QTextCursor(block)
                    cursor.insertText(insert_text)
                    if block == last_block:
                        break
                    block = block.next()
                cursor.endEditBlock()
                #if event.modifiers() & Qt.ControlModifier:
                #    self.inc_state_nesting()

        elif event.key() == Qt.Key_Backtab:
            # shift-ctrl-tab rejected, reserved for tab change
            if event.modifiers() & Qt.ControlModifier:
                event.setAccepted(False)
                return

            cursor = self.textCursor()

            # BackTab without no selection: remove spaces on the left of the
            # cursor until it is aligned on a tab stop
            if not cursor.hasSelection():
                position = cursor.position()
                pos_in_line = position - cursor.block().position()
                if pos_in_line:
                    nb_remove = 1 + (pos_in_line-1) % TAB_WIDTH
                else:
                    nb_remove = 0
                for i in range(nb_remove):
                    if not self.document().characterAt(position-1).isspace():
                        return
                    cursor.deletePreviousChar()
                    position -= 1
                #if event.modifiers() & Qt.ControlModifier:
                #    self.dec_state_nesting()

            # BackTab with selection: remove tab_width spaces from the beginning
            # of selected each line
            else:
                block = self.document().findBlock(cursor.selectionStart())
                last_block = self.document().findBlock(cursor.selectionEnd()-1)
                cursor.beginEditBlock()
                while True:
                    cursor = QTextCursor(block)
                    for i in range(TAB_WIDTH):
                        if 1 >= block.length() or \
                            not self.document().characterAt(cursor.position()).isspace():
                            break
                        cursor.deleteChar()
                    if block == last_block:
                        break
                    block = block.next()
                cursor.endEditBlock()
                #if event.modifiers() & Qt.ControlModifier:
                #    self.dec_state_nesting()

        elif event.key() == Qt.Key_Return:
            cursor = self.textCursor()
            position = QTextCursor(cursor.block()).position()
            position_end = position + cursor.block().length() - 1
            ins = '\n'
            while self.document().characterAt(position).isspace() and \
                  position < position_end:
                ins += ' '
                position += 1

            cursor.insertText(ins)

        else:
            super(DesignEdit, self).keyPressEvent(event)

    def clear_error_marks(self):
        self.setExtraSelections([])

    def display_errors(self, errors, level=2):
        """Highlight error spans with ExtraSelections (not wiped by syntax highlight)."""
        if not errors:
            self.clear_error_marks()
            return
        fmt = self.json_error_fmt if level == 1 else self.other_error_fmt
        selections = []
        for err in errors:
            line = err[0]
            columns = err[1]
            block = self.document().findBlockByLineNumber(line - 1)
            if not block.isValid():
                continue
            s = max(0, int(columns[0]))
            e = max(int(columns[1]), s + 1)
            # Clamp to block content (exclude trailing newline)
            max_col = max(0, block.length() - 1)
            s = min(s, max_col)
            e = min(e, max_col)
            if e <= s:
                e = min(s + 1, max_col) if max_col else s
            cursor = QTextCursor(block)
            cursor.setPosition(block.position() + s)
            cursor.setPosition(block.position() + e, QTextCursor.KeepAnchor)
            sel = QTextEdit.ExtraSelection()
            sel.cursor = cursor
            sel.format = fmt
            selections.append(sel)
        self.setExtraSelections(selections)


class StatusBar(QStatusBar):
    jumpToError = Signal(tuple)

    def __init__(self, parent=None):
        super(StatusBar, self).__init__(parent)
        self._errors = []
        self._level = 0
        self._current_error = None
        self._errors_wg = QToolButton()
        # Button click jumps; menu arrow lists all errors
        self._errors_wg.setPopupMode(QToolButton.MenuButtonPopup)
        self._errors_wg.setToolTip('Go to error (line / column)')
        self._errors_wg.clicked.connect(self._on_errors_clicked)
        self.addPermanentWidget(self._errors_wg)
        self.display_build_status([])

    def display_build_status(self, errors, level=0):
        self._errors = errors
        self._level = level
        nb_errors = len(errors)
        if nb_errors == 0:
            self._current_error = None
            self._errors_wg.setText('No errors')
            self._errors_wg.setMenu(None)
        else:
            prefix = 'JSON' if level == 1 else 'SM'
            self._wrapped = []
            menu = QMenu(self.parentWidget())
            for error in self._errors:
                wrapper = functools.partial(self.signal_jumpToError, error)
                self._wrapped.append(wrapper)
                menu.addAction('%s line %d: %s' % (prefix, error[0], error[2]), wrapper)
            self._errors_wg.setMenu(menu)
            self.display_error(self._errors[0])

    def display_error(self, error):
        self._current_error = error
        prefix = 'JSON' if getattr(self, '_level', 0) == 1 else 'SM'
        self._errors_wg.setText('%s line %d: %s' %
                                 (prefix, error[0], error[2]))

    def _on_errors_clicked(self):
        if self._current_error is not None:
            self.jumpToError.emit(self._current_error)
        elif self._errors:
            self.jumpToError.emit(self._errors[0])

    def signal_jumpToError(self, error):
        self.jumpToError.emit(error)


class MainWindow(QMainWindow):

    def __init__(self, file_name):
        super(MainWindow, self).__init__(None)
        self._controller = DesignController(self)
        self._model = self._controller.model()
        self._diagram_ctrls = {}  # view widget: DiagramController
        self._build_errors = []
        self._cur_build_error = -1
        self.wrapped = []
        self._borders = []
        self._file_watcher = QFileSystemWatcher()
        self._recent_file_actions = []
        self.setAcceptDrops(True)
        self._menu_actions = {}
        self._build_level = 0

        def add_menus(menu, items):
            for text, slot, shortcut in items:
                if text:
                    action = menu.addAction(text, slot, shortcut)
                    self._menu_actions[text] = action
                else:
                    menu.addSeparator()
        def add_menu_group(menu, func, items):
            group = QActionGroup(self)
            for item in items:
                wrapper = functools.partial(func, item[1])
                self.wrapped.append(wrapper)
                menu_action = QAction(item[0], group, checkable=True, triggered=wrapper)
                menu.addAction(menu_action)
                menu_action.setChecked(item[2])



        self._tabs_wg = QTabWidget()
        self._tabs_wg.setDocumentMode(True)
        self._tabs_wg.setMovable(True)
        self._tabs_wg.setTabsClosable(True)

        self._design_page = QWidget()
        design_ly = QVBoxLayout(self._design_page)
        design_ly.setContentsMargins(0,0,0,0)
        design_ly.setSpacing(0)
        search_ly = QHBoxLayout()
        search_ly.setContentsMargins(0,0,0,0)
        search_ly.setSpacing(0)
        search_ly.addStretch(0)
        self._search_wg = QWidget()
        design_ly.addWidget(self._search_wg)
        self._search_wg.setLayout(search_ly)
        search_ly.addWidget(QLabel('Find:'))
        search_ly.addSpacing(5)
        self._find_prev_wg = QToolButton(arrowType=Qt.LeftArrow)
        search_ly.addWidget(self._find_prev_wg)
        self._find_next_wg = QToolButton(arrowType=Qt.RightArrow)
        search_ly.addWidget(self._find_next_wg)
        self._find_combo_wg = QLineEdit()
        self._find_combo_wg.setSizePolicy(QSizePolicy.MinimumExpanding, QSizePolicy.Fixed)
        #self._find_combo_wg.setInsertPolicy(QComboBox.InsertAtTop)
        #self._find_combo_wg.setEditable(True)
        search_ly.addSpacing(5)
        search_ly.addWidget(self._find_combo_wg)
        search_ly.addSpacing(5)
        self._find_done_wg = QPushButton('Done')
        search_ly.addWidget(self._find_done_wg)
        self.design_text = DesignEdit(self._model.document())
        design_ly.addWidget(self.design_text)
        self._search_wg.hide()

        self.setCentralWidget(self._tabs_wg)

        # Create the outline dock
        self._outline_wg = QTreeWidget()
        palette = self._outline_wg.palette()
        palette.setColor(QPalette.Inactive, QPalette.Base, WindowColors.OUTLINE_BACKGROUND_INACTIVE)
        palette.setColor(QPalette.Active, QPalette.Base, WindowColors.OUTLINE_BACKGROUND_ACTIVE)
        self._outline_wg.setPalette(palette)
        self._outline_wg.setColumnCount(1)
        self._outline_wg.header().hide()
        self._ol_states_wg = QTreeWidgetItem(('STATES',))
        self._ol_states_wg.setFlags(Qt.ItemIsEnabled)
        self._ol_events_wg = QTreeWidgetItem(('EVENTS',))
        self._ol_events_wg.setFlags(Qt.ItemIsEnabled)
        self._ol_guards_wg = QTreeWidgetItem(('GUARDS',))
        self._ol_guards_wg.setFlags(Qt.ItemIsEnabled)
        self._ol_actions_wg = QTreeWidgetItem(('ACTIONS',))
        self._ol_actions_wg.setFlags(Qt.ItemIsEnabled)
        headerBrush = QBrush(WindowColors.OUTLINE_HEADER)
        for item in (self._ol_states_wg, self._ol_events_wg, self._ol_guards_wg, self._ol_actions_wg):
            item.setForeground(0, headerBrush)
            self._outline_wg.addTopLevelItem(item)
            self._outline_wg.expandItem(item)

        outline_dock = QDockWidget('Outline')
        outline_dock.setObjectName('OutlineDock')
        outline_dock.setWidget(self._outline_wg)
        self._outline_dock = outline_dock
        self._outline_dock.setTitleBarWidget(QWidget())
        self.addDockWidget(Qt.LeftDockWidgetArea, outline_dock)

        self._help_panel = HelpPanel()
        self._help_dock = QDockWidget('Help')
        self._help_dock.setObjectName('HelpDock')
        self._help_dock.setWidget(self._help_panel)
        self.addDockWidget(Qt.RightDockWidgetArea, self._help_dock)
        self._setup_simulation_dock()
        self._help_dock.hide()

        self._status_bar = StatusBar()
        self.setStatusBar(self._status_bar)
        self._help_panel.message.connect(lambda text: self._status_bar.showMessage(text, 3000))

        # Create menus
        fileMenu = self.menuBar().addMenu('File')
        add_menus(fileMenu, (
                    ('New', self.cmd_new, QKeySequence.New),
                    ('&Open...', self.cmd_open, QKeySequence.Open),
                    ('&Save', self.cmd_save, QKeySequence.Save),
                    ('Save as...', self.cmd_save_as, QKeySequence.SaveAs),
                    ('', None, None),
                    ('New View', self.cmd_new_diagram, QKeySequence()),
                    ('', None, None),
                    ('Print...', self.cmd_print, QKeySequence.Print),
                    ('Export...', self.cmd_export, QKeySequence()),
                    ('Import...', self.cmd_import, QKeySequence()),
                    ('', None, None),
                 ))
        for i in range(MAX_RECENT_FILES):
            action = QAction(self)
            self._recent_file_actions.append(action)
            action.setVisible(False)
            fileMenu.addAction(action)
            action.triggered.connect(self.cmd_open_recent_file)
        self._recent_file_separator = fileMenu.addSeparator()
        add_menus(fileMenu, (
            ('&Quit', self.cmd_quit, 'Alt+F4'),
                ))

        searchMenu = self.menuBar().addMenu('Search')
        add_menus(searchMenu, (
                    ("Find...", self.cmd_find, QKeySequence.Find),
                    ("Find Next", self.cmd_find_next, QKeySequence.FindNext),
                    ("Find Previous", self.cmd_find_prev, QKeySequence.FindPrevious),
                    ('', None, None),
                    ("Next error", self.cmd_next_error, 'F4'),
                    ("Previous error", self.cmd_prev_error, 'Shift+F4'),
                 ))

        editMenu = self.menuBar().addMenu('Edit')
        style = self.style()
        undo_action = QAction(
            style.standardIcon(QStyle.SP_ArrowBack), 'Undo', self)
        undo_action.setShortcut(QKeySequence.Undo)  # Ctrl+Z
        undo_action.triggered.connect(self.cmd_undo)
        undo_action.setEnabled(False)
        editMenu.addAction(undo_action)
        self._menu_actions['Undo'] = undo_action
        redo_action = QAction(
            style.standardIcon(QStyle.SP_ArrowForward), 'Redo', self)
        redo_action.setShortcut(QKeySequence.Redo)  # Ctrl+Y on Windows
        # Ensure Ctrl+Y even if the platform Redo sequence differs
        redo_action.setShortcuts([QKeySequence.Redo, QKeySequence('Ctrl+Y')])
        redo_action.triggered.connect(self.cmd_redo)
        redo_action.setEnabled(False)
        editMenu.addAction(redo_action)
        self._menu_actions['Redo'] = redo_action
        editMenu.addSeparator()
        add_menus(editMenu, (
                    ("Auto colorize all states", self.cmd_auto_colorize, QKeySequence()),
                    ("Auto layout all states", self.cmd_auto_layout, QKeySequence()),
                 ))
        self._undo_available = False
        self._redo_available = False
        self.design_text.undoAvailable.connect(self._on_undo_available)
        self.design_text.redoAvailable.connect(self._on_redo_available)

        viewMenu = self.menuBar().addMenu('View')
        viewMenu.addAction(self._outline_dock.toggleViewAction())
        viewMenu.addAction(self._sim_dock.toggleViewAction())
        viewMenu.addAction(self._help_dock.toggleViewAction())
        viewMenu.addSeparator()
        add_menus(viewMenu, (
                    ("Zoom in", self.cmd_zoom_in, 'Ctrl++'),
                    ("Zoom out", self.cmd_zoom_out, 'Ctrl+-'),
                    ("100%", self.cmd_zoom_100, 'Ctrl+='),
                 ))


        helpMenu = self.menuBar().addMenu('Help')
        add_menus(helpMenu, (
                    ("Help", self.cmd_help, QKeySequence.HelpContents),
                    ('', None, None),
                    ("About...", self.cmd_about, QKeySequence()),
                 ))

        self.update_title()
        self._tabs_wg.currentChanged.connect(self.currentTabChanged)
        self._tabs_wg.tabCloseRequested.connect(self.tabCloseRequested)
        self._model.validated.connect(self._on_validated)
        self._model.dirtyChanged.connect(self.setWindowModified)
        self._controller.diagramAdded.connect(self._on_diagram_added)
        self._controller.diagramsCleared.connect(self._on_diagrams_cleared)
        self._controller.currentFileChanged.connect(self.set_current_file)
        self._find_combo_wg.installEventFilter(self)
        self._find_combo_wg.returnPressed.connect(self.cmd_find_next)
        self._find_prev_wg.clicked.connect(self.cmd_find_prev)
        self._find_next_wg.clicked.connect(self.cmd_find_next)
        self._find_done_wg.clicked.connect(self.cmd_find_done)
        self._status_bar.jumpToError.connect(self.cmd_jump_to_error)
        self._file_watcher.fileChanged.connect(self.file_changed)
        self.update_recent_file_actions()

        self.read_settings()

        if file_name:
            finf = QFileInfo(file_name)
            file_base = finf.absolutePath() + '/' + finf.completeBaseName()
            loaded = self.load_files(file_base)
        else:
            loaded = False

        if not loaded:
            self._controller.reset(True)

    def cmd_new(self):
        # ask for confirmation before losing current changes
        if not self.offer_save():
            return

        self._controller.reset(True)

    def cmd_open(self):
        # ask for confirmation before losing current changes
        if not self.offer_save():
            return

        # ask for file name to open
        (file_name, filter) = QFileDialog.getOpenFileName(self,
                    SOFTWARE_NAME + ' - Open', self._controller.file_base(),
                    'Design (*.smd);;View (*.smv)')
        if not file_name:
            return

        # ok, load for real
        finf = QFileInfo(file_name)
        file_base = finf.path() + '/' + finf.completeBaseName()
        self.load_files(file_base)


    def cmd_save(self):
        if not self._controller.file_base():
            return self.cmd_save_as()
        else:
            return self.save_files(self._controller.file_base())

    def cmd_save_as(self):
        # ask for file name to save
        (file_name, filter) = QFileDialog.getSaveFileName(self,
                            SOFTWARE_NAME + ' - Save As', self._controller.file_base(),
                            "Design (*.smd)",
                            options=QFileDialog.DontConfirmOverwrite)
        if not file_name:
            return False

        # remove user-appended extensions
        lower = file_name.lower()
        if lower.endswith('.smd') or lower.endswith('.smv'):
            file_name = file_name[:-4]

        # ask for confirmation before overwriting
        finf = QFileInfo(file_name)
        file_base = finf.path() + '/' + finf.completeBaseName()
        smd_name = file_base + '.smd'
        smv_name = file_base + '.smv'
        exists = []
        if QFile.exists(smd_name):
            exists.append(str(QDir.toNativeSeparators(smd_name)))
        if QFile.exists(smv_name):
            exists.append(str(QDir.toNativeSeparators(smv_name)))
        if exists:
            if len(exists) > 1:
                exists.append('already exist. Do you want to replace them?')
            else:
                exists.append('already exists. Do you want to replace it?')
            msg = '\n'.join(exists)
            res = QMessageBox.warning(self, SOFTWARE_NAME,
                          msg,
                          QMessageBox.Yes | QMessageBox.No,
                          QMessageBox.No)
            if res == QMessageBox.No:
                return False

        # ok, save for real
        return self.save_files(file_base)

    def cmd_open_recent_file(self):
        action = self.sender()
        if action:
            if not self.offer_save():
                return
            self.load_files(action.data())

    def cmd_quit(self):
        if self.offer_save():
            self.write_settings()
            QCoreApplication.quit()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        # ask for confirmation before losing current changes
        if not self.offer_save():
            return

        # ask for file name to open
        file_name = event.mimeData().urls()[0].toLocalFile()

        # ok, load for real
        finf = QFileInfo(file_name)
        file_base = finf.path() + '/' + finf.completeBaseName()
        self.load_files(file_base)


    def cmd_about(self):
        message = QMessageBox(self)
        message.setWindowTitle(SOFTWARE_NAME)
        message.setTextFormat(Qt.RichText)
        message.setTextInteractionFlags(Qt.TextBrowserInteraction)
        message.setText(
            f'<p><b>{SOFTWARE_NAME} {SOFTWARE_VERSION}</b></p>'
            '<p>Foundation state machine designer (.smd / .smv).</p>'
            '<p>Project: <a href="https://github.com/pierre-quelin/'
            'statemachine-designer">Statemachine Designer</a>.</p>'
            '<p>Code is generated by <a href="https://github.com/pierre-quelin/'
            'Foundation/tree/main/src/tools/statemachine_gen">statemachine_gen'
            '</a>, part of Foundation.</p>'
            '<p>Qt 6 is available under commercial licenses or open-source '
            '(<a href="https://opensource.org/license/lgpl-3-0">LGPLv3</a> or '
            '<a href="https://opensource.org/license/gpl-3-0">GPLv3</a>). See '
            '<a href="https://doc.qt.io/qt-6/licensing.html">Qt licensing</a>.</p>'
            '<p>PySide6 (Qt for Python) is available under commercial licenses '
            'or open-source (<a href="https://opensource.org/license/lgpl-3-0">'
            'LGPLv3</a>, <a href="https://opensource.org/license/gpl-2-0">GPLv2'
            '</a> or <a href="https://opensource.org/license/gpl-3-0">GPLv3</a>). '
            'See <a href="https://doc.qt.io/qtforpython-6/">Qt for Python</a> '
            'and <a href="https://pypi.org/project/PySide6/">PyPI</a>.</p>'
        )
        message.exec()

    def cmd_help(self):
        """Show the help panel, at the section of the key under the editor cursor."""
        self._help_dock.show()
        self._help_dock.raise_()
        if self.design_text.hasFocus():
            section = help_section(self.design_text.help_path())
            # The browser is laid out only once the dock is visible
            QTimer.singleShot(0, lambda: self._help_panel.show_section(section))

    def _current_diagram_ctrl(self):
        """Controller of the visible view, or None on the Design tab."""
        return self._diagram_ctrls.get(self._tabs_wg.currentWidget())

    def _export_diagram_ctrl(self):
        """Controller of the visible view, else of the first view."""
        ctrl = self._current_diagram_ctrl()
        if ctrl is None:
            diagrams = self._controller.diagrams()
            if diagrams:
                ctrl = diagrams[0]
        return ctrl

    def preview_print(self, printer):
        ctrl = self._current_diagram_ctrl()
        if ctrl is not None:
            painter = QPainter(printer)
            ctrl.render(painter)
            painter.end()
        else:
            self.design_text.print_(printer)

    def cmd_print(self):
        dialog = QPrintPreviewDialog()
        dialog.paintRequested.connect(self.preview_print)
        dialog.exec()

    def _setup_simulation_dock(self):
        self._sim = None
        self._sim_guard_checks = {}
        self._sim_dock = QDockWidget('Simulation', self)
        self._sim_dock.setObjectName('SimulationDock')
        panel = QWidget(self._sim_dock)
        layout = QVBoxLayout(panel)

        top = QHBoxLayout()
        self._sim_state_lbl = QLabel('State: -')
        reset_btn = QPushButton('Start / Reset')
        reset_btn.clicked.connect(self._sim_reset)
        top.addWidget(self._sim_state_lbl, 1)
        top.addWidget(reset_btn)
        layout.addLayout(top)

        self._sim_guards_box = QGroupBox('Guards')
        self._sim_guards_layout = QVBoxLayout(self._sim_guards_box)
        layout.addWidget(self._sim_guards_box)

        self._sim_events_box = QGroupBox('Events')
        self._sim_events_layout = QVBoxLayout(self._sim_events_box)
        layout.addWidget(self._sim_events_box)

        self._sim_log = QPlainTextEdit()
        self._sim_log.setReadOnly(True)
        layout.addWidget(self._sim_log, 1)

        self._sim_dock.setWidget(panel)
        self._sim_dock.setTitleBarWidget(QWidget())
        self.addDockWidget(Qt.LeftDockWidgetArea, self._sim_dock)
        self.setTabPosition(Qt.LeftDockWidgetArea, QTabWidget.North)
        self.tabifyDockWidget(self._outline_dock, self._sim_dock)
        self._outline_dock.raise_()
        self._sim_dock.visibilityChanged.connect(
            lambda visible: visible and self._sim is None and self._controller._model.text().strip() and self._sim_reset()
        )
        self._sim_dock.toggleViewAction().triggered.connect(
            lambda checked: checked and self._sim_reset()
        )

    def _sim_clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _sim_reset(self):
        from . import smd_parser, smd_simulator

        try:
            doc = smd_parser.parse(self._controller._model.text())
        except Exception as exc:
            QMessageBox.warning(self, SOFTWARE_NAME, f'Cannot simulate:\n{exc}')
            return
        prev_guards = {g: cb.isChecked() for g, cb in self._sim_guard_checks.items()}
        self._sim = smd_simulator.SmdSimulator(doc)
        self._sim_log.clear()
        self._sim_clear_layout(self._sim_guards_layout)
        self._sim_guard_checks = {}
        guard_names = sorted({
            tr.guard for tr in doc.transitions if tr.guard
        })
        for g in guard_names:
            cb = QCheckBox(g)
            cb.setChecked(prev_guards.get(g, False))
            cb.toggled.connect(self._sim_on_guard_toggled)
            self._sim_guards_layout.addWidget(cb)
            self._sim_guard_checks[g] = cb
        self._sim_refresh_ui()
        self._sim_on_guard_toggled()

    def _sim_on_guard_toggled(self):
        if self._sim is None:
            return
        st = self._sim._states_by_q.get(self._sim.current_state)
        if st and st.entry_check:
            self._sim_step('check')

    def _sim_refresh_ui(self):
        if self._sim is None:
            return
        self._sim_state_lbl.setText(f'State: {self._sim.current_state}')
        ctrl = self._export_diagram_ctrl()
        if ctrl is not None:
            ctrl.highlight_state(self._sim.current_state)
        self._sim_clear_layout(self._sim_events_layout)
        events = self._sim.available_events()
        for ev in events:
            btn = QPushButton(ev)
            btn.clicked.connect(lambda checked=False, e=ev: self._sim_step(e))
            self._sim_events_layout.addWidget(btn)

    def _sim_step(self, event):
        from .smd_simulator import SimulationError

        if self._sim is None:
            return
        guards = {g: cb.isChecked() for g, cb in self._sim_guard_checks.items()}
        try:
            res = self._sim.step(event, guards)
        except SimulationError as exc:
            QMessageBox.warning(self, SOFTWARE_NAME, str(exc))
            return
        acts = ', '.join(res.actions) if res.actions else '-'
        self._sim_log.appendPlainText(
            f'{res.from_state} --({res.event})--> {res.to_state} [{acts}]'
        )
        self._sim_refresh_ui()

    def cmd_export(self):
        """Single Export… dialog: PDF / SVG / PNG (view) or PlantUML (design)."""
        filters = (
            'PDF (*.pdf);;'
            'SVG (*.svg);;'
            'PNG (*.png);;'
            'PlantUML (*.puml *.plantuml);;'
            'Mermaid (*.mmd)'
        )
        path, selected = QFileDialog.getSaveFileName(
            self, SOFTWARE_NAME + ' - Export',
            self._controller.file_base() or 'view',
            filters)
        if not path:
            return
        selected = selected or ''
        lower = path.lower()

        def _ensure_ext(ext):
            nonlocal path
            if not lower.endswith(ext):
                path += ext

        if 'PlantUML' in selected or lower.endswith(('.puml', '.plantuml')):
            if not lower.endswith(('.puml', '.plantuml')):
                path += '.puml'
            error = self._controller.export_plantuml(path)
            if error:
                QMessageBox.warning(self, SOFTWARE_NAME, error)
            return

        if 'Mermaid' in selected or lower.endswith('.mmd'):
            _ensure_ext('.mmd')
            error = self._controller.export_mermaid(path)
            if error:
                QMessageBox.warning(self, SOFTWARE_NAME, error)
            return

        if 'SVG' in selected or lower.endswith('.svg'):
            _ensure_ext('.svg')
            fmt = 'SVG'
        elif 'PNG' in selected or lower.endswith('.png'):
            _ensure_ext('.png')
            fmt = 'PNG'
        else:
            _ensure_ext('.pdf')
            fmt = 'PDF'

        ctrl = self._export_diagram_ctrl()
        if ctrl is None:
            QMessageBox.information(self, SOFTWARE_NAME, 'No view to export.')
            return
        if fmt == 'SVG':
            ok = ctrl.export_svg(path, title=SOFTWARE_NAME)
        elif fmt == 'PNG':
            ok = ctrl.export_png(path)
        else:
            ok = ctrl.export_pdf(path)
        if not ok:
            QMessageBox.warning(self, SOFTWARE_NAME, 'Failed to export %s.' % fmt)

    def cmd_copy_image(self):
        ctrl = self._export_diagram_ctrl()
        if ctrl is None:
            QMessageBox.information(self, SOFTWARE_NAME, 'No view to copy.')
            return
        image = ctrl.render_image()
        if image is None:
            QMessageBox.warning(self, SOFTWARE_NAME, 'Failed to render diagram image.')
            return
        QGuiApplication.clipboard().setImage(image)

    def cmd_copy_mermaid(self):
        from .smd_mermaid import emit_mermaid_from_smd_text

        try:
            text = emit_mermaid_from_smd_text(self._controller._model.text())
        except ValueError as exc:
            QMessageBox.warning(self, SOFTWARE_NAME, 'Cannot export Mermaid:\n%s' % exc)
            return
        QGuiApplication.clipboard().setText(text)

    def cmd_copy_plantuml(self):
        from .smd_plantuml import PlantUmlDiagramMode, emit_plantuml_from_smd_text

        try:
            text = emit_plantuml_from_smd_text(
                self._controller._model.text(),
                mode=PlantUmlDiagramMode.Logical,
            )
        except ValueError as exc:
            QMessageBox.warning(self, SOFTWARE_NAME, 'Cannot export PlantUML:\n%s' % exc)
            return
        QGuiApplication.clipboard().setText(text)

    def cmd_import(self):
        if not self.offer_save():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, SOFTWARE_NAME + ' - Import',
            self._controller.file_base() or '',
            'Supported files (*.puml *.plantuml);;All files (*.*)')
        if not path:
            return
        src = QFile(path)
        if not src.open(QIODevice.ReadOnly):
            QMessageBox.warning(
                self, SOFTWARE_NAME,
                'Cannot open %s' % QDir.toNativeSeparators(path))
            return
        raw = bytes(src.readAll()).decode('utf-8')
        src.close()
        kind = self._detect_import_kind(path, raw)
        if kind != 'plantuml':
            QMessageBox.warning(
                self, SOFTWARE_NAME,
                'Unrecognized file format:\n%s' % QDir.toNativeSeparators(path))
            return
        error = self._controller.import_plantuml(raw)
        if error:
            QMessageBox.critical(self, SOFTWARE_NAME, error)

    @staticmethod
    def _detect_import_kind(path, text):
        """Detect import format from extension and/or content."""
        lower = path.lower()
        head = text.lstrip()[:200].lower()
        if lower.endswith(('.puml', '.plantuml')) or '@startuml' in head:
            return 'plantuml'
        return None

    def cmd_zoom_100(self):
        ctrl = self._current_diagram_ctrl()
        if ctrl is not None:
            ctrl.zoom_100()

    def cmd_zoom_in(self):
        ctrl = self._current_diagram_ctrl()
        if ctrl is not None:
            ctrl.zoom_in()

    def cmd_zoom_out(self):
        ctrl = self._current_diagram_ctrl()
        if ctrl is not None:
            ctrl.zoom_out()

    def closeEvent(self, event):
        if self.offer_save():
            self.write_settings()
        else:
            event.ignore()

    def cmd_find(self):
        if self._help_panel.isAncestorOf(QApplication.focusWidget()):
            self._help_panel.focus_search()
            return
        cursor = self.design_text.textCursor()
        text = cursor.selectedText()
        if text:
            self._find_combo_wg.setText(text)
        self._search_wg.show()
        self._find_combo_wg.setFocus(Qt.OtherFocusReason)
        self._find_combo_wg.selectAll()

    def cmd_find_done(self):
        self._search_wg.hide()

    def cmd_find_next(self):
        self.design_text.find(self._find_combo_wg.text())

    def cmd_find_prev(self):
        self.design_text.find(self._find_combo_wg.text(), QTextDocument.FindBackward)

    def cmd_undo(self):
        ctrl = self._current_diagram_ctrl()
        if ctrl is not None:
            ctrl.undo_stack().undo()
        else:
            self.design_text.undo()

    def cmd_redo(self):
        ctrl = self._current_diagram_ctrl()
        if ctrl is not None:
            ctrl.undo_stack().redo()
        else:
            self.design_text.redo()

    def _on_undo_available(self, available):
        self._undo_available = available
        self._update_undo_redo_actions()

    def _on_redo_available(self, available):
        self._redo_available = available
        self._update_undo_redo_actions()

    def _update_undo_redo_actions(self):
        ctrl = self._current_diagram_ctrl()
        if ctrl is not None:
            stack = ctrl.undo_stack()
            can_undo, can_redo = stack.canUndo(), stack.canRedo()
        else:
            can_undo, can_redo = self._undo_available, self._redo_available
        if 'Undo' in self._menu_actions:
            self._menu_actions['Undo'].setEnabled(can_undo)
        if 'Redo' in self._menu_actions:
            self._menu_actions['Redo'].setEnabled(can_redo)

    def cmd_auto_layout(self):
        ctrl = self._current_diagram_ctrl()
        if ctrl is not None:
            ctrl.auto_layout()

    def cmd_auto_colorize(self):
        ctrl = self._current_diagram_ctrl()
        if ctrl is not None:
            ctrl.auto_colorize()

    def _on_validated(self, result):
        """Show the design validation result (JSON + SM). Not a code build."""
        self._build_errors = result.errors
        self._build_level = result.level
        self._cur_build_error = -1
        self._status_bar.display_build_status(self._build_errors, level=result.level)
        self.design_text.display_errors(self._build_errors, level=result.level)
        self.design_text.set_completion(result)

        def update_tree(wg, children):
            while wg.childCount():
                wg.removeChild(wg.child(0))
            for child in sorted(children):
                item = QTreeWidgetItem((child,))
                item.setFlags(Qt.ItemIsEnabled)
                wg.addChild(item)

        update_tree(self._ol_states_wg, result.all_states)
        all_events_names = set(result.all_events)
        if '' in all_events_names:
            all_events_names.remove('')
        update_tree(self._ol_events_wg, all_events_names)
        update_tree(self._ol_guards_wg, result.all_guards)
        update_tree(self._ol_actions_wg, result.all_actions)

    def cmd_next_error(self):
        if self._cur_build_error < (len(self._build_errors)-1):
            self._cur_build_error += 1
        if self._cur_build_error != -1:
            self.cmd_jump_to_error(self._build_errors[self._cur_build_error])

    def cmd_prev_error(self):
        if self._cur_build_error > 0:
            self._cur_build_error -= 1
        if self._cur_build_error != -1:
            self.cmd_jump_to_error(self._build_errors[self._cur_build_error])

    def cmd_jump_to_error(self, error):
        # Ensure Design tab is visible
        if self._tabs_wg.currentWidget() is not self._design_page:
            self._tabs_wg.setCurrentWidget(self._design_page)
        block = self.design_text.document().findBlockByLineNumber(error[0] - 1)
        if not block.isValid():
            return
        col0 = max(0, int(error[1][0]))
        col1 = max(col0 + 1, int(error[1][1]))
        max_col = max(0, block.length() - 1)
        col0 = min(col0, max_col)
        col1 = min(col1, max_col if max_col else col0 + 1)
        cursor = self.design_text.textCursor()
        cursor.setPosition(block.position() + col0)
        cursor.setPosition(block.position() + col1, QTextCursor.KeepAnchor)
        self.design_text.setTextCursor(cursor)
        self.design_text.centerCursor()
        self.design_text.setFocus(Qt.OtherFocusReason)
        self._status_bar.display_error(error)

    def file_changed(self, path):
        res = QMessageBox.warning(self, SOFTWARE_NAME,
                     'Another application has modified the file\n\n%s\n\n'
                     'Do you wish to reload the state machine ?' %
                     QDir.toNativeSeparators(path),
                     QMessageBox.Yes | QMessageBox.No,
                     QMessageBox.Yes)
        if res == QMessageBox.Yes:
            finf = QFileInfo(path)
            file_base = finf.path() + '/' + finf.completeBaseName()
            self.load_files(file_base)

    def offer_save(self):
        if self._model.is_dirty():
            res = QMessageBox.warning(self, SOFTWARE_NAME,
                         'Save changes to %s before proceeding?' % QDir.toNativeSeparators(self._controller.file_base()),
                         QMessageBox.Discard | QMessageBox.Save | QMessageBox.Cancel,
                         QMessageBox.Save)
            if res == QMessageBox.Cancel:
                return False
            if res == QMessageBox.Save:
                if not self.cmd_save():
                    return False
        return True

    def cmd_new_diagram(self, name=''):
        ctrl = self._controller.new_diagram(name)
        self._tabs_wg.setCurrentWidget(ctrl.view())
        return ctrl

    def _on_diagrams_cleared(self):
        self._diagram_ctrls.clear()
        self._tabs_wg.clear()
        self._tabs_wg.addTab(self._design_page, 'Design')

    def _on_diagram_added(self, ctrl):
        self._diagram_ctrls[ctrl.view()] = ctrl
        stack = ctrl.undo_stack()
        stack.canUndoChanged.connect(self._update_undo_redo_actions)
        stack.canRedoChanged.connect(self._update_undo_redo_actions)
        self._tabs_wg.addTab(ctrl.view(), ctrl.name())

    def load_files(self, file_base):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            error = self._controller.load_files(file_base)
        finally:
            QApplication.restoreOverrideCursor()
        if error:
            QMessageBox.warning(self, SOFTWARE_NAME, error)
            return False
        return True

    def save_files(self, file_base):
        # we don't want to watch the files we're saving
        self._unwatch_files()
        error = self._controller.save_files(file_base)
        if error:
            QMessageBox.warning(self, SOFTWARE_NAME, error)
            return False
        return True

    def _unwatch_files(self):
        watched = self._file_watcher.files()
        if watched:
            self._file_watcher.removePaths(watched)

    def set_current_file(self, file_base):
        self._unwatch_files()
        self.update_title()

        if file_base:
            smd_file = file_base + '.smd'
            smv_file = file_base + '.smv'
            if QFile.exists(smd_file):
                self._file_watcher.addPath(smd_file)
            if QFile.exists(smv_file):
                self._file_watcher.addPath(smv_file)

            settings = QSettings()
            files = settings.value("recentFileList", [])
            files = [f for f in files if f != file_base]
            files.insert(0, file_base)
            files = files[:MAX_RECENT_FILES]
            settings.setValue("recentFileList", files)

            self.update_recent_file_actions()

    def update_recent_file_actions(self):
        settings = QSettings()
        files = settings.value("recentFileList", [])
        num_recent_files = min(len(files), MAX_RECENT_FILES)
        for i in range(num_recent_files):
            text = '&%d %s' % (i + 1, self.stripped_name(files[i]))
            self._recent_file_actions[i].setText(text)
            self._recent_file_actions[i].setData(files[i])
            self._recent_file_actions[i].setVisible(True)
        for i in range(num_recent_files, MAX_RECENT_FILES):
            self._recent_file_actions[i].setVisible(False)
        self._recent_file_separator.setVisible(num_recent_files > 0)

    def update_title(self):
        title = ''
        file_base = self._controller.file_base()
        if file_base:
            title += self.stripped_name(file_base)
        title += '[*] - ' + SOFTWARE_NAME
        self.setWindowTitle(title)

    def stripped_name(self, file_base):
        return QFileInfo(file_base).fileName()

    def currentTabChanged(self, index):
        ctrl = self._current_diagram_ctrl()
        is_diag = ctrl is not None
        if is_diag:
            ctrl.refresh()
            if self._sim_dock.isVisible():
                self._sim_reset()
        for m in ("Zoom in", "Zoom out", "100%",
                  "Auto colorize all states",
                  "Auto layout all states"):
            if m in self._menu_actions:
                self._menu_actions[m].setEnabled(is_diag)
        for m in ("Export...", "Import..."):
            if m in self._menu_actions:
                self._menu_actions[m].setEnabled(True)
        for m in ("Find...", "Find Next", "Find Previous"):
            self._menu_actions[m].setEnabled(not is_diag)
        for m in ("Next error", "Previous error"):
            if m in self._menu_actions:
                self._menu_actions[m].setEnabled(not is_diag)
        self._update_undo_redo_actions()

    def tabCloseRequested(self, index):
        ctrl = self._diagram_ctrls.get(self._tabs_wg.widget(index))
        if ctrl is None:
            return
        res = QMessageBox.warning(self, SOFTWARE_NAME,
                     'Do you really want to discard the selected view?',
                     QMessageBox.Discard | QMessageBox.Cancel,
                     QMessageBox.Cancel)
        if res == QMessageBox.Cancel:
            return
        self._tabs_wg.removeTab(index)
        del self._diagram_ctrls[ctrl.view()]
        self._controller.remove_diagram(ctrl)

    def eventFilter(self, object, event):
        if event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Escape:
                if self._find_combo_wg == object:
                    self._search_wg.hide()
        return super(MainWindow, self).eventFilter(object, event)

    def write_settings(self):
        settings = QSettings()
        settings.beginGroup('MainWindow');
        settings.setValue('geometry', self.saveGeometry())
        settings.setValue('state', self.saveState())
        settings.endGroup();

    def read_settings(self):
        settings = QSettings()
        settings.beginGroup('MainWindow');
        self.restoreGeometry(settings.value('geometry', QByteArray()))
        self.restoreState(settings.value('state', QByteArray()))
        settings.endGroup();


def msg_excepthook(type, value, tback):
    msg = ''.join(traceback.format_exception(type, value, tback))
    res = QMessageBox.warning(None, "Software exception", msg)
    sys.__excepthook__(type, value, tback)


def main():
    parser = OptionParser()
    (options, args) = parser.parse_args()

    if len(args) > 0:
        initial_file = sys.argv[1]
    else:
        initial_file = None

    sys.excepthook = msg_excepthook

    app = QApplication(sys.argv)
    icon = QIcon(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              'statemachine_designer.png'))
    app.setWindowIcon(icon)
    QCoreApplication.setOrganizationName(ORGANIZATION_NAME)
    QCoreApplication.setOrganizationDomain(ORGANIZATION_DOMAIN)
    QCoreApplication.setApplicationName(SOFTWARE_NAME)
    wnd = MainWindow(initial_file)
    wnd.setWindowIcon(icon)
    wnd.show()
    app.exec()
    return 0


if __name__ == "__main__":
    sys.exit(main())
