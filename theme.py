"""主题配色与 QSS。"""

DARK = {
    "name": "dark",
    "bg": "#1B1B1F",
    "panel": "#1F1F24",
    "surface": "#26262C",
    "surface2": "#2E2E35",
    "hover": "#31313A",
    "border": "#3A3A42",
    "text": "#F2F2F5",
    "text2": "#B4B4BC",
    "text3": "#7C7C86",
    "accent": "#4CC2FF",
    "accent_dim": "#1E4A63",
    "accent_text": "#0B2430",
    "star": "#FFC83D",
    "danger": "#FF6B6B",
    "ok": "#4ADE80",
    "shadow": (0, 0, 0, 140),
}

LIGHT = {
    "name": "light",
    "bg": "#EDEDF1",
    "panel": "#F7F7FA",
    "surface": "#FFFFFF",
    "surface2": "#F1F1F5",
    "hover": "#EDEDF3",
    "border": "#DEDEE5",
    "text": "#1A1A1E",
    "text2": "#5A5A63",
    "text3": "#8A8A94",
    "accent": "#0067C0",
    "accent_dim": "#CCE4F7",
    "accent_text": "#FFFFFF",
    "star": "#E5A100",
    "danger": "#C42B1C",
    "ok": "#107C10",
    "shadow": (0, 0, 0, 60),
}

FONT_FAMILY = "Microsoft YaHei UI"


def get(name: str) -> dict:
    return LIGHT if (name or "").lower() == "light" else DARK


def stylesheet(t: dict) -> str:
    return f"""
* {{ font-family: "{FONT_FAMILY}"; }}
QWidget {{
    color: {t['text']};
    font-size: 13px;
}}

QFrame#Panel {{
    background: {t['panel']};
    border-radius: 14px;
    border: 1px solid {t['border']};
}}

QLineEdit#Search {{
    background: {t['surface']};
    border: 1px solid {t['border']};
    border-radius: 9px;
    padding: 7px 10px;
    color: {t['text']};
    font-size: 14px;
    selection-background-color: {t['accent']};
    selection-color: {t['accent_text']};
}}
QLineEdit#Search:focus {{
    border: 1px solid {t['accent']};
    background: {t['surface']};
}}

QPushButton {{
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 6px 10px;
    color: {t['text2']};
}}
QPushButton:hover {{ background: {t['hover']}; color: {t['text']}; }}
QPushButton:pressed {{ background: {t['surface2']}; }}
QPushButton:checked {{ background: {t['accent_dim']}; color: {t['text']}; font-weight: 600; }}

QPushButton#TabBtn {{
    padding: 5px 14px;
    border-radius: 12px;
    font-size: 12px;
    color: {t['text2']};
}}
QPushButton#TabBtn:checked {{
    background: {t['accent']};
    color: {t['accent_text']};
    font-weight: 600;
}}
QPushButton#TabBtn:hover {{ color: {t['text']}; }}

QPushButton#GhostIcon {{
    padding: 4px;
    border-radius: 6px;
    font-size: 15px;
}}

QPushButton#Primary {{
    background: {t['accent']};
    color: {t['accent_text']};
    border-radius: 8px;
    padding: 8px 18px;
    font-weight: 600;
}}
QPushButton#Primary:hover {{ background: {t['accent']}; }}

QPushButton#Danger {{
    color: {t['danger']};
}}

QListView {{
    background: transparent;
    border: none;
    outline: none;
}}
QListView::item {{ border: none; }}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px 0;
}}
QScrollBar::handle:vertical {{
    background: {t['border']};
    border-radius: 5px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{ background: {t['text3']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QLabel#Hint {{ color: {t['text3']}; font-size: 11px; }}
QLabel#Empty {{ color: {t['text3']}; font-size: 13px; }}
QLabel#SectionTitle {{ color: {t['text2']}; font-size: 12px; font-weight: 600; }}

QMenu {{
    background: {t['surface']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 22px 6px 12px;
    border-radius: 5px;
    color: {t['text']};
}}
QMenu::item:selected {{ background: {t['hover']}; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px 8px; }}

QCheckBox {{ color: {t['text2']}; spacing: 8px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px;
    border-radius: 4px;
    border: 1px solid {t['border']};
    background: {t['surface']};
}}
QCheckBox::indicator:checked {{
    background: {t['accent']};
    border: 1px solid {t['accent']};
}}

QSpinBox, QComboBox, QLineEdit#Field {{
    background: {t['surface']};
    border: 1px solid {t['border']};
    border-radius: 6px;
    padding: 5px 8px;
    color: {t['text']};
    min-height: 22px;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 0px;
    border: none;
    background: transparent;
}}
QSpinBox {{
    padding-right: 8px;
}}
QKeySequenceEdit {{
    background: {t['surface']};
    border: 1px solid {t['border']};
    border-radius: 6px;
    padding: 2px 4px;
    min-height: 26px;
}}
QKeySequenceEdit QLineEdit {{
    background: transparent;
    border: none;
    color: {t['text']};
    padding: 2px 4px;
}}
QKeySequenceEdit:focus {{
    border: 1px solid {t['accent']};
}}
QSpinBox:focus, QComboBox:focus, QLineEdit#Field:focus {{ border: 1px solid {t['accent']}; }}
QComboBox QAbstractItemView {{
    background: {t['surface']};
    border: 1px solid {t['border']};
    selection-background-color: {t['accent_dim']};
}}

QDialog {{ background: {t['panel']}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QPlainTextEdit, QTextEdit {{
    background: {t['surface']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    color: {t['text']};
    padding: 6px 8px;
    selection-background-color: {t['accent_dim']};
    selection-color: {t['text']};
}}
QPlainTextEdit:focus, QTextEdit:focus {{ border: 1px solid {t['accent']}; }}

QPushButton#ConvBtn {{
    background: {t['surface']};
    border: 1px solid {t['border']};
    border-radius: 7px;
    padding: 6px 8px;
    color: {t['text2']};
    font-size: 12px;
    text-align: center;
}}
QPushButton#ConvBtn:hover {{
    background: {t['hover']};
    border-color: {t['accent_dim']};
    color: {t['text']};
}}
QPushButton#ConvBtn:disabled {{ color: {t['text3']}; }}
QPushButton#ConvBtnHint {{
    background: {t['surface']};
    border: 1px solid {t['accent']};
    border-radius: 7px;
    padding: 6px 8px;
    color: {t['accent']};
    font-size: 12px;
    text-align: center;
}}
QPushButton#ConvBtnHint:hover {{ background: {t['accent_dim']}; color: {t['text']}; }}

QToolTip {{
    background: {t['surface']};
    color: {t['text']};
    border: 1px solid {t['border']};
    padding: 4px 8px;
}}
"""
