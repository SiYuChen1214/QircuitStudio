"""功能區的向量圖示：每個命令一個線條圖示，顏色跟著主題權杖。

圖示用 24×24 的 SVG 線稿（圓角線頭、1.8 線寬，和 `icons.py` 的執行／復原同一個風格），
用 QtSvg 畫成兩倍解析度的點陣圖，所以不需要圖檔、換主題只是換顏色。
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QMenu, QStyle, QStyleOptionMenuItem, QWidget

SIZE = 24
SCALE = 4  # 大按鈕的圖示有 36 px，點陣圖要夠大才不會糊
_HEAD = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="C" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
)

_FILE = (
    '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>'
)
_SEARCH = '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>'
_RESTART = '<path d="M20 12a8 8 0 1 1-2.5-5.8"/><path d="M20 4v5h-5"/>'
_CODE = '<path d="M8 8l-4 4 4 4M16 8l4 4-4 4M14 5l-4 14"/>'
_TRASH = '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>'
_LAYERS = '<path d="M12 4l9 4.5-9 4.5-9-4.5z"/><path d="M3 12.5l9 4.5 9-4.5"/><path d="M3 16.5l9 4.5 9-4.5"/>'
_WAVE = '<path d="M3 12h3l2-6 4 12 3-9 2 3h4"/>'
_SAVE = '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4"/><path d="M8 20v-6h8v6"/>'
_BARS = '<path d="M5 20V10M12 20V4M19 20v-7"/>'
_SLIDERS = '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>'
_TABLE = _FILE.replace("M14 3v5h5", "M14 3v5h5") + '<path d="M8 12h8M8 16h8M12 12v6"/>'
_PLUS_BOX = '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M12 8v8M8 12h8"/>'
_EXPORT = '<path d="M5 13v5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5"/><path d="M12 15V3"/><path d="M7.5 7.5L12 3l4.5 4.5"/>'
_IMPORT = '<path d="M5 13v5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5"/><path d="M12 3v12"/><path d="M7.5 10.5L12 15l4.5-4.5"/>'
_PANES = '<rect x="3" y="4" width="18" height="16" rx="2"/>'
_ARROWS = '<path d="M5 8h13l-3-3M19 16H6l3 3"/>'
_ZOOM = '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>'

GLYPHS: dict[str, str] = {
    "new": _FILE + '<path d="M12 12v6M9 15h6"/>',
    "open": '<path d="M3 18V6a1 1 0 0 1 1-1h5l2 2h7a1 1 0 0 1 1 1v2"/><path d="M3 18l3-8h16l-3 8z"/>',
    "recent": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "save": _SAVE,
    "save_as": '<path d="M5 4h10l3 3v4"/><path d="M5 4v16h6"/><path d="M8 4v5h6"/><path d="M13 20l1-3 6-6 2 2-6 6z"/>',
    "import": _IMPORT,
    "export": _EXPORT,
    "qasm": _FILE + '<path d="M10 13l-2 2 2 2M14 13l2 2-2 2"/>',
    "latex": _FILE + '<path d="M9 12h6M9 16h6"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.5"/><path d="M4 18l5-5 4 4 3-3 4 4"/>',
    "table": _TABLE,
    "power": '<path d="M12 3v8"/><path d="M7 6.5a8 8 0 1 0 10 0"/>',
    "restart": _RESTART,
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    "redo": '<path d="M15 14l5-5-5-5"/><path d="M20 9H10a6 6 0 0 0 0 12h3"/>',
    "paste": '<rect x="6" y="5" width="12" height="16" rx="2"/><path d="M9 5V4h6v1"/><path d="M9 12h6M9 16h6"/>',
    "cut": '<circle cx="6" cy="18" r="3"/><circle cx="18" cy="18" r="3"/><path d="M8 16L18 4M16 16L6 4"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    "duplicate": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M4 16V6a2 2 0 0 1 2-2h10"/><path d="M14 11v6M11 14h6"/>',
    "select_all": '<rect x="4" y="4" width="16" height="16" rx="2" stroke-dasharray="3 3"/><path d="M9 12l2 2 4-4"/>',
    "code": _CODE,
    "list": '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
    "play": '<path d="M7 5l12 7-12 7z" fill="C"/>',
    "pause": '<rect x="6" y="5" width="4.5" height="14" rx="1.2" fill="C" stroke="none"/>'
    '<rect x="13.5" y="5" width="4.5" height="14" rx="1.2" fill="C" stroke="none"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" fill="C"/>',
    "library": '<rect x="4" y="4" width="4" height="16" rx="1"/><rect x="10" y="4" width="4" height="16" rx="1"/><path d="M16.5 5.5l3.5 14"/>',
    "bell": '<circle cx="8" cy="12" r="3.5"/><circle cx="16" cy="12" r="3.5"/><path d="M11 12h2"/>',
    "bookmark": '<path d="M7 4h10v16l-5-4-5 4z"/>',
    "matrix": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M12 4v16M4 12h16"/>',
    "cube": '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12v9M12 12L4 7.5"/>',
    "expand": '<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/><path d="M4 4l5 5M20 4l-5 5M4 20l5-5M20 20l-5-5"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "trash": _TRASH,
    "layers": _LAYERS,
    "register_c": '<path d="M3 9h18M3 15h18M7 5v14"/>',
    "rename": '<path d="M4 20l1-4L16 5l3 3L8 19z"/><path d="M14 7l3 3"/>',
    "plus_box": _PLUS_BOX,
    "minus_box": '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 12h8"/>',
    "swap": _ARROWS,
    "clear": '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
    "col_insert": '<rect x="4" y="4" width="7" height="16" rx="1"/><path d="M17 8v8M13 12h8"/>',
    "col_delete": '<rect x="4" y="4" width="7" height="16" rx="1"/><path d="M14 9l6 6M20 9l-6 6"/>',
    "col_compact": '<path d="M4 5v14M20 5v14M9 12h6M9 12l2-2M9 12l2 2M15 12l-2-2M15 12l-2 2"/>',
    "zoom_in": _ZOOM + '<path d="M11 8v6M8 11h6"/>',
    "zoom_out": _ZOOM + '<path d="M8 11h6"/>',
    "zoom_reset": _ZOOM + '<path d="M10 9l1-1v6"/>',
    "step_prev": '<path d="M17 5l-8 7 8 7z"/>',
    "step_next": '<path d="M7 5l8 7-8 7z"/>',
    "step_reset": '<path d="M6 5v14"/><path d="M18 5l-9 7 9 7z"/>',
    "step_end": '<path d="M18 5v14"/><path d="M6 5l9 7-9 7z"/>',
    "play_pause": '<path d="M6 5l8 7-8 7z"/><path d="M18 6v12"/>',
    "more": '<path d="M6 12h.01M12 12h.01M18 12h.01" stroke-width="3"/>',
    "noise": _WAVE,
    "noise_off": _WAVE + '<path d="M4 4l16 16"/>',
    "chip": '<rect x="7" y="7" width="10" height="10" rx="1"/><path d="M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "profile": '<path d="M5 4h10l4 4v12H5z"/><path d="M8 13h8M8 17h5"/>',
    "bars": _BARS,
    "sliders": _SLIDERS,
    "transpile": '<path d="M4 7h8l4 10h4M4 17h8l4-10h4"/>',
    "grid": '<rect x="3" y="3" width="8" height="8" rx="1.5"/><rect x="13" y="3" width="8" height="8" rx="1.5"/><rect x="3" y="13" width="8" height="8" rx="1.5"/><rect x="13" y="13" width="8" height="8" rx="1.5"/>',
    "camera": '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
    "layout_top": _PANES + '<path d="M3 15h18"/>',
    "layout_mid": _PANES + '<path d="M3 12h18"/>',
    "layout_low": _PANES + '<path d="M3 9h18"/>',
    "layout_reset": '<path d="M4 12a8 8 0 1 0 2.5-5.8"/><path d="M4 4v5h5"/>',
    "maximize": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "panels": _PANES + '<path d="M9 4v16M9 12h12"/>',
    "terminal": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 10l3 2-3 2M12 15h5"/>',
    "workspace_save": '<rect x="3" y="4" width="14" height="16" rx="2"/><path d="M17 12h4M19 10v4"/>',
    "theme": '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="C"/>',
    "palette": '<path d="M12 3a9 9 0 1 0 0 18c1.5 0 2-1 1.5-2.2-.6-1.4.2-2.8 1.8-2.8H18a3 3 0 0 0 3-3C21 7 17 3 12 3z"/><circle cx="8" cy="11" r="1"/><circle cx="12" cy="7.5" r="1"/><circle cx="16" cy="11" r="1"/>',
    # 設定：八齒齒輪（以前是圓圈加八條放射線，看起來像太陽／亮度）
    "gear": '<path d="M10.11 4.95L10.51 2.62L13.49 2.62L13.89 4.95A7.3 7.3 0 0 1 15.65 5.68L15.65 5.68L17.58 4.31L19.69 6.42L18.32 8.35A7.3 7.3 0 0 1 19.05 10.11L19.05 10.11L21.38 10.51L21.38 13.49L19.05 13.89A7.3 7.3 0 0 1 18.32 15.65L18.32 15.65L19.69 17.58L17.58 19.69L15.65 18.32A7.3 7.3 0 0 1 13.89 19.05L13.89 19.05L13.49 21.38L10.51 21.38L10.11 19.05A7.3 7.3 0 0 1 8.35 18.32L8.35 18.32L6.42 19.69L4.31 17.58L5.68 15.65A7.3 7.3 0 0 1 4.95 13.89L4.95 13.89L2.62 13.49L2.62 10.51L4.95 10.11A7.3 7.3 0 0 1 5.68 8.35L5.68 8.35L4.31 6.42L6.42 4.31L8.35 5.68A7.3 7.3 0 0 1 10.11 4.95Z"/><circle cx="12" cy="12" r="3"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7"/><path d="M12 17h.01"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/>',
    "keyboard": '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.01M11 10h.01M15 10h.01M7 14h10"/>',
    "plug": '<path d="M9 3v4M15 3v4"/><path d="M6 7h12v4a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>',
    "folder": '<path d="M3 6a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/>',
    "braces": '<path d="M8 4c-2 0-3 1-3 3v2c0 1-1 2-2 3 1 1 2 2 2 3v2c0 2 1 3 3 3M16 4c2 0 3 1 3 3v2c0 1 1 2 2 3-1 1-2 2-2 3v2c0 2-1 3-3 3"/>',
    "block": '<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/>',
    "forward": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "fast_forward": '<path d="M5 6l6 6-6 6M12 6l6 6-6 6"/>',
    "fast_back": '<path d="M19 6l-6 6 6 6M12 6l-6 6 6 6"/>',
    "profile_import": '<path d="M5 4h10l4 4v12H5z"/><path d="M12 9.5v6M9.5 13l2.5 2.5 2.5-2.5"/>',
    "profile_export": '<path d="M5 4h10l4 4v12H5z"/><path d="M12 15.5v-6M9.5 12l2.5-2.5 2.5 2.5"/>',
    "profile_save": '<path d="M5 4h10l4 4v12H5z"/><path d="M9 13.5l2.2 2.2L15.5 11"/>',
    "profile_load": '<path d="M5 4h10l4 4v12H5z"/><path d="M8.5 13.5h6M12.5 11l2.5 2.5-2.5 2.5"/>',
    "settings_import": '<path d="M4 6h9M4 12h5M4 18h9"/><path d="M17 5v10M13.5 11.5L17 15l3.5-3.5"/><path d="M14.5 19h5"/>',
    "settings_export": '<path d="M4 6h9M4 12h5M4 18h9"/><path d="M17 15V5M13.5 8.5L17 5l3.5 3.5"/><path d="M14.5 19h5"/>',
    "qasm2": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9.4 13.3c.2-1.1 1.3-1.6 2.4-1.4 1.4.2 1.9 1.6 1.2 2.7L9.4 18.4h5"/>',
    "qasm3": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9.6 12h4.2l-2.6 2.8c1.7-.1 2.9.8 2.9 2.1 0 1.4-1.3 2.3-3.3 2"/>',
    "table_transpile": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M8 18.5h2.5V16H13v-2.5h2.5V11"/>',
    "table_scan": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M8 18l2.5-4 2 2 3-5"/>',
    "reload": '<path d="M20 12a8 8 0 1 1-2.5-5.8"/><path d="M20 4v5h-5"/><circle cx="12" cy="12" r="1.6" fill="C"/>',
    "sync": '<path d="M4.5 11a7.5 7.5 0 0 1 13-4"/><path d="M18 3v4h-4"/><path d="M19.5 13a7.5 7.5 0 0 1-13 4"/><path d="M6 21v-4h4"/>',
    "trash_custom": '<path d="M10 3l6.5 3.6v7L10 17.2l-6.5-3.6v-7z"/><path d="M10 10.2l6.5-3.6M10 10.2v7M10 10.2l-6.5-3.6"/><path d="M15.5 17.5l5 4M20.5 17.5l-5 4"/>',
    "trash_register": '<path d="M12 3l8.5 4.2L12 11.4 3.5 7.2z"/><path d="M3.5 11.2L12 15.4l8.5-4.2"/><path d="M9.5 18l5 3.6M14.5 18l-5 3.6"/>',
    "link_views": '<rect x="3" y="7" width="7" height="10" rx="1.5"/><rect x="14" y="7" width="7" height="10" rx="1.5"/><path d="M10.5 12h3"/>',
    "windows": '<rect x="3" y="4" width="8" height="7" rx="1.5"/><rect x="13" y="13" width="8" height="7" rx="1.5"/><path d="M14 7h5l-2-2M10 17H5l2 2"/>',
    "chart_line": '<path d="M4 4v16h16"/><path d="M8 15l3.5-4.5 3 2.5 4.5-6"/>',
    "before_after": '<path d="M4 20v-7M9 20V9"/><path d="M13.5 15h6.5M17.5 12l3 3-3 3"/>',
    # 固定基準：時間軸上兩個標記，中間的弧線是「這兩步比較」
    "compare_steps": '<path d="M3 18h18"/><path d="M7 18v-4M17 18v-4"/><path d="M7 10.5c1.5-4 8.5-4 10 0"/><circle cx="7" cy="12" r="1.2" fill="C"/><circle cx="17" cy="12" r="1.2" fill="C"/>',
    # 設為基準：圖釘
    "pin_step": '<path d="M9 4h6l-1 5 3 3H7l3-3z"/><path d="M12 12v8"/>',
    "workspace_code": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M10 9.5l-2.5 2.5 2.5 2.5M14 9.5l2.5 2.5-2.5 2.5"/>',
    "workspace_list": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 9h8M8 12h8M8 15h8"/>',
    "workspace_edit": '<rect x="3" y="5" width="12" height="14" rx="2"/><path d="M13.5 20l.8-3 6-6 2.2 2.2-6 6z"/>',
    # 入門工作區：一株剛發芽的幼苗（不和「布洛赫球」面板共用圖示）
    "workspace_beginner": '<path d="M12 21v-9"/><path d="M12 12C12 8 9 6 5 6c0 4 3 6 7 6z"/><path d="M12 15c0-3 2.5-5 6-5 0 3-2.5 5-6 5z"/>',
    "rule_add": '<path d="M4 6h9M4 12h6M4 18h9"/><path d="M17 11v7M13.5 14.5h7"/>',
    "customize": '<rect x="3" y="5" width="18" height="6" rx="1.5"/><rect x="3" y="13" width="8" height="6" rx="1.5"/><path d="M15 16h5M17.5 13.5v5"/>',
    "sparkles": '<path d="M10 3l1.8 5.2L17 10l-5.2 1.8L10 17l-1.8-5.2L3 10l5.2-1.8z"/><path d="M18 14l.9 2.1L21 17l-2.1.9L18 20l-.9-2.1L15 17l2.1-.9z"/>',
    "visibility": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "density": '<path d="M4 5h16M4 19h16"/><path d="M12 8v3M9.5 9l2.5 2.5L14.5 9M12 16v-3M9.5 15l2.5-2.5 2.5 2.5"/>',
    "maximize_results": '<path d="M4 8V4h4M20 8V4h-4M4 16v4h4M20 16v4h-4"/><path d="M9 16v-3M12 16V8M15 16v-5"/>',
    "restore": '<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>',
    "maximize_code": '<path d="M4 8V4h4M20 8V4h-4M4 16v4h4M20 16v4h-4"/><path d="M10 10l-2 2 2 2M14 10l2 2-2 2"/>',
    "fullscreen": '<path d="M8 3H5a2 2 0 0 0-2 2v3M16 3h3a2 2 0 0 1 2 2v3M8 21H5a2 2 0 0 1-2-2v-3M16 21h3a2 2 0 0 0 2-2v-3"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
    "chevron_up": '<path d="M4 16l8-8 8 8" stroke-width="2.4"/>',  # 左右撐滿，粗一點：小尺寸才看得清楚
    "chevron_down": '<path d="M4 8l8 8 8-8" stroke-width="2.4"/>',
    # 「顯示面板」：保留泛用分割窗給下拉按鈕及未指定圖示的外掛。
    "panel_circuit": '<path d="M2 7h3m7 0h10M2 17h20M17 7v13"/><rect x="5" y="3.5" width="7" height="7" rx="1.5"/><circle cx="17" cy="7" r="1.2" fill="C"/><circle cx="17" cy="17" r="3.5"/>',
    "panel_gates": '<rect x="3" y="3" width="7" height="7" rx="1.4"/><rect x="14" y="3" width="7" height="7" rx="1.4"/><rect x="3" y="14" width="7" height="7" rx="1.4"/><path d="M14 17.5h7M17.5 14v7"/>',
    "panel_toolbar": '<rect x="2" y="6" width="20" height="12" rx="3"/><path d="M7 10v4M12 10v4M17 10v4"/>',
    "panel_inspector": '<g transform="rotate(90 12 12)">' + _SLIDERS + "</g>",
    "panel_code": '<path d="M9 5l-7 7 7 7M15 5l7 7-7 7"/>',
    "panel_experiment": '<path d="M8 3h8M10 3v6L4 18a2 2 0 0 0 1.7 3h12.6a2 2 0 0 0 1.7-3l-6-9V3M7 14h10"/>',
    "panel_histogram": '<path d="M3 21h18"/><path d="M5 19v-7M10 19V4M15 19V9M20 19v-4" stroke-width="2.8"/>',
    "panel_numbers": _PANES + '<path d="M3 9h18M3 14h18M10 4v16"/>',
    "panel_statevector": '<path d="M3 3v18M18 3l4 9-4 9M6.5 8c0 4 1 6 4 6s4-2 4-6M10.5 5v13"/>',
    "panel_bloch": '<circle cx="12" cy="12" r="9.5"/><ellipse cx="12" cy="13.5" rx="9.3" ry="3.3"/><path d="M12 13.5l4.5-6.5M13 7h3.5v3.5"/>',
    "panel_steps": '<path d="M5 5l10 7-10 7z" fill="C"/><path d="M19 5v14"/>',
    "panel_charts": '<path d="M10 3a9 9 0 1 0 11 11H10zM14 2v8h8a9 9 0 0 0-8-8z"/>',
    "panel_quantum_info": '<ellipse cx="12" cy="12" rx="10.5" ry="4" transform="rotate(42 12 12)"/><ellipse cx="12" cy="12" rx="10.5" ry="4" transform="rotate(-42 12 12)"/><circle cx="12" cy="12" r="1" fill="C"/>',
    "panel_compare": '<path d="M12 3v18M8 8H3v11h5M16 5h5v14h-5"/>',
    "panel_scan": '<path d="M3 18c4-1 5-12 9-12s5 11 9 12M12 10v10"/><circle cx="12" cy="6" r="1.8" fill="C"/>',
    "panel_transpile": '<circle cx="5" cy="6" r="2"/><circle cx="5" cy="18" r="2"/><path d="M7 6h2l4 6h8M7 18h2l4-6M17 8l4 4-4 4"/>',
    "panel_noise": '<path d="M2 12h3l2-7 3 14 3-16 3 18 2-9h4"/>',
    # 模型：H 算符、最佳化曲線，以及六種不依賴字型的模型動作。
    "hamiltonian": '<path d="M6 3H3v18h3M18 3h3v18h-3M8 7v10M16 7v10M8 12h8"/>',
    "variational": '<path d="M3 5C5 15 8 19 12 19S19 15 21 5M7 4l4 5M7 9h4V5"/><circle cx="12" cy="19" r="1.7" fill="C"/>',
    "ground_state": '<path d="M4 5h8M4 12h8M4 19h16M18 4v10m-3-3 3 3 3-3"/>',
    "energy_levels": '<path d="M3 4c4 0 5 5 9 5s5-5 9-5M3 19c4 0 5-6 9-6s5 6 9 6"/>',
    "entropy_curve": '<path d="M3 4v16h18M6 16c2 0 2-10 5-10s3 7 5 7 2-4 5-4"/>',
    "trotter_circuit": '<path d="M2 7h3m6 0h11M2 17h11m6 0h3M16 7v7"/><rect x="5" y="4" width="6" height="6" rx="1"/><rect x="13" y="14" width="6" height="6" rx="1"/><circle cx="16" cy="7" r="1.3" fill="C"/>',
    "model_csv": '<path d="M10 18H3V4h14v5M3 9h14M3 14h7M8 4v14M16 12v9m-4-4 4 4 4-4"/>',
    "model_cancel": '<circle cx="12" cy="12" r="9"/><rect x="9" y="9" width="6" height="6" rx="1" fill="C"/>',
    # 另存腳本：折角的文件，裡面是命令列提示符號
    "script": '<path d="M13 3H6v18h12V8zM13 3v5h5"/><path d="M8.5 12l2.5 2.5L8.5 17M12.5 17h3"/>',
    # 執行紀錄：下緣撕開的收據
    "record": '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9.5 8h5M9.5 12h5"/>',
    # Quirk JSON：大括號裡一個向上的匯出箭頭
    "quirk": '<path d="M8 3H6a2 2 0 0 0-2 2v4l-2 3 2 3v4a2 2 0 0 0 2 2h2M16 3h2a2 2 0 0 1 2 2v4l2 3-2 3v4a2 2 0 0 1-2 2h-2"/><path d="M12 17V7M8.5 10.5L12 7l3.5 3.5"/>',
    # 其他外掛的匯出格式：文件和向右的箭頭
    "plugin_export": '<path d="M12 21H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h9l4 4v4"/><path d="M14 3v5h4M10 16h11M17 12l4 4-4 4"/>',
    "dot": '<rect x="5" y="5" width="14" height="14" rx="3"/>',
}

_BY_COMMAND: dict[str, str] = {
    "file.new": "new", "file.open": "open", "file.open_recent": "recent", "file.save": "save",
    "file.save_as": "save_as", "file.import_qasm": "import", "file.export_qasm3": "qasm3",
    "file.export_qasm2": "qasm2", "file.export_latex": "latex", "file.quit": "power",
    "file.export_script": "script",
    "export.figures": "image", "export.csv": "table", "transpile.export_csv": "table_transpile",
    "scan.export_csv": "table_scan", "app.restart": "restart", "export.format.quirk-json": "quirk",
    "edit.undo": "undo", "edit.redo": "redo", "circuit.paste": "paste", "circuit.cut": "cut",
    "circuit.copy": "copy", "circuit.duplicate": "duplicate", "circuit.select_all": "select_all",
    "code.copy_qiskit": "code", "code.copy_qasm": "qasm", "numbers.copy": "list",
    "record.copy": "record",
    "sim.run": "play", "sim.cancel": "stop",
    "template.browse": "library",
    "template.save_current": "bookmark",
    "gate.new_matrix": "matrix", "gate.make_custom": "cube", "gate.expand_custom": "expand",
    "gate.assign_qubits": "link", "gate.delete_custom": "trash_custom",
    "register.add_q": "layers", "register.add_c": "register_c", "register.rename": "rename",
    "register.delete": "trash_register", "circuit.add_qubit": "plus_box", "circuit.remove_qubit": "minus_box",
    "circuit.delete_selection": "trash", "circuit.swap_control_target": "swap",
    "circuit.clear": "clear", "circuit.insert_column": "col_insert",
    "circuit.delete_column": "col_delete", "circuit.compact_columns": "col_compact",
    "view.zoom_in": "zoom_in", "view.zoom_out": "zoom_out", "view.zoom_reset": "zoom_reset",
    "inspect.step_prev": "step_prev", "inspect.step_next": "step_next",
    "inspect.step_reset": "step_reset", "inspect.step_end": "step_end",
    "inspect.play_toggle": "play_pause", "inspect.release": "forward",
    "inspect.toggle_sync": "link_views", "inspect.speed_up": "fast_forward",
    "inspect.speed_down": "fast_back", "inspect.mode_before_after": "before_after",
    "inspect.mode_ideal_noisy": "noise", "inspect.mode_pinned": "compare_steps",
    "inspect.pin_base": "pin_step",
    "noise.add_rule": "rule_add", "noise.pick_backend": "chip", "noise.clear_source": "noise_off",
    "noise.toggle_mitigation": "shield", "noise.save_profile": "profile_save", "noise.load_profile": "profile_load",
    "noise.import_profile": "profile_import", "noise.export_profile": "profile_export",
    "compare.run": "bars", "scan.run": "sliders", "transpile.run": "transpile",
    "view.show_panel.circuit.canvas": "panel_circuit",
    "view.show_panel.gates.palette": "panel_gates",
    "view.show_panel.app.toolbar": "panel_toolbar",
    "view.show_panel.gate.inspector": "panel_inspector",
    "view.show_panel.code.view": "panel_code",
    "view.show_panel.experiment.card": "panel_experiment",
    "view.show_panel.results.histogram": "panel_histogram",
    "view.show_panel.results.numbers": "panel_numbers",
    "view.show_panel.results.statevector": "panel_statevector",
    "view.show_panel.results.bloch": "panel_bloch",
    "view.show_panel.results.steps": "panel_steps",
    "view.show_panel.results.advanced": "panel_charts",
    "view.show_panel.results.info": "panel_quantum_info",
    "view.show_panel.results.compare": "panel_compare",
    "view.show_panel.results.scan": "panel_scan",
    "view.show_panel.results.transpile": "panel_transpile",
    "view.show_panel.noise.editor": "panel_noise",
    "view.show_panel.physics.model": "hamiltonian", "view.show_panel.results.vqe": "variational",
    "physics.ground": "ground_state", "physics.scan": "energy_levels",
    "physics.entropy": "entropy_curve", "physics.circuit": "trotter_circuit",
    "physics.export": "model_csv", "physics.cancel": "model_cancel",
    "view.workspace.all": "grid", "view.workspace.beginner": "workspace_beginner",
    "view.workspace.edit": "workspace_edit", "view.workspace.analysis": "chart_line",
    "view.workspace.code": "workspace_code", "view.workspace.report": "camera",
    "view.layout_circuit": "layout_top", "view.layout_balanced": "layout_mid",
    "view.layout_results": "layout_low", "view.reset_layout": "layout_reset",
    "view.toggle_fullscreen": "fullscreen", "view.toggle_canvas_max": "maximize", "view.toggle_code_max": "maximize_code",
    "view.toggle_results_max": "maximize_results",
    "view.command_palette": "terminal", "workspace.save": "workspace_save",
    "workspace.switch": "windows", "workspace.manage": "workspace_list", "view.toggle_theme": "theme",
    "settings.appearance": "palette", "ribbon.customize": "customize",
    "ribbon.visibility": "visibility",
    "ribbon.toggle_density": "density",
    "settings.open": "gear", "settings.keymap": "keyboard", "settings.plugins": "plug",
    "settings.reload": "reload", "settings.open_folder": "folder", "settings.snippets": "braces",
    "settings.snippets_reload": "sync", "settings.snippets_disable_all": "block",
    "settings.profile_export": "settings_export", "settings.profile_import": "settings_import",
    "help.about": "info", "help.whats_new": "sparkles",
}  # fmt: skip


def glyph_for_command(command_id: str) -> str:
    if command_id in _BY_COMMAND:
        return _BY_COMMAND[command_id]
    if command_id.startswith("template.load.bell"):
        return "bell"
    if command_id.startswith("view.show_panel."):
        return "panels"
    if command_id.startswith("export.format."):
        return "plugin_export"
    return "dot"


def _render(glyph: str, color: QColor) -> QPixmap:
    return _drawn(glyph, color.name())


# 一個主題約三百張，每張 36 KB。要裝得下兩個主題：裝不下時，在兩個主題間來回切換每次都整批重畫
@lru_cache(maxsize=768)
def _drawn(glyph: str, color: str) -> QPixmap:
    """功能區有兩百多個圖示，換模式、換主題、開始與停止執行都要重新拿一次；同一張不重畫。"""
    body = GLYPHS.get(glyph, GLYPHS["dot"])
    svg = (_HEAD + body + "</svg>").replace('"C"', f'"{color}"')
    pix = QPixmap(SIZE * SCALE, SIZE * SCALE)
    pix.setDevicePixelRatio(SCALE)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(painter, QRectF(0, 0, SIZE, SIZE))
    painter.end()
    return pix


def glyph_icon(glyph: str, color: str, disabled_color: str) -> QIcon:
    icon = QIcon()
    icon.addPixmap(_render(glyph, QColor(color)), QIcon.Mode.Normal)
    icon.addPixmap(_render(glyph, QColor(disabled_color)), QIcon.Mode.Disabled)
    return icon


def command_icon(command_id: str, color: str, disabled_color: str) -> QIcon:
    return glyph_icon(glyph_for_command(command_id), color, disabled_color)


class PanelIconMenu(QMenu):
    """只調整選單反白圖示；同一個 QAction 放在「我的功能」時，滑過仍用一般文字色。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._highlighted: dict[tuple[str, str], QIcon] = {}

    def initStyleOption(self, option: QStyleOptionMenuItem, action: QAction) -> None:
        super().initStyleOption(option, action)
        if not (option.state & QStyle.StateFlag.State_Selected) or not action.isEnabled():
            return
        if option.icon.isNull():
            return
        glyph = glyph_for_command(action.objectName().removeprefix("action:"))
        color = option.palette.highlightedText().color()
        key = glyph, color.name()
        if key not in self._highlighted:
            self._highlighted[key] = QIcon(_render(glyph, color))
        option.icon = self._highlighted[key]
