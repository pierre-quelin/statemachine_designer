"""Application colors, grouped by role. Change a color here only."""

from PySide6.QtGui import QColor


class Diagram:
    LINE = QColor('#990033')            # state borders, separators, transitions
    TEXT = QColor('#000000')            # state names, actions, transition labels
    PSEUDO_STATE = QColor('#000000')    # initial pseudo-state fill
    OUT_OF_PARENT = QColor('#ff0000')   # vertex drawn outside its parent state
    SHADOW = QColor(0, 0, 0, 70)
    HANDLE_BORDER = QColor('#000000')   # resize handles
    HANDLE_FILL = QColor('#ffffff')
    SELECTION = QColor('#000000')       # dotted selection outline of transitions
    EXPORT_BACKGROUND = QColor('#ffffff')
    AUTO_COLORIZE_BACKGROUNDS = ('#c0c0c0', '#e0e0e0', '#ffd0d0', '#ffffcc',
                                 '#d0ffd0')

class Editor:
    JSON_KEY = QColor('#0451a5')
    JSON_STRING = QColor('#a31515')
    JSON_NUMBER = QColor('#098658')
    JSON_KEYWORD = QColor('#0000ff')
    JSON_PUNCTUATION = QColor('#393939')
    JSON_ERROR = QColor('#c00000')
    JSON_ERROR_BACKGROUND = QColor(255, 200, 200, 120)
    DESIGN_ERROR = QColor('#c27c00')
    DESIGN_ERROR_BACKGROUND = QColor(255, 240, 180, 120)
    GUTTER_BACKGROUND = QColor('#f0f0f0')
    GUTTER_TEXT = QColor('#808080')
    COMPLETION_DESCRIPTION = QColor('#808080')


class Help:
    TEXT = QColor('#24292f')
    HEADING = QColor('#990033')
    LINK = QColor('#0b62c4')
    TABLE_BORDER = QColor('#d0d7de')
    TABLE_HEADER_BACKGROUND = QColor('#f3f4f6')
    CODE_TEXT = QColor('#0451a5')
    CODE_BACKGROUND = QColor('#eef1f4')
    SEARCH_MATCH = QColor('#fff59d')
    SEARCH_CURRENT = QColor('#ffb74d')


class Window:
    OUTLINE_BACKGROUND_ACTIVE = QColor('#d9dfe7')
    OUTLINE_BACKGROUND_INACTIVE = QColor('#ededed')
    OUTLINE_HEADER = QColor('#808080')
