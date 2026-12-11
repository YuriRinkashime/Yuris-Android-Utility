from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

NAV_PATHS = {
    "ADB": '<rect x="6" y="2.5" width="12" height="19" rx="2.5"/><path d="M10 18h4M10 6h4"/>',
    "Fastboot": '<path d="m13 2-8 12h6l-1 8 9-12h-6z"/>',
    "Scrcpy": '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4m-2-13 5 2.5-5 2.5z"/>',
    "Logcat": '<path d="M4 4h16v16H4zM8 8h8m-8 4h8m-8 4h5"/>',
    "ROM Tools": '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3m-12-3h6"/>',
    "Extras": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M17.5 14v7M14 17.5h7"/>',
}

APP_SVG = """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs><linearGradient id="bg" x2="100%" y2="100%">
    <stop stop-color="#0F172A"/><stop offset="1" stop-color="#16387A"/>
  </linearGradient></defs>
  <rect x="3" y="3" width="58" height="58" rx="15" fill="url(#bg)" stroke="#3B82F6" stroke-width="2"/>
  <path d="M22 20l10 13 10-13M32 33v13" stroke="#F8FAFC" stroke-width="4.5"
        stroke-linecap="round" stroke-linejoin="round" fill="none"/>
  <path d="M14 31l-4 4 4 4m36-8 4 4-4 4" stroke="#60A5FA" stroke-width="2.5"
        stroke-linecap="round" stroke-linejoin="round" fill="none"/>
</svg>
"""


def svg_pixmap(svg: str, size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    renderer.render(painter)
    painter.end()
    return pixmap


def navigation_icon(name: str) -> QIcon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="#93C5FD" stroke-width="1.8" stroke-linecap="round" '
           f'stroke-linejoin="round">{NAV_PATHS[name]}</svg>')
    icon = QIcon()
    for scale in (1, 2, 3):
        pixmap = svg_pixmap(svg, 16 * scale)
        pixmap.setDevicePixelRatio(scale)
        icon.addPixmap(pixmap)
    return icon
