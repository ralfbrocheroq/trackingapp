"""
Central design system for the Watchtower client (applied once in main.py).

Widgets opt into looks with setObjectName(...):
    PageTitle, Heading, SectionLabel, HelpText, BigNumber   (QLabel)
    StatusPill + property "state" = idle | working | break  (QLabel)
    PrimaryButton, DangerButton                             (QPushButton)
    Card                                                    (QFrame)
"""

from PySide6.QtGui import QFont

BG = "#FFFFFF"
BG_SUBTLE = "#F7F7F8"
BG_HOVER = "#F1F1F3"
BORDER = "#E4E4E7"
BORDER_STRONG = "#D4D4D8"

TEXT_PRIMARY = "#18181B"
TEXT_SECONDARY = "#71717A"
TEXT_MUTED = "#A1A1AA"

ACCENT = "#4F46E5"
ACCENT_HOVER = "#4338CA"
ACCENT_PRESSED = "#3730A3"
ACCENT_SOFT = "#EEF2FF"

SUCCESS = "#16A34A"
SUCCESS_SOFT = "#F0FDF4"
DANGER = "#DC2626"
DANGER_SOFT = "#FEF2F2"
WARNING = "#D97706"
WARNING_SOFT = "#FFFBEB"

FONT_FAMILY = '"Segoe UI", "Helvetica Neue", Helvetica, Arial, sans-serif'
FONT_SIZE_BASE = 12
FONT_SIZE_SMALL = 11
FONT_SIZE_TITLE = 18
FONT_SIZE_HEADING = 14


def apply_theme(app) -> None:
    app.setFont(QFont(FONT_FAMILY.split(",")[0].strip('"'), 10))
    app.setStyleSheet(_STYLESHEET)


def repolish(widget) -> None:
    """Call after changing a dynamic property (e.g. StatusPill state) so the stylesheet re-applies."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


_STYLESHEET = f"""
* {{ font-family: {FONT_FAMILY}; font-size: {FONT_SIZE_BASE}px; color: {TEXT_PRIMARY}; }}
QMainWindow, QDialog, QWidget {{ background-color: {BG}; }}
QLabel {{ background: transparent; }}

QLabel#PageTitle {{ font-size: {FONT_SIZE_TITLE}px; font-weight: 600; padding: 2px 0px; }}
QLabel#Heading {{ font-size: {FONT_SIZE_HEADING}px; font-weight: 600; }}
QLabel#SectionLabel {{ font-size: {FONT_SIZE_SMALL}px; font-weight: 600; color: {TEXT_SECONDARY}; padding: 2px 0px; }}
QLabel#HelpText {{ font-size: {FONT_SIZE_SMALL}px; color: {TEXT_SECONDARY}; }}
QLabel#BigNumber {{ font-size: 28px; font-weight: 600; }}

QLabel#StatusPill {{
    background-color: {BG_SUBTLE}; color: {TEXT_SECONDARY};
    border: 1px solid {BORDER}; border-radius: 11px;
    padding: 3px 12px; font-weight: 600;
}}
QLabel#StatusPill[state="working"] {{ background-color: {SUCCESS_SOFT}; color: {SUCCESS}; border-color: #BBF7D0; }}
QLabel#StatusPill[state="break"] {{ background-color: {WARNING_SOFT}; color: {WARNING}; border-color: #FDE68A; }}

QFrame#Card {{ background-color: {BG}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#Card QLabel {{ background: transparent; }}

QPushButton {{
    background-color: {BG}; color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG}; border-radius: 6px;
    padding: 5px 12px; min-height: 20px;
}}
QPushButton:hover {{ background-color: {BG_HOVER}; border-color: {TEXT_MUTED}; }}
QPushButton:pressed {{ background-color: {BORDER}; }}
QPushButton:disabled {{ color: {TEXT_MUTED}; background-color: {BG_SUBTLE}; border-color: {BORDER}; }}

QPushButton#PrimaryButton {{ background-color: {ACCENT}; color: white; border: 1px solid {ACCENT}; font-weight: 600; }}
QPushButton#PrimaryButton:hover {{ background-color: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#PrimaryButton:pressed {{ background-color: {ACCENT_PRESSED}; }}
QPushButton#PrimaryButton:disabled {{ background-color: {BORDER_STRONG}; border-color: {BORDER_STRONG}; color: white; }}

QPushButton#DangerButton {{ background-color: {BG}; color: {DANGER}; border: 1px solid #FCA5A5; }}
QPushButton#DangerButton:hover {{ background-color: {DANGER_SOFT}; border-color: {DANGER}; }}
QPushButton#DangerButton:disabled {{ color: {TEXT_MUTED}; border-color: {BORDER}; background-color: {BG_SUBTLE}; }}

QLineEdit, QComboBox, QDateEdit, QSpinBox, QTextEdit {{
    background-color: {BG}; border: 1px solid {BORDER_STRONG}; border-radius: 6px;
    padding: 4px 8px; selection-background-color: {ACCENT_SOFT}; selection-color: {ACCENT};
}}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus, QTextEdit:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit:disabled {{ background-color: {BG_SUBTLE}; color: {TEXT_MUTED}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{
    background-color: {BG}; border: 1px solid {BORDER};
    selection-background-color: {ACCENT_SOFT}; selection-color: {ACCENT}; outline: none;
}}
QTextEdit {{ padding: 8px; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; top: -1px; background: {BG}; }}
QTabBar::tab {{
    background: transparent; color: {TEXT_SECONDARY}; padding: 8px 16px; margin-right: 2px;
    border-bottom: 2px solid transparent; font-weight: 500;
}}
QTabBar::tab:selected {{ color: {ACCENT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT_PRIMARY}; }}

QTableWidget, QListWidget {{
    background-color: {BG}; border: 1px solid {BORDER}; border-radius: 8px;
    gridline-color: {BORDER}; outline: none; alternate-background-color: {BG_SUBTLE};
}}
QTableWidget::item, QListWidget::item {{ padding: 4px 6px; border-bottom: 1px solid {BORDER}; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background-color: {ACCENT_SOFT}; color: {TEXT_PRIMARY}; }}
QHeaderView::section {{
    background-color: {BG_SUBTLE}; color: {TEXT_SECONDARY}; padding: 6px 8px; border: none;
    border-bottom: 1px solid {BORDER}; border-right: 1px solid {BORDER};
    font-weight: 600; font-size: {FONT_SIZE_SMALL}px;
}}
QTableCornerButton::section {{ background-color: {BG_SUBTLE}; border: none; }}

QScrollArea {{ border: 1px solid {BORDER}; border-radius: 8px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0px; }}
QScrollBar::handle:vertical {{ background: {BORDER_STRONG}; border-radius: 5px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {TEXT_MUTED}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {BORDER_STRONG}; border-radius: 5px; min-width: 24px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}

QToolTip {{ background-color: {TEXT_PRIMARY}; color: white; border: none; padding: 4px 8px; }}
QMessageBox {{ background-color: {BG}; }}
QStackedWidget {{ background: transparent; }}
"""